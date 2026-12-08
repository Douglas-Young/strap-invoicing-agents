"""Pause, resume, duplicates and revisions, through the same Runner the CLI and the API use.

Saved state goes to a real SQLite file in a temporary folder. No model, no API key.
"""

from __future__ import annotations

import pytest

from strap import config, db, render, rules
from strap.runner import NotWaiting, Runner, settled_status
from tests.fakes import fake_roles, scripted
from tests.samples import ALL, SAMPLES
from tests.test_graph import Bank


def path_of(name: str) -> str:
    return str((config.SAMPLES_DIR if name in SAMPLES else config.EXTRA_DIR) / name)


def reading_extractor():
    """An extractor stand-in that returns the faithful reading of whichever sample it is given."""
    from strap.reader import read_file

    by_text = {read_file(path_of(name)): invoice for name, invoice in ALL.items()}
    return lambda raw_text, previous, error: by_text[raw_text]


@pytest.fixture
def make_runner(app_db, tmp_path):
    runners = []

    def build(bank=None, **roles):
        roles.setdefault("extract", reading_extractor())
        runner = Runner(
            fake_roles(app_db, **roles),
            db_path=app_db,
            checkpoint_path=tmp_path / "checkpoints.db",
            pay_fn=bank or Bank(),
            log_path=tmp_path / "runs.jsonl",
        )
        runners.append(runner)
        return runner

    yield build
    for runner in runners:
        runner.close()


# --- the pause ----------------------------------------------------------------


def test_a_flagged_invoice_pauses_and_nothing_is_paid(make_runner, app_db):
    bank = Bank()
    view = make_runner(bank).start(path_of("invoice_1010.txt"))
    assert view["result"] == "WAITING" and view["status"] == "waiting"
    assert {reason["code"] for reason in view["card"]["reasons"]} == {rules.INFERRED_MATCH, rules.PRICE_OFF_REFERENCE}
    assert view["card"]["total"] == "$7,185.00"
    assert bank.payments == [] and db.ledger_status(view["run_id"], app_db) == "waiting"


def test_approving_a_paused_run_pays_it_once(make_runner, app_db):
    bank = Bank()
    runner = make_runner(bank)
    run_id = runner.start(path_of("invoice_1010.txt"))["run_id"]
    view = runner.resume(run_id, approved=True, note="rush order confirmed")
    assert view["result"] == "PAID" and view["outcome"]["decided_by"] == "person"
    assert view["human_decision"] == {"approved": True, "note": "rush order confirmed"}
    assert bank.payments == [("Consolidated Materials Group", 7185.00)]
    assert db.ledger_status(run_id, app_db) == "paid"


def test_rejecting_a_paused_run_records_the_note(make_runner, app_db):
    bank = Bank()
    runner = make_runner(bank)
    run_id = runner.start(path_of("invoice_1014.xml"))["run_id"]
    view = runner.resume(run_id, approved=False, note="we do not pay in EUR")
    assert view["result"] == "REJECTED" and "we do not pay in EUR" in view["outcome"]["summary"]
    assert bank.payments == [] and db.ledger_status(run_id, app_db) == "rejected"


def test_a_pause_survives_a_new_process(make_runner, app_db):
    bank = Bank()
    first = make_runner(bank)
    run_id = first.start(path_of("invoice_1012.pdf"))["run_id"]
    first.close()

    second = make_runner(bank)  # a fresh Runner on the same files, as a new process would be
    assert second.view(run_id)["result"] == "WAITING"
    assert second.resume(run_id, approved=True)["result"] == "PAID"
    assert bank.payments == [("QuickShip Distributers", 9975.00)]


def test_a_run_can_only_be_decided_once(make_runner):
    runner = make_runner()
    run_id = runner.start(path_of("invoice_1014.xml"))["run_id"]
    runner.resume(run_id, approved=True)
    with pytest.raises(NotWaiting):
        runner.resume(run_id, approved=True)


def test_a_finished_run_cannot_be_resumed(make_runner):
    runner = make_runner()
    run_id = runner.start(path_of("invoice_1001.txt"))["run_id"]
    with pytest.raises(NotWaiting):
        runner.resume(run_id, approved=True)


# --- the ledger across runs ---------------------------------------------------


