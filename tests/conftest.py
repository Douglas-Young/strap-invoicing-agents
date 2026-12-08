"""Shared test fixtures. Nothing here needs a model or an API key."""

from __future__ import annotations

import pytest

from strap import db


@pytest.fixture
def app_db(tmp_path):
    """A fresh inventory / ledger / runs database for one test."""
    path = tmp_path / "inventory.db"
    db.ensure_ready(path)
    return path
