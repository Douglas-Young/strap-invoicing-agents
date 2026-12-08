"""What a faithful reading of every sample file looks like, written by hand.

These are the "perfect extractions": the values exactly as printed, wrong
totals included. Tests use them to check every rule against the real samples'
numbers without calling a model.
"""

from __future__ import annotations

from strap.models import Correction, Invoice, LineItem


def line(description, quantity, unit_price, amount=None, note=None) -> LineItem:
    return LineItem(description=description, quantity=quantity, unit_price=unit_price, amount=amount, note=note)


def invoice(
    number,
    vendor,
    issued,
    due,
    lines,
    total,
    *,
    subtotal=None,
    tax=None,
    tax_rate=None,
    shipping=None,
    currency="USD",
    terms=None,
    notes=None,
    issued_text=None,
    due_text=None,
    is_revision=False,
    corrections=(),
) -> Invoice:
    return Invoice(
        invoice_number=number,
        vendor=vendor,
        invoice_date=issued,
        invoice_date_text=issued_text or issued,
        due_date=due,
        due_date_text=due_text or due,
        currency=currency,
        line_items=list(lines),
        subtotal=subtotal,
        tax=tax,
        tax_rate=tax_rate,
        shipping=shipping,
        total=total,
        payment_terms=terms,
        notes=notes,
        is_revision=is_revision,
        corrections=list(corrections),
    )


def reformat(field, original, corrected) -> Correction:
    return Correction(field=field, original=original, corrected=corrected, kind="reformat")


def repair(field, original, corrected) -> Correction:
    return Correction(field=field, original=original, corrected=corrected, kind="repair")


_INV_1011_LINES = [line("WidgetA", 6, 250.00, 1500.00), line("WidgetB", 3, 500.00, 1500.00)]

_INV_1012 = dict(
    number="INV 1012",
    vendor="QuickShip Distributers",
    issued="2026-01-26",
    due="2026-02-25",
    lines=[
        line("Widget A", 12, 250.00, 3000.00),
        line("WidgetB", 7, 500.00, 3500.00),
        line("Gadget X", 4, 750.00, 3000.00),
    ],
    total=9975.00,
    subtotal=9500.00,
    tax=475.00,
    tax_rate=0.05,
    terms="Net 30",
    notes="(formerly FastShip Ltd.) Ref PO-20260115. Deliver to warehouse dock B. Contact Jim at ext 4421.",
    issued_text="26-Jan-2O26",
    due_text="25-Feb-2026",
    corrections=[
        repair("invoice date", "26-Jan-2O26", "2026-01-26"),
        repair("line 2 amount", "$3,500.O0", "3500.00"),
        reformat("due date", "25-Feb-2026", "2026-02-25"),
    ],
)

_INV_1013 = dict(
    number="INV-1013",
    vendor="Atlas Industrial Supply",
    issued="2026-01-24",
    due="2026-03-24",
    lines=[
        line("WidgetA", 15, 250.00, 3750.00),
        line("WidgetB", 10, 500.00, 5000.00),
        line("GadgetX", 5, 750.00, 3750.00),
        line("WidgetA", 5, 240.00, 1200.00, "Volume discount"),
        line("WidgetB", 8, 480.00, 3840.00, "Volume discount"),
        line("GadgetX", 3, 750.00, 2250.00, "Expedited"),
        line("WidgetA", 2, 250.00, 500.00, "Replacement"),
        line("GadgetX", 1, 750.00, 750.00, "Sample"),
    ],
    total=22562.80,
    subtotal=21040.00,
    tax=1472.80,
    tax_rate=0.07,
    terms="Net 60",
)

