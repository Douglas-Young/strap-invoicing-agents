"""The app's own SQLite tables: inventory, ledger, runs.

* inventory: what Acme stocks (the brief's seed data, plus a reference price).
* ledger:    one row per processed invoice, so the same invoice is never paid twice.
* runs:      one row per run, for the inbox list and for runs that have not started yet.

Every function opens a short-lived connection, so any thread may call it.
LangGraph's saved state lives in a separate file (see config.CHECKPOINT_DB).
"""

from __future__ import annotations

import difflib
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from strap import config
from strap.models import Invoice
from strap.rules import (
    LIVE_STATUSES,
    InventoryItem,
    LedgerRow,
    cents,
    invoice_key,
    normalize_name,
    same_vendor,
    vendor_key,
)

# The brief's seed data, with a reference unit price added (the brief invites this).
# Every sample invoice agrees on these three prices.
SEED_INVENTORY = [
    ("WidgetA", 15, 250.00),
    ("WidgetB", 10, 500.00),
    ("GadgetX", 5, 750.00),
    ("FakeItem", 0, None),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS inventory (
    item TEXT PRIMARY KEY,
    stock INTEGER NOT NULL,
    unit_price REAL
);
CREATE TABLE IF NOT EXISTS ledger (
    run_id TEXT PRIMARY KEY,
    invoice_number TEXT,
    invoice_key TEXT NOT NULL,
    vendor TEXT,
    vendor_key TEXT NOT NULL,
    total_cents INTEGER,
    currency TEXT,
    status TEXT NOT NULL,            -- waiting | paying | paid | rejected
    note TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_by_invoice ON ledger (invoice_key);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,            -- the file that was processed
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,            -- queued | running | waiting | done | failed
    error TEXT
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect(path: Path | str | None = None):
    path = Path(path or config.APP_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def ensure_ready(path: Path | str | None = None) -> None:
    """Create the tables and seed the inventory. Safe to call on every start."""
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT OR IGNORE INTO inventory (item, stock, unit_price) VALUES (?, ?, ?)", SEED_INVENTORY)


def reset(path: Path | str | None = None) -> None:
    """Forget every processed invoice and every run. The inventory is re-seeded."""
    ensure_ready(path)
    with connect(path) as conn:
        conn.execute("DELETE FROM ledger")
        conn.execute("DELETE FROM runs")
        conn.executemany("INSERT OR REPLACE INTO inventory (item, stock, unit_price) VALUES (?, ?, ?)", SEED_INVENTORY)


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------


def get_inventory(path: Path | str | None = None) -> dict[str, InventoryItem]:
    with connect(path) as conn:
        rows = conn.execute("SELECT item, stock, unit_price FROM inventory").fetchall()
    return {r["item"]: InventoryItem(r["item"], r["stock"], cents(r["unit_price"])) for r in rows}


def lookup_inventory(item_name: str, path: Path | str | None = None) -> dict:
    """Find an item by name. This is the function behind the validation agent's tool.

    An exact match ignores case, spaces and punctuation ('Widget A' finds WidgetA).
    When nothing matches exactly, `similar` lists the closest names so the caller
    can decide whether one of them is the same product.
    """
    inventory = get_inventory(path)
    wanted = normalize_name(item_name)
    for name, item in inventory.items():
        if normalize_name(name) == wanted:
            return {"found": True, "item": name, "stock": item.stock, "similar": []}

    keys = {normalize_name(name): name for name in inventory}
    close = difflib.get_close_matches(wanted, list(keys), n=3, cutoff=0.6)
    contained = [key for key in keys if wanted and (key in wanted or wanted in key)]
    similar = [keys[key] for key in dict.fromkeys(contained + close)]
    return {"found": False, "item": None, "stock": None, "similar": similar}


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------


def ledger_rows(number: str | None, path: Path | str | None = None) -> list[LedgerRow]:
    """Every earlier row for this invoice number."""
    key = invoice_key(number)
    if not key:
        return []
    with connect(path) as conn:
        rows = conn.execute(
            "SELECT run_id, invoice_key, vendor_key, total_cents, status FROM ledger WHERE invoice_key = ?", (key,)
        ).fetchall()
    return [LedgerRow(r["run_id"], r["invoice_key"], r["vendor_key"], r["total_cents"], r["status"]) for r in rows]


def _upsert(conn: sqlite3.Connection, run_id: str, invoice: Invoice | None, status: str, note: str = "") -> None:
    conn.execute(
        """
        INSERT INTO ledger (run_id, invoice_number, invoice_key, vendor, vendor_key,
                            total_cents, currency, status, note, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (run_id) DO UPDATE SET
            status = excluded.status, note = excluded.note, updated_at = excluded.updated_at
        """,
        (
            run_id,
            invoice.invoice_number if invoice else None,
            invoice_key(invoice.invoice_number) if invoice else "",
            invoice.vendor if invoice else None,
            vendor_key(invoice.vendor) if invoice else "",
            cents(invoice.total) if invoice else None,
            invoice.currency if invoice else None,
            status,
            note,
            _now(),
        ),
    )


def record(run_id: str, invoice: Invoice | None, status: str, note: str = "", path: Path | str | None = None) -> None:
    """Write (or update) this run's ledger row. Used for 'waiting' and 'rejected'."""
    with connect(path) as conn:
        _upsert(conn, run_id, invoice, status, note)


def begin_payment(run_id: str, invoice: Invoice, path: Path | str | None = None) -> str:
    """Step 1 of paying, in one transaction. Returns what the caller may do next.

    'ok'               this run now holds the invoice as 'paying'; go ahead and pay
    'duplicate'        another run already paid it, is paying it, or has it waiting
    'already_paying'   this run was interrupted between paying and recording; do NOT pay again
    'already_paid'     this run already finished paying
    """
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        own = conn.execute("SELECT status FROM ledger WHERE run_id = ?", (run_id,)).fetchone()
        if own is not None and own["status"] == "paid":
            return "already_paid"
        if own is not None and own["status"] == "paying":
            return "already_paying"
        total, vendor = cents(invoice.total), vendor_key(invoice.vendor)
        others = conn.execute(
            "SELECT vendor_key, total_cents, status FROM ledger WHERE invoice_key = ? AND run_id != ?",
            (invoice_key(invoice.invoice_number), run_id),
        ).fetchall()
        for row in others:
            if (
                row["status"] in LIVE_STATUSES
                and row["total_cents"] == total
                and same_vendor(row["vendor_key"], vendor)
            ):
                return "duplicate"
        _upsert(conn, run_id, invoice, "paying")
        return "ok"


def finish_payment(run_id: str, note: str = "", path: Path | str | None = None) -> None:
    with connect(path) as conn:
        conn.execute(
            "UPDATE ledger SET status = 'paid', note = ?, updated_at = ? WHERE run_id = ?", (note, _now(), run_id)
        )


def ledger_status(run_id: str, path: Path | str | None = None) -> str | None:
    with connect(path) as conn:
        row = conn.execute("SELECT status FROM ledger WHERE run_id = ?", (run_id,)).fetchone()
    return row["status"] if row else None


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def create_run(run_id: str, source: str, status: str = "queued", path: Path | str | None = None) -> None:
    with connect(path) as conn:
        conn.execute(
            "INSERT INTO runs (run_id, source, created_at, status) VALUES (?, ?, ?, ?)",
            (run_id, source, _now(), status),
        )


def set_run_status(run_id: str, status: str, error: str | None = None, path: Path | str | None = None) -> None:
    with connect(path) as conn:
        conn.execute("UPDATE runs SET status = ?, error = ? WHERE run_id = ?", (status, error, run_id))


def claim_waiting(run_id: str, path: Path | str | None = None) -> bool:
    """Move a run from waiting to running. False if someone else already did (a double click)."""
    with connect(path) as conn:
        cursor = conn.execute("UPDATE runs SET status = 'running' WHERE run_id = ? AND status = 'waiting'", (run_id,))
        return cursor.rowcount == 1


def get_run(run_id: str, path: Path | str | None = None) -> dict | None:
    with connect(path) as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def list_runs(path: Path | str | None = None) -> list[dict]:
    with connect(path) as conn:
        rows = conn.execute("SELECT * FROM runs ORDER BY created_at DESC, rowid DESC").fetchall()
    return [dict(row) for row in rows]


def fail_orphans(path: Path | str | None = None) -> int:
    """After a restart, nothing is really running. Mark such runs failed so they do not look busy forever."""
    with connect(path) as conn:
        cursor = conn.execute(
            "UPDATE runs SET status = 'failed', error = 'the service restarted mid-run' "
            "WHERE status IN ('queued', 'running')"
        )
        return cursor.rowcount
