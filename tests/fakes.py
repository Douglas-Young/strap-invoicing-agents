"""Stand-ins for the four model roles, so the graph can be tested with no model.

Each is a plain function with a canned answer. `scripted(...)` returns a
function that gives its answers one call at a time, for testing loops.
"""

from __future__ import annotations

from strap import db, rules
from strap.models import Decision, LineResolution, Review, ValidationReport
from strap.roles import Case, ResolveResult, RoleError, Roles

# What a careful agent answers for the lines that are not exact names.
ALIASES = {"WidgetA (rush order)": "WidgetA", "Wdgt-A": "WidgetA"}


def scripted(*answers):
    """A role that returns `answers` in order, then keeps returning the last one.

    An answer that is an exception is raised instead of returned.
    """
    calls = {"n": 0}

    def role(*args, **kwargs):
        answer = answers[min(calls["n"], len(answers) - 1)]
        calls["n"] += 1
        if isinstance(answer, Exception):
            raise answer
        return answer

    role.calls = calls
    return role


def careful_resolver(db_path):
    """Looks every line up in the real (temporary) inventory, the way a careful agent would."""

    def resolve(invoice, error):
        lookups, resolutions = [], []
        for index, line in enumerate(invoice.line_items, start=1):
            result = db.lookup_inventory(line.description, db_path)
            lookups.append({"query": line.description, **result})
            item = result["item"] or ALIASES.get(line.description)
            resolutions.append(LineResolution(line_index=index, inventory_item=item, reason="test"))
        return ResolveResult(ValidationReport(resolutions=resolutions), lookups)

    return resolve


def sensible_approver(case: Case, previous, review) -> Decision:
    """Rejects anything blocked, escalates a bank-detail change, approves the rest."""
    if any(f.blocking for f in case.findings):
        return Decision(recommendation="reject", reasoning="A hard rule failed.", concerns=[])
    if "bank details" in (case.invoice.notes or "").lower():
        return Decision(
            recommendation="escalate",
            reasoning="The vendor asks to change bank details and to be paid today.",
            concerns=["Request to change bank details"],
        )
    return Decision(recommendation="approve", reasoning="Ordinary invoice.", concerns=[])


def agreeable_critic(case: Case, decision: Decision) -> Review:
    return Review(verdict="agree", objections=[])


def fake_roles(db_path, *, extract=None, resolve=None, approve=None, critique=None) -> Roles:
    def no_extractor(raw_text, previous, error):
        raise RoleError("no extractor was given to this test")

    return Roles(
        extract=extract or no_extractor,
        resolve=resolve or careful_resolver(db_path),
        approve=approve or sensible_approver,
        critique=critique or agreeable_critic,
    )


__all__ = ["ALIASES", "scripted", "careful_resolver", "sensible_approver", "agreeable_critic", "fake_roles", "rules"]
