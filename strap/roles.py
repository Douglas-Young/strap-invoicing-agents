"""The four model roles, each behind one plain function.

The graph never talks to a model directly. It calls four functions:

    extract(raw_text, previous, error)   -> Invoice
    resolve(invoice, error)              -> ResolveResult (a ValidationReport + the lookups made)
    approve(case, previous, review)      -> Decision
    critique(case, decision)             -> Review

`make_roles()` returns versions backed by a real model. Tests pass plain
functions with canned answers instead, so the whole graph can be tested with
no model and no API key.

Every role returns a typed object (see strap/models.py). The model's only
power is to fill one in.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from strap import config, db
from strap.models import Decision, Finding, Invoice, LineMatch, Review, ValidationReport
from strap.rules import money


class RoleError(Exception):
    """The model answered, but not usably: a refusal, or an answer that did not fit the shape.

    This is the kind of failure a second try can fix, so nodes catch it and the
    routers send the step back. A network or API failure is different: it says
    nothing about the invoice, so it is NOT turned into a RoleError. It is left
    to raise, the run is marked failed with the reason, and nothing is rejected.
    """


@dataclass
class Case:
    """Everything the approver and the critic are shown."""

    invoice: Invoice
    raw_text: str
    findings: list[Finding]
    matches: list[LineMatch]


@dataclass
class ResolveResult:
    report: ValidationReport | None
    lookups: list[dict] = field(default_factory=list)


@dataclass
class Roles:
    extract: Callable[[str, Invoice | None, str | None], Invoice]
    resolve: Callable[[Invoice, str | None], ResolveResult]
    approve: Callable[[Case, Decision | None, Review | None], Decision]
    critique: Callable[[Case, Decision], Review]
    model: str = "fake"


# ---------------------------------------------------------------------------
# Instructions
# ---------------------------------------------------------------------------

EXTRACTOR_INSTRUCTIONS = """\
You read invoices for an accounts-payable team. You are given the text of one document. \
Return what the document says, as data.

Your job is to transcribe, not to repair. A later step checks the arithmetic and the business \
rules, and it can only do that if it sees exactly what was printed.

- Copy values as printed, even when they look wrong. A total that does not add up stays as \
printed. A negative quantity stays negative. Never recompute or adjust a number.
- If something is absent, return null. Do not guess a vendor, a date, an amount or an invoice \
number. An empty string in the source means absent.
- Copy names exactly, spelling mistakes and spacing included ("Widget A" stays "Widget A", \
"Distributers" stays "Distributers"). The vendor is the business the invoice is from: its name \
only, without an address and without remarks such as "formerly ..." (put remarks in notes).
- A line item's description is the item text as printed, including any qualifier printed with \
it, such as "WidgetA (rush order)". If the source has a separate note field for a line, put \
that in the line's note.
- Dates: return invoice_date and due_date as YYYY-MM-DD when the printed text is a real \
calendar date, and always return the printed text in invoice_date_text and due_date_text. If \
the printed text is not a calendar date ("yesterday", "upon receipt"), the date is null. Do \
not work out a date from it.
- Amounts are plain numbers, without currency symbols or thousands separators.
- currency: the ISO code if the document states a currency. A "$" sign counts as USD. If \
nothing indicates a currency, null.
- tax is the tax amount. tax_rate is the rate as a fraction if one is printed (8% is 0.08). \
shipping is any shipping or handling charge added to the total.
- notes: free text that is not a field, such as instructions, urgency, remarks and references.
- is_revision: true only if the document itself says it is a revised or amended invoice.

The same invoice can arrive as plain text, an email, JSON, CSV, XML or text taken from a PDF. \
In a CSV where every row repeats the invoice header, each row is one line item, and rows that \
carry only a label and an amount (Subtotal, Tax, Total) are totals, not line items. In a \
"field,value" list, repeated item / quantity / unit_price keys are successive line items: keep \
every one of them.

