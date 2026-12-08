"""The graph, run end to end with stand-in roles. No model, no API key."""

from __future__ import annotations

from strap import config, db, rules
from strap.graph import build_graph
from strap.models import Decision, LineResolution, Review, ValidationReport
from strap.roles import ResolveResult, RoleError
from tests.fakes import fake_roles, scripted
from tests.samples import ALL, SAMPLES


def sample(name: str) -> str:
    return str(config.SAMPLES_DIR / name)


def codes(findings) -> set[str]:
    return {f.code for f in findings}


class Bank:
    """A stand-in for the payment function that remembers what it was asked to pay."""

    def __init__(self):
        self.payments = []

    def __call__(self, vendor, amount):
        self.payments.append((vendor, amount))
        return {"status": "success"}


def run(app_db, name, bank=None, run_id="test", **roles):
    roles.setdefault("extract", scripted(ALL[name]))
    path = sample(name) if name in SAMPLES else str(config.EXTRA_DIR / name)
    graph = build_graph(fake_roles(app_db, **roles), db_path=app_db, pay_fn=bank or Bank())
    return graph.invoke({"file_path": path, "run_id": run_id})


def approve(concerns=()) -> Decision:
    return Decision(recommendation="approve", reasoning="Looks fine.", concerns=list(concerns))


REVISE = Review(verdict="revise", objections=["The reasoning does not address the due date."])
AGREE = Review(verdict="agree", objections=[])


# --- extraction: typed output, the gate, and the capped retry ----------------


def test_the_extractor_writes_a_typed_invoice_into_state(app_db):
    state = run(app_db, "invoice_1001.txt", extract=scripted(SAMPLES["invoice_1001.txt"]))
    assert "Widgets Inc." in state["raw_text"]
    assert state["invoice"].vendor == "Widgets Inc."
    assert state["extraction_attempts"] == 1 and state["extraction_findings"] == []


def test_a_misread_is_sent_back_and_fixed(app_db):
    right = SAMPLES["invoice_1001.txt"]
    misread = right.model_copy(update={"total": 5500.00})
    extract = scripted(misread, right)
    state = run(app_db, "invoice_1001.txt", extract=extract)
    assert state["extraction_attempts"] == 2
    assert state["invoice"].total == 5000.00 and state["extraction_findings"] == []


def test_a_document_that_is_really_wrong_is_read_twice_then_accepted_as_printed(app_db):
    state = run(app_db, "invoice_1013.json", extract=scripted(SAMPLES["invoice_1013.json"]))
    assert state["extraction_attempts"] == 2  # the re-read came back the same, so stop asking
    assert state["invoice"].total == 22562.80  # still as printed: transcribe, don't repair
    assert rules.TOTALS_MISMATCH in codes(state["extraction_findings"])


def test_the_retry_loop_stops_at_the_cap(app_db):
    base = SAMPLES["invoice_1001.txt"]
    wrong = [base.model_copy(update={"total": total}) for total in (5100.00, 5200.00, 5300.00, 5400.00)]
    extract = scripted(*wrong)
    state = run(app_db, "invoice_1001.txt", extract=extract)
    assert state["extraction_attempts"] == config.MAX_EXTRACTION_ATTEMPTS == extract.calls["n"]
    assert rules.TOTALS_MISMATCH in codes(state["extraction_findings"])


def test_a_model_that_keeps_failing_ends_as_unreadable(app_db):
    extract = scripted(RoleError("the model call failed"))
    state = run(app_db, "invoice_1001.txt", extract=extract)
    assert extract.calls["n"] == config.MAX_EXTRACTION_ATTEMPTS
    assert state.get("invoice") is None and codes(state["extraction_findings"]) == {rules.UNREADABLE}


