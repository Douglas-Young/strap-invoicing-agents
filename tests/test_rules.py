"""Every rule, checked against the real samples' numbers. No model, no API key."""

from __future__ import annotations

import pytest

from strap import rules
from strap.models import LineResolution, ValidationReport
from strap.rules import InventoryItem, LedgerRow
from tests.samples import ALL, BAD_ARITHMETIC, SAMPLES, invoice, line

INVENTORY = {
    "WidgetA": InventoryItem("WidgetA", 15, 25000),
    "WidgetB": InventoryItem("WidgetB", 10, 50000),
    "GadgetX": InventoryItem("GadgetX", 5, 75000),
    "FakeItem": InventoryItem("FakeItem", 0, None),
}

# What a careful agent would answer for the lines that are not exact names.
ALIASES = {"WidgetA (rush order)": "WidgetA", "Wdgt-A": "WidgetA"}


def perfect_report(inv) -> ValidationReport:
    names = {rules.normalize_name(name): name for name in INVENTORY}
    resolutions = []
    for index, item in enumerate(inv.line_items, start=1):
        match = ALIASES.get(item.description) or names.get(rules.normalize_name(item.description))
        resolutions.append(LineResolution(line_index=index, inventory_item=match, reason="test"))
    return ValidationReport(resolutions=resolutions)


def codes(findings) -> set[str]:
    return {f.code for f in findings}


def validate(name, ledger=(), **kwargs):
    inv = ALL[name]
    return rules.check_validation(inv, perfect_report(inv), INVENTORY, list(ledger), **kwargs)


# --- money and names ---------------------------------------------------------


def test_cents_is_exact():
    assert rules.cents(22562.80) == 2256280
    assert rules.cents(0.1 + 0.2) == 30
    assert rules.cents(None) is None
    assert rules.money(1563500) == "$15,635.00"


def test_names_and_numbers_normalize():
    assert rules.normalize_name("Widget A") == rules.normalize_name("widget-a") == "widgeta"
    assert rules.invoice_key("INV 1012") == rules.invoice_key("inv-1012") == "INV1012"
    assert rules.vendor_key("Widgets Inc.") == "widgets inc"
    assert rules.same_vendor("quickship distributers", "quickship distributers formerly fastship ltd")


def test_only_a_stated_other_currency_is_foreign():
    assert rules.is_home_currency(None)
    assert rules.is_home_currency("USD")
    assert rules.is_home_currency("$")
    assert not rules.is_home_currency("EUR")


# --- the extraction gate -----------------------------------------------------


@pytest.mark.parametrize("name", sorted(ALL))
def test_arithmetic_on_every_sample(name):
    errors = rules.arithmetic_errors(ALL[name])
    assert bool(errors) == (name in BAD_ARITHMETIC), errors


def test_1007_total_is_110_short():
    (error,) = rules.arithmetic_errors(SAMPLES["invoice_1007.csv"])
    assert "$15,635.00" in error and "$15,525.00" in error


def test_1013_total_is_50_over():
    (error,) = rules.arithmetic_errors(SAMPLES["invoice_1013.json"])
    assert "$22,512.80" in error and "$22,562.80" in error


def test_a_tax_rate_alone_is_enough():
    inv = invoice("X-1", "V", "2026-01-01", "2026-01-31", [line("WidgetA", 2, 250.00)], 540.00, tax_rate=0.08)
    assert rules.arithmetic_errors(inv) == []


def test_clean_invoice_has_no_findings():
    findings, error = rules.check_extraction(SAMPLES["invoice_1001.txt"])
    assert findings == [] and error is None


def test_1009_is_invalid_three_ways():
    findings, error = rules.check_extraction(SAMPLES["invoice_1009.json"])
    assert {rules.MISSING_FIELD, rules.INVALID_QUANTITY, rules.TOTALS_MISMATCH, rules.DUE_DATE_ISSUE} <= codes(findings)
    # A re-read could fix a missed vendor or a misread number. It cannot fix a quantity of -5.
    assert "vendor" in error and "quantity" not in error


def test_1003_due_date_is_not_a_date():
    findings, error = rules.check_extraction(SAMPLES["invoice_1003.txt"])
    assert codes(findings) == {rules.DUE_DATE_ISSUE}
    assert "yesterday" in findings[0].message and error is None


def test_only_repairs_are_flagged_not_reformats():
    repaired, _ = rules.check_extraction(SAMPLES["invoice_1012.pdf"])
    assert codes(repaired) == {rules.EXTRACTOR_CORRECTION}
    reformatted, _ = rules.check_extraction(SAMPLES["invoice_1007.csv"])
    assert rules.EXTRACTOR_CORRECTION not in codes(reformatted)


def test_no_invoice_at_all_is_unreadable():
    findings, error = rules.check_extraction(None)
    assert codes(findings) == {rules.UNREADABLE} and error


# --- the validation gate -----------------------------------------------------


@pytest.mark.parametrize("name", ["invoice_1001.txt", "invoice_1004.json", "invoice_1006.csv", "invoice_1015.csv"])
def test_clean_invoices_pass_validation(name):
    findings, matches, error = validate(name)
    assert findings == [] and error is None
    assert all(m.match == "exact" for m in matches)


def test_1002_exceeds_stock_and_threshold():
    findings, _, _ = validate("invoice_1002.txt")
    assert codes(findings) == {rules.EXCEEDS_STOCK, rules.OVER_THRESHOLD}


