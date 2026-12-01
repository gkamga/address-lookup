"""HTTP API service: trigger runs with POST /jobs, poll status, fetch results.

Only one lookup runs at a time (a single polite browser session); concurrent
requests get HTTP 409. Jobs live under out/jobs/<id>/ with job.json status,
the input names file, and the standard output files.

Each job runs in its own PROCESS (multiprocessing spawn), not a thread: sync
Playwright refuses to run inside the server's asyncio event loop, and a
process also isolates browser crashes from the API. The worker writes
job.json itself; the parent reaps jobs whose worker died.

NOTE: no `from __future__ import annotations` here — FastAPI must resolve the
Pydantic model annotation of the /jobs endpoint at route registration, and a
locally-defined model (inside create_app) is invisible to get_type_hints.
"""
import json
import multiprocessing
import os
import threading
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import Config, load_config
from .counties import apply_county, get_county, list_counties
from .io_input import names_from_list
from .runner import Runner
from . import store


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _update_job(job_dir: Path, **updates) -> dict:
    job_path = job_dir / "job.json"
    job = json.loads(job_path.read_text(encoding="utf-8"))
    job.update(updates)
    job_path.write_text(json.dumps(job, indent=2), encoding="utf-8")
    return job


def _job_worker(job_id: str, county_key: str | None, jobs_dir: str) -> None:
    """Job entry point IN THE CHILD PROCESS: config -> runner -> outputs."""
    job_dir = Path(jobs_dir) / job_id
    try:
        cfg = load_config()
        if county_key and county_key != cfg.county_key:
            apply_county(cfg, get_county(county_key, cfg.data_dir))

        def progress(name: str, outcome) -> None:
            """Refresh job.json counts after each name (best effort)."""
            try:
                state = json.loads((job_dir / "state.json").read_text())
                done = sum(1 for v in state.values()
                           if v.get("status") in {"ok", "zero", "cached", "partial", "failed"})
                records = json.loads((job_dir / "records.json").read_text())
                _update_job(job_dir, names_done=done,
                            parcels_found=len({r["parcel_id"] for r in records}))
            except Exception:
                pass

        runner = Runner(cfg, run_dir=job_dir, live=True, use_cache=True,
                        resume=True, progress_cb=progress)
        entries = names_from_list(
            (job_dir / "names.csv").read_text().splitlines()[1:], cfg.max_names)
        records, outcomes, summary = runner.run(entries)
        store.write_outputs(job_dir, records, outcomes, cfg,
                            label=job_id, summary=summary)
        errors = [f"{outcome.name}: {outcome.error}" for outcome in outcomes
                  if outcome.status in {"failed", "partial"}]
        _update_job(job_dir, status="failed" if errors else "done",
                    error="; ".join(errors) if errors else None,
                    parcels_found=summary["parcels"], finished=_now_iso())
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        (job_dir / "error.txt").write_text(
            err + "\n\n" + traceback.format_exc(), encoding="utf-8")
        try:
            _update_job(job_dir, status="failed", error=err, finished=_now_iso())
        except Exception:
            pass


