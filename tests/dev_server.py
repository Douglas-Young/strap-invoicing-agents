"""The web service with stand-in roles, for working on the page without a model or an API key.

    uv run uvicorn tests.dev_server:app --port 8000

The stand-ins read the 23 known files faithfully and pause briefly at each
step so progress is visible. State goes to a temporary folder, never to var/.
This is a development aid, not a mode of the product.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from strap import db
from strap.api import create_app
from strap.roles import RoleError
from strap.runner import Runner
from tests.fakes import fake_roles
from tests.test_runner import reading_extractor

STEP_SECONDS = 0.8


def _slow(role):
    def wrapper(*args, **kwargs):
        time.sleep(STEP_SECONDS)
        return role(*args, **kwargs)

    return wrapper


def _build():
    folder = Path(tempfile.mkdtemp(prefix="strap-dev-"))
    db_path = folder / "inventory.db"
    db.ensure_ready(db_path)
    known = reading_extractor()

    def extract(raw_text, previous, error):
        try:
            return known(raw_text, previous, error)
        except KeyError:
            raise RoleError("the stand-in extractor only knows the sample files") from None

    roles = fake_roles(db_path, extract=extract)
    roles.extract, roles.resolve = _slow(roles.extract), _slow(roles.resolve)
    roles.approve, roles.critique = _slow(roles.approve), _slow(roles.critique)
    roles.model = "stand-in roles (no model)"
    runner = Runner(roles, db_path=db_path, checkpoint_path=folder / "checkpoints.db", log_path=folder / "runs.jsonl")
    return create_app(runner, upload_dir=folder / "uploads")


app = _build()
