"""Structured logs: one JSON line per node run.

Every node is wrapped once, in build_graph, so no node has to remember to log.
The wrapper times the node, counts the model's tokens, writes one line to the
log file, and adds the same entry to the run's `timeline` in state (which is
what the web page shows).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.errors import GraphBubbleUp

MODEL_NODES = {"extractor", "validation_agent", "approver", "critic"}


def summarize(node: str, change: dict) -> str:
    """One short line about what a node wrote into state."""
    if node == "read_file":
        return f"{len(change.get('raw_text') or '')} characters"
    if node == "extractor":
        invoice = change.get("invoice")
        if invoice is None:
            return "no reading"
        return f"{invoice.invoice_number}, {len(invoice.line_items)} lines, total {invoice.total}"
    if node == "extraction_gate":
        codes = [f.code for f in change.get("extraction_findings") or []]
        return ("findings: " + ", ".join(codes)) if codes else "ok"
    if node == "validation_agent":
        if change.get("resolution") is None:
            return "no usable report"
        return f"{len(change.get('lookups') or [])} lookups"
    if node == "validation_gate":
        if change.get("validation_error"):
            return "report sent back"
        codes = [f.code for f in change.get("validation_findings") or []]
        return ("findings: " + ", ".join(codes)) if codes else "ok"
    if node == "approver":
        decisions = change.get("decisions") or []
        return decisions[-1].recommendation if decisions else "no decision"
    if node == "critic":
        reviews = change.get("reviews") or []
        return reviews[-1].verdict if reviews else "no review"
    if node == "human_approval":
        decision = change.get("human_decision")
        return ("approved" if decision.approved else "rejected") if decision else "waiting"
    outcome = change.get("outcome")
    return outcome.status if outcome else ""


def _attempt(node: str, state: dict, change: dict) -> int:
    if node == "extractor":
        return change.get("extraction_attempts", 1)
    if node == "validation_agent":
        return change.get("validation_attempts", 1)
    if node == "approver":
        return len(state.get("decisions") or []) + 1
    if node == "critic":
        return len(state.get("reviews") or []) + 1
    return 1


def logged(node: str, fn: Callable[[dict], dict], log_path: Path | str | None, model: str) -> Callable[[dict], dict]:
    """Wrap a node so that every run of it is timed, counted and written down."""

    def wrapper(state: dict) -> dict:
        started = time.perf_counter()
        change: dict = {}
        note = None
        with get_usage_metadata_callback() as usage:
            try:
                change = dict(fn(state) or {})
            except GraphBubbleUp:
                # interrupt() pauses by raising. That is not an error, and it must not be swallowed.
                note = "paused for a person"
                raise
            except Exception as error:
                note = f"error: {type(error).__name__}: {error}"
                raise
            finally:
                tokens_in = sum(u.get("input_tokens", 0) for u in usage.usage_metadata.values())
                tokens_out = sum(u.get("output_tokens", 0) for u in usage.usage_metadata.values())
                entry = {
                    "node": node,
                    "kind": "model" if node in MODEL_NODES else "code",
                    "attempt": _attempt(node, state, change),
                    "ms": round((time.perf_counter() - started) * 1000),
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "summary": note or summarize(node, change),
                }
                _write(log_path, {"ts": _now(), "run_id": state.get("run_id"), "model": model, **entry})
        change["timeline"] = [entry]
        return change

    return wrapper


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _write(log_path: Path | str | None, line: dict) -> None:
    if log_path is None:
        return
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")
