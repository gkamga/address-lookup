"""One explicitly started worker with durable queue and cooperative shutdown."""
import fcntl
import json
import logging
import signal
import threading
from contextlib import contextmanager

from .config import load_config
from .io_input import NameEntry
from .jobs import DatabaseCheckpoint, JobStore
from .models import NameOutcome, ParcelRecord
from .runner import Runner
from .store import write_outputs
from .validation import engine_version, records_valid, result_context

LOG = logging.getLogger(__name__)


@contextmanager
def worker_lock(store):
    with (store.root / "worker.lock").open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another worker already owns this application queue.") from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def run_job(store: JobStore, row: dict, stop: threading.Event, runner_factory=Runner):
    job_id = row["id"]
    cfg = store.processing_config(row)
    entries = [NameEntry(**entry) for entry in json.loads(row["inputs"])]
    runner = runner_factory(cfg, store.folder(job_id), checkpoint_backend=DatabaseCheckpoint(store, job_id),
        should_stop=lambda: stop.is_set() or store.draining(),
        detail_progress_cb=lambda name, stage: store.progress(job_id, name, stage))
    try:
        records, outcomes, summary = runner.run(entries)
        errors = [f"{outcome.name}: {outcome.error}" for outcome in outcomes
                  if outcome.status in {"failed", "partial"}]
        status = ("paused" if summary.get("paused") else
                  "partial" if errors and records else "failed" if errors else "completed")
        write_outputs(store.folder(job_id), records, outcomes, cfg, label=job_id,
                      summary=summary, spreadsheet_safe=True)
        store.finish(job_id, status, summary, "; ".join(errors)[:700] or None)
    except Exception:
        LOG.exception("Lookup job %s failed", job_id)
        # Expose an actionable message rather than private host paths/tracebacks.
        store.fail(job_id, "Processing stopped unexpectedly. Your committed records are safe. Resume to retry.")
        restore_exports(store, job_id)
    finally:
        runner._close_session()


def restore_exports(store: JobStore, job_id: str):
    """Publish the last committed snapshot after an abnormal worker exit."""
    try:
        snapshot = store.read_checkpoint(job_id)
        if not snapshot:
            return
        with store.connection() as db:
            row = dict(db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        cfg = store.processing_config(row)
        if (snapshot.get("engine_version") != engine_version()
                or snapshot.get("context") != result_context(cfg)
                or not records_valid(snapshot["records"], [record["parcel_id"] for record in snapshot["records"]])):
            return
        records = [ParcelRecord.from_dict(record) for record in snapshot["records"]]
        outcomes = [NameOutcome.from_dict(state) for state in snapshot["state"].values()]
        summary = {"parcels": len(records), "names_total": len(json.loads(row["inputs"])), "paused": True}
        write_outputs(store.folder(job_id), records, outcomes, cfg, label=job_id, summary=summary, spreadsheet_safe=True)
        with store.connection() as db:
            db.execute("UPDATE jobs SET export_ready=1,export_count=? WHERE id=?", (len(records), job_id))
    except Exception:
        LOG.exception("Could not export committed snapshot for %s", job_id)


def run_worker(cfg=None, stop=None):
    cfg, stop = cfg or load_config(), stop or threading.Event()
    store = JobStore(cfg)
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
    with worker_lock(store):
        # No reconciliation can race another worker holding this lock.
        store.reconcile()
        for job in _interrupted_jobs(store):
            restore_exports(store, job)
        heartbeat_stop = threading.Event()

        def heartbeat():
            import time
            while not heartbeat_stop.is_set():
                try:
                    store.set_flag("worker_heartbeat", str(time.time()))
                except Exception:
                    LOG.exception("Worker heartbeat failed")
                heartbeat_stop.wait(2)

        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            while not stop.is_set() and not store.draining():
                row = store.claim()
                if row:
                    run_job(store, row, stop)
                else:
                    stop.wait(.5)
        finally:
            heartbeat_stop.set()
            thread.join(timeout=5)
            store.set_flag("worker_heartbeat", "0")


def _interrupted_jobs(store):
    with store.connection() as db:
        return [row[0] for row in db.execute("SELECT id FROM jobs WHERE status='interrupted'")]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()