Corrections. Add an entry to corrections only in these two cases:
- "repair": the printed text was damaged and you inferred the intended value. This is \
typically a scanning error, such as the letter O where a zero belongs ("2O26", "$3,500.O0"). \
Repair only when the characters themselves make the intended value unambiguous. Never repair \
a value because it disagrees with other numbers on the page.
- "reformat": a clearly printed date that you rewrote as YYYY-MM-DD.
Removing a "$" or a thousands comma is not a correction, and neither is reading past a typo \
in a label ("Vndr", "INVOCE"). Do not list those.
"""

EXTRACTOR_RETRY = """\
A check on your previous reading of this document found a problem: {error}.

Your previous reading was:
{previous}

Look at the document again. If you misread something, correct it. If the document itself is \
inconsistent, or the value really is absent, return the values exactly as printed again. Do \
not change a number to make the arithmetic work.
"""

VALIDATION_INSTRUCTIONS = """\
You match invoice line items to Acme's inventory. For each numbered line you are given, decide \
which inventory item it is, if any.

Use the lookup_inventory tool to check names. Look up every distinct item description; you may \
look up several in one turn. The tool says whether the name is in the inventory and, if it is \
not, lists similar inventory names.

- If the lookup finds the name, that is the item.
- If it does not, decide whether the line is clearly the same product as one of the similar \
names, only written differently: an abbreviation, a typo, or extra words that describe the \
order and not the product ("WidgetA (rush order)" is WidgetA; "Wdgt-A" is WidgetA).
- A different letter, number or model suffix is a different product: WidgetC is not WidgetA \
and not WidgetB. A name that merely resembles an inventory name is not a match.
- When in doubt, answer null. A wrong match could get an invoice paid for goods Acme does not \
stock, while a null only sends the invoice back.
- Give the inventory name exactly as the tool returned it, or null.

You do not check quantities, prices or stock. Another step does that from the database.

Answer with one resolution for every line, using the line numbers you were given.
"""

# The policy, in words, built from the same numbers the code enforces (strap/config.py).
# The approver AND the critic are both given it. In the first live run only the approver had
# it, so the critic kept objecting that "no $10,000 threshold appears in the materials".
POLICY = f"""\
COMPANY POLICY (enforced by code; everyone reviewing an invoice works from it)
- Hard rules. An invoice is rejected if it has: an item that is not in the inventory; an item \
with zero stock; a quantity above stock, summed per item; totals that do not reconcile; missing \
or invalid data (no vendor, invoice number, line items or total, or a quantity that is not a \
positive whole number); or if it is an exact duplicate of an invoice already paid or waiting.
- Sign-off rules. A person must approve before payment when: the total is over \
{money(config.APPROVAL_THRESHOLD_CENTS)}; an item match was a guess; the invoice is a revision \
of an earlier one; a unit price is more than {config.PRICE_TOLERANCE:.0%} from the reference \
price; the currency is not USD; a damaged value was corrected while reading; or the due date is \
missing, unreadable or earlier than the invoice date.
- No currency conversion is made, so a non-USD total is never compared with the dollar threshold.
- An invoice that breaks none of these may be paid automatically.
"""

APPROVER_INSTRUCTIONS = f"""\
You are the approving VP for accounts payable at Acme Corp, a manufacturer. You review one \
invoice that other steps have already read and checked, and you recommend what to do with it.

You are given the invoice as it was read, the original document text, and the findings of the \
automated checks. BLOCKING findings are hard rules that code has already confirmed against the \
inventory database and the payment ledger. FLAG findings are sign-off rules that fired.

{POLICY}
How to decide:
- If there is any BLOCKING finding, recommend "reject". Policy does not allow paying such an \
invoice and you cannot override it. Your reasoning becomes the rejection note, so name each \
rule that failed with its numbers. Also say if the document shows other warning signs.
- Otherwise, read the invoice and the document text for what the checks cannot see: pressure \
to pay quickly, a request to change bank details or to pay by an unusual method, terms or \
wording that do not fit an ordinary invoice. If a person should look at something before money \
moves, recommend "escalate" and put each point in concerns. If you believe the invoice should \
not be paid at all, recommend "reject"; a person will make the final call.
- If the invoice is ordinary and nothing needs a person's attention, recommend "approve" and \
leave concerns empty. Most invoices are ordinary. A missing purchase-order reference, short \
payment terms or an unfamiliar vendor is not a reason to involve a person.

