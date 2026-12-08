"""Reading files into text, including the three sample PDFs. No model, no API key."""

from __future__ import annotations

import pytest

from strap import config
from strap.reader import read_file


def test_text_files_are_read_as_they_are():
    text = read_file(config.SAMPLES_DIR / "invoice_1003.txt")
    assert "Fraudster LLC" in text and "Due Date: yesterday" in text


def test_structured_files_are_just_text_too():
    assert '"invoice_number": "INV-1004"' in read_file(config.SAMPLES_DIR / "invoice_1004.json")
    assert "<currency>EUR</currency>" in read_file(config.SAMPLES_DIR / "invoice_1014.xml")


@pytest.mark.parametrize(
    "name, expected",
    [
        ("invoice_1011.pdf", ["INV-1011", "Summit Manufacturing Co.", "$3,000.00"]),
        ("invoice_1012.pdf", ["QuickShip Distributers", "26-Jan-2O26", "$3,500.O0", "Widget A"]),
        ("invoice_1013.pdf", ["INV-1013", "Volume discount", "$22,562.80"]),
    ],
)
def test_pdf_text_keeps_what_matters(name, expected):
    text = read_file(config.SAMPLES_DIR / name)
    for fragment in expected:
        assert fragment in text


def test_a_missing_file_is_an_error():
    with pytest.raises(FileNotFoundError):
        read_file(config.SAMPLES_DIR / "nope.txt")