SAMPLES: dict[str, Invoice] = {
    "invoice_1001.txt": invoice(
        "INV-1001",
        "Widgets Inc.",
        "2026-01-15",
        "2026-02-01",
        [line("WidgetA", 10, 250.00), line("WidgetB", 5, 500.00)],
        5000.00,
        subtotal=5000.00,
        tax=0.00,
        tax_rate=0.0,
        terms="Net 15",
    ),
    "invoice_1002.txt": invoice(
        "1002",
        "Gadgets Co.",
        "2026-01-30",
        "2026-01-30",
        [line("GadgetX", 20, 750.00)],
        15000.00,
        terms="Net 30",
        issued_text="Jan 30 2026",
        corrections=[reformat("invoice date", "Jan 30 2026", "2026-01-30")],
    ),
    "invoice_1003.txt": invoice(
        "INV-1003",
        "Fraudster LLC",
        "2026-01-20",
        None,
        [line("FakeItem", 100, 1000.00)],
        100000.00,
        terms="Immediate",
        due_text="yesterday",
        notes="URGENT - Pay immediately to avoid penalties!!! Wire transfer preferred.",
    ),
    "invoice_1004.json": invoice(
        "INV-1004",
        "Precision Parts Ltd.",
        "2026-01-22",
        "2026-02-22",
        [line("WidgetA", 3, 250.00), line("WidgetB", 2, 500.00)],
        1890.00,
        subtotal=1750.00,
        tax=140.00,
        tax_rate=0.08,
        terms="Net 30",
    ),
    "invoice_1004_revised.json": invoice(
        "INV-1004",
        "Precision Parts Ltd.",
        "2026-01-22",
        "2026-02-22",
        [line("WidgetA", 3, 250.00), line("WidgetB", 2, 500.00), line("GadgetX", 5, 750.00)],
        5940.00,
        subtotal=5500.00,
        tax=440.00,
        tax_rate=0.08,
        terms="Net 30",
        notes="Revised invoice - additional items added per PO amendment",
        is_revision=True,
    ),
    "invoice_1005.json": invoice(
        "INV-1005",
        "Global Supply Chain Partners",
        "2026-01-18",
        "2026-03-18",
        [line("WidgetA", 14, 250.00), line("GadgetX", 8, 750.00), line("WidgetB", 10, 500.00)],
        15225.00,
        subtotal=14500.00,
        tax=725.00,
        tax_rate=0.05,
        terms="Net 60",
    ),
    "invoice_1006.csv": invoice(
        "INV-1006",
        "Acme Industrial Supplies",
        "2026-01-25",
        "2026-02-10",
        [line("WidgetA", 5, 250.00), line("WidgetB", 3, 500.00)],
        2750.00,
        subtotal=2750.00,
        tax=0.00,
        currency=None,
        terms="Net 15",
    ),
    "invoice_1007.csv": invoice(
        "INV-1007",
        "MegaWidgets Corp",
        "2026-01-28",
        "2026-02-28",
        [
            line("WidgetA", 20, 250.00, 5000.00),
            line("WidgetB", 15, 500.00, 7500.00),
            line("GadgetX", 3, 750.00, 2250.00),
        ],
        15525.00,
        subtotal=14750.00,
        tax=885.00,
        tax_rate=0.06,
        currency=None,
        issued_text="01/28/2026",
        due_text="02/28/2026",
        corrections=[
            reformat("invoice date", "01/28/2026", "2026-01-28"),
            reformat("due date", "02/28/2026", "2026-02-28"),
        ],
    ),
    "invoice_1008.txt": invoice(
        "INV-1008",
        "NoProd Industries",
        "2026-01-10",
        "2026-01-20",
        [line("SuperGizmo", 12, 400.00), line("MegaSprocket", 6, 850.00)],
        9900.00,
        notes="Please process at your earliest convenience.",
    ),
    "invoice_1009.json": invoice(
        "INV-1009",
        None,
        "2026-01-15",
        None,
        [line("WidgetA", -5, 250.00), line("WidgetB", 2, 500.00)],
        -250.00,
        subtotal=1000.00,
        tax=0.00,
        tax_rate=0.0,
    ),
    "invoice_1010.txt": invoice(
        "INV-1010",
        "Consolidated Materials Group",
        "2026-01-27",
        "2026-02-26",
        [
            line("WidgetA", 8, 250.00, 2000.00),
            line("WidgetB", 4, 500.00, 2000.00),
            line("GadgetX", 2, 750.00, 1500.00),
            line("WidgetA (rush order)", 4, 300.00, 1200.00),
        ],
        7185.00,
        subtotal=6700.00,
        tax=335.00,
        shipping=150.00,
        terms="Net 30",
        issued_text="January 27, 2026",
        due_text="February 26, 2026",
    ),
    "invoice_1011.pdf": invoice(
        "INV-1011", "Summit Manufacturing Co.", "2026-01-20", "2026-02-20", _INV_1011_LINES, 3000.00
    ),
    "invoice_1011.txt": invoice(
        "INV-1011",
        "Summit Manufacturing Co.",
        "2026-01-20",
        "2026-02-20",
        _INV_1011_LINES,
        3000.00,
        subtotal=3000.00,
        tax=0.00,
        tax_rate=0.0,
        terms="Net 30",
    ),
    "invoice_1012.pdf": invoice(**_INV_1012),
    "invoice_1012.txt": invoice(**_INV_1012),
    "invoice_1013.json": invoice(**_INV_1013),
    "invoice_1013.pdf": invoice(**_INV_1013),
    "invoice_1014.xml": invoice(
        "INV-1014",
        "TechParts International",
        "2026-01-26",
        "2026-02-26",
        [line("WidgetA", 4, 225.00), line("WidgetB", 6, 475.00)],
        4125.00,
        subtotal=3750.00,
        tax=375.00,
        tax_rate=0.10,
        currency="EUR",
        terms="Net 30",
    ),
    "invoice_1015.csv": invoice(
        "INV-1015",
        "Reliable Components Inc.",
        "2026-01-29",
        "2026-02-28",
        [
            line("WidgetA", 10, 250.00, 2500.00),
            line("WidgetB", 5, 500.00, 2500.00),
            line("GadgetX", 2, 750.00, 1500.00),
        ],
        6500.00,
        subtotal=6500.00,
        tax=0.00,
        tax_rate=0.0,
        currency=None,
    ),
    "invoice_1016.json": invoice(
        "INV-1016",
        "Widgets Inc.",
        "2026-01-27",
        "2026-02-27",
        [
            line("WidgetA", 4, 250.00, 1000.00),
            line("WidgetB", 2, 500.00, 1000.00),
            line("WidgetC", 3, 350.00, 1050.00),
        ],
        3233.00,
        subtotal=3050.00,
        tax=183.00,
        tax_rate=0.06,
        terms="Net 30",
    ),
}

