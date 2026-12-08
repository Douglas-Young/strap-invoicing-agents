"""The inventory lookup, the ledger and the runs table. No model, no API key."""

from __future__ import annotations

from strap import db
from tests.samples import SAMPLES


def test_seeding_twice_is_safe(app_db):
    db.ensure_ready(app_db)
    inventory = db.get_inventory(app_db)
    assert {name: item.stock for name, item in inventory.items()} == {
        "WidgetA": 15,
        "WidgetB": 10,
        "GadgetX": 5,
        "FakeItem": 0,
    }
    assert inventory["WidgetA"].unit_price_cents == 25000


def test_lookup_finds_exact_names_however_they_are_spaced(app_db):
    assert db.lookup_inventory("Widget A", app_db) == {"found": True, "item": "WidgetA", "stock": 15, "similar": []}
    assert db.lookup_inventory("gadget-x", app_db)["item"] == "GadgetX"


def test_lookup_offers_similar_names_but_does_not_decide(app_db):
    assert db.lookup_inventory("WidgetC", app_db)["found"] is False
    assert set(db.lookup_inventory("WidgetC", app_db)["similar"]) >= {"WidgetA", "WidgetB"}
    assert db.lookup_inventory("WidgetA (rush order)", app_db)["similar"] == ["WidgetA"]
    assert "WidgetA" in db.lookup_inventory("Wdgt-A", app_db)["similar"]
    assert db.lookup_inventory("SuperGizmo", app_db) == {"found": False, "item": None, "stock": None, "similar": []}


def test_payment_is_safe_to_repeat(app_db):
    invoice = SAMPLES["invoice_1001.txt"]
    assert db.begin_payment("r1", invoice, app_db) == "ok"
    # The process died after the bank call and the run came back: it must not pay again.
    assert db.begin_payment("r1", invoice, app_db) == "already_paying"
    db.finish_payment("r1", path=app_db)
    assert db.begin_payment("r1", invoice, app_db) == "already_paid"
    assert db.ledger_status("r1", app_db) == "paid"


def test_a_second_run_cannot_pay_the_same_invoice(app_db):
    db.begin_payment("r1", SAMPLES["invoice_1011.pdf"], app_db)
    db.finish_payment("r1", path=app_db)
    assert db.begin_payment("r2", SAMPLES["invoice_1011.txt"], app_db) == "duplicate"


def test_a_waiting_invoice_blocks_a_copy_but_can_itself_be_paid(app_db):
    invoice = SAMPLES["invoice_1012.pdf"]
    db.record("r1", invoice, "waiting", path=app_db)
    assert db.begin_payment("r2", SAMPLES["invoice_1012.txt"], app_db) == "duplicate"
    assert db.begin_payment("r1", invoice, app_db) == "ok"


def test_ledger_rows_are_found_by_normalized_number(app_db):
    db.record("r1", SAMPLES["invoice_1012.pdf"], "waiting", path=app_db)  # printed as "INV 1012"
    (row,) = db.ledger_rows("inv-1012", app_db)
    assert row.status == "waiting" and row.total_cents == 997500


def test_a_waiting_run_can_be_claimed_once(app_db):
    db.create_run("r1", "invoice_1010.txt", path=app_db)
    db.set_run_status("r1", "waiting", path=app_db)
    assert db.claim_waiting("r1", app_db) is True
    assert db.claim_waiting("r1", app_db) is False  # the second click loses


def test_runs_left_running_by_a_restart_are_marked_failed(app_db):
    db.create_run("r1", "a.txt", status="running", path=app_db)
    db.create_run("r2", "b.txt", status="done", path=app_db)
    assert db.fail_orphans(app_db) == 1
    assert db.get_run("r1", app_db)["status"] == "failed"
    assert db.get_run("r2", app_db)["status"] == "done"


def test_reset_forgets_invoices_and_runs_but_keeps_inventory(app_db):
    db.record("r1", SAMPLES["invoice_1001.txt"], "paid", path=app_db)
    db.create_run("r1", "invoice_1001.txt", path=app_db)
    db.reset(app_db)
    assert db.ledger_rows("INV-1001", app_db) == [] and db.list_runs(app_db) == []
    assert len(db.get_inventory(app_db)) == 4
