"""
The SanoX API: one process, one JSON data directory, used by the patient app (port 3200) and the doctor app (3100).

    uvicorn sanox_server.app:app --app-dir server --port 8000

Configuration comes from the environment, then server/.env (see .env.example). Nothing secret is hard-coded.
"""

import logging
import os
import sys
import time
import uuid
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]
ROOT = SERVER_DIR.parent
for p in (SERVER_DIR, ROOT / "patient_app" / "backend", ROOT / "doctor_portal" / "backend"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def load_env_file(path: Path = SERVER_DIR / ".env") -> None:
    """KEY=value lines. Variables already set in the environment win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = (x.strip() for x in line.split("=", 1))
            os.environ.setdefault(k, v)


load_env_file()

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

import sanox_core  # noqa: E402
from sanox_core import audit, care  # noqa: E402
from sanox_core.accounts import Accounts  # noqa: E402
from sanox_core.jsonstore import StorageError  # noqa: E402

from sanox_patient.api import mount as mount_patient  # noqa: E402
from sanox_patient.engine import make_engine  # noqa: E402
from sanox_patient.providers import GuardedEngine  # noqa: E402
from sanox_patient.service import Consultations, Settings  # noqa: E402
from sanox_patient.store import Store as PatientStore  # noqa: E402

from sanox_doctor import intake, reports  # noqa: E402
from sanox_doctor.api import router as doctor_router  # noqa: E402
from sanox_doctor.gemma import GemmaService, chat_from_env  # noqa: E402
from sanox_doctor.store import Store as DoctorStore  # noqa: E402

log = logging.getLogger("sanox.api")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        import json
        entry = {"at": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname,
                 "logger": record.name, "msg": record.getMessage()}
        for k in ("request_id", "method", "path", "status", "ms", "event", "call", "engine", "attempt", "reason"):
            if hasattr(record, k):
                entry[k] = getattr(record, k)
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info).splitlines()[-1]
        return json.dumps(entry, ensure_ascii=False)


def setup_logging() -> None:
    root = logging.getLogger("sanox")
    if root.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(os.environ.get("SANOX_LOG_LEVEL", "INFO"))
    root.propagate = False


def build(data_dir: Path = None, *, engine=None, gemma: GemmaService = None, settings: Settings = None) -> FastAPI:
    setup_logging()
    js = sanox_core.open_store(data_dir)
    accounts = Accounts(js)
    with js.tx() as tx:
        issues = care.integrity_issues(tx)
    for issue in issues:
        log.error("integrity: %s", issue)

    ctx = reports.context()
    gemma = gemma or GemmaService(chat_from_env(), ctx)
    doctors = DoctorStore(js)

    def on_queued(consultation_id: str) -> None:
        """The interview is over: prepare what the assigned doctor sees. A model failure leaves the summary
        pending; it never blocks the hand-over and never invents content."""
        c = js.read(care.CONSULTATIONS, {}).get(consultation_id) or {}
        record = js.read(sanox_core.record_file(c["record_id"])) if c.get("record_id") else None
        if not record:
            return
        try:
            headline, issues, summary = intake.prepare(record, gemma, ctx)
        except Exception:  # noqa: BLE001  (model or network failure: keep the hand-over)
            log.exception("intake preparation failed for a consultation")
            headline, issues, summary = gemma.headline(record, None), ["Préparation de la synthèse impossible."], None
        doctors.set_intake(consultation_id, headline=headline, issues=issues, summary=summary)
        with js.tx() as tx:
            doctor_id = care.assignment(tx, consultation_id).get("doctor_id")
        audit.record(js, "consultation.queued", target=consultation_id, doctor=doctor_id or "none",
                     summary="ready" if summary else "pending")

    engine = engine or GuardedEngine(make_engine(os.environ.get("SANOX_INTERVIEW_ENGINE", "dev")),
                                     timeout=float(os.environ.get("SANOX_ENGINE_TIMEOUT", "20")),
                                     retries=int(os.environ.get("SANOX_ENGINE_RETRIES", "1")))
    consultations = Consultations(PatientStore(js), engine, settings or Settings(), on_queued=on_queued)
    secure = os.environ.get("SANOX_SECURE_COOKIES", "0") == "1"

    app = FastAPI(title="SanoX API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    origins = [o.strip() for o in os.environ.get("SANOX_CORS_ORIGINS", "http://localhost:3100,http://localhost:3200").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-Sanox-Staff-Key", "X-Sanox-Ingest-Key"])

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled error", extra={"request_id": rid, "method": request.method, "path": request.url.path})
            return JSONResponse({"detail": {"code": "server_error", "message": "Erreur interne. Réessayez."}}, status_code=500)
        response.headers["X-Request-Id"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        # path only, never the query string (it may hold a search term)
        log.info("request", extra={"request_id": rid, "method": request.method, "path": request.url.path,
                                   "status": response.status_code, "ms": round((time.perf_counter() - start) * 1000)})
        return response

    @app.exception_handler(StorageError)
    def storage_error(_: Request, exc: StorageError):
        log.error("storage: %s", exc)
        return JSONResponse({"detail": {"code": "storage", "message": "Le stockage est momentanément indisponible."}}, status_code=503)

    @app.get("/api/health")
    def health():
        with js.tx() as tx:
            problems = care.integrity_issues(tx)
        return {"ok": not problems, "storage": "json", "engine": consultations.engine.name,
                "development": consultations.engine.development, "summary_model": "connected" if gemma.available else "absent",
                "integrity_issues": len(problems)}

    mount_patient(app, consultations, accounts, secure_cookies=secure,
                  public_url=os.environ.get("SANOX_PUBLIC_URL", "http://localhost:3200"), health=False)
    app.include_router(doctor_router(doctors, gemma, accounts, ingest_key=os.environ.get("SANOX_INGEST_KEY") or None,
                                     secure_cookies=secure))
    app.state.store, app.state.accounts, app.state.consultations, app.state.doctors = js, accounts, consultations, doctors
    return app


app = build() if os.environ.get("SANOX_NO_AUTOBUILD") != "1" else None
