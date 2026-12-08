"""The typed shapes that move through the graph.

Two kinds live here:

* Shapes the MODEL fills in (Invoice, ValidationReport, Decision, Review). Every
  field is required, and anything a document can lack is "X | None", so the model
  can say "missing" instead of inventing a value. There are no numeric limits in
  these shapes on purpose: a quantity of -5 must arrive as -5 and become a
  finding, not a parse error.
* Shapes CODE fills in (Finding, LineMatch, HumanDecision, Outcome) and the
  graph's State.
"""

from __future__ import annotations

import operator
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Filled in by the extractor (model)
# ---------------------------------------------------------------------------


class LineItem(BaseModel):
    description: str = Field(description="The item exactly as written on the document.")
    quantity: float | None = Field(description="Quantity as printed, even if negative or zero.")
    unit_price: float | None = Field(description="Price per unit as printed.")
    amount: float | None = Field(description="The line total, only if the document prints one.")
    note: str | None = Field(description="Any note printed for this line, such as 'Volume discount'.")


class Correction(BaseModel):
    field: str = Field(description="Which field was changed, e.g. 'line 2 amount'.")
    original: str = Field(description="The text exactly as printed.")
    corrected: str = Field(description="The value you returned.")
    kind: Literal["reformat", "repair"] = Field(
        description=(
            "'reformat' = a clean value written another way (a date style, a thousands comma). "
            "'repair' = the printed text was damaged and you inferred the intended value "
            "(a letter O read as a zero)."
        )
    )


class Invoice(BaseModel):
    invoice_number: str | None
    vendor: str | None = Field(description="The vendor's name exactly as printed, typos included.")
    invoice_date: str | None = Field(description="YYYY-MM-DD, or null if absent or unreadable.")
    invoice_date_text: str | None = Field(description="The invoice date exactly as printed.")
    due_date: str | None = Field(description="YYYY-MM-DD, or null if absent or not a real date.")
    due_date_text: str | None = Field(description="The due date exactly as printed.")
    currency: str | None = Field(
        description="ISO code if the document states one ('$' counts as USD); null if none is stated."
    )
    line_items: list[LineItem]
    subtotal: float | None
    tax: float | None = Field(description="The tax AMOUNT as printed; null if only a rate is printed.")
    tax_rate: float | None = Field(description="The tax rate as a fraction (8% is 0.08), if printed.")
    shipping: float | None = Field(description="Shipping or other charges added to the total.")
    total: float | None = Field(description="The total exactly as printed, even if it looks wrong.")
    payment_terms: str | None
    notes: str | None = Field(description="Free text on the document: instructions, urgency, remarks.")
    is_revision: bool = Field(description="True only if the document says it is a revised invoice.")
    corrections: list[Correction]


# ---------------------------------------------------------------------------
# Filled in by the validation agent (model + lookup tool)
# ---------------------------------------------------------------------------


class LineResolution(BaseModel):
    line_index: int = Field(description="The line number as given in the request, starting at 1.")
    inventory_item: str | None = Field(
        description="The exact inventory name returned by lookup_inventory, or null if no item is this product."
    )
    reason: str = Field(description="One short sentence.")


class ValidationReport(BaseModel):
    resolutions: list[LineResolution]


# ---------------------------------------------------------------------------
# Filled in by the approver and the critic (model)
# ---------------------------------------------------------------------------


class Decision(BaseModel):
    recommendation: Literal["approve", "reject", "escalate"]
    reasoning: str
    concerns: list[str] = Field(
        description="Only things a person should look at before money moves. Empty if you approve cleanly."
    )


class Review(BaseModel):
    verdict: Literal["agree", "revise"]
    objections: list[str]


# ---------------------------------------------------------------------------
# Filled in by code
# ---------------------------------------------------------------------------


class Finding(BaseModel):
    """One thing a gate found. Blocking findings reject; the rest are flags for a person."""

    code: str
    blocking: bool
    message: str


class LineMatch(BaseModel):
    """What the validation gate concluded about one invoice line."""

    line_index: int
    description: str
    item: str | None
    match: Literal["exact", "inferred", "none"]
    quantity: float | None


class HumanDecision(BaseModel):
    approved: bool
    note: str = ""


class Outcome(BaseModel):
    # UNCONFIRMED: a payment was started but its result is unknown. It is never retried automatically.
    status: Literal["PAID", "REJECTED", "UNCONFIRMED"]
    summary: str
    reasons: list[str] = []
    decided_by: Literal["rules", "rules + model", "person"] = "rules"


# ---------------------------------------------------------------------------
# The graph's state: one dictionary that travels through the whole run
# ---------------------------------------------------------------------------


class State(TypedDict, total=False):
    run_id: str
    file_path: str

    # ingestion
    raw_text: str
    invoice: Invoice | None
    extraction_attempts: int
    extraction_error: str | None  # set by the gate when a re-read could fix it
    extraction_settled: bool  # a re-read returned the same values: the document is what it is
    extraction_findings: list[Finding]  # replaced on every gate run, never appended

    # validation
    resolution: ValidationReport | None
    lookups: list[dict]  # the tool calls the agent made, for display
    validation_attempts: int
    validation_error: str | None
    validation_findings: list[Finding]
    matches: list[LineMatch]

    # approval: both rounds are kept, so these two lists are appended to
    decisions: Annotated[list[Decision], operator.add]
    reviews: Annotated[list[Review], operator.add]
    approval_error: str | None

    # the end
    human_decision: HumanDecision | None
    outcome: Outcome | None

    # one entry per node run (name, attempt, milliseconds, tokens, summary)
    timeline: Annotated[list[dict], operator.add]


# Classes kept inside State. The checkpointer needs this list to load them back.
STATE_MODELS = [
    Invoice,
    LineItem,
    Correction,
    ValidationReport,
    LineResolution,
    Decision,
    Review,
    Finding,
    LineMatch,
    HumanDecision,
    Outcome,
]
