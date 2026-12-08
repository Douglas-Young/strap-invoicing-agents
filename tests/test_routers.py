"""The routers are plain functions, so each is tested with a hand-built state and no graph."""

from __future__ import annotations

from strap import config, rules
from strap.graph import route_after_critic, route_after_extraction, route_after_validation
from strap.models import Decision, Review
from tests.samples import SAMPLES

INVOICE = SAMPLES["invoice_1001.txt"]


def test_router_1_sends_a_fixable_problem_back():
    state = {"raw_text": "x", "invoice": INVOICE, "extraction_error": "totals", "extraction_attempts": 1}
    assert route_after_extraction(state) == "extractor"


def test_router_1_stops_at_the_cap():
    state = {
        "raw_text": "x",
        "invoice": INVOICE,
        "extraction_error": "totals",
        "extraction_attempts": config.MAX_EXTRACTION_ATTEMPTS,
    }
    assert route_after_extraction(state) == "validation_agent"


def test_router_1_stops_when_the_re_read_came_back_the_same():
    state = {
        "raw_text": "x",
        "invoice": INVOICE,
        "extraction_error": "totals",
        "extraction_attempts": 2,
        "extraction_settled": True,
    }
    assert route_after_extraction(state) == "validation_agent"


def test_router_1_moves_on_when_there_is_nothing_to_fix():
    state = {"raw_text": "x", "invoice": INVOICE, "extraction_error": None, "extraction_attempts": 1}
    assert route_after_extraction(state) == "validation_agent"


def test_router_1_rejects_when_there_is_no_invoice_at_all():
    state = {"raw_text": "", "invoice": None, "extraction_error": "no invoice", "extraction_attempts": 1}
    assert route_after_extraction(state) == "record_rejection"


# --- routers 2 and 3: retry, then who has the last word -----------------------

APPROVE = Decision(recommendation="approve", reasoning="fine", concerns=[])
AGREE = Review(verdict="agree", objections=[])
REVISE = Review(verdict="revise", objections=["something"])
BLOCK = rules.block(rules.EXCEEDS_STOCK, "GadgetX: 20 requested, 5 in stock.")
FLAG = rules.flag(rules.NON_USD, "The invoice is in EUR.")


def test_router_2_retries_then_moves_on():
    assert route_after_validation({"validation_error": "line 2", "validation_attempts": 1}) == "validation_agent"
    assert route_after_validation({"validation_error": None, "validation_attempts": 1}) == "approver"
    capped = {"validation_error": "line 2", "validation_attempts": config.MAX_VALIDATION_ATTEMPTS}
    assert route_after_validation(capped) == "approver"


def test_router_3_pays_only_a_clean_agreed_invoice():
    assert route_after_critic({"decisions": [APPROVE], "reviews": [AGREE]}) == "pay"


def test_router_3_code_wins_over_the_model():
    state = {"decisions": [APPROVE], "reviews": [AGREE], "validation_findings": [BLOCK]}
    assert route_after_critic(state) == "record_rejection"


def test_router_3_any_flag_goes_to_a_person():
    state = {"decisions": [APPROVE], "reviews": [AGREE], "validation_findings": [FLAG]}
    assert route_after_critic(state) == "human_approval"


def test_router_3_the_model_can_only_tighten():
    reject = Decision(recommendation="reject", reasoning="no", concerns=[])
    worried = Decision(recommendation="approve", reasoning="ok", concerns=["check the terms"])
    for decision in (reject, worried):
        assert route_after_critic({"decisions": [decision], "reviews": [AGREE]}) == "human_approval"
    assert route_after_critic({"approval_error": "refused"}) == "human_approval"


def test_router_3_allows_one_revision():
    assert route_after_critic({"decisions": [APPROVE], "reviews": [REVISE]}) == "approver"
    two_rounds = {"decisions": [APPROVE, APPROVE], "reviews": [REVISE, REVISE]}
    assert route_after_critic(two_rounds) == "human_approval"


def test_router_3_only_the_latest_round_counts():
    state = {"decisions": [APPROVE, APPROVE], "reviews": [REVISE, AGREE]}
    assert route_after_critic(state) == "pay"
