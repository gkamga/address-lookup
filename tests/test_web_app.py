import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lookup.auth import Authenticator, Identity
from lookup.config import Config
from lookup.extract import build_record, parse_detail
from lookup.io_input import NameEntry
from lookup.jobs import AppDraining, DatabaseCheckpoint, JobStore
from lookup.models import GridParcel
from lookup.runner import Runner
from lookup.server import create_app
from lookup.uploads import parse_upload
from lookup.worker import restore_exports, run_job, worker_lock

FIXTURE = Path(__file__).resolve().parent.parent / "lookup/fixtures/detail_cobb.txt"


class TestAuth:
    __test__ = False

    def identity(self, request):
        return Identity(request.headers.get("x-test-owner", "alice"), "tester@example.com")


@pytest.fixture
def app(tmp_path):
    return create_app(Config(data_dir=str(tmp_path), name_delay=0, page_delay=0,
                             detail_delay=0, variants=False, request_retries=0), TestAuth())


def upload(client, names=b'owner_name\r\n"Smith, Jane"\r\nKoffi\r\n'):
    response = client.post("/api/uploads", data={"county": "cobb-ga"},
                           files={"file": ("names.csv", names, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()


def test_upload_preview_submission_ownership_and_idempotency(app):
    with TestClient(app) as client:
        preview = upload(client)
        assert preview["entries"][0]["name"] == "Smith, Jane"
        assert client.get("/api/jobs").json() == []
        body = {"preview_id": preview["id"]}
        first = client.post("/api/jobs", json=body)
        assert first.status_code == 202 and first.json()["status"] == "queued"
        assert client.post("/api/jobs", json=body).json()["id"] == preview["id"]
        assert len(client.get("/api/jobs").json()) == 1
        for path in ["", "/results.csv", "/records"]:
            assert client.get("/api/jobs/" + preview["id"] + path, headers={"x-test-owner": "bob"}).status_code == 404
        assert client.post("/api/jobs/" + preview["id"] + "/resume", headers={"x-test-owner": "bob"}).status_code == 404
        assert client.get("/api/jobs", headers={"x-test-owner": "bob"}).json() == []
        assert client.get("/").status_code == 200
        assert client.get("/assets/app.js").status_code == 200


@pytest.mark.parametrize("data", [b"name\nSmith\n", b"owner_name\n", b'owner_name\n"bad quote', b"owner_name\n\xff\n"])
def test_bad_csv_rejected_before_a_job_exists(app, data):
    with TestClient(app) as client:
        assert client.post("/api/uploads", data={"county": "cobb-ga"}, files={"file": ("n.csv", data)}).status_code == 422
        assert client.get("/api/jobs").json() == []


def test_upload_limits_and_cross_origin(app):
    with TestClient(app) as client:
        assert client.post("/api/jobs", json={"names": ["Smith"]}, headers={"Origin": "https://other.test"}).status_code == 403
        assert client.post("/api/uploads", content=b"x" * (1048576 + 65537)).status_code == 413
        app.state.store.set_flag("draining", "1")
        assert client.post("/api/jobs", json={"names": ["Smith"]}).status_code == 503


def test_csv_validation_counts_and_optional_case_ids():
    entries, stats = parse_upload(b'\xef\xbb\xbfowner_name,case_id\r\n"Smith, Jane",x1\r\n\r\nsmith  ,x2\r\nSMITH,x3\r\n', 200, 1048576)
    assert entries[0] == NameEntry("Smith, Jane", "x1")
    assert stats == {"rows": 4, "accepted": 2, "duplicates": 1, "blank": 1}
    with pytest.raises(ValueError, match="name limit"):
        parse_upload(b"owner_name\nOne\nTwo\n", 1, 1048576)


def test_fifo_claim_lock_and_restart_reconciliation(app):
    store = app.state.store
    entries = [NameEntry("Smith")]
    first = store.preview("alice", "cobb-ga", "n.csv", entries, {}, b"owner_name\nSmith")
    second = store.preview("bob", "cobb-ga", "n.csv", entries, {}, b"owner_name\nSmith")
    store.submit(first["id"], "alice")
    store.submit(second["id"], "bob")
    with worker_lock(store):
        with pytest.raises(RuntimeError, match="Another worker"):
            with worker_lock(store):
                pass
        assert store.claim()["id"] == first["id"]
        assert store.claim() is None
    fresh = JobStore(store.cfg)
    with worker_lock(fresh):
        fresh.reconcile()
    assert fresh.get(first["id"], "alice")["status"] == "interrupted"
    assert fresh.get(second["id"], "bob")["status"] == "queued"


def fixture_runner(monkeypatch, stop=None, calls=None):
    from lookup import runner as module

    class Session:
        def close(self, **kwargs): pass
        def ensure_ready(self): pass

    monkeypatch.setattr(Runner, "_get_session", lambda _: Session())
    monkeypatch.setattr(Runner, "_get_controls", lambda _: {})
    monkeypatch.setattr(module, "search_candidates", lambda *args: ([
        GridParcel("16051200310", detail_href="one"), GridParcel("second", detail_href="two")], 1))

    def detail(_session, href, _cfg):
        if calls is not None: calls.append(href)
        if stop is not None and href == "one": stop.set()
        return {"text": FIXTURE.read_text().replace("16051200310", "second") if href == "two" else FIXTURE.read_text(), "html": "<html>fixture</html>"}

    monkeypatch.setattr(module, "fetch_detail", detail)


def test_pause_checkpoint_resume_download_and_no_duplicates(app, monkeypatch):
    stop = threading.Event()
    calls = []
    fixture_runner(monkeypatch, stop, calls)
    with TestClient(app) as client:
        job = upload(client, b"owner_name\nKoffi\n")
        client.post("/api/jobs", json={"preview_id": job["id"]})
        run_job(app.state.store, app.state.store.claim(), stop)
        paused = client.get("/api/jobs/" + job["id"]).json()
        assert paused["status"] == "paused" and paused["parcels_found"] == 1
        assert paused["can_resume"] and paused["download_ready"]
        assert client.get("/api/jobs/" + job["id"] + "/results.csv").status_code == 200
        stop.clear()
        assert client.post("/api/jobs/" + job["id"] + "/resume").status_code == 202
        fixture_runner(monkeypatch, calls=calls)
        run_job(app.state.store, app.state.store.claim(), stop)
        complete = client.get("/api/jobs/" + job["id"]).json()
        assert complete["status"] == "completed" and complete["parcels_found"] == 2
        assert calls == ["one", "two"]
        csv = client.get("/api/jobs/" + job["id"] + "/results.csv")
        assert "attachment" in csv.headers["content-disposition"] and csv.text.count("Koffi") == 2
        assert client.delete("/api/jobs/" + job["id"]).status_code == 204
        assert client.get("/api/jobs/" + job["id"]).status_code == 404


def test_changed_processor_invalidates_database_checkpoint(app, monkeypatch):
    from lookup.validation import engine_version
    store = app.state.store
    job = store.preview("alice", "cobb-ga", "n.csv", [NameEntry("Smith")], {}, b"owner_name\nSmith")
    cfg = replace(store.cfg, county_key="cobb-ga")
    record = build_record(parse_detail(FIXTURE.read_text()), source_url="https://example.test/record", matched_names=["Smith"])
    backend = DatabaseCheckpoint(store, job["id"])
    backend.save(cfg, [record], {})
    with store.connection() as db:
        meta = json.loads(db.execute("SELECT checkpoint FROM jobs WHERE id=?", (job["id"],)).fetchone()[0])
        meta["engine_version"] = "old-version"
        db.execute("UPDATE jobs SET checkpoint=? WHERE id=?", (json.dumps(meta), job["id"]))
    runner = Runner(cfg, store.folder(job["id"]), checkpoint_backend=backend)
    runner._load_checkpoint()
    assert runner.records == []


def test_access_signatures_audiences_allowlist_and_local_header_spoofing(tmp_path):
    cfg = Config(data_dir=str(tmp_path), auth_mode="cloudflare", cf_team_domain="team.cloudflareaccess.com",
                 cf_audience="audience", allowed_emails="alice@example.com")
    auth = Authenticator(cfg)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    auth.keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=key.public_key()))
    claims = {"sub": "alice-id", "email": "alice@example.com", "aud": "audience", "iss": "https://team.cloudflareaccess.com", "iat": int(time.time()), "exp": int(time.time()) + 300}
    with TestClient(create_app(cfg, auth)) as client:
        assert client.get("/api/me").status_code == 401
        def status(payload, signing_key=key):
            return client.get("/api/me", headers={"cf-access-jwt-assertion": jwt.encode(payload, signing_key, algorithm="RS256")}).status_code
        assert status(claims) == 200
        assert status({**claims, "aud": "wrong"}) == 401
        assert status({**claims, "exp": int(time.time()) - 1}) == 401
        assert status({**claims, "email": "outsider@example.com"}) == 403
        assert status(claims, rsa.generate_private_key(public_exponent=65537, key_size=2048)) == 401
    with TestClient(create_app(replace(cfg, auth_mode="local")), base_url="http://localhost") as client:
        assert client.get("/api/me", headers={"cf-access-jwt-assertion": "fake"}).status_code == 403
        assert client.get("/api/me", headers={"host": "public.example.com"}).status_code == 403


def test_forced_process_exit_preserves_committed_sqlite_rows(app):
    import subprocess
    import sys
    store = app.state.store
    preview = store.preview("alice", "cobb-ga", "names.csv", [NameEntry("Koffi")], {}, b"owner_name\nKoffi\n")
    store.submit(preview["id"], "alice")
    script = """
import json, os, signal, sys
from lookup.config import Config
from lookup.jobs import JobStore
from lookup.worker import worker_lock
from lookup.extract import parse_detail, build_record
from pathlib import Path
store = JobStore(Config(data_dir=sys.argv[1]))
with worker_lock(store):
    row = store.claim()
    cfg = store.processing_config(row)
    record = build_record(parse_detail(Path(sys.argv[2]).read_text()), source_url='https://example.test/parcel', matched_names=['Koffi'])
    state = {'Koffi': {'name':'Koffi', 'status':'running', 'parcel_ids':[record.parcel_id]}}
    store.checkpoint(row['id'], cfg, [record], state)
    os.kill(os.getpid(), signal.SIGKILL)
"""
    result = subprocess.run([sys.executable, "-c", script, str(store.cfg.data_dir), str(FIXTURE)], timeout=15)
    assert result.returncode < 0
    fresh = JobStore(store.cfg)
    with worker_lock(fresh):
        fresh.reconcile()
        restore_exports(fresh, preview["id"])
    restored = fresh.get(preview["id"], "alice")
    assert restored["status"] == "interrupted" and restored["parcels_found"] == 1
    assert restored["download_ready"]
    assert "2920 ROCKBRIDGE RD" in (fresh.folder(preview["id"]) / "results.csv").read_text()


def test_public_job_errors_hide_private_diagnostics(app):
    store = app.state.store
    preview = store.preview("alice", "cobb-ga", "n.csv", [NameEntry("Smith")], {}, b"owner_name\nSmith")
    state = {"Smith": {"name": "Smith", "status": "failed", "parcel_ids": [],
        "error": "PermissionError: /private/secret/session.json",
        "parcel_errors": {"123": "Browser error: token=private-value"}}}
    store.checkpoint(preview["id"], store.cfg, [], state)
    store.fail(preview["id"], "PermissionError: /private/secret/session.json")
    result = store.get(preview["id"], "alice")
    serialized = json.dumps(result)
    assert "/private/secret" not in serialized and "private-value" not in serialized
    assert result["issues"][0]["parcels"]["123"]
    state["Smith"]["error"] = "capped at 50 parcels (2000 matched; raise LOOKUP_MAX_PARCELS_PER_NAME)"
    store.checkpoint(preview["id"], store.cfg, [], state)
    result = store.get(preview["id"], "alice")
    assert result["issues"][0]["message"] == "Record limit reached: 50 selected from 2000 matches."


def test_browser_shutdown_prevents_new_operations():
    from lookup.cancellation import LookupPaused
    from lookup.session import BrowserSession
    session = BrowserSession(Config(), should_stop=lambda: True)
    session._page = SimpleNamespace(evaluate=lambda *_: pytest.fail("Started a new operation during shutdown"))
    with pytest.raises(LookupPaused):
        session.eval("() => fetch('/new-operation')")
    with pytest.raises(LookupPaused):
        session.ensure_ready()
