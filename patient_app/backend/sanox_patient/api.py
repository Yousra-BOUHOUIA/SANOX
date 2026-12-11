import os
import secrets as _secrets
from typing import Any, Dict, Literal, Optional

from fastapi import Body, Cookie, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from sanox_core import audit, care
from sanox_core.accounts import Accounts, AuthError, SESSION_HOURS, public

from . import history, records
from .patients import PatientError, Patients, DEVICE_DAYS, SESSION_HOURS as PATIENT_HOURS
from .service import ApiError, Consultations

COOKIE = "sanox_patient"
STAFF_COOKIE = "sanox_staff"
ACCOUNT_COOKIE = "sanox_account"   # the patient's signed-in session (hours)
DEVICE_COOKIE = "sanox_device"     # this phone remembers the patient (months); never enough on its own


class RegisterBody(BaseModel):
    full_name: str = Field(max_length=120)
    sex: Literal["female", "male"]
    date_of_birth: str = Field(max_length=10)
    phone: str = Field(max_length=20)


class PatientLoginBody(BaseModel):
    phone: Optional[str] = Field(None, max_length=20)   # absent: the remembered phone


class ProfileAnswer(BaseModel):
    choices: list = Field(default_factory=list, max_length=12)
    other: Optional[str] = Field(None, max_length=300)
    skip: bool = False


class VisitBody(BaseModel):
    doctor_id: str = Field(max_length=40)


class EntryBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ConsentBody(BaseModel):
    accept: bool
    version: str


class AnswerBody(BaseModel):
    client_msg_id: str = Field(min_length=8, max_length=64)
    text: str = Field(max_length=4000)
    action: Literal["answer", "refuse", "skip"] = "answer"


class ReviseBody(BaseModel):
    n: int
    client_msg_id: str = Field(min_length=8, max_length=64)
    text: str = Field(max_length=4000)


class MessageBody(BaseModel):
    client_msg_id: str = Field(min_length=8, max_length=64)
    text: str


class NewSessionBody(BaseModel):
    category: str
    profile: Optional[Any] = None          # "synthetic" (development) | a schema `patient` object | null
    patient_id: Optional[str] = Field(None, max_length=40)   # a patient already registered at the clinic
    doctor_id: Optional[str] = Field(None, max_length=40)    # reception's choice; otherwise the assignment rule
    consent_reference: Optional[str] = None