def test_the_same_invoice_in_another_format_is_a_duplicate(make_runner):
    bank = Bank()
    runner = make_runner(bank)
    assert runner.start(path_of("invoice_1011.pdf"))["result"] == "PAID"
    second = runner.start(path_of("invoice_1011.txt"))
    assert second["result"] == "REJECTED" and second["outcome"]["reasons"] == [rules.DUPLICATE]
    assert "already paid" in second["outcome"]["summary"]
    assert len(bank.payments) == 1


def test_a_copy_of_a_waiting_invoice_is_a_duplicate(make_runner):
    runner = make_runner()
    assert runner.start(path_of("invoice_1012.pdf"))["result"] == "WAITING"
    second = runner.start(path_of("invoice_1012.txt"))
    assert second["result"] == "REJECTED" and "already waiting on approval" in second["outcome"]["summary"]


def test_a_revision_waits_for_a_person(make_runner):
    runner = make_runner()
    assert runner.start(path_of("invoice_1004.json"))["result"] == "PAID"
    revised = runner.start(path_of("invoice_1004_revised.json"))
    assert revised["result"] == "WAITING"
    assert "$1,890.00 then, $5,940.00 now" in revised["card"]["reasons"][0]["message"]


def test_a_rejected_invoice_can_come_back_and_is_judged_again(make_runner):
    runner = make_runner()
    assert runner.start(path_of("invoice_1013.json"))["result"] == "REJECTED"
    again = runner.start(path_of("invoice_1013.pdf"))
    assert again["result"] == "REJECTED" and rules.DUPLICATE not in again["outcome"]["reasons"]


def test_reset_forgets_everything(make_runner):
    runner = make_runner()
    runner.start(path_of("invoice_1011.pdf"))
    runner.reset()
    assert runner.summaries() == []
    assert runner.start(path_of("invoice_1011.txt"))["result"] == "PAID"


# --- what a person sees -------------------------------------------------------


def test_the_view_and_the_terminal_text_come_from_saved_state(make_runner):
    runner = make_runner()
    seen = []
    view = runner.start(path_of("invoice_1003.txt"), on_step=lambda node, change: seen.append(node))
    assert seen == [
        "read_file",
        "extractor",
        "extraction_gate",
        "validation_agent",
        "validation_gate",
        "approver",
        "critic",
        "record_rejection",
    ]
    assert view["invoice"]["vendor"] == "Fraudster LLC"
    assert view["validation"]["lookups"][0]["query"] == "FakeItem"
    assert "REJECTED" in render.result(view) and "FakeItem has 0 in stock" in render.result(view)
    (row,) = runner.summaries()
    assert row["result"] == "REJECTED" and row["vendor"] == "Fraudster LLC"


def test_a_run_that_stops_without_an_outcome_is_reported_as_failed_with_a_reason():
    from types import SimpleNamespace

    assert settled_status(SimpleNamespace(interrupts=("pause",), values={})) == ("waiting", None)
    assert settled_status(SimpleNamespace(interrupts=(), values={"outcome": object()})) == ("done", None)
    status, error = settled_status(SimpleNamespace(interrupts=(), values={}))
    assert status == "failed" and "without reaching an outcome" in error


def test_an_outage_fails_the_run_and_never_rejects_the_invoice(make_runner, app_db):
    """A network or API failure says nothing about the invoice. The run fails, visibly, and can be run again."""
    bank = Bank()
    down = make_runner(bank, extract=scripted(ConnectionError("api unreachable")))
    view = down.start(path_of("invoice_1001.txt"))
    assert view["result"] == "FAILED" and "api unreachable" in view["error"]
    assert view["outcome"] is None and db.ledger_rows("INV-1001", app_db) == []
    assert bank.payments == []

    # Later, with the service back, the same file is processed normally.
    assert make_runner(bank).start(path_of("invoice_1001.txt"))["result"] == "PAID"


def test_an_outage_in_the_approval_step_also_fails_the_run(make_runner, app_db):
    bank = Bank()
    view = make_runner(bank, approve=scripted(TimeoutError("timed out"))).start(path_of("invoice_1001.txt"))
    assert view["result"] == "FAILED" and bank.payments == []
    assert db.ledger_rows("INV-1001", app_db) == []