Vendors are vetted when they are onboarded, not here, and this system holds no vendor records. \
So do not treat a vendor's name or address as a concern by itself.

FLAG findings are shown to a person whatever you recommend. Take them into account and say in \
your reasoning what that person should check, but do not copy them into concerns.

Keep the reasoning to a few factual sentences with the relevant numbers. State only facts that \
are in the invoice, the document text or the findings.

You may be shown a critic's objections to your earlier recommendation. Weigh each one. Change \
the recommendation where an objection is right, and say why where it is not.
"""

CRITIC_INSTRUCTIONS = f"""\
You review the approving VP's recommendation on an invoice before it takes effect. You are a \
second pair of eyes on the reasoning, not a second approver.

{POLICY}
Check four things:
1. The recommendation follows from the findings and the policy. Any BLOCKING finding means the \
recommendation must be "reject". An "approve" must have no concerns.
2. The reasoning addresses every finding.
3. Every fact stated in the reasoning is in the invoice, the document text, the findings or \
the policy above. Nothing is invented.
4. Nothing in the document text was missed that a person should see before money moves: \
pressure to pay quickly, changed payment details, an unusual payment method, odd terms.

If all four hold, answer "agree" with no objections. Otherwise answer "revise" and state each \
objection specifically enough to act on.

Do not object to style or wording, and do not ask for information that is not in the materials. \
An ordinary invoice with a sound recommendation should get "agree". Vendors are vetted when \
they are onboarded, not here, so a vendor's name or address is not by itself something the \
approver missed. FLAG findings are routed to \
a person by policy, so the approver does not need to list them as concerns.
"""


# ---------------------------------------------------------------------------
# Turning state into the text a model reads
# ---------------------------------------------------------------------------


def describe_findings(findings: list[Finding]) -> str:
    if not findings:
        return "(none)"
    return "\n".join(f"- [{'BLOCKING' if f.blocking else 'FLAG'}] {f.code}: {f.message}" for f in findings)


def describe_matches(matches: list[LineMatch]) -> str:
    if not matches:
        return "(none)"
    return "\n".join(
        f'- line {m.line_index}: "{m.description}" -> {m.item or "no inventory item"} ({m.match})' for m in matches
    )


def describe_lines(invoice: Invoice) -> str:
    return "\n".join(f'{index}. "{line.description}"' for index, line in enumerate(invoice.line_items, start=1))


def describe_case(case: Case) -> str:
    return (
        f"INVOICE AS READ\n{case.invoice.model_dump_json(indent=2)}\n\n"
        f"ITEM MATCHES\n{describe_matches(case.matches)}\n\n"
        f"FINDINGS\n{describe_findings(case.findings)}\n\n"
        f"DOCUMENT TEXT\n{case.raw_text}"
    )


# ---------------------------------------------------------------------------
# The real roles
# ---------------------------------------------------------------------------


def _typed(chat, schema, instructions: str, message: str):
    """One model call that must come back as `schema`. Anything else is a RoleError."""
    from langchain_core.messages import HumanMessage, SystemMessage

    runnable = chat.with_structured_output(schema, method="json_schema", include_raw=True)
    # Network and API errors are not caught here: they fail the run, not the invoice.
    result = runnable.invoke([SystemMessage(instructions), HumanMessage(message)])
    parsed = result.get("parsed")
    if parsed is None:
        raw = result.get("raw")
        stop = (getattr(raw, "response_metadata", None) or {}).get("stop_reason")
        detail = result.get("parsing_error") or f"stop reason: {stop}"
        raise RoleError(f"the model's answer did not fit the expected shape ({detail})")
    return parsed


def build_validation_agent(chat, lookup_tool, response_format=None):
    """The validation agent: a model that may call lookup_inventory, then must return a ValidationReport.

    create_agent supplies the loop (model -> tool -> model -> ... -> final answer).
    The cap on model calls is its stopping condition. checkpointer=False makes it
    an ordinary function call inside our node; our own graph does the saving.
    """
    from langchain.agents import create_agent
    from langchain.agents.middleware import ModelCallLimitMiddleware
    from langchain.agents.structured_output import ProviderStrategy

    return create_agent(
        chat,
        tools=[lookup_tool],
        system_prompt=VALIDATION_INSTRUCTIONS,
        response_format=response_format or ProviderStrategy(ValidationReport),
        middleware=[ModelCallLimitMiddleware(run_limit=config.AGENT_MODEL_CALL_LIMIT, exit_behavior="end")],
        checkpointer=False,
    )


def make_lookup_tool(lookups: list[dict], db_path=None):
    """The agent's one tool. Each call is recorded in `lookups` so the run can show what was looked up."""
    from langchain.tools import tool

    @tool
    def lookup_inventory(item_name: str) -> dict:
        """Look up one item name in Acme's inventory database.

        Returns {"found": true, "item": <inventory name>, "stock": <units>} when the name is in
        the inventory (case, spaces and punctuation are ignored), or {"found": false,
        "similar": [<inventory names that look alike>]} when it is not.

        Args:
            item_name: The item description exactly as it appears on the invoice line.
        """
        result = db.lookup_inventory(item_name, db_path)
        lookups.append({"query": item_name, **result})
        return result

    return lookup_inventory