class JobManager:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.jobs_dir = Path(self.cfg.out_dir) / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._active: str | None = None

    # -- job bookkeeping -------------------------------------------------------

    def _job_dir(self, job_id: str) -> Path:
        return self.jobs_dir / job_id

    def _job_path(self, job_id: str) -> Path:
        return self._job_dir(job_id) / "job.json"

    def _read(self, job_id: str) -> dict:
        job = json.loads(self._job_path(job_id).read_text(encoding="utf-8"))
        return self._reap(job_id, job)

    def _reap(self, job_id: str, job: dict) -> dict:
        """Mark a 'running' job failed if its worker process died."""
        if job.get("status") == "running" and job.get("pid"):
            try:
                os.kill(int(job["pid"]), 0)  # alive check (no signal sent)
            except ProcessLookupError:
                job = _update_job(self._job_dir(job_id), status="failed",
                                  error="worker process died unexpectedly",
                                  finished=_now_iso())
            except (ValueError, OverflowError):
                pass
        return job

    def _brief(self, job: dict) -> dict:
        keys = ("id", "status", "county", "names_count", "names_done",
                "parcels_found", "created", "started", "finished", "error",
                "label")
        return {k: job.get(k) for k in keys}

    # -- API surface ------------------------------------------------------------

    def create(self, names: list[str], label: str | None = None,
               county: str | None = None) -> dict:
        entries = names_from_list(names, self.cfg.max_names)  # validates count
        county_key = self.cfg.county_key
        if county:
            if get_county(county, self.cfg.data_dir) is None:
                raise ValueError(f"unknown county {county!r} — GET /counties lists "
                                 f"registered counties")
            county_key = county
        with self._lock:
            if self._active is not None:
                active_job = self._read(self._active)
                if active_job.get("status") in {"done", "failed"}:
                    self._active = None  # worker finished; slot free again
                else:
                    raise BusyError(f"job {self._active} is already running")
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            job_id = f"{stamp}-{uuid.uuid4().hex[:6]}"
            job_dir = self._job_dir(job_id)
            job_dir.mkdir(parents=True)
            (job_dir / "names.csv").write_text(
                "owner_name\n" + "\n".join(e.name for e in entries) + "\n",
                encoding="utf-8")
            job = {
                "id": job_id,
                "status": "queued",
                "county": county_key,
                "label": label or job_id,
                "names_count": len(entries),
                "names_done": 0,
                "parcels_found": 0,
                "created": _now_iso(),
                "started": None,
                "finished": None,
                "error": None,
                "pid": None,
            }
            self._job_path(job_id).write_text(json.dumps(job, indent=2),
                                              encoding="utf-8")
            self._active = job_id

        ctx = multiprocessing.get_context("spawn")
        proc = ctx.Process(target=_job_worker,
                           args=(job_id, county_key, str(self.jobs_dir)),
                           daemon=True)
        proc.start()
        _update_job(job_dir, status="running", started=_now_iso(), pid=proc.pid)
        return self._brief(_read_json(self._job_path(job_id)))

    def list_jobs(self) -> list[dict]:
        return [self._brief(self._read(d.name))
                for d in sorted(self.jobs_dir.iterdir())
                if (d / "job.json").exists()]

    def get_job(self, job_id: str) -> dict:
        if not self._job_path(job_id).exists():
            raise KeyError(job_id)
        return self._read(job_id)

    def result_file(self, job_id: str, filename: str) -> Path:
        path = self._job_dir(job_id) / filename
        if not path.exists():
            raise KeyError(f"{job_id}/{filename}")
        return path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class BusyError(RuntimeError):
    pass


def create_app(cfg: Config | None = None):
    """Build the FastAPI app (lazy imports keep CLI/selftest dependency-free)."""
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import FileResponse
    from pydantic import BaseModel, field_validator

    cfg = cfg or Config()
    mgr = JobManager(cfg)

    class JobIn(BaseModel):
        names: list[str] | None = None
        label: str | None = None
        county: str | None = None  # registry key; default county if omitted

        @field_validator("names")
        @classmethod
        def _names_valid(cls, v):
            if v is not None:
                cleaned = [n.strip() for n in v if n and n.strip()]
                if not cleaned:
                    raise ValueError("names[] is empty")
                if any(len(n) < 2 for n in cleaned):
                    raise ValueError("every name must be at least 2 characters")
            return v

    app = FastAPI(
        title="address-lookup",
        description="Batch owner-name lookup on qPublic county sites "
                    "(default: Paulding County GA; multi-county via /counties)",
        version="2.0.0")

    @app.post("/jobs", status_code=202)
    def post_job(job: JobIn):
        if not job.names:
            raise HTTPException(422, "provide a non-empty 'names' array")
        try:
            return mgr.create(job.names, label=job.label, county=job.county)
        except BusyError as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.get("/counties")
    def get_counties():
        return [{"key": c.key, "name": c.name, "search_url": c.search_url,
                 "source": c.source}
                for c in list_counties(mgr.cfg.data_dir)]

    @app.get("/jobs")
    def list_jobs():
        return mgr.list_jobs()

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str):
        try:
            return mgr.get_job(job_id)
        except KeyError:
            raise HTTPException(404, f"unknown job {job_id}")

    @app.get("/jobs/{job_id}/results.csv")
    def get_results_csv(job_id: str):
        try:
            return FileResponse(mgr.result_file(job_id, "results.csv"),
                                media_type="text/csv")
        except KeyError:
            raise HTTPException(404, "results.csv not available for this job yet")

    @app.get("/jobs/{job_id}/results.md")
    def get_results_md(job_id: str):
        try:
            return FileResponse(mgr.result_file(job_id, "results.md"),
                                media_type="text/markdown")
        except KeyError:
            raise HTTPException(404, "results.md not available for this job yet")

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


def serve(cfg: Config) -> None:
    import uvicorn

    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="info")
