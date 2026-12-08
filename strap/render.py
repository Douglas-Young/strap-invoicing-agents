"""Turn a run into lines of text for the terminal. No logic lives here, only wording."""

from __future__ import annotations

import sys
import textwrap

from strap import rules

WIDTH = 92
LABELS = {
    "read_file": "read",
    "extractor": "extract",
    "extraction_gate": "check",
    "validation_agent": "validate",
    "validation_gate": "check",
    "approver": "approver",
    "critic": "critic",
    "human_approval": "person",
    "pay": "pay",
    "record_rejection": "reject",
}
COLORS = {"PAID": "32", "REJECTED": "31", "WAITING": "33", "UNCONFIRMED": "33", "FAILED": "31"}


def _color(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if sys.stdout.isatty() else text


def _wrap(text: str, indent: int) -> str:
    return textwrap.fill(text, WIDTH, initial_indent=" " * indent, subsequent_indent=" " * indent)


def _row(label: str, text: str) -> str:
    body = textwrap.wrap(text, WIDTH - 13) or [""]
    lines = [f"  {label:<9}  {body[0]}"] + [" " * 13 + more for more in body[1:]]
    return "\n".join(lines)


def _findings(findings, label: str = "") -> list[str]:
    rows = []
    for index, f in enumerate(findings):
        text = f"{'BLOCKING' if f.blocking else 'flag'}  {f.code}: {f.message}"
        rows.append(_row(label if index == 0 else "", text))
    return rows


def step(node: str, change: dict) -> str | None:
    """One node finished. Describe what it wrote into state."""
    label = LABELS.get(node, node)

    if node == "read_file":
        size = len(change.get("raw_text") or "")
        return _row(label, f"{size} characters of text" if size else "nothing could be read from the file")

    if node == "extractor":
        invoice, attempt = change.get("invoice"), change.get("extraction_attempts", 1)
        if invoice is None:
            return _row(label, f"attempt {attempt}: no reading ({change.get('extraction_error') or 'no text'})")
        total = rules.money(rules.cents(invoice.total))
        summary = f"{invoice.invoice_number or '(no number)'} · {invoice.vendor or '(no vendor)'} · {total}"
        summary += f" · {len(invoice.line_items)} line(s)"
        if attempt > 1:
            summary += f"   (attempt {attempt}" + (", same as before)" if change.get("extraction_settled") else ")")
        repairs = [c for c in invoice.corrections if c.kind == "repair"]
        lines = [_row(label, summary)]
        lines += [_row("", f'repaired {c.field}: "{c.original}" read as "{c.corrected}"') for c in repairs]
        return "\n".join(lines)

    if node == "extraction_gate":
        findings, error = change.get("extraction_findings") or [], change.get("extraction_error")
        if not findings:
            return _row(label, "fields present, arithmetic adds up")
        return "\n".join(_findings(findings, label))

    if node == "validation_agent":
        lookups, attempt = change.get("lookups") or [], change.get("validation_attempts", 1)
        if change.get("resolution") is None:
            return _row(label, f"attempt {attempt}: the agent returned no usable report")
        found = sum(1 for look in lookups if look.get("found"))
        note = f"   (attempt {attempt})" if attempt > 1 else ""
        return _row(label, f"looked up {len(lookups)} name(s) in the inventory, {found} found{note}")

    if node == "validation_gate":
        if change.get("validation_error"):
            return _row(label, f"report sent back: {change['validation_error']}")
        matches, findings = change.get("matches") or [], change.get("validation_findings") or []
        kinds = [m.match for m in matches]
        summary = f"{kinds.count('exact')} exact, {kinds.count('inferred')} guessed, {kinds.count('none')} unknown"
        lines = [_row(label, f"items: {summary}" + ("" if findings else "; stock, prices and ledger are fine"))]
        return "\n".join(lines + _findings(findings))

    if node == "approver":
        decisions = change.get("decisions") or []
        if not decisions:
            return _row(label, f"no decision ({change.get('approval_error')})")
        decision = decisions[-1]
        lines = [_row(label, f"{decision.recommendation.upper()}: {decision.reasoning}")]
        lines += [_row("", f"concern: {concern}") for concern in decision.concerns]
        return "\n".join(lines)

    if node == "critic":
        reviews = change.get("reviews") or []
        if not reviews:
            return _row(label, f"no review ({change.get('approval_error') or 'nothing to review'})")
        review = reviews[-1]
        lines = [_row(label, review.verdict.upper())]
        lines += [_row("", f"objection: {objection}") for objection in review.objections]
        return "\n".join(lines)

    if node == "human_approval":
        decision = change.get("human_decision")
        if decision is None:
            return None
        text = "approved" if decision.approved else "rejected"
        return _row(label, text + (f' with the note "{decision.note}"' if decision.note else ""))

    if node in ("pay", "record_rejection"):
        outcome = change.get("outcome")
        return _row(label, outcome.summary) if outcome else None

    return None


def card(view: dict) -> str:
    """The approval card shown when a run is waiting on a person."""
    info = view.get("card") or {}
    lines = [f"  {info.get('invoice_number')} · {info.get('vendor')} · {info.get('total')} {info.get('currency')}"]
    for reason in info.get("reasons") or []:
        lines.append(_wrap(f"- {reason['code']}: {reason['message']}", 4))
    recommendation = info.get("recommendation")
    if recommendation:
        lines.append(_wrap(f"The approver recommends: {recommendation['recommendation']}.", 2))
    return "\n".join(lines)


def result(view: dict) -> str:
    """The last line of a run: where it ended and why."""
    label = view["result"]
    banner = _color(f"{label:<11}", COLORS.get(label, "0"))
    if label == "WAITING":
        return f"\n{banner} run {view['run_id']} needs a person's approval.\n{card(view)}"
    if label == "FAILED":
        return f"\n{banner} run {view['run_id']}: {view.get('error') or 'no outcome was produced'}"
    outcome = view.get("outcome") or {}
    by = outcome.get("decided_by")
    summary = textwrap.wrap(outcome.get("summary", ""), WIDTH - 12) or [""]
    lines = [f"\n{banner} {summary[0]}"] + [" " * 12 + more for more in summary[1:]]
    if by:
        lines.append(" " * 12 + f"(decided by: {by})")
    return "\n".join(lines)


def resume_help(run_id: str) -> str:
    return (
        "  To decide it later:\n"
        f"    python main.py --resume {run_id} --approve\n"
        f'    python main.py --resume {run_id} --reject --note "why"'
    )