def test_an_empty_file_never_reaches_the_model(app_db, tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    extract = scripted(SAMPLES["invoice_1001.txt"])
    state = build_graph(fake_roles(app_db, extract=extract), db_path=app_db).invoke({"file_path": str(empty)})
    assert extract.calls["n"] == 0
    assert codes(state["extraction_findings"]) == {rules.UNREADABLE}


# --- validation: the agent proposes, the gate checks against the database ----


def test_spaced_names_are_looked_up_and_matched_exactly(app_db):
    state = run(app_db, "invoice_1012.pdf")
    assert [m.match for m in state["matches"]] == ["exact", "exact", "exact"]
    assert [look["query"] for look in state["lookups"]] == ["Widget A", "WidgetB", "Gadget X"]
    assert state["validation_findings"] == [] and state["validation_attempts"] == 1


def test_unknown_items_block(app_db):
    state = run(app_db, "invoice_1008.txt")
    assert codes(state["validation_findings"]) == {rules.UNKNOWN_ITEM}


def test_stock_is_checked_on_the_sum_per_item(app_db):
    state = run(app_db, "invoice_1013.json")
    stock = [f.message for f in state["validation_findings"] if f.code == rules.EXCEEDS_STOCK]
    assert len(stock) == 3 and any("WidgetA: 22 requested" in message for message in stock)


def test_a_guessed_match_is_flagged_not_trusted(app_db):
    state = run(app_db, "extra_misspelled_item.txt")
    assert codes(state["validation_findings"]) == {rules.INFERRED_MATCH}
    assert state["matches"][0].item == "WidgetA" and state["matches"][0].match == "inferred"


def test_a_lazy_agent_is_sent_back_then_fails_closed(app_db):
    only_line_one = ResolveResult(
        ValidationReport(resolutions=[LineResolution(line_index=1, inventory_item="WidgetA", reason="")])
    )
    resolve = scripted(only_line_one)
    state = run(app_db, "invoice_1001.txt", resolve=resolve)
    assert resolve.calls["n"] == config.MAX_VALIDATION_ATTEMPTS
    assert codes(state["validation_findings"]) == {rules.UNKNOWN_ITEM}
    assert "could not be verified" in state["validation_findings"][0].message


def test_an_agent_that_recovers_on_the_second_try_passes(app_db):
    inv = SAMPLES["invoice_1001.txt"]
    lazy = ResolveResult(ValidationReport(resolutions=[]))
    good = ResolveResult(
        ValidationReport(
            resolutions=[
                LineResolution(line_index=1, inventory_item="WidgetA", reason=""),
                LineResolution(line_index=2, inventory_item="WidgetB", reason=""),
            ]
        )
    )
    state = run(app_db, "invoice_1001.txt", resolve=scripted(lazy, good), extract=scripted(inv))
    assert state["validation_attempts"] == 2 and state["validation_findings"] == []


def test_an_agent_that_errors_or_hits_its_cap_fails_closed(app_db):
    for resolve in (scripted(RoleError("agent failed")), scripted(ResolveResult(None))):
        state = run(app_db, "invoice_1001.txt", resolve=resolve)
        assert codes(state["validation_findings"]) == {rules.UNKNOWN_ITEM}
        assert all(f.blocking for f in state["validation_findings"])


# --- approval and the outcome: the model recommends, code decides ------------


def test_a_clean_invoice_is_paid_once(app_db):
    bank = Bank()
    state = run(app_db, "invoice_1001.txt", bank=bank)
    assert state["outcome"].status == "PAID" and state["outcome"].decided_by == "rules + model"
    assert bank.payments == [("Widgets Inc.", 5000.00)]
    assert db.ledger_status("test", app_db) == "paid"
    assert len(state["decisions"]) == 1 and len(state["reviews"]) == 1


def test_a_blocked_invoice_is_rejected_with_the_approvers_reasoning(app_db):
    bank = Bank()
    state = run(app_db, "invoice_1003.txt", bank=bank)
    assert state["outcome"].status == "REJECTED" and state["outcome"].decided_by == "rules"
    assert rules.ZERO_STOCK in state["outcome"].reasons
    assert state["decisions"][-1].recommendation == "reject"  # it still went through approval
    assert bank.payments == [] and db.ledger_status("test", app_db) == "rejected"


def test_code_wins_when_the_model_approves_a_blocked_invoice(app_db):
    bank = Bank()
    state = run(app_db, "invoice_1002.txt", bank=bank, approve=scripted(approve()))
    assert state["decisions"][-1].recommendation == "approve"  # the model said yes
    assert state["outcome"].status == "REJECTED"  # the router said no
    assert bank.payments == []


def test_one_revision_then_agreement_pays(app_db):
    bank = Bank()
    state = run(app_db, "invoice_1001.txt", bank=bank, critique=scripted(REVISE, AGREE))
    assert len(state["decisions"]) == 2 and len(state["reviews"]) == 2
    assert state["outcome"].status == "PAID"


def test_disagreement_at_the_cap_goes_to_a_person_not_to_payment(app_db):
    bank = Bank()
    approver = scripted(approve())
    state = run(app_db, "invoice_1001.txt", bank=bank, approve=approver, critique=scripted(REVISE))
    assert approver.calls["n"] == config.MAX_CRITIQUE_ROUNDS  # the loop stopped
    assert state.get("outcome") is None and bank.payments == []
    assert rules.person_reasons(state)[0].code == rules.MODEL_CONCERN


def test_the_model_alone_never_rejects_or_pays(app_db):
    bank = Bank()
    for decision in (
        Decision(recommendation="reject", reasoning="I do not trust this vendor.", concerns=[]),
        Decision(recommendation="escalate", reasoning="Odd wording.", concerns=["Odd wording"]),
        approve(concerns=["Please double check the terms"]),
    ):
        state = run(app_db, "invoice_1001.txt", bank=bank, approve=scripted(decision))
        assert state.get("outcome") is None  # neither paid nor rejected: it waits for a person
    assert bank.payments == []


def test_a_failed_approval_step_never_pays(app_db):
    bank = Bank()
    state = run(app_db, "invoice_1001.txt", bank=bank, approve=scripted(RoleError("refused")))
    assert state.get("outcome") is None and bank.payments == []
    assert "did not complete" in rules.person_reasons(state)[0].message


def test_flagged_invoices_wait_for_a_person(app_db):
    bank = Bank()
    for name in ("invoice_1014.xml", "invoice_1010.txt", "invoice_1012.pdf", "extra_bank_change.txt"):
        state = run(app_db, name, bank=bank, run_id=name)
        assert state.get("outcome") is None, name
    assert bank.payments == []


def test_an_unreadable_file_is_rejected_without_reaching_the_approver(app_db, tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    graph = build_graph(fake_roles(app_db), db_path=app_db, pay_fn=Bank())
    state = graph.invoke({"file_path": str(empty), "run_id": "test"})
    assert state["outcome"].status == "REJECTED" and state["outcome"].reasons == [rules.UNREADABLE]
    assert not state.get("decisions")