def test_1003_zero_stock():
    findings, _, _ = validate("invoice_1003.txt")
    assert rules.ZERO_STOCK in codes(findings)


def test_1008_and_1016_unknown_items():
    assert codes(validate("invoice_1008.txt")[0]) == {rules.UNKNOWN_ITEM}
    findings, matches, _ = validate("invoice_1016.json")
    assert codes(findings) == {rules.UNKNOWN_ITEM}
    assert [m.match for m in matches] == ["exact", "exact", "none"]


def test_1013_stock_is_summed_across_lines():
    findings, _, _ = validate("invoice_1013.json")
    stock = sorted(f.message for f in findings if f.code == rules.EXCEEDS_STOCK)
    assert len(stock) == 3
    assert any("WidgetA: 22 requested across 3 lines, 15 in stock" in m for m in stock)
    assert any("WidgetB: 18 requested" in m for m in stock)
    assert any("GadgetX: 9 requested" in m for m in stock)


def test_1010_rush_line_is_inferred_and_priced_off_reference():
    findings, matches, _ = validate("invoice_1010.txt")
    assert codes(findings) == {rules.INFERRED_MATCH, rules.PRICE_OFF_REFERENCE}
    assert matches[3].match == "inferred" and matches[3].item == "WidgetA"
    assert any("+20%" in f.message for f in findings)


def test_1013_volume_discounts_are_within_tolerance():
    findings, _, _ = validate("invoice_1013.json")
    assert rules.PRICE_OFF_REFERENCE not in codes(findings)


def test_1012_spaced_names_are_exact():
    findings, matches, _ = validate("invoice_1012.pdf")
    assert findings == []
    assert [m.match for m in matches] == ["exact", "exact", "exact"]


def test_1014_is_flagged_for_currency_only():
    findings, _, _ = validate("invoice_1014.xml")
    assert codes(findings) == {rules.NON_USD}


def test_extra_invoices():
    assert codes(validate("extra_over_threshold.txt")[0]) == {rules.OVER_THRESHOLD}
    assert codes(validate("extra_misspelled_item.txt")[0]) == {rules.INFERRED_MATCH}
    assert validate("extra_bank_change.txt")[0] == []  # no code rule fires; only the model can catch it


def test_an_unanswered_line_goes_back_then_fails_closed():
    inv = SAMPLES["invoice_1001.txt"]
    report = ValidationReport(resolutions=[LineResolution(line_index=1, inventory_item="WidgetA", reason="")])

    findings, matches, error = rules.check_validation(inv, report, INVENTORY, [])
    assert findings == [] and matches == [] and "line 2" in error

    findings, matches, error = rules.check_validation(inv, report, INVENTORY, [], final=True)
    assert error is None and codes(findings) == {rules.UNKNOWN_ITEM}
    assert "could not be verified" in findings[0].message


def test_a_made_up_item_name_goes_back():
    inv = SAMPLES["invoice_1016.json"]
    report = perfect_report(inv)
    report.resolutions[2].inventory_item = "WidgetC"
    _, _, error = rules.check_validation(inv, report, INVENTORY, [])
    assert "not an inventory item" in error


def test_no_report_at_all_fails_closed():
    findings, _, error = rules.check_validation(SAMPLES["invoice_1001.txt"], None, INVENTORY, [], final=True)
    assert error is None and [f.code for f in findings] == [rules.UNKNOWN_ITEM, rules.UNKNOWN_ITEM]


# --- the ledger rules --------------------------------------------------------


def row(run_id, name, status) -> LedgerRow:
    inv = ALL[name]
    return LedgerRow(
        run_id, rules.invoice_key(inv.invoice_number), rules.vendor_key(inv.vendor), rules.cents(inv.total), status
    )


def test_exact_repeat_of_a_paid_invoice_is_a_duplicate():
    findings, _, _ = validate("invoice_1011.txt", ledger=[row("r1", "invoice_1011.pdf", "paid")])
    assert codes(findings) == {rules.DUPLICATE}
    assert "already paid (run r1)" in findings[0].message


def test_exact_repeat_of_a_waiting_invoice_is_a_duplicate():
    findings, _, _ = validate("invoice_1012.txt", ledger=[row("r1", "invoice_1012.pdf", "waiting")])
    assert rules.DUPLICATE in codes(findings)


def test_same_number_different_content_is_a_revision():
    findings, _, _ = validate("invoice_1004_revised.json", ledger=[row("r1", "invoice_1004.json", "paid")])
    assert codes(findings) == {rules.REVISION}
    assert "$1,890.00 then, $5,940.00 now" in findings[0].message


def test_a_document_that_says_it_is_a_revision_is_flagged_on_an_empty_ledger():
    findings, _, _ = validate("invoice_1004_revised.json")
    assert codes(findings) == {rules.REVISION}


def test_a_rejected_invoice_may_be_resubmitted():
    findings, _, _ = validate("invoice_1013.pdf", ledger=[row("r1", "invoice_1013.json", "rejected")])
    assert rules.DUPLICATE not in codes(findings) and rules.REVISION not in codes(findings)


def test_a_run_is_not_a_duplicate_of_itself():
    findings, _, _ = validate("invoice_1001.txt", ledger=[row("me", "invoice_1001.txt", "waiting")], run_id="me")
    assert findings == []
