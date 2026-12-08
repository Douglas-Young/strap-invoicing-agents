"""The whole answer key, end to end, with stand-in roles. No model, no API key.

The stand-ins read each file faithfully and judge sensibly, so this proves that
the rules, the routers and the ledger produce the answer key on their own.
What it cannot prove is that a real model reads and judges that well; the live
scorecard (python main.py --all) measures that.
"""

from __future__ import annotations

import json

from strap import scorecard
from tests.test_graph import Bank
from tests.test_runner import make_runner  # noqa: F401  (a fixture)


def test_every_file_ends_as_the_answer_key_says(make_runner):  # noqa: F811
    bank = Bank()
    rows = scorecard.run_all(make_runner(bank))
    misses = [(row["file"], row["expected"], row["actual"]) for row in rows if not row["ok"]]
    assert misses == []
    assert len(rows) == 23
    results = [row["actual"] for row in rows]
    assert (results.count("PAID"), results.count("WAITING"), results.count("REJECTED")) == (5, 7, 11)
    # Only the five clean invoices were paid, once each.
    assert sorted(amount for _, amount in bank.payments) == [1890.00, 2750.00, 3000.00, 5000.00, 6500.00]


def test_the_answer_key_covers_every_file():
    key = scorecard.load_answer_key()
    assert set(key) == {path.name for path in scorecard.all_files()}
    assert set(key.values()) == {"PAID", "REJECTED", "WAITING"}


def test_every_node_run_is_one_parseable_log_line(make_runner, tmp_path):  # noqa: F811
    runner = make_runner()
    view = runner.start(str(scorecard.config.SAMPLES_DIR / "invoice_1013.json"))
    lines = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert [line["node"] for line in lines] == [
        "read_file",
        "extractor",
        "extraction_gate",
        "extractor",  # sent back once: the totals do not reconcile
        "extraction_gate",
        "validation_agent",
        "validation_gate",
        "approver",
        "critic",
        "record_rejection",
    ]
    assert all(line["run_id"] == view["run_id"] and "ms" in line and "tokens_in" in line for line in lines)
    assert lines[3]["attempt"] == 2 and lines[1]["kind"] == "model" and lines[2]["kind"] == "code"
    assert "totals_mismatch" in lines[4]["summary"]
    # The same entries are in the saved state, for the web page.
    assert [entry["node"] for entry in view["timeline"]] == [line["node"] for line in lines]


def test_a_pause_is_logged_and_not_swallowed(make_runner, tmp_path):  # noqa: F811
    runner = make_runner()
    view = runner.start(str(scorecard.config.SAMPLES_DIR / "invoice_1014.xml"))
    assert view["result"] == "WAITING"
    last = json.loads((tmp_path / "runs.jsonl").read_text().splitlines()[-1])
    assert last["node"] == "human_approval" and last["summary"] == "paused for a person"
