"""The web service: a thin shell over the same Runner the command line uses.

    uvicorn strap.api:app --port 8000

    POST /runs                  start a run (upload a file, or name a sample); returns its id
    GET  /runs                  the inbox: every run, newest first
    GET  /runs/{id}             one run, read from its saved state (the page polls this)
    POST /runs/{id}/decision    approve or reject a run that is waiting on a person
    GET  /samples               the sample files that can be run by name
    POST /reset                 forget every processed invoice and run

Runs execute one at a time on a single background worker, so two runs never
race on the ledger. Every endpoint is a plain `def`: LangGraph's SQLite saver
has no async methods, and FastAPI runs plain functions on a thread pool.
"""

from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from strap import config, db, scorecard
from strap.runner import NotWaiting, Runner

ALLOWED_SUFFIXES = {".txt", ".pdf", ".json", ".csv", ".xml"}
MAX_UPLOAD_BYTES = 2_000_000


class DecisionBody(BaseModel):
    approved: bool
    note: str = ""


def create_app(runner: Runner | None = None, upload_dir: Path | None = None) -> FastAPI:
    """Build the app. Tests pass a Runner with stand-in roles; production builds a real one on first use."""
    app = FastAPI(title="Strap", description="Invoice processing: extract, validate, approve, pay.")
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="strap-run")
    lock = threading.Lock()
    holder: dict[str, Runner | None] = {"runner": runner}
    uploads = Path(upload_dir or config.VAR_DIR / "uploads")

    def get_runner() -> Runner:
        with lock:
            if holder["runner"] is None:
                load_dotenv(config.ROOT / ".env")
                problem = config.missing_key()
                if problem:
                    raise HTTPException(503, problem)
                from strap.roles import make_roles

                holder["runner"] = Runner(make_roles())
                # Nothing is really running right after a start; do not let old runs look busy forever.
                db.fail_orphans(holder["runner"].db_path)
            return holder["runner"]

    def sample_files() -> dict[str, Path]:
        return {path.name: path for path in scorecard.all_files()}

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "model": config.model_name()}

    @app.get("/samples")
    def samples() -> list[str]:
        return list(sample_files())

    @app.post("/runs", status_code=202)
    def start_run(sample: str | None = Form(None), file: UploadFile | None = File(None)) -> dict:
        active = get_runner()
        if file is not None:
            name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "upload").name)
            if Path(name).suffix.lower() not in ALLOWED_SUFFIXES:
                raise HTTPException(400, f"Unsupported file type. Use one of: {', '.join(sorted(ALLOWED_SUFFIXES))}.")
            content = file.file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "The file is larger than 2 MB.")
            uploads.mkdir(parents=True, exist_ok=True)
            run_id = active.create(name)
            path = uploads / f"{run_id}_{name}"
            path.write_bytes(content)
        elif sample:
            path = sample_files().get(sample)
            if path is None:
                raise HTTPException(404, f"No sample called {sample}.")
            run_id = active.create(path)
        else:
            raise HTTPException(400, "Send a file, or the name of a sample.")

        worker.submit(active.execute, run_id, path)
        return {"run_id": run_id}

    @app.get("/runs")
    def list_runs() -> list[dict]:
        return get_runner().summaries()

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        view = get_runner().view(run_id)
        if view is None:
            raise HTTPException(404, f"No run {run_id}.")
        return view

    @app.post("/runs/{run_id}/decision")
    def decide(run_id: str, body: DecisionBody) -> dict:
        active = get_runner()
        if active.view(run_id) is None:
            raise HTTPException(404, f"No run {run_id}.")
        try:
            # Only code runs after the pause (pay or record_rejection), so this finishes within the request.
            return active.resume(run_id, approved=body.approved, note=body.note)
        except NotWaiting as error:
            raise HTTPException(409, str(error)) from error

    @app.post("/reset")
    def reset() -> dict:
        active = get_runner()
        busy = [row for row in db.list_runs(active.db_path) if row["status"] in ("queued", "running")]
        if busy:
            raise HTTPException(409, "A run is in progress. Try again when it has finished.")
        active.reset()
        return {"ok": True}

    return app


app = create_app()