class LoginBody(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class AssignBody(BaseModel):
    doctor_id: Optional[str] = Field(None, max_length=40)


def create_api(consultations: Consultations, secure_cookies: bool = False, public_url: str = "",
               accounts: Optional[Accounts] = None) -> FastAPI:
    """Stand-alone app (tests). The running system is sanox_server.app, which mounts these routes with the doctor's."""
    app = FastAPI(title="SanoX patient API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    mount(app, consultations, accounts or Accounts(consultations.store.js), secure_cookies=secure_cookies,
          public_url=public_url)
    app.state.consultations = consultations
    return app


def mount(app: FastAPI, consultations: Consultations, accounts: Accounts, *, secure_cookies: bool = False,
          public_url: str = "", health: bool = True) -> None:
    js = consultations.store.js

    @app.exception_handler(ApiError)
    def api_error(_: Request, exc: ApiError):
        return JSONResponse({"detail": {"code": exc.code, "message": exc.message}}, status_code=exc.status)

    def session(sanox_patient: Optional[str] = Cookie(None)) -> Dict[str, Any]:
        return consultations.from_cookie(sanox_patient)

    def ok(s: Dict[str, Any]) -> Dict[str, Any]:
        return consultations.view(s)

    # ---------------------------------------------------------------- patient
    @app.post("/api/entry")
    def entry(body: EntryBody, response: Response, sanox_patient: Optional[str] = Cookie(None)):
        s, cookie = consultations.claim(body.token, sanox_patient)
        if cookie:
            response.set_cookie(COOKIE, cookie, max_age=int(consultations.settings.session_ttl.total_seconds()),
                                httponly=True, samesite="lax", secure=secure_cookies, path="/")
        return ok(s)

    @app.get("/api/session")
    def get_session(s=Depends(session)):
        return ok(s)

    @app.post("/api/session/consent")
    def consent(body: ConsentBody, s=Depends(session)):
        return ok(consultations.consent(s, body.accept, body.version))

    @app.post("/api/session/identity")
    def identity(body: Dict[str, Any] = Body(...), s=Depends(session)):
        return ok(consultations.identity(s, body))

    @app.post("/api/interview/answer")
    def answer(body: AnswerBody, s=Depends(session)):
        return ok(consultations.answer(s, body.client_msg_id, body.text, body.action))

    @app.post("/api/interview/revise")
    def revise(body: ReviseBody, s=Depends(session)):
        return ok(consultations.revise(s, body.n, body.client_msg_id, body.text))

    @app.post("/api/interview/retry")
    def retry(s=Depends(session)):
        return ok(consultations.retry(s))

    @app.post("/api/interview/stop")
    def stop(s=Depends(session)):
        return ok(consultations.stop(s))

    @app.post("/api/messages")
    def message(body: MessageBody, s=Depends(session)):
        return ok(consultations.message(s, body.client_msg_id, body.text))

    # ---------------------------------------------------------------- patient account (the clinic's single QR)
    patients = Patients(js)

    @app.exception_handler(PatientError)
    def patient_error(_: Request, exc: PatientError):
        return JSONResponse({"detail": {"code": exc.code, "message": exc.message}}, status_code=exc.status)

    def signed_in(request: Request) -> str:
        return patients.from_session(request.cookies.get(ACCOUNT_COOKIE))

    def set_patient_cookies(response: Response, token: str, device: Optional[str]) -> None:
        response.set_cookie(ACCOUNT_COOKIE, token, httponly=True, samesite="lax", secure=secure_cookies,
                            max_age=PATIENT_HOURS * 3600, path="/")
        if device:
            response.set_cookie(DEVICE_COOKIE, device, httponly=True, samesite="lax", secure=secure_cookies,
                                max_age=DEVICE_DAYS * 86400, path="/")

    @app.get("/api/clinic")
    def clinic_info():
        """What the clinic QR opens on: the clinic's name and its doctors (names are on the door anyway)."""
        labels = records.category_labels()
        return {"name": os.environ.get("SANOX_CLINIC_NAME", "Cabinet médical"),
                "doctors": [{"id": d["id"], "name": d["name"], "specialty_label": labels.get(d["specialty"], d["specialty"])}
                            for d in sorted(accounts.doctors(), key=lambda d: (d["specialty"], d["name"]))]}

    @app.get("/api/account/remembered")
    def remembered(request: Request):
        return {"patient": patients.remembered(request.cookies.get(DEVICE_COOKIE))}

    @app.post("/api/account/register", status_code=201)
    def register(body: RegisterBody, response: Response):
        pid, token, device = patients.register(**body.model_dump())
        audit.record(js, "patient.register", actor=pid)
        set_patient_cookies(response, token, device)
        return patients.form(pid)

    @app.post("/api/account/login")
    def patient_login(body: PatientLoginBody, request: Request, response: Response):
        if body.phone:
            # Requests arrive through the web app's proxy: the caller is the first X-Forwarded-For address.
            caller = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() \
                or (request.client.host if request.client else "") or "unknown"
            pid, token, device = patients.login(body.phone, caller)
        else:
            pid, token, device = patients.login_device(request.cookies.get(DEVICE_COOKIE))
        audit.record(js, "patient.login", actor=pid)
        set_patient_cookies(response, token, device)
        return patients.form(pid)

    @app.post("/api/account/logout", status_code=204)
    def patient_logout(request: Request, response: Response, forget: bool = False):
        patients.logout(request.cookies.get(ACCOUNT_COOKIE))
        response.delete_cookie(ACCOUNT_COOKIE, path="/")
        if forget:  # "ماشي أنا" / a shared phone: this phone stops remembering
            patients.forget_device(request.cookies.get(DEVICE_COOKIE))
            response.delete_cookie(DEVICE_COOKIE, path="/")

    @app.get("/api/account")
    def account(pid: str = Depends(signed_in)):
        with js.tx() as tx:
            mine = [d for d in care.doctors_of(tx, pid)]
        return {**patients.form(pid), "my_doctors": mine}

    @app.get("/api/account/consultations")
    def my_consultations(pid: str = Depends(signed_in)):
        return {"items": history.history(consultations.store, pid)}

    @app.get("/api/account/consultations/{consultation_id}")
    def my_consultation(consultation_id: str, pid: str = Depends(signed_in)):
        found = history.visit(consultations.store, pid, consultation_id)
        if not found:  # absent and "someone else's" look the same
            raise PatientError(404, "not_found", "Consultation introuvable.")
        return found

    @app.put("/api/account/profile/{key}")
    def profile_answer(key: str, body: ProfileAnswer, pid: str = Depends(signed_in)):
        return patients.answer(pid, key, [str(c)[:40] for c in body.choices], body.other, body.skip)

    @app.post("/api/account/visit")
    def visit(body: VisitBody, response: Response, pid: str = Depends(signed_in)):
        s, cookie = consultations.start_visit(pid, body.doctor_id)
        audit.record(js, "consultation.start", actor=pid, target=s["id"], doctor=body.doctor_id)
        response.set_cookie(COOKIE, cookie, httponly=True, samesite="lax", secure=secure_cookies,
                            max_age=int(consultations.settings.session_ttl.total_seconds()), path="/")
        return ok(s)

    # ---------------------------------------------------------------- reception
    # A reception account (role "reception") logs in with its own e-mail and password. SANOX_STAFF_KEY remains as
    # an optional machine credential (kiosk, scripts); it is off unless set.
    def staff(request: Request, x_sanox_staff_key: Optional[str] = Header(None)) -> str:
        user = accounts.user_for(request.cookies.get(STAFF_COOKIE))
        if user and user["role"] == "reception":
            return user["id"]
        key = consultations.settings.staff_key
        if key and x_sanox_staff_key and _secrets.compare_digest(x_sanox_staff_key, key):
            return "staff-key"
        raise ApiError(401, "staff_auth", "Connectez-vous à l'accueil.")

    @app.post("/api/staff/login")
    def staff_login(body: LoginBody, response: Response):
        try:
            token, user = accounts.login(body.email, body.password)
        except AuthError as exc:
            audit.record(js, "auth.login", outcome="denied", app="reception")
            raise ApiError(exc.status, "login", exc.message)
        if user["role"] != "reception":
            accounts.logout(token)
            raise ApiError(403, "role", "Ce compte n'a pas accès à l'accueil.")
        audit.record(js, "auth.login", actor=user["id"], app="reception")
        response.set_cookie(STAFF_COOKIE, token, httponly=True, samesite="lax", secure=secure_cookies,
                            max_age=SESSION_HOURS * 3600, path="/")
        return public(user)

    @app.post("/api/staff/logout", status_code=204)
    def staff_logout(request: Request, response: Response):
        accounts.logout(request.cookies.get(STAFF_COOKIE))
        response.delete_cookie(STAFF_COOKIE, path="/")

    @app.get("/api/staff/me")
    def staff_me(who: str = Depends(staff)):
        user = accounts.get(who)
        return public(user) if user else {"id": who, "role": "reception", "name": "Accueil"}

    @app.get("/api/staff/doctors", dependencies=[Depends(staff)])
    def staff_doctors():
        labels = records.category_labels()
        return [{"id": d["id"], "name": d["name"], "specialty": d["specialty"],
                 "specialty_label": labels.get(d["specialty"], d["specialty"])} for d in accounts.doctors()]

    @app.get("/api/staff/patients", dependencies=[Depends(staff)])
    def staff_patients(q: str = ""):
        """Registered patients (name, age, sex only), for "patient connu". At least 2 characters to search."""
        needle = q.strip().lower()
        if len(needle) < 2:
            return []
        out = []
        for p in js.read("patients.json", {}).values():
            prof = p.get("profile") or {}
            if needle in str(prof.get("full_name", "")).lower() or needle in p["patient_id"].lower():
                out.append({"patient_id": p["patient_id"], "full_name": prof.get("full_name"),
                            "age": prof.get("age"), "sex": prof.get("sex")})
        return out[:20]

    @app.post("/api/staff/sessions/{session_id}/assign")
    def staff_assign(session_id: str, body: AssignBody, who: str = Depends(staff)):
        a = consultations.assign(session_id, body.doctor_id, who)
        audit.record(js, "consultation.assign", actor=who, target=session_id, doctor=body.doctor_id or "none")
        return {"session_id": session_id, "doctor_id": a["doctor_id"], "status": a["status"]}

    @app.get("/api/staff/categories", dependencies=[Depends(staff)])
    def staff_categories():
        labels = records.category_labels()
        return [{"key": c, "label": labels.get(c, c)} for c in records.categories()]

    @app.post("/api/staff/sessions", status_code=201)
    def staff_new(body: NewSessionBody, who: str = Depends(staff)):
        if body.patient_id:
            profile, source = None, "registry"
        elif body.profile == "synthetic":
            profile, source = records.synthetic_profile(body.category), "synthetic"
        elif isinstance(body.profile, dict):
            profile, source = body.profile, "clinic"
        elif body.profile is None:
            profile, source = None, "none"
        else:
            raise ApiError(422, "bad_profile", "profile doit valoir \"synthetic\", un objet patient ou null.")
        token, s = consultations.create(body.category, profile, source, body.consent_reference,
                                        patient_id=body.patient_id, doctor_id=body.doctor_id, by=who)
        audit.record(js, "consultation.create", actor=who, target=s["id"])
        path = f"/q/{token}"
        return {"session_id": s["id"], "token": token, "path": path, "url": (public_url.rstrip("/") + path) if public_url else path,
                "expires_at": s["token_expires_at"], "category": s["category"], "profile_source": source}

    @app.get("/api/staff/sessions", dependencies=[Depends(staff)])
    def staff_desk():
        return consultations.desk()

    @app.get("/api/staff/sessions/{session_id}", dependencies=[Depends(staff)])
    def staff_session(session_id: str):
        s = consultations.store.session(session_id)
        if not s:
            raise ApiError(404, "not_found", "Session inconnue.")
        # reception sees where the patient is, never what they said
        return {"state": s["state"], "record_id": s["record_id"], "closing": (s["closing"] or {}).get("type"),
                "record_valid": s["record"] is not None and not s["record_errors"], "called_at": s["called_at"]}

    @app.post("/api/staff/sessions/{session_id}/called")
    def staff_called(session_id: str, who: str = Depends(staff)):
        s = consultations.call_in(session_id, who)
        audit.record(js, "queue.call", actor=who, target=session_id)
        return {"session_id": s["id"], "called_at": s["called_at"]}

    if health:
        @app.get("/api/health")
        def health_check():
            return {"ok": True, "engine": consultations.engine.name, "development": consultations.engine.development}
