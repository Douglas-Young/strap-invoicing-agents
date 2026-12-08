"""Run every sample and compare each outcome with the answer key.

The key (data/answer_key.csv) says how each file should end when all of them
are run in file-name order on an empty ledger: PAID, REJECTED or WAITING.
"""

from __future__ import annotations

import contextlib
import csv
import io
from pathlib import Path
from typing import Callable

from strap import config
from strap.runner import Runner


def load_answer_key(path: Path | str | None = None) -> dict[str, str]:
    with Path(path or config.ANSWER_KEY).open(newline="", encoding="utf-8") as handle:
        return {row["file"]: row["expected"] for row in csv.DictReader(handle)}


def all_files() -> list[Path]:
    """The brief's samples in file-name order, then our own extra invoices."""

    def visible(folder: Path) -> list[Path]:
        return sorted(f for f in folder.iterdir() if f.is_file() and not f.name.startswith("."))

    return visible(config.SAMPLES_DIR) + visible(config.EXTRA_DIR)


def run_all(runner: Runner, on_row: Callable[[dict], None] | None = None) -> list[dict]:
    """Process every file on an empty ledger. Never asks a question: paused runs stay waiting."""
    key = load_answer_key()
    runner.reset()  # the key assumes nothing has been processed before
    rows = []
    for path in all_files():
        with contextlib.redirect_stdout(io.StringIO()):  # mock_payment prints; keep the table clean
            view = runner.start(path)
        timeline = view.get("timeline") or []
        row = {
            "file": path.name,
            "run_id": view["run_id"],
            "expected": key.get(path.name, "?"),
            "actual": view["result"],
            "ok": key.get(path.name) == view["result"],
            "seconds": sum(entry["ms"] for entry in timeline) / 1000,
            "tokens": sum(entry["tokens_in"] + entry["tokens_out"] for entry in timeline),
            "summary": (view.get("outcome") or {}).get("summary") or _waiting_summary(view) or view.get("error") or "",
        }
        rows.append(row)
        if on_row:
            on_row(row)
    return rows


def _waiting_summary(view: dict) -> str:
    reasons = (view.get("card") or {}).get("reasons") or []
    return "; ".join(reason["code"] for reason in reasons)


def score(rows: list[dict]) -> str:
    passed = sum(1 for row in rows if row["ok"])
    return f"{passed} of {len(rows)} outcomes match the answer key"
