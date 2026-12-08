"""Every rule in the system, as plain functions.

Nothing in this file calls a model, opens a database or knows about LangGraph.
Each function takes data in and returns findings out, so every rule can be
tested with a hand-built invoice.

A finding is either BLOCKING (the invoice is rejected and can never be paid)
or a FLAG (never rejects; it sends the invoice to a person instead of paying
it automatically).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from strap import config
from strap.models import Finding, Invoice, LineMatch, ValidationReport

# --- hard rules (blocking) ---------------------------------------------------
UNREADABLE = "unreadable"
MISSING_FIELD = "missing_field"
INVALID_QUANTITY = "invalid_quantity"
TOTALS_MISMATCH = "totals_mismatch"
UNKNOWN_ITEM = "unknown_item"
ZERO_STOCK = "zero_stock"
EXCEEDS_STOCK = "exceeds_stock"
DUPLICATE = "duplicate"

# --- flags (a person decides) ------------------------------------------------
OVER_THRESHOLD = "over_threshold"
INFERRED_MATCH = "inferred_match"
REVISION = "revision"
PRICE_OFF_REFERENCE = "price_off_reference"
NON_USD = "non_usd"
EXTRACTOR_CORRECTION = "extractor_correction"
DUE_DATE_ISSUE = "due_date_issue"
MODEL_CONCERN = "model_concern"


def block(code: str, message: str) -> Finding:
    return Finding(code=code, blocking=True, message=message)


def flag(code: str, message: str) -> Finding:
    return Finding(code=code, blocking=False, message=message)


# ---------------------------------------------------------------------------
# Money and names
# ---------------------------------------------------------------------------


def cents(value: float | int | str | None) -> int | None:
    """Turn a number from the model into whole cents. All comparisons use cents."""
    if value is None:
        return None
    try:
        return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def money(amount_cents: int | None) -> str:
    if amount_cents is None:
        return "(none)"
    sign = "-" if amount_cents < 0 else ""
    return f"{sign}${Decimal(abs(amount_cents)) / 100:,.2f}"


def normalize_name(text: str | None) -> str:
    """'Widget A', 'widget-a' and 'WidgetA' are the same name."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def invoice_key(number: str | None) -> str:
    """'INV 1012', 'INV-1012' and 'inv1012' are the same invoice number."""
    return re.sub(r"[^A-Z0-9]", "", (number or "").upper())


def vendor_key(vendor: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]", "", (vendor or "").lower()).split())


def same_vendor(a: str, b: str) -> bool:
    return bool(a) and bool(b) and (a == b or a in b or b in a)


def parse_date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def is_home_currency(currency: str | None) -> bool:
    """No stated currency, or a '$', means USD. Only a stated other currency counts."""
    return currency is None or currency.strip().upper() in {"", config.HOME_CURRENCY, "$", "US$"}


# ---------------------------------------------------------------------------
# The extraction gate: is what the model read complete and does it add up?
# ---------------------------------------------------------------------------


