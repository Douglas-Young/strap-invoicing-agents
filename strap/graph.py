"""The graph: the nodes an invoice passes through, and the wiring between them.

LangGraph has three parts, and they all appear in this file:

* STATE  one dictionary that travels through the whole run (strap/models.py).
* NODES  plain functions. Each takes the state and returns only the keys it changed.
* EDGES  what runs next.

Nodes marked (model) call one of the four roles in strap/roles.py. The model's
answer is a typed object that the node stores in state. That is all a model
can do here: write into state.
"""

from __future__ import annotations

from functools import partial

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from strap import config, db, rules
from strap.logs import logged
from strap.models import HumanDecision, Invoice, Outcome, State, ValidationReport
from strap.payment import mock_payment
from strap.reader import read_file as read_text
from strap.roles import Case, RoleError, Roles

# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


def read_file(state: State) -> dict:
    """NODE (code). Turn the file into text. No model: this step always runs."""
    try:
        text = read_text(state["file_path"])
    except Exception as error:  # an unreadable file is a finding later, not a crash
        return {"raw_text": "", "extraction_error": f"the file could not be read ({error})"}
    return {"raw_text": text}


def extractor(state: State, roles: Roles) -> dict:
    """NODE (model). Read the text into a typed Invoice."""
    attempts = state.get("extraction_attempts", 0) + 1
    if not state.get("raw_text"):
        return {"extraction_attempts": attempts}
    previous = state.get("invoice")
    try:
        invoice = roles.extract(state["raw_text"], previous, state.get("extraction_error"))
    except RoleError as error:
        # Keep whatever was read before; the gate decides what happens next.
        return {"extraction_attempts": attempts, "extraction_error": str(error)}
    # A re-read that comes back the same means the document says what it says.
    settled = previous is not None and _same_reading(invoice, previous)
    return {"invoice": invoice, "extraction_attempts": attempts, "extraction_settled": settled}


def _same_reading(a: Invoice, b: Invoice) -> bool:
    return a.model_dump(exclude={"corrections"}) == b.model_dump(exclude={"corrections"})


def extraction_gate(state: State) -> dict:
    """NODE (code). Check the reading: required fields present, arithmetic adds up.

    This is the "programmatic check" between model steps. It writes its findings
    fresh on every run (it can run up to three times), and sets extraction_error
    only when a second look at the document could fix the problem.
    """
    findings, error = rules.check_extraction(state.get("invoice"))
    return {"extraction_findings": findings, "extraction_error": error}


def validation_agent(state: State, roles: Roles) -> dict:
    """NODE (model + tool). Say which inventory item each invoice line is.

    This is the one place a model calls a tool. Inside, the agent loops:
    the model asks for a lookup, code runs it against SQLite, the model reads
    the result, and so on until it returns a typed ValidationReport.
    """
    attempts = state.get("validation_attempts", 0) + 1
    invoice = state["invoice"]
    if not invoice.line_items:
        return {"validation_attempts": attempts, "resolution": ValidationReport(resolutions=[]), "lookups": []}
    try:
        result = roles.resolve(invoice, state.get("validation_error"))
    except RoleError:
        # No usable report. The gate will send it back, then fail closed.
        return {"validation_attempts": attempts, "resolution": None, "lookups": []}
    return {"validation_attempts": attempts, "resolution": result.report, "lookups": result.lookups}


def validation_gate(state: State, db_path=None) -> dict:
    """NODE (code). Check the agent's report against the database.

    The agent only says which item each line is. Code decides whether that
    match is exact, sums the quantities from the invoice, and compares them
    with stock, prices and the ledger. On the last attempt, any line the agent
    did not verify fails closed as an unknown item.
    """
    invoice = state["invoice"]
    findings, matches, error = rules.check_validation(
        invoice,
        state.get("resolution"),
        db.get_inventory(db_path),
        db.ledger_rows(invoice.invoice_number, db_path),
        run_id=state.get("run_id", ""),
        final=state.get("validation_attempts", 0) >= config.MAX_VALIDATION_ATTEMPTS,
    )
    return {"validation_findings": findings, "matches": matches, "validation_error": error}


def _case(state: State) -> Case:
    """What the approver and the critic are shown: the invoice, the document, and every finding."""
    return Case(
        invoice=state["invoice"],
        raw_text=state.get("raw_text", ""),
        findings=rules.all_findings(state),
        matches=state.get("matches") or [],
    )


