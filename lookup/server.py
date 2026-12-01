"""Private web interface/API; the separate worker consumes the durable queue."""
import csv
import io
import json
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from .auth import Authenticator, Identity, same_origin
from .config import Config, load_config
from .counties import list_counties
from .jobs import AppDraining, JobStore, QueueBusy, TERMINAL
from .uploads import parse_upload
from .validation import engine_version


class JobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str | None = None
    names: list[str] | None = None
    county: str | None = None


class BodyLimit:
    """Bound bodies before multipart spooling, including chunked uploads."""
    def __init__(self, app, limit):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > self.limit:
                return await JSONResponse({"detail": "The upload exceeds the configured size limit."}, status_code=413)(scope, receive, send)
            if not message.get("more_body"):
                break
        consumed = False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def create_app(cfg: Config | None = None, authenticator=None):
    cfg = cfg or load_config()
    store, auth = JobStore(cfg), authenticator or Authenticator(cfg)
    app = FastAPI(title="Address Lookup", version="3.0.0")
    app.state.store, app.state.auth = store, auth
    app.add_middleware(BodyLimit, limit=cfg.upload_max_bytes + 64 * 1024)

    @app.middleware("http")
    async def headers(request, call_next):
        try:
            same_origin(request)
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        response = await call_next(request)
        response.headers.update({"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"})
        return response

    @app.exception_handler(KeyError)
    async def missing(_request, _exc):
        return JSONResponse({"detail": "Job not found."}, status_code=404)

    @app.exception_handler(AppDraining)
    async def draining(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.exception_handler(QueueBusy)
    async def busy(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=429)

    @app.exception_handler(ValueError)
    async def invalid(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    def identity(request: Request):
        return auth.identity(request)

    api = APIRouter()

    @api.get("/me")
    def me(user: Identity = Depends(identity)):
        return {"email": user.email, "mode": cfg.auth_mode, "max_names": cfg.max_names,
                "record_limit": cfg.max_parcels_per_name, "upload_max_bytes": cfg.upload_max_bytes,
                "engine_version": engine_version(), "worker": store.worker_status()}

    @api.get("/counties")
    def counties(user: Identity = Depends(identity)):
        return [{"key": county.key, "name": county.name,
                 "verification_status": county.verification_status} for county in list_counties(cfg.data_dir)]

    @api.get("/template.csv")
    def template(user: Identity = Depends(identity)):
        return Response("owner_name\r\nKoffi\r\nSmith\r\n", media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="names-template.csv"'})

    @api.post("/uploads", status_code=201)
    async def upload(county: str = Form(...), file: UploadFile = File(...), user: Identity = Depends(identity)):
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise ValueError("Upload a .csv file containing an owner_name column.")
        data = await file.read(cfg.upload_max_bytes + 1)
        await file.close()
        entries, stats = parse_upload(data, cfg.max_names, cfg.upload_max_bytes)
        return store.preview(user.owner, county, file.filename, entries, stats, data)

    @api.post("/jobs", status_code=202)
    def submit(body: JobIn, user: Identity = Depends(identity)):
        if body.preview_id and body.names is not None:
            raise ValueError("Submit a preview identifier or names, not both.")
        if body.preview_id:
            return store.submit(body.preview_id, user.owner)
        if not body.names:
            raise ValueError("Upload and review a CSV before starting a lookup.")
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(["owner_name"])
        writer.writerows([[name] for name in body.names])
        data = buffer.getvalue().encode("utf-8")
        entries, stats = parse_upload(data, cfg.max_names, cfg.upload_max_bytes)
        preview = store.preview(user.owner, body.county or cfg.county_key, "names.csv", entries, stats, data)
        return store.submit(preview["id"], user.owner)

    @api.get("/jobs")
    def jobs(user: Identity = Depends(identity)):
        return store.list(user.owner)

    @api.get("/jobs/{job_id}")
    def job(job_id: str, user: Identity = Depends(identity)):
        return store.get(job_id, user.owner)

    @api.post("/jobs/{job_id}/resume", status_code=202)
    def resume(job_id: str, user: Identity = Depends(identity)):
        return store.resume(job_id, user.owner)

    @api.get("/jobs/{job_id}/records")
    def records(job_id: str, limit: int = Query(10, ge=1, le=50), user: Identity = Depends(identity)):
        store.get(job_id, user.owner)
        with store.connection() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT record FROM parcels WHERE job_id=? ORDER BY parcel_id LIMIT ?", (job_id, limit))]

    @api.get("/jobs/{job_id}/results.csv")
    def download(job_id: str, user: Identity = Depends(identity)):
        job = store.get(job_id, user.owner)
        if not job["download_ready"]:
            raise HTTPException(409, "The CSV will be available after processing or a safe pause.")
        path = store.folder(job_id) / "results.csv"
        if not path.exists():
            raise HTTPException(409, "The saved records are safe. Resume the job to regenerate its CSV.")
        return Response(path.read_bytes(), media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{job["county"]}-{job_id[:8]}-results.csv"'})

    @api.delete("/jobs/{job_id}", status_code=204)
    def delete(job_id: str, user: Identity = Depends(identity)):
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            job = store._owned(db, job_id, user.owner)
            if job["status"] not in TERMINAL | {"draft"}:
                raise HTTPException(409, "Wait for the job to finish or pause before deleting it.")
            db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        shutil.rmtree(store.folder(job_id), ignore_errors=True)
        return Response(status_code=204)

    app.include_router(api, prefix="/api")
    app.include_router(api, include_in_schema=False)
    assets = Path(__file__).parent / "web"
    app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(assets / "index.html")

    @app.get("/health")
    def health():
        return {"ok": True, "engine_version": engine_version(), "auth_mode": cfg.auth_mode,
                "worker": store.worker_status()}

    return app


def serve(cfg: Config) -> None:
    import uvicorn
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="info")