def arithmetic_errors(invoice: Invoice) -> list[str]:
    """Check whatever arithmetic the document provides. Returns one message per mismatch."""
    errors: list[str] = []
    line_values: list[int | None] = []
    for index, line in enumerate(invoice.line_items, start=1):
        price, stated = cents(line.unit_price), cents(line.amount)
        computed = None
        if line.quantity is not None and price is not None:
            computed = int((Decimal(str(line.quantity)) * price).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if stated is not None and computed is not None and stated != computed:
            errors.append(
                f"line {index}: {line.quantity:g} x {money(price)} is {money(computed)}, "
                f"but the line amount says {money(stated)}"
            )
        line_values.append(stated if stated is not None else computed)

    lines_total = None
    if line_values and all(value is not None for value in line_values):
        lines_total = sum(line_values)  # type: ignore[arg-type]

    subtotal, total = cents(invoice.subtotal), cents(invoice.total)
    if subtotal is not None and lines_total is not None and subtotal != lines_total:
        errors.append(f"the lines add up to {money(lines_total)}, but the subtotal says {money(subtotal)}")

    base = subtotal if subtotal is not None else lines_total
    if base is not None and total is not None:
        tax = cents(invoice.tax)
        if tax is None and invoice.tax_rate is not None:
            tax = int((Decimal(str(invoice.tax_rate)) * base).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        tax = tax or 0
        shipping = cents(invoice.shipping) or 0
        expected = base + tax + shipping
        if expected != total:
            errors.append(
                f"{money(base)} + tax {money(tax)} + shipping {money(shipping)} is {money(expected)}, "
                f"but the total says {money(total)}"
            )
    return errors


def check_extraction(invoice: Invoice | None) -> tuple[list[Finding], str | None]:
    """Returns (findings, error).

    `error` is set only for problems a second look at the document could fix:
    a missing required field or arithmetic that does not add up. A negative
    quantity is a finding but not an error; re-reading will not change it.
    """
    if invoice is None:
        return [block(UNREADABLE, "No invoice could be read from this file.")], "no invoice was returned"

    findings: list[Finding] = []
    retry: list[str] = []

    required = {
        "invoice number": (invoice.invoice_number or "").strip(),
        "vendor": (invoice.vendor or "").strip(),
        "line items": invoice.line_items,
        "total": invoice.total is not None,
    }
    for name, present in required.items():
        if not present:
            findings.append(block(MISSING_FIELD, f"The {name} is missing."))
            retry.append(f"the {name} is missing")

    for index, line in enumerate(invoice.line_items, start=1):
        quantity = line.quantity
        if quantity is None or quantity <= 0 or quantity != int(quantity):
            shown = "missing" if quantity is None else f"{quantity:g}"
            findings.append(
                block(
                    INVALID_QUANTITY,
                    f'Line {index} ("{line.description}"): quantity {shown} is not a positive whole number.',
                )
            )

    for message in arithmetic_errors(invoice):
        findings.append(block(TOTALS_MISMATCH, f"The totals do not reconcile: {message}."))
        retry.append(message)

    findings.extend(_due_date_findings(invoice))

    repairs = [c for c in invoice.corrections if c.kind == "repair"]
    if repairs:
        listed = "; ".join(f'{c.field}: "{c.original}" read as "{c.corrected}"' for c in repairs)
        findings.append(flag(EXTRACTOR_CORRECTION, f"Damaged values were corrected while reading ({listed})."))

    return findings, ("; ".join(retry) if retry else None)


def _due_date_findings(invoice: Invoice) -> list[Finding]:
    due = parse_date(invoice.due_date)
    if due is None:
        if invoice.due_date_text:
            return [flag(DUE_DATE_ISSUE, f'The due date is not a readable date ("{invoice.due_date_text}").')]
        return [flag(DUE_DATE_ISSUE, "The due date is missing.")]
    issued = parse_date(invoice.invoice_date)
    if issued is not None and due < issued:
        return [flag(DUE_DATE_ISSUE, f"The due date ({due}) is earlier than the invoice date ({issued}).")]
    return []


# ---------------------------------------------------------------------------
# The validation gate: check the agent's report against the database
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InventoryItem:
    name: str
    stock: int
    unit_price_cents: int | None


@dataclass(frozen=True)
class LedgerRow:
    run_id: str
    invoice_key: str
    vendor_key: str
    total_cents: int | None
    status: str  # waiting | paying | paid | rejected


LIVE_STATUSES = {"waiting", "paying", "paid"}


def classify_repeat(invoice: Invoice, rows: list[LedgerRow], own_run_id: str) -> tuple[str, LedgerRow | None]:
    """Have we seen this invoice number before? Returns ('new' | 'duplicate' | 'revision', the earlier row).

    Same content as a row that was paid or is waiting -> duplicate.
    Otherwise, a different-content row that was paid or is waiting -> revision.
    Otherwise (never seen, or only rejected before) -> new.
    """
    key = invoice_key(invoice.invoice_number)
    live = [r for r in rows if r.invoice_key == key and r.run_id != own_run_id and r.status in LIVE_STATUSES]
    if not key or not live:
        return "new", None
    total, vendor = cents(invoice.total), vendor_key(invoice.vendor)
    for row in live:
        if row.total_cents == total and same_vendor(row.vendor_key, vendor):
            return "duplicate", row
    return "revision", live[0]


def check_validation(
    invoice: Invoice,
    report: ValidationReport | None,
    inventory: dict[str, InventoryItem],
    ledger: list[LedgerRow],
    *,
    run_id: str = "",
    final: bool = False,
) -> tuple[list[Finding], list[LineMatch], str | None]:
    """Returns (findings, matches, error).

    The agent only says which inventory item each line is. Everything else here
    is computed by code from the invoice and the database: whether a match is
    exact, the summed quantities, stock, prices, currency, the threshold and
    the ledger.

    `error` is set when the report itself is unusable (a line left unanswered,
    or a name that is not in the inventory) and `final` is False, so the agent
    gets another try. When `final` is True the unverified lines fail closed.
    """
    by_name = {normalize_name(name): item for name, item in inventory.items()}
    answers = {r.line_index: r for r in (report.resolutions if report else [])}

    problems: list[str] = []
    resolved: dict[int, InventoryItem | None] = {}
    unverified: set[int] = set()
    for index, line in enumerate(invoice.line_items, start=1):
        answer = answers.get(index)
        if answer is None:
            problems.append(f'line {index} ("{line.description}") has no answer')
            unverified.add(index)
        elif answer.inventory_item is None:
            resolved[index] = None
        elif normalize_name(answer.inventory_item) in by_name:
            resolved[index] = by_name[normalize_name(answer.inventory_item)]
        else:
            problems.append(
                f'line {index}: "{answer.inventory_item}" is not an inventory item. '
                "Use the exact name lookup_inventory returned, or null"
            )
            unverified.add(index)

    if problems and not final:
        return [], [], "; ".join(problems)

    findings: list[Finding] = []
    matches: list[LineMatch] = []
    requested: dict[str, float] = defaultdict(float)
    line_count: dict[str, int] = defaultdict(int)

    for index, line in enumerate(invoice.line_items, start=1):
        item = resolved.get(index)
        if item is None:
            why = "could not be verified against the inventory" if index in unverified else "is not in the inventory"
            findings.append(block(UNKNOWN_ITEM, f'Line {index}: "{line.description}" {why}.'))
            kind = "none"
        elif normalize_name(line.description) == normalize_name(item.name):
            kind = "exact"
        else:
            kind = "inferred"
            findings.append(
                flag(INFERRED_MATCH, f'Line {index}: "{line.description}" was read as {item.name}, which is a guess.')
            )
        matches.append(
            LineMatch(
                line_index=index,
                description=line.description,
                item=item.name if item else None,
                match=kind,
                quantity=line.quantity,
            )
        )
        if item is not None and line.quantity is not None and line.quantity > 0:
            requested[item.name] += line.quantity
            line_count[item.name] += 1

    # Stock is compared against the SUM per item, not line by line (INV-1013).
    for name, quantity in requested.items():
        stock = inventory[name].stock
        if stock == 0:
            findings.append(block(ZERO_STOCK, f"{name} has 0 in stock ({quantity:g} requested)."))
        elif quantity > stock:
            across = "" if line_count[name] == 1 else f" across {line_count[name]} lines"
            findings.append(block(EXCEEDS_STOCK, f"{name}: {quantity:g} requested{across}, {stock} in stock."))

    home = is_home_currency(invoice.currency)
    if not home:
        findings.append(flag(NON_USD, f"The invoice is in {invoice.currency}, not USD. No conversion is made."))

    if home:  # reference prices are in USD
        for index, line in enumerate(invoice.line_items, start=1):
            item, price = resolved.get(index), cents(line.unit_price)
            if item is None or price is None or not item.unit_price_cents:
                continue
            deviation = (Decimal(price) - item.unit_price_cents) / item.unit_price_cents
            if abs(deviation) > config.PRICE_TOLERANCE:
                findings.append(
                    flag(
                        PRICE_OFF_REFERENCE,
                        f'Line {index} ("{line.description}"): unit price {money(price)} is '
                        f"{deviation:+.0%} from the reference {money(item.unit_price_cents)}.",
                    )
                )

    total = cents(invoice.total)
    if total is not None and total > config.APPROVAL_THRESHOLD_CENTS:
        findings.append(
            flag(OVER_THRESHOLD, f"The total {money(total)} is over {money(config.APPROVAL_THRESHOLD_CENTS)}.")
        )

    kind, earlier = classify_repeat(invoice, ledger, run_id)
    if kind == "duplicate" and earlier is not None:
        state = "is already waiting on approval" if earlier.status == "waiting" else "was already paid"
        findings.append(
            block(DUPLICATE, f"{invoice.invoice_number} {state} (run {earlier.run_id}). Duplicate blocked.")
        )
    elif kind == "revision" and earlier is not None:
        findings.append(
            flag(
                REVISION,
                f"{invoice.invoice_number} was processed before with different content "
                f"({money(earlier.total_cents)} then, {money(total)} now; run {earlier.run_id}).",
            )
        )
    elif invoice.is_revision:
        findings.append(flag(REVISION, "The document says it is a revised invoice; no original is on record."))

    return findings, matches, None


# ---------------------------------------------------------------------------
# What the routers ask
# ---------------------------------------------------------------------------


def all_findings(state: dict) -> list[Finding]:
    return list(state.get("extraction_findings") or []) + list(state.get("validation_findings") or [])


def blocking_findings(state: dict) -> list[Finding]:
    return [f for f in all_findings(state) if f.blocking]


def model_concern(state: dict) -> Finding | None:
    """The model may only tighten: anything short of a clean, agreed 'approve' goes to a person."""
    if state.get("approval_error"):
        return flag(MODEL_CONCERN, f"The approval step did not complete ({state['approval_error']}).")
    decisions, reviews = state.get("decisions") or [], state.get("reviews") or []
    if not decisions:
        return flag(MODEL_CONCERN, "No approval decision was produced.")
    decision = decisions[-1]  # only the latest round counts
    if decision.recommendation != "approve":
        return flag(MODEL_CONCERN, f"The approver recommends {decision.recommendation}: {decision.reasoning}")
    if decision.concerns:
        return flag(MODEL_CONCERN, "The approver raised concerns: " + "; ".join(decision.concerns))
    if not reviews or reviews[-1].verdict != "agree":
        objections = "; ".join(reviews[-1].objections) if reviews else "no review was produced"
        return flag(MODEL_CONCERN, f"The approver and the critic did not agree: {objections}")
    return None


def person_reasons(state: dict) -> list[Finding]:
    """Every reason this invoice must wait for a person (empty means it may be paid automatically)."""
    reasons = [f for f in all_findings(state) if not f.blocking]
    concern = model_concern(state)
    if concern is not None:
        reasons.append(concern)
    return reasons