def approver(state: State, roles: Roles) -> dict:
    """NODE (model). Recommend approve, reject or escalate, with reasoning.

    Every invoice comes through here, blocked or not. On the second round the
    approver is shown the critic's objections. Decisions are appended, so both
    rounds stay in state.
    """
    decisions, reviews = state.get("decisions") or [], state.get("reviews") or []
    try:
        decision = roles.approve(_case(state), decisions[-1] if decisions else None, reviews[-1] if reviews else None)
    except RoleError as error:
        return {"approval_error": str(error)}
    return {"decisions": [decision], "approval_error": None}


def critic(state: State, roles: Roles) -> dict:
    """NODE (model). A second pair of eyes on the approver's latest recommendation."""
    decisions = state.get("decisions") or []
    if state.get("approval_error") or not decisions:
        return {}
    try:
        review = roles.critique(_case(state), decisions[-1])
    except RoleError as error:
        return {"approval_error": str(error)}
    return {"reviews": [review]}


def approval_card(state: State) -> dict:
    """What a person is shown at the pause. Plain JSON, because it is saved with the run."""
    invoice = state["invoice"]
    decisions, reviews = state.get("decisions") or [], state.get("reviews") or []
    return {
        "invoice_number": invoice.invoice_number,
        "vendor": invoice.vendor,
        "total": rules.money(rules.cents(invoice.total)),
        "currency": invoice.currency or config.HOME_CURRENCY,
        "reasons": [reason.model_dump() for reason in rules.person_reasons(state)],
        "recommendation": decisions[-1].model_dump() if decisions else None,
        "review": reviews[-1].model_dump() if reviews else None,
    }


def human_approval(state: State, db_path=None) -> dict:
    """NODE (code). Pause the run until a person approves or rejects.

    interrupt() saves the whole state and stops the run. When someone answers,
    seconds or days later, this node runs again from its first line and
    interrupt() returns their answer. So the only thing before it is a write
    that is safe to repeat, and payment is a separate node after this one.
    """
    db.record(state["run_id"], state["invoice"], "waiting", path=db_path)
    answer = interrupt(approval_card(state))
    return {"human_decision": HumanDecision(approved=bool(answer.get("approved")), note=str(answer.get("note") or ""))}


def pay(state: State, db_path=None, pay_fn=mock_payment) -> dict:
    """NODE (code). The only place money moves, and it is safe to run twice.

    1. In one transaction: stop if another run holds this invoice, else mark it 'paying'.
    2. Call the payment function.
    3. Mark it 'paid'.
    If the process dies between 2 and 3 and this node runs again, step 1 sees
    'paying' and refuses to pay a second time.
    """
    invoice, run_id = state["invoice"], state["run_id"]
    amount = rules.money(rules.cents(invoice.total))
    step = db.begin_payment(run_id, invoice, db_path)

    if step == "duplicate":
        db.record(run_id, invoice, "rejected", "duplicate found at payment time", db_path)
        summary = f"{invoice.invoice_number} is already paid or waiting under another run. Duplicate blocked."
        return {"outcome": Outcome(status="REJECTED", summary=summary, reasons=[rules.DUPLICATE])}
    if step == "already_paying":
        summary = f"A payment of {amount} to {invoice.vendor} was started earlier and never confirmed. Not paid again."
        return {"outcome": Outcome(status="UNCONFIRMED", summary=summary)}

    person = state.get("human_decision")
    decided_by = "person" if person is not None else "rules + model"
    if step == "ok":
        result = pay_fn(invoice.vendor, invoice.total)
        if (result or {}).get("status") != "success":
            summary = f"The payment of {amount} to {invoice.vendor} did not succeed. Not retried."
            return {"outcome": Outcome(status="UNCONFIRMED", summary=summary, decided_by=decided_by)}
        db.finish_payment(run_id, person.note if person else "", db_path)

    reasons = [f.code for f in rules.person_reasons(state)] if person is not None else []
    summary = f"Paid {amount} to {invoice.vendor}".rstrip(".") + "."
    return {"outcome": Outcome(status="PAID", summary=summary, reasons=reasons, decided_by=decided_by)}