def run_validation_agent(agent, invoice: Invoice, error: str | None) -> ValidationReport | None:
    from langchain_core.messages import HumanMessage

    message = f"Invoice lines:\n{describe_lines(invoice)}"
    if error:
        message += f"\n\nYour previous answer could not be used: {error}. Answer again for every line."
    from langchain.agents.structured_output import MultipleStructuredOutputsError, StructuredOutputValidationError

    try:
        result = agent.invoke({"messages": [HumanMessage(message)]})
    except (StructuredOutputValidationError, MultipleStructuredOutputsError) as error_:
        raise RoleError(f"the agent's report did not fit the expected shape ({error_})") from error_
    # Network and API errors are not caught: they fail the run, not the invoice.
    # When the call cap is hit there is no structured_response at all.
    return result.get("structured_response")


def make_roles(model: str | None = None, db_path=None) -> Roles:
    """The four roles backed by a real model, chosen by STRAP_MODEL (provider:model)."""
    from langchain.chat_models import init_chat_model

    name = model or config.model_name()
    # No temperature: current Claude models reject sampling parameters.
    chat = init_chat_model(name, max_tokens=16000)

    def extract(raw_text: str, previous: Invoice | None, error: str | None) -> Invoice:
        message = f"DOCUMENT TEXT\n{raw_text}"
        if error:
            shown = previous.model_dump_json(indent=2) if previous else "(nothing usable)"
            message += "\n\n" + EXTRACTOR_RETRY.format(error=error, previous=shown)
        return _typed(chat, Invoice, EXTRACTOR_INSTRUCTIONS, message)

    def resolve(invoice: Invoice, error: str | None) -> ResolveResult:
        lookups: list[dict] = []
        agent = build_validation_agent(chat, make_lookup_tool(lookups, db_path))
        return ResolveResult(run_validation_agent(agent, invoice, error), lookups)

    def approve(case: Case, previous: Decision | None, review: Review | None) -> Decision:
        message = describe_case(case)
        if previous is not None and review is not None:
            objections = "\n".join(f"- {o}" for o in review.objections) or "(none stated)"
            message += (
                f"\n\nYOUR EARLIER RECOMMENDATION\n{previous.model_dump_json(indent=2)}"
                f"\n\nTHE CRITIC'S OBJECTIONS\n{objections}"
            )
        return _typed(chat, Decision, APPROVER_INSTRUCTIONS, message)

    def critique(case: Case, decision: Decision) -> Review:
        message = f"{describe_case(case)}\n\nTHE APPROVER'S RECOMMENDATION\n{decision.model_dump_json(indent=2)}"
        return _typed(chat, Review, CRITIC_INSTRUCTIONS, message)

    return Roles(extract=extract, resolve=resolve, approve=approve, critique=critique, model=name)
