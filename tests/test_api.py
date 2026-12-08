"""The web service, driven the way the page drives it. Stand-in roles, no model, no API key."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from strap import config
from strap.api import create_app
from tests.test_graph import Bank
from tests.test_runner import make_runner  # noqa: F401  (a fixture)


@pytest.fixture
def client(make_runner, tmp_path):  # noqa: F811
    bank = Bank()
    app = create_app(make_runner(bank), upload_dir=tmp_path / "uploads")
    with TestClient(app) as test_client:
        test_client.bank = bank
        yield test_client


def wait_for(client, run_id, timeout=10.0) -> dict:
    """Poll the way the page does, until the run is no longer queued or running."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view = client.get(f"/runs/{run_id}").json()
        if view["status"] not in ("queued", "running"):
            return view
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not finish: {view}")


def start(client, sample) -> str:
    response = client.post("/runs", data={"sample": sample})
    assert response.status_code == 202
    return response.json()["run_id"]


def test_samples_are_listed(client):
    names = client.get("/samples").json()
    assert len(names) == 23 and names[0] == "invoice_1001.txt"


def test_a_clean_sample_runs_in_the_background_and_is_paid(client):
    view = wait_for(client, start(client, "invoice_1001.txt"))
    assert view["result"] == "PAID" and view["invoice"]["vendor"] == "Widgets Inc."
    assert [entry["node"] for entry in view["timeline"]][-1] == "pay"
    assert client.bank.payments == [("Widgets Inc.", 5000.00)]


def test_a_flagged_sample_waits_then_is_approved_from_the_page(client):
    run_id = start(client, "invoice_1010.txt")
    view = wait_for(client, run_id)
    assert view["result"] == "WAITING" and view["card"]["total"] == "$7,185.00"

    decided = client.post(f"/runs/{run_id}/decision", json={"approved": True, "note": "confirmed"})
    assert decided.status_code == 200 and decided.json()["result"] == "PAID"
    assert client.get(f"/runs/{run_id}").json()["human_decision"] == {"approved": True, "note": "confirmed"}

    # A second click must not pay twice.
    again = client.post(f"/runs/{run_id}/decision", json={"approved": True})
    assert again.status_code == 409
    assert len(client.bank.payments) == 1


def test_rejecting_from_the_page(client):
    run_id = start(client, "invoice_1014.xml")
    wait_for(client, run_id)
    decided = client.post(f"/runs/{run_id}/decision", json={"approved": False, "note": "no EUR"}).json()
    assert decided["result"] == "REJECTED" and client.bank.payments == []


def test_the_inbox_lists_runs_newest_first(client):
    first = start(client, "invoice_1001.txt")
    wait_for(client, first)
    second = start(client, "invoice_1003.txt")
    wait_for(client, second)
    inbox = client.get("/runs").json()
    assert [row["run_id"] for row in inbox] == [second, first]
    assert inbox[0]["result"] == "REJECTED" and inbox[0]["vendor"] == "Fraudster LLC"


def test_an_uploaded_file_is_processed(client):
    content = (config.SAMPLES_DIR / "invoice_1015.csv").read_bytes()
    response = client.post("/runs", files={"file": ("my invoice.csv", content, "text/csv")})
    assert response.status_code == 202
    view = wait_for(client, response.json()["run_id"])
    assert view["result"] == "PAID" and view["file"].endswith("my_invoice.csv")


def test_bad_requests_are_refused(client):
    assert client.post("/runs").status_code == 400
    assert client.post("/runs", data={"sample": "nope.txt"}).status_code == 404
    assert client.post("/runs", files={"file": ("virus.exe", b"x", "application/octet-stream")}).status_code == 400
    assert client.get("/runs/unknown").status_code == 404
    assert client.post("/runs/unknown/decision", json={"approved": True}).status_code == 404


def test_reset_empties_the_inbox(client):
    wait_for(client, start(client, "invoice_1001.txt"))
    assert client.post("/reset").status_code == 200
    assert client.get("/runs").json() == []