def record_rejection(state: State, db_path=None) -> dict:
    """NODE (code). Write down why the invoice was rejected, in the ledger and in the outcome."""
    person = state.get("human_decision")
    blocking = rules.blocking_findings(state)
    if person is not None and not person.approved:
        reasons = [f.code for f in rules.person_reasons(state)]
        summary = "Rejected by a person." + (f' Note: "{person.note}"' if person.note else "")
        decided_by = "person"
    else:
        reasons = list(dict.fromkeys(f.code for f in blocking))
        summary = "Rejected. " + " ".join(f.message for f in blocking)
        decided_by = "rules"

    decisions = state.get("decisions") or []
    note = decisions[-1].reasoning if decisions else summary  # the approver's reasoning is the rejection note
    db.record(state.get("run_id", ""), state.get("invoice"), "rejected", note, db_path)
    return {"outcome": Outcome(status="REJECTED", summary=summary, reasons=reasons, decided_by=decided_by)}


# ---------------------------------------------------------------------------
# Routers: plain functions that read state and name the next node
# ---------------------------------------------------------------------------


def route_after_extraction(state: State) -> str:
    """ROUTER 1. Send a fixable problem back to the extractor, up to the cap."""
    worth_retrying = (
        state.get("extraction_error")
        and state.get("raw_text")
        and not state.get("extraction_settled")
        and state.get("extraction_attempts", 0) < config.MAX_EXTRACTION_ATTEMPTS
    )
    if worth_retrying:
        return "extractor"
    if state.get("invoice") is None:
        return "record_rejection"  # nothing to validate or approve
    return "validation_agent"


def route_after_validation(state: State) -> str:
    """ROUTER 2. Send an unusable report back to the agent, up to the cap."""
    if state.get("validation_error") and state.get("validation_attempts", 0) < config.MAX_VALIDATION_ATTEMPTS:
        return "validation_agent"
    return "approver"


def route_after_critic(state: State) -> str:
    """ROUTER 3. Who has the last word: code.

    First the critique loop: one revision at most. Then the outcome:
      a hard rule failed                -> reject   (whatever the model said)
      any flag, or no clean agreement   -> a person (the model may only tighten)
      otherwise                         -> pay
    """
    decisions, reviews = state.get("decisions") or [], state.get("reviews") or []
    wants_revision = bool(reviews) and reviews[-1].verdict == "revise" and not state.get("approval_error")
    if wants_revision and len(decisions) < config.MAX_CRITIQUE_ROUNDS:
        return "approver"

    if rules.blocking_findings(state):
        return "record_rejection"
    if rules.person_reasons(state):
        return "human_approval"
    return "pay"


def route_after_human(state: State) -> str:
    """ROUTER 4. The person's answer."""
    return "pay" if state["human_decision"].approved else "record_rejection"


# ---------------------------------------------------------------------------
# Wiring
# ---------------------------------------------------------------------------


def build_graph(roles: Roles, db_path=None, checkpointer=None, pay_fn=mock_payment, log_path=None):
    graph = StateGraph(State)

    def add(name, node):
        """Add a node, wrapped so that every run of it is timed and logged."""
        graph.add_node(name, logged(name, node, log_path, roles.model))

    add("read_file", read_file)
    add("extractor", partial(extractor, roles=roles))
    add("extraction_gate", extraction_gate)
    add("validation_agent", partial(validation_agent, roles=roles))
    add("validation_gate", partial(validation_gate, db_path=db_path))
    add("approver", partial(approver, roles=roles))
    add("critic", partial(critic, roles=roles))
    add("human_approval", partial(human_approval, db_path=db_path))
    add("pay", partial(pay, db_path=db_path, pay_fn=pay_fn))
    add("record_rejection", partial(record_rejection, db_path=db_path))

    graph.add_edge(START, "read_file")
    graph.add_edge("read_file", "extractor")
    graph.add_edge("extractor", "extraction_gate")
    graph.add_conditional_edges(
        "extraction_gate",
        route_after_extraction,
        {"extractor": "extractor", "record_rejection": "record_rejection", "validation_agent": "validation_agent"},
    )
    graph.add_edge("validation_agent", "validation_gate")
    graph.add_conditional_edges(
        "validation_gate",
        route_after_validation,
        {"validation_agent": "validation_agent", "approver": "approver"},
    )
    graph.add_edge("approver", "critic")
    graph.add_conditional_edges(
        "critic",
        route_after_critic,
        {
            "approver": "approver",
            "record_rejection": "record_rejection",
            "human_approval": "human_approval",
            "pay": "pay",
        },
    )
    graph.add_conditional_edges(
        "human_approval",
        route_after_human,
        {"pay": "pay", "record_rejection": "record_rejection"},
    )
    graph.add_edge("pay", END)
    graph.add_edge("record_rejection", END)

    return graph.compile(checkpointer=checkpointer)
