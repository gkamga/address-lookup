"""Durable FIFO queue, private job metadata and transactional parcel checkpoints."""
from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

from .config import Config
from .counties import apply_county, get_county
from .files import atomic_write
from .io_input import NameEntry
from .validation import engine_version, result_context

TERMINAL = {"completed", "partial", "failed", "paused", "interrupted"}
RESUMABLE = {"partial", "failed", "paused", "interrupted"}
PROCESSOR_FIELDS = (
    "county_key", "county_name", "search_url", "sample_name", "name_input_id",
    "search_target", "grid_id", "max_names", "max_parcels_per_name", "max_pages_per_search",
    "name_delay", "page_delay", "detail_delay", "variants", "typeahead_max",
    "cache_ttl_hours", "request_retries", "challenge_timeout_s", "headless",
    "viewport_w", "viewport_h", "request_timeout_s",
)


class QueueBusy(ValueError):
    pass


class AppDraining(ValueError):
    pass


def _public_error(message):
    """Keep detailed diagnostics in local logs, never in account API responses."""
    if not message:
        return None
    cap = re.fullmatch(r"capped at (\d+) parcels \((\d+) matched; raise LOOKUP_MAX_PARCELS_PER_NAME\)(.*)", message)
    if cap:
        result = f"Record limit reached: {cap[1]} selected from {cap[2]} matches."
        failures = re.search(r"\d+ of \d+ selected parcels failed", cap[3])
        return result + (" " + failures[0] + "." if failures else "")
    if re.fullmatch(r"\d+ of \d+ selected parcels failed", message):
        return message + "."
    safe_messages = {
        "The worker stopped unexpectedly. Resume to continue from saved progress.",
        "The worker is offline. Start the app, then resume this job.",
        "Processing stopped unexpectedly. Your committed records are safe. Resume to retry.",
    }
    if message in safe_messages:
        return message
    if message.startswith("ExtractionError:"):
        return "The county response could not be validated. Retry unfinished work; report the issue if it persists."
    return "The lookup could not complete this work. Retry unfinished work; detailed diagnostics are available to the app owner."