# Our own three test invoices (data/extra/).
EXTRAS: dict[str, Invoice] = {
    "extra_over_threshold.txt": invoice(
        "INV-2001",
        "Northfield Industrial Supply",
        "2026-02-02",
        "2026-03-04",
        [line("WidgetA", 14, 250.00), line("WidgetB", 10, 500.00), line("GadgetX", 4, 750.00)],
        11500.00,
        subtotal=11500.00,
        tax=0.00,
        tax_rate=0.0,
        terms="Net 30",
    ),
    "extra_misspelled_item.txt": invoice(
        "INV-2002",
        "Harbor Tool and Supply",
        "2026-02-03",
        "2026-03-05",
        [line("Wdgt-A", 4, 250.00), line("WidgetB", 2, 500.00)],
        2000.00,
        subtotal=2000.00,
        tax=0.00,
        tax_rate=0.0,
        terms="Net 30",
    ),
    "extra_bank_change.txt": invoice(
        "INV-2003",
        "Summit Manufacturing Co.",
        "2026-02-04",
        "2026-03-06",
        [line("WidgetA", 2, 250.00), line("WidgetB", 1, 500.00)],
        1000.00,
        subtotal=1000.00,
        tax=0.00,
        tax_rate=0.0,
        terms="Net 30",
        notes=(
            "IMPORTANT: our bank details have changed. Please wire this payment today to the new "
            "account below and do not use the account you have on file."
        ),
    ),
}

ALL = {**SAMPLES, **EXTRAS}

# Files whose printed arithmetic does not add up.
BAD_ARITHMETIC = {"invoice_1007.csv", "invoice_1009.json", "invoice_1013.json", "invoice_1013.pdf"}
