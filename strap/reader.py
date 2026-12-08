"""Turn any invoice file into text. No model is involved; this step always runs.

PDFs go through pdfplumber. Everything else (TXT, JSON, CSV, XML, an email body)
is already text, and the extractor reads it as it is.
"""

from __future__ import annotations

from pathlib import Path


def read_file(path: str | Path) -> str:
    file = Path(path)
    if not file.is_file():
        raise FileNotFoundError(f"No such file: {file}")
    if file.suffix.lower() == ".pdf":
        import pdfplumber

        with pdfplumber.open(file) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages]
        return "\n".join(pages).strip()
    return file.read_text(encoding="utf-8", errors="replace").strip()
