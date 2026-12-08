"""Start, resume and look at runs.

The command line and the web service both go through this file, so a run
behaves the same wherever it was started.

A run's id is also its LangGraph thread id. LangGraph saves the whole state to
SQLite after every node (the "checkpointer"), which is what lets a paused run
be resumed later, from another process.
"""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path
from typing import Callable

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from strap import config, db
from strap.graph import build_graph
from strap.models import STATE_MODELS
from strap.payment import mock_payment
from strap.roles import Roles

StepCallback = Callable[[str, dict], None]


class NotWaiting(Exception):
    """Someone tried to decide a run that is not paused for a decision."""


def open_checkpointer(path: Path | str | None = None) -> SqliteSaver:
    """LangGraph's saved state, in its own SQLite file.

    The serializer is told which of our classes may be loaded back from disk.
    check_same_thread=False is safe here because SqliteSaver locks internally.
    """
    path = Path(path or config.CHECKPOINT_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    serde = JsonPlusSerializer(allowed_msgpack_modules=[(m.__module__, m.__name__) for m in STATE_MODELS])
    return SqliteSaver(sqlite3.connect(path, check_same_thread=False), serde=serde)


def result_label(status: str, outcome: dict | None) -> str:
    """One word for how a run stands: PAID, REJECTED, WAITING, RUNNING, QUEUED, UNCONFIRMED or FAILED."""
    if status == "done":
        return outcome["status"] if outcome else "FAILED"
    return {"waiting": "WAITING", "running": "RUNNING", "queued": "QUEUED"}.get(status, "FAILED")


def settled_status(snapshot) -> tuple[str, str | None]:
    """Where a run stands once the graph has stopped: waiting on a person, done, or failed."""
    if snapshot.interrupts:
        return "waiting", None
    if (snapshot.values or {}).get("outcome") is None:
        # Every path through the graph ends in pay or record_rejection. If this happens, say so plainly.
        return "failed", "the run ended without reaching an outcome"
    return "done", None


def _dump(value):
    if value is None:
        return None
    if isinstance(value, list):
        return [_dump(item) for item in value]
    return value.model_dump() if hasattr(value, "model_dump") else value


class Runner:
    def __init__(
        self,
        roles: Roles,
        *,
        db_path: Path | str | None = None,
        checkpoint_path: Path | str | None = None,
        pay_fn=mock_payment,
        log_path: Path | str | None = config.LOG_FILE,
    ):
        self.db_path = db_path
        self.model = roles.model
        db.ensure_ready(db_path)
        self.saver = open_checkpointer(checkpoint_path)
        self.graph = build_graph(
            roles, db_path=db_path, checkpointer=self.saver, pay_fn=pay_fn, log_path=log_path
        )

    def close(self) -> None:
        self.saver.conn.close()

    @staticmethod
    def _config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": config.RECURSION_LIMIT}

    # --- starting and resuming ------------------------------------------------

    def create(self, file_path: Path | str) -> str:
        """Register a run without starting it (the web service queues runs this way)."""
        run_id = uuid.uuid4().hex[:8]
        db.create_run(run_id, str(file_path), path=self.db_path)
        return run_id

    def execute(self, run_id: str, file_path: Path | str, on_step: StepCallback | None = None) -> dict:
        db.set_run_status(run_id, "running", path=self.db_path)
        return self._drive(run_id, {"file_path": str(file_path), "run_id": run_id}, on_step)

    def start(self, file_path: Path | str, on_step: StepCallback | None = None) -> dict:
        return self.execute(self.create(file_path), file_path, on_step)

    def resume(self, run_id: str, approved: bool, note: str = "", on_step: StepCallback | None = None) -> dict:
        """Answer a paused run. The answer becomes what interrupt() returns inside human_approval."""
        snapshot = self.graph.get_state(self._config(run_id))
        if not snapshot.interrupts or not db.claim_waiting(run_id, self.db_path):
            raise NotWaiting(f"Run {run_id} is not waiting on a decision.")
        return self._drive(run_id, Command(resume={"approved": approved, "note": note}), on_step)

    def _drive(self, run_id: str, graph_input, on_step: StepCallback | None) -> dict:
        try:
            for update in self.graph.stream(graph_input, self._config(run_id), stream_mode="updates"):
                for node, change in update.items():
                    if on_step and not node.startswith("__"):
                        on_step(node, change or {})
        except Exception as error:
            db.set_run_status(run_id, "failed", f"{type(error).__name__}: {error}", self.db_path)
            return self.view(run_id)
        status, error = settled_status(self.graph.get_state(self._config(run_id)))
        db.set_run_status(run_id, status, error, self.db_path)
        return self.view(run_id)

    # --- looking ---------------------------------------------------------------

    def view(self, run_id: str) -> dict | None:
        """Everything about one run, as plain JSON, read from the saved state."""
        row = db.get_run(run_id, self.db_path)
        if row is None:
            return None
        snapshot = self.graph.get_state(self._config(run_id))
        values = snapshot.values or {}
        outcome = _dump(values.get("outcome"))
        status = row["status"]
        return {
            "run_id": run_id,
            "file": Path(row["source"]).name,
            "source": row["source"],
            "created_at": row["created_at"],
            "status": status,
            "result": result_label(status, outcome),
            "error": row["error"],
            "node": snapshot.next[0] if status == "running" and snapshot.next else None,
            "model": self.model,
            "invoice": _dump(values.get("invoice")),
            "extraction": {
                "attempts": values.get("extraction_attempts", 0),
                "findings": _dump(values.get("extraction_findings") or []),
            },
            "validation": {
                "attempts": values.get("validation_attempts", 0),
                "lookups": values.get("lookups") or [],
                "matches": _dump(values.get("matches") or []),
                "findings": _dump(values.get("validation_findings") or []),
            },
            "approval": {
                "decisions": _dump(values.get("decisions") or []),
                "reviews": _dump(values.get("reviews") or []),
                "error": values.get("approval_error"),
            },
            "card": snapshot.interrupts[0].value if snapshot.interrupts else None,
            "human_decision": _dump(values.get("human_decision")),
            "outcome": outcome,
            "timeline": values.get("timeline") or [],
        }

    def summaries(self) -> list[dict]:
        """The inbox: every run, newest first, with just enough to show a row."""
        rows = []
        for row in db.list_runs(self.db_path):
            view = self.view(row["run_id"]) or {}
            invoice = view.get("invoice") or {}
            rows.append(
                {
                    "run_id": row["run_id"],
                    "file": view.get("file"),
                    "created_at": row["created_at"],
                    "status": row["status"],
                    "result": view.get("result"),
                    "node": view.get("node"),
                    "invoice_number": invoice.get("invoice_number"),
                    "vendor": invoice.get("vendor"),
                    "total": invoice.get("total"),
                    "currency": invoice.get("currency"),
                }
            )
        return rows

    # --- starting over ---------------------------------------------------------

    def reset(self) -> None:
        """Forget every processed invoice, every run and every saved state."""
        db.reset(self.db_path)
        self.saver.setup()
        with self.saver.cursor() as cursor:
            cursor.execute("DELETE FROM writes")
            cursor.execute("DELETE FROM checkpoints")
