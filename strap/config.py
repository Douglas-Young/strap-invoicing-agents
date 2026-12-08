"""Settings and policy numbers.

Every threshold and every cap in the system lives in this file, so there is one
place to read (and change) the rules a controller would ask about.
"""

from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# --- where things live -------------------------------------------------------
DATA_DIR = ROOT / "data"
SAMPLES_DIR = DATA_DIR / "invoices"  # the brief's files, unchanged
EXTRA_DIR = DATA_DIR / "extra"  # our own test invoices
ANSWER_KEY = DATA_DIR / "answer_key.csv"

VAR_DIR = Path(os.environ.get("STRAP_VAR_DIR", ROOT / "var"))
APP_DB = VAR_DIR / "inventory.db"  # inventory, ledger, runs (the brief's file name)
CHECKPOINT_DB = VAR_DIR / "checkpoints.db"  # LangGraph's saved state for each run
LOG_FILE = Path(os.environ.get("STRAP_LOG_FILE", ROOT / "logs" / "runs.jsonl"))

# --- the model ---------------------------------------------------------------
DEFAULT_MODEL = "anthropic:claude-opus-5-5"


def model_name() -> str:
    """The model as provider:model, from STRAP_MODEL."""
    return os.environ.get("STRAP_MODEL") or DEFAULT_MODEL


# The API key each provider needs.
API_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "xai": "XAI_API_KEY"}


def missing_key() -> str | None:
    """What to tell the user if the chosen model's API key is not set, else None."""
    key = API_KEYS.get(model_name().split(":")[0])
    if key and not os.environ.get(key):
        return f"No {key} found. Copy .env.example to .env and add your key."
    return None


# --- policy: money -----------------------------------------------------------
APPROVAL_THRESHOLD_CENTS = 10_000_00  # over this, a person must approve
PRICE_TOLERANCE = Decimal("0.10")  # a unit price more than 10% off the reference is flagged
HOME_CURRENCY = "USD"

# --- policy: how many times the model may try ---------------------------------
MAX_EXTRACTION_ATTEMPTS = 3  # the first read plus two re-reads
MAX_VALIDATION_ATTEMPTS = 3
MAX_CRITIQUE_ROUNDS = 2  # the approver decides, then gets one chance to answer the critic
AGENT_MODEL_CALL_LIMIT = 6  # the validation agent's own stopping condition
RECURSION_LIMIT = 100  # a backstop on graph steps; the longest real path is about 20