class JobStore:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.root = Path(cfg.data_dir) / "app"
        self.root.mkdir(parents=True, exist_ok=True)
        self.root.chmod(0o700)
        self.path = self.root / "jobs.sqlite3"
        with self.connection() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] > 1:
                raise RuntimeError("This database requires a newer application version.")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, county TEXT NOT NULL,
                    county_name TEXT NOT NULL, filename TEXT NOT NULL, label TEXT NOT NULL,
                    status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    started REAL, finished REAL, inputs TEXT NOT NULL, config TEXT NOT NULL,
                    preview TEXT NOT NULL, summary TEXT, error TEXT, checkpoint TEXT,
                    current_name TEXT, stage TEXT, export_ready INTEGER NOT NULL DEFAULT 0,
                    export_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner, created);
                CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(status, created);
                CREATE TABLE IF NOT EXISTS parcels (
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    parcel_id TEXT NOT NULL, record TEXT NOT NULL,
                    PRIMARY KEY(job_id, parcel_id)
                );
                CREATE TABLE IF NOT EXISTS name_states (
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    name TEXT NOT NULL, outcome TEXT NOT NULL,
                    PRIMARY KEY(job_id, name)
                );
                CREATE TABLE IF NOT EXISTS runtime (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                INSERT OR IGNORE INTO runtime VALUES ('draining', '0');
                PRAGMA user_version = 1;
            """)
        self.path.chmod(0o600)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def folder(self, job_id: str) -> Path:
        # IDs are generated here, never taken from uploaded filenames.
        if len(job_id) != 32 or any(ch not in "0123456789abcdef" for ch in job_id):
            raise KeyError(job_id)
        return self.root / "jobs" / job_id

    def flag(self, key: str) -> str | None:
        with self.connection() as db:
            row = db.execute("SELECT value FROM runtime WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_flag(self, key: str, value: str):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO runtime VALUES (?,?)", (key, value))

    def draining(self) -> bool:
        return self.flag("draining") == "1"

    def worker_status(self) -> dict:
        try:
            heartbeat = float(self.flag("worker_heartbeat") or 0)
        except ValueError:
            heartbeat = 0
        return {"online": time.time() - heartbeat < 15,
                "last_seen": heartbeat or None, "draining": self.draining()}

    def preview(self, owner: str, county: str, filename: str, entries: list[NameEntry],
                stats: dict, data: bytes) -> dict:
        source = get_county(county, self.cfg.data_dir)
        if source is None:
            raise ValueError("Select a county from the list.")
        config = apply_county(replace(self.cfg), source)
        settings = {key: getattr(config, key) for key in PROCESSOR_FIELDS}
        job_id, now = uuid.uuid4().hex, time.time()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._accepting(db)
            drafts = db.execute("SELECT COUNT(*) FROM jobs WHERE owner=? AND status='draft' AND created>?",
                                (owner, now - 86400)).fetchone()[0]
            if drafts >= 10:
                raise QueueBusy("Too many upload previews. Submit an existing preview or try again tomorrow.")
            atomic_write(self.folder(job_id) / "input.csv", data)
            db.execute("""INSERT INTO jobs
                (id,owner,county,county_name,filename,label,status,created,updated,inputs,config,preview)
                VALUES (?,?,?,?,?,?,'draft',?,?,?,?,?)""",
                (job_id, owner, source.key, source.name, Path(filename).name[:120],
                 f"{source.name} lookup", now, now,
                 json.dumps([asdict(entry) for entry in entries]), json.dumps(settings), json.dumps(stats)))
        return self.get(job_id, owner)

    @staticmethod
    def _accepting(db):
        row = db.execute("SELECT value FROM runtime WHERE key='draining'").fetchone()
        if row and row[0] == "1":
            raise AppDraining("The app is stopping. Your saved jobs will be here when it starts again.")

    def submit(self, job_id: str, owner: str) -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._accepting(db)
            row = self._owned(db, job_id, owner)
            if row["status"] == "draft":
                if time.time() - row["created"] > 86400:
                    raise ValueError("This preview has expired. Upload the file again.")
                self._queue_limit(db, owner)
                db.execute("UPDATE jobs SET status='queued',created=?,updated=? WHERE id=?",
                           (time.time(), time.time(), job_id))
        return self.get(job_id, owner)

    def _queue_limit(self, db, owner):
        count = db.execute("SELECT COUNT(*) FROM jobs WHERE owner=? AND status IN ('queued','running')",
                           (owner,)).fetchone()[0]
        if count >= self.cfg.queued_jobs_per_user:
            raise QueueBusy(f"You already have {count} active jobs. Wait for one to finish.")

    @staticmethod
    def _owned(db, job_id, owner):
        row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=?", (job_id, owner)).fetchone()
        if not row:
            raise KeyError(job_id)
        return row

    def resume(self, job_id: str, owner: str) -> dict:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._accepting(db)
            row = self._owned(db, job_id, owner)
            if row["status"] not in RESUMABLE:
                raise ValueError("This job is not waiting for a resume or retry.")
            self._queue_limit(db, owner)
            db.execute("UPDATE jobs SET status='queued',updated=?,created=?,finished=NULL,error=NULL WHERE id=?",
                       (time.time(), time.time(), job_id))
        return self.get(job_id, owner)

    def reconcile(self):
        """Only call under the worker's exclusive process lock."""
        with self.connection() as db:
            db.execute("UPDATE jobs SET status='interrupted',updated=?,error=? WHERE status='running'",
                       (time.time(), "The worker stopped unexpectedly. Resume to continue from saved progress."))

    def reconcile_stale(self):
        # Only a missing heartbeat may abandon an active job. The worker lock
        # prevents a second live worker from claiming anything concurrently.
        if not self.worker_status()["online"]:
            with self.connection() as db:
                db.execute("UPDATE jobs SET status='interrupted',updated=?,error=? WHERE status='running' AND updated<?",
                           (time.time(), "The worker is offline. Start the app, then resume this job.", time.time() - 30))

    def claim(self) -> dict | None:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT value FROM runtime WHERE key='draining'").fetchone()[0] == "1":
                return None
            if db.execute("SELECT 1 FROM jobs WHERE status='running'").fetchone():
                return None
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created,id LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE jobs SET status='running',started=?,updated=?,error=NULL WHERE id=?",
                       (time.time(), time.time(), row["id"]))
        return dict(row)

    def processing_config(self, row: dict) -> Config:
        return replace(self.cfg, **json.loads(row["config"]))

    def read_checkpoint(self, job_id: str) -> dict | None:
        with self.connection() as db:
            row = db.execute("SELECT checkpoint FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or not row[0]:
                return None
            meta = json.loads(row[0])
            meta["records"] = [json.loads(r[0]) for r in db.execute("SELECT record FROM parcels WHERE job_id=?", (job_id,))]
            meta["state"] = {r[0]: json.loads(r[1]) for r in db.execute("SELECT name,outcome FROM name_states WHERE job_id=?", (job_id,))}
            return meta

    def checkpoint(self, job_id: str, cfg: Config, records: list, state: dict):
        meta = {"engine_version": engine_version(), "context": result_context(cfg), "ts": time.time()}
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT checkpoint FROM jobs WHERE id=?", (job_id,)).fetchone()
            if previous and previous[0]:
                old = json.loads(previous[0])
                if old.get("engine_version") != meta["engine_version"] or old.get("context") != meta["context"]:
                    db.execute("UPDATE jobs SET export_ready=0,export_count=0 WHERE id=?", (job_id,))
            db.execute("DELETE FROM parcels WHERE job_id=?", (job_id,))
            db.executemany("INSERT INTO parcels VALUES (?,?,?)",
                           [(job_id, record.parcel_id, json.dumps(record.to_dict())) for record in records])
            db.execute("DELETE FROM name_states WHERE job_id=?", (job_id,))
            db.executemany("INSERT INTO name_states VALUES (?,?,?)",
                           [(job_id, name, json.dumps(outcome)) for name, outcome in state.items()])
            db.execute("UPDATE jobs SET checkpoint=?,updated=? WHERE id=?", (json.dumps(meta), time.time(), job_id))

    def progress(self, job_id, name, stage):
        with self.connection() as db:
            db.execute("UPDATE jobs SET current_name=?,stage=?,updated=? WHERE id=?",
                       (name, stage, time.time(), job_id))

    def finish(self, job_id, status, summary, error=None):
        with self.connection() as db:
            db.execute("""UPDATE jobs SET status=?,summary=?,error=?,updated=?,finished=?,
                current_name=NULL,stage=NULL,export_ready=1,export_count=? WHERE id=?""",
                (status, json.dumps(summary), error, time.time(), time.time(), summary.get("parcels", 0), job_id))

    def fail(self, job_id, message):
        with self.connection() as db:
            count = db.execute("SELECT COUNT(*) FROM parcels WHERE job_id=?", (job_id,)).fetchone()[0]
            db.execute("UPDATE jobs SET status=?,error=?,updated=? WHERE id=?",
                       ("interrupted" if count else "failed", message[:700], time.time(), job_id))

    def list(self, owner: str) -> list[dict]:
        self.reconcile_stale()
        with self.connection() as db:
            rows = db.execute("SELECT * FROM jobs WHERE owner=? AND status!='draft' ORDER BY created DESC LIMIT 100", (owner,)).fetchall()
            return [self._view(db, row, detail=False) for row in rows]

    def get(self, job_id: str, owner: str) -> dict:
        self.reconcile_stale()
        with self.connection() as db:
            return self._view(db, self._owned(db, job_id, owner), detail=True)

    def _view(self, db, row, detail):
        inputs = json.loads(row["inputs"])
        states = [json.loads(r[0]) for r in db.execute("SELECT outcome FROM name_states WHERE job_id=?", (row["id"],))]
        for outcome in states:
            outcome["error"] = _public_error(outcome.get("error"))
            outcome["parcel_errors"] = {pid: _public_error(message)
                for pid, message in outcome.get("parcel_errors", {}).items()}
        config = json.loads(row["config"])
        count = db.execute("SELECT COUNT(*) FROM parcels WHERE job_id=?", (row["id"],)).fetchone()[0]
        position = 0
        if row["status"] == "queued":
            position = db.execute("SELECT COUNT(*) FROM jobs WHERE status='queued' AND (created<? OR (created=? AND id<=?))",
                                  (row["created"], row["created"], row["id"])).fetchone()[0]
        errors = [{"name": outcome["name"], "message": outcome.get("error"),
                   "parcels": outcome.get("parcel_errors", {})} for outcome in states
                  if outcome.get("error") or outcome.get("parcel_errors")]
        result = {key: row[key] for key in ("id", "county", "county_name", "filename", "label", "status",
                  "created", "updated", "started", "finished", "error", "current_name", "stage", "export_count")}
        result["error"] = _public_error(result["error"])
        result.update({"names_count": len(inputs), "names_done": sum(s["status"] in {"ok", "zero", "cached", "partial", "failed"} for s in states),
            "parcels_found": count, "matched_count": sum(s.get("matched_count", 0) for s in states),
            "failed_parcels": sum(len(s.get("parcel_errors", {})) for s in states),
            "cached_names": sum(s["status"] == "cached" for s in states),
            "limited_names": sum(s.get("matched_count", 0) > config["max_parcels_per_name"] for s in states),
            "record_limit": config["max_parcels_per_name"], "queue_position": position,
            "download_ready": bool(row["export_ready"]), "can_resume": row["status"] in RESUMABLE,
            "summary": json.loads(row["summary"]) if row["summary"] else None,
            "validation": json.loads(row["preview"])})
        if detail:
            result.update({"entries": inputs, "outcomes": states, "issues": errors})
        return result


class DatabaseCheckpoint:
    def __init__(self, store: JobStore, job_id: str):
        self.store, self.job_id = store, job_id

    def load(self):
        return self.store.read_checkpoint(self.job_id)

    def save(self, cfg, records, state):
        self.store.checkpoint(self.job_id, cfg, records, state)
