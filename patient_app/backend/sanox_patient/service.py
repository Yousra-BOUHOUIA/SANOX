"""
Consultation sessions: QR entry, consent, identity, interview turns, closing and record assembly.

Session lifecycle
  new ──claim(QR)──▶ welcome ──consent──▶ identity ──confirm/complete──▶ interview ──engine closes──▶ closed
                        │  └─declines──▶ declined            └─not me──▶ wrong_patient     ├─patient stops──▶ closed (incomplete)
                        └─idle past session TTL──▶ expired                                 └─idle──▶ closed (abandoned)
A QR token is single-use: once claimed, only the browser holding the session cookie can reopen it.
Closing the page never completes anything: an interview left idle is closed as "abandoned".
"""

import hashlib
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from sanox_core import care, ids
from sanox_core.care import CareError

from . import choices, clinic, records
from .engine import EngineUnavailable, InterviewContext, InterviewEngine
from .store import Store

CONSENT_VERSION = "2026-12-dev-1"
MAX_ANSWER_CHARS = 2000

# After the interview the patient may keep writing while waiting: only these closings open the waiting room.
WAITING_CLOSINGS = ("completed", "incomplete", "abandoned")


def _minutes_per_patient() -> Tuple[int, int]:
    lo, _, hi = os.environ.get("SANOX_MINUTES_PER_PATIENT", "10-20").partition("-")
    return int(lo), int(hi or lo)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Settings:
    qr_ttl: timedelta = timedelta(minutes=int(os.environ.get("SANOX_QR_TTL_MIN", "240")))
    session_ttl: timedelta = timedelta(minutes=int(os.environ.get("SANOX_SESSION_TTL_MIN", "480")))
    abandon_after: timedelta = timedelta(minutes=int(os.environ.get("SANOX_ABANDON_MIN", "30")))
    staff_key: Optional[str] = os.environ.get("SANOX_STAFF_KEY") or None
    minutes_per_patient: Tuple[int, int] = field(default_factory=_minutes_per_patient)  # wait estimate, per patient ahead
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds")


class Consultations:
    def __init__(self, store: Store, engine: InterviewEngine, settings: Optional[Settings] = None,
                 on_queued: Optional[Callable[[str], None]] = None):
        self.store, self.engine, self.settings = store, engine, settings or Settings()
        self.on_queued = on_queued  # the doctor side's intake (headline, summary checks), wired by sanox_server

    def now(self) -> datetime:
        return self.settings.clock()

    # ------------------------------------------------------------------ staff (development reception)
    def create(self, category: str, profile: Optional[Dict[str, Any]], profile_source: str,
               consent_reference: Optional[str] = None, *, patient_id: Optional[str] = None,
               doctor_id: Optional[str] = None, by: str = "staff") -> Tuple[str, Dict[str, Any]]:
        """Opens a consultation for a registered patient (`patient_id`), a given profile, or nobody yet (the patient
        fills in the identity form). The consultation is assigned to a doctor straight away (sanox_core.care)."""
        if category not in records.categories():
            raise ApiError(422, "bad_category", f"Spécialité inconnue : {category}")
        if patient_id:
            registered = self.store.js.read(care.PATIENTS, {}).get(patient_id)
            if not registered:
                raise ApiError(404, "unknown_patient", "Patient inconnu.")
            profile, profile_source = registered["profile"], registered.get("source", profile_source)
        if profile:
            errors = records.validate_profile(records.complete_profile(profile, profile.get("patient_id") or "P-000"))
            if errors:
                raise ApiError(422, "bad_profile", "; ".join(errors[:5]))
        token, now = secrets.token_urlsafe(32), self.now()
        sid = str(uuid.uuid4())
        try:
            with self.store.tx() as tx:
                pid = None
                if profile and profile.get("patient_id"):
                    pid = care.upsert_patient(tx, profile, profile_source)
                self.store.insert_session({
                    "id": sid, "token_hash": _hash(token), "token_expires_at": _iso(now + self.settings.qr_ttl),
                    "category": category, "profile": profile or {}, "profile_source": profile_source, "patient_id": pid,
                    "consent_reference": consent_reference, "state": "new", "engine": self.engine.name, "ui_language": "ar",
                    "created_at": _iso(now), "last_activity_at": _iso(now)}, tx=tx)
                chosen, method = care.choose_doctor(tx, category, pid, doctor_id)
                care.assign(tx, sid, chosen, by=by, method=method)
        except CareError as exc:
            raise ApiError(exc.status, exc.code, exc.message)
        return token, self.store.session(sid)

    def start_visit(self, patient_id: str, doctor_id: str) -> Tuple[Dict[str, Any], Optional[str]]:
        """A signed-in patient starts today's consultation with the doctor they came to see.
        Returns (session, cookie value). An unfinished visit of today with that doctor is resumed instead."""
        self.sweep()
        doctor = self.store.js.read(care.USERS, {}).get(doctor_id)
        if not doctor or doctor.get("role") != "doctor" or not doctor.get("active", True):
            raise ApiError(422, "bad_doctor", "Médecin inconnu.")
        today = _iso(self.now())[:10]
        with self.store.tx() as tx:
            cons = tx.doc(care.CONSULTATIONS, {})
            for cid, c in sorted(cons.items(), key=lambda kv: kv[1]["created_at"], reverse=True):
                if c.get("patient_id") == patient_id and c["created_at"][:10] == today and c.get("profile_source") == "account"                         and care.assignment(tx, cid).get("doctor_id") == doctor_id and c["state"] not in care.CLOSED_OUT                         and not c.get("called_at"):
                    secret = secrets.token_urlsafe(32)
                    self.store.update(tx, cid, secret_hash=_hash(secret), last_activity_at=_iso(self.now()))
                    return self.store.session(cid), f"{cid}.{secret}"
        _, s = self.create(doctor["specialty"], None, "account", patient_id=patient_id, doctor_id=doctor_id, by=patient_id)
        secret = secrets.token_urlsafe(32)
        with self.store.tx() as tx:
            self.store.update(tx, s["id"], profile_source="account", claimed_at=_iso(self.now()), token_hash=None,
                              secret_hash=_hash(secret), state="welcome", last_activity_at=_iso(self.now()))
        return self.store.session(s["id"]), f"{s['id']}.{secret}"

    # ------------------------------------------------------------------ entry
    def claim(self, token: str, cookie: Optional[str]) -> Tuple[Dict[str, Any], Optional[str]]:
        """Returns (session, new cookie value or None when the browser already holds it)."""
        self.sweep()
        s = self.store.session_by_token(_hash(token or ""))
        if not s:
            raise ApiError(404, "qr_invalid", "Ce code QR n'est pas reconnu.")
        if s["claimed_at"]:
            if self._cookie_matches(s, cookie):
                return self._touch(s), None
            raise ApiError(409, "qr_used", "Ce code QR a déjà été utilisé sur un autre téléphone.")
        if self.now() > datetime.fromisoformat(s["token_expires_at"]):
            raise ApiError(410, "qr_expired", "Ce code QR a expiré.")
        secret = secrets.token_urlsafe(32)
        with self.store.tx() as db:
            self.store.update(db, s["id"], claimed_at=_iso(self.now()), secret_hash=_hash(secret), state="welcome",
                              last_activity_at=_iso(self.now()))
        return self.store.session(s["id"]), f"{s['id']}.{secret}"

    def from_cookie(self, cookie: Optional[str]) -> Dict[str, Any]:
        self.sweep()
        sid = (cookie or "").split(".", 1)[0]
        s = self.store.session(sid) if sid else None
        if not s or not self._cookie_matches(s, cookie):
            raise ApiError(401, "no_session", "Aucune consultation ouverte sur ce téléphone.")
        return s

    @staticmethod
    def _cookie_matches(s: Dict[str, Any], cookie: Optional[str]) -> bool:
        if not cookie or "." not in cookie or not s.get("secret_hash"):
            return False
        sid, secret = cookie.split(".", 1)
        return sid == s["id"] and secrets.compare_digest(_hash(secret), s["secret_hash"])

    def _touch(self, s: Dict[str, Any]) -> Dict[str, Any]:
        with self.store.tx() as db:
            self.store.update(db, s["id"], last_activity_at=_iso(self.now()))
        return self.store.session(s["id"])

    # ------------------------------------------------------------------ before the interview
    def consent(self, s: Dict[str, Any], accept: bool, version: str) -> Dict[str, Any]:
        self._expect(s, "welcome")
        if version != CONSENT_VERSION:
            raise ApiError(409, "consent_outdated", "Le texte de consentement a changé. Rechargez la page.")
        now = _iso(self.now())
        with self.store.tx() as db:
            if accept:
                self.store.update(db, s["id"], state="identity", consent_version=version, consent_at=now, last_activity_at=now)
            else:
                self.store.update(db, s["id"], state="declined", closed_at=now, last_activity_at=now)
        if accept and s["profile_source"] == "account":  # signed in with their own code: nothing to confirm again
            return self.identity(self.store.session(s["id"]), {"confirm": True})
        return self.store.session(s["id"])

    def identity(self, s: Dict[str, Any], body: Dict[str, Any]) -> Dict[str, Any]:
        self._expect(s, "identity")
        now = _iso(self.now())
        if body.get("not_me"):
            with self.store.tx() as db:
                self.store.update(db, s["id"], state="wrong_patient", closed_at=now, last_activity_at=now)
            return self.store.session(s["id"])
        profile = dict(s["profile"])
        gaps = records.identity_gaps(profile)
        if gaps:
            profile.update(self._identity_form(body, gaps))
        elif not body.get("confirm"):
            raise ApiError(422, "confirm_required", "Confirmez qu'il s'agit bien de vous.")
        with self.store.tx() as db:
            number = self.store.next_record_number(db, s["id"])
            profile = records.complete_profile(profile, profile.get("patient_id") or f"P-{500000 + number}")
            errors = records.validate_profile(profile)
            if errors:
                raise ApiError(422, "bad_identity", "; ".join(errors[:3]))
            pid = care.upsert_patient(db, profile, s["profile_source"] if s["profile_source"] != "none" else "self_reported")
            self.store.update(db, s["id"], profile=profile, patient_id=pid, state="interview", identity_at=now,
                              last_activity_at=now, record_id=f"REC-{500000 + number}")
            care.patient_known(db, s["id"], pid)
        return self._advance(self.store.session(s["id"]))

    @staticmethod
    def _identity_form(body: Dict[str, Any], gaps: List[str]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if "full_name" in gaps:
            name = " ".join(str(body.get("full_name") or "").split())[:120]
            if len(name) < 2:
                raise ApiError(422, "bad_identity", "Indiquez votre prénom et votre nom.")
            out["full_name"] = name
        sex = body.get("sex") if "sex" in gaps else None
        if "sex" in gaps:
            if sex not in ("female", "male"):
                raise ApiError(422, "bad_identity", "Indiquez votre sexe.")
            out["sex"] = sex
        if "age" in gaps:
            try:
                age = int(body.get("age"))
            except (TypeError, ValueError):
                raise ApiError(422, "bad_identity", "Indiquez votre âge en années.")
            if not 0 <= age <= 120:
                raise ApiError(422, "bad_identity", "Indiquez votre âge en années.")
            out["age"] = age
        if "female_profile" in gaps or sex == "female":
            fp = body.get("female_profile") or {}
            if fp.get("cycle") not in ("regular", "irregular", "absent", "unknown") or not isinstance(fp.get("menopause"), bool) \
                    or fp.get("pregnancy") not in ("not_pregnant", "suspected", "confirmed", "unknown"):
                raise ApiError(422, "bad_identity", "Répondez aux trois questions sur le cycle, la ménopause et la grossesse.")
            out["female_profile"] = {"cycle": fp["cycle"], "menopause": fp["menopause"], "pregnancy": {"status": fp["pregnancy"]}}
        return out

    # ------------------------------------------------------------------ interview
    def context(self, s: Dict[str, Any]) -> InterviewContext:
        exchanges = [{"n": e["n"], "question": e["question"], "answer": e["answer"]} for e in self.store.exchanges(s["id"])]
        return InterviewContext(category=s["category"], profile=s["profile"], exchanges=exchanges, ui_language=s["ui_language"])

    def _advance(self, s: Dict[str, Any]) -> Dict[str, Any]:
        """Asks the engine for the next step. On engine failure the session keeps its answers and waits for a retry."""
        try:
            step = self.engine.next_step(self.context(s))
        except EngineUnavailable:
            with self.store.tx() as db:
                self.store.update(db, s["id"], current_question=None)
            raise ApiError(503, "interview_unavailable", "L'entretien est momentanément indisponible. Vos réponses sont enregistrées.")
        if "closing" in step:
            return self._close(s, step["closing"])
        with self.store.tx() as db:
            self.store.update(db, s["id"], current_question=step["question"], last_activity_at=_iso(self.now()))
        return self.store.session(s["id"])

    def retry(self, s: Dict[str, Any]) -> Dict[str, Any]:
        self._expect(s, "interview")
        return s if s["current_question"] else self._advance(s)

    def answer(self, s: Dict[str, Any], client_msg_id: str, text: str, action: str) -> Dict[str, Any]:
        if self.store.seen_message(s["id"], client_msg_id):
            return s  # duplicate submission (double tap, network retry): already recorded once
        self._expect(s, "interview")
        question = s["current_question"]
        if not question:
            raise ApiError(409, "no_question", "Aucune question en attente.")
        text = self._clean(text, action)
        status = {"answer": "answered", "refuse": "refused", "skip": "skipped"}[action]
        try:
            ans = self.engine.read_answer(self.context(s), question, text, status)
        except EngineUnavailable:
            raise ApiError(503, "interview_unavailable", "Votre réponse n'a pas pu être lue. Réessayez dans un instant.")
        ans["text"] = text  # the patient's words are stored exactly as written, whatever the engine returns
        with self.store.tx() as db:
            n = len(self.store.exchanges(s["id"])) + 1
            self.store.add_exchange(db, s["id"], n, question, ans, client_msg_id, _iso(self.now()))
            self.store.update(db, s["id"], current_question=None, last_activity_at=_iso(self.now()))
        return self._advance(self.store.session(s["id"]))

    def revise(self, s: Dict[str, Any], n: int, client_msg_id: str, text: str) -> Dict[str, Any]:
        """Correcting is allowed for the latest answer only, while the interview is open: later questions may depend on it."""
        if self.store.seen_message(s["id"], client_msg_id):
            return s
        self._expect(s, "interview")
        exchanges = self.store.exchanges(s["id"])
        if not exchanges or exchanges[-1]["n"] != n:
            raise ApiError(409, "revise_not_allowed", "Seule la dernière réponse peut être corrigée.")
        text = self._clean(text, "answer")
        ctx = self.context(s)
        ctx.exchanges = ctx.exchanges[:-1]
        try:
            ans = self.engine.read_answer(ctx, exchanges[-1]["question"], text, "answered")
        except EngineUnavailable:
            raise ApiError(503, "interview_unavailable", "La correction n'a pas pu être lue. Réessayez dans un instant.")
        ans["text"] = text
        with self.store.tx() as db:
            self.store.replace_answer(db, s["id"], n, ans, client_msg_id)
            self.store.update(db, s["id"], current_question=None, last_activity_at=_iso(self.now()))
        return self._advance(self.store.session(s["id"]))

    def stop(self, s: Dict[str, Any]) -> Dict[str, Any]:
        if s["state"] == "closed":
            return s
        self._expect(s, "interview")
        return self._close(s, self._engine_closing(s, "incomplete", "patient_discontinued"))

    @staticmethod
    def _clean(text: str, action: str) -> str:
        text = (text or "").replace("\r\n", "\n").strip()
        if not text:
            raise ApiError(422, "empty_answer", "Écrivez une réponse avant d'envoyer.")
        if len(text) > MAX_ANSWER_CHARS:
            raise ApiError(422, "answer_too_long", f"Votre réponse dépasse {MAX_ANSWER_CHARS} caractères.")
        return text

    # ------------------------------------------------------------------ waiting room
    def message(self, s: Dict[str, Any], client_msg_id: str, text: str) -> Dict[str, Any]:
        """A message written while waiting. Practical questions get the clinic sheet's own sentence; everything else
        (health, treatment, anything unclear) is passed to the doctor. SanoX itself never answers."""
        self._expect(s, "closed")
        if (s["closing"] or {}).get("type") not in WAITING_CLOSINGS:
            raise ApiError(409, "messages_closed", "Les messages ne sont pas ouverts pour cette consultation.")
        if self.store.chat_seen(s["id"], client_msg_id):
            return s
        text = self._clean(text, "answer")
        sheet = clinic.sheet()
        try:
            route = self.engine.route_message(self.context(s), text, list(sheet))
        except EngineUnavailable:
            route = {"kind": "for_doctor"}  # safe default: a person will read it
        patient = {"author": "patient", "kind": route.get("kind", "for_doctor"), "topic": route.get("topic"),
                   "text": text, "client_msg_id": client_msg_id}
        if route.get("red_flag"):
            patient["kind"], reply = "for_doctor", {"author": "sanox", "kind": "urgent"}
        elif patient["kind"] == "practical" and route.get("topic") in sheet:
            reply = {"author": "sanox", "kind": "clinic_answer", "topic": route["topic"], "text": sheet[route["topic"]]}
        else:
            patient["kind"], patient["topic"], reply = "for_doctor", None, {"author": "sanox", "kind": "forwarded"}
        now = _iso(self.now())
        with self.store.tx() as db:
            if not self.store.chat_seen(s["id"], client_msg_id):
                self.store.add_messages(db, s["id"], [patient, reply], now)
                self.store.update(db, s["id"], last_activity_at=now)
        return self.store.session(s["id"])

    def desk(self) -> List[Dict[str, Any]]:
        """Reception's view of the day: who arrived, where each patient is, and who is waiting to be called in."""
        self.sweep()
        labels = records.category_labels()
        out = []
        with self.store.tx() as tx:
            users = tx.doc(care.USERS, {})
            assigned = {cid: care.assignment(tx, cid) for cid in tx.doc(care.CONSULTATIONS, {})}
        for s in self.store.day(_iso(self.now())[:10]):
            profile = s["profile"] or {}
            a = assigned.get(s["id"]) or {}
            doctor = users.get(a.get("doctor_id") or "")
            out.append({
                "doctor_id": a.get("doctor_id"), "doctor_name": doctor["name"] if doctor else None,
                "patient_id": s.get("patient_id"), "ticket": s.get("ticket"),
                "session_id": s["id"], "category": s["category"], "category_label": labels.get(s["category"], s["category"]),
                "full_name": str(profile.get("full_name") or "").strip() or None, "age": profile.get("age"),
                "sex": profile.get("sex"), "state": s["state"], "closing": (s["closing"] or {}).get("type"),
                "created_at": s["created_at"], "called_at": s["called_at"],
                "doctor_messages": self.store.doctor_messages(s["id"]),
            })
        return out

    def call_in(self, session_id: str, by: str = "staff") -> Dict[str, Any]:
        """Reception or the doctor: the patient has been called into the consultation room."""
        try:
            with self.store.tx() as tx:
                care.call_in(tx, session_id, by)
        except CareError as exc:
            raise ApiError(exc.status, exc.code, exc.message)
        return self.store.session(session_id)

    def assign(self, session_id: str, doctor_id: Optional[str], by: str) -> Dict[str, Any]:
        """Reception assigns or reassigns a consultation (doctor_id None = back to unassigned)."""
        try:
            with self.store.tx() as tx:
                return care.assign(tx, session_id, doctor_id, by=by, method="reception" if doctor_id else "unassigned")
        except CareError as exc:
            raise ApiError(exc.status, exc.code, exc.message)

    # ------------------------------------------------------------------ closing
    def _engine_closing(self, s: Dict[str, Any], closing_type: str, reason: Optional[str]) -> Dict[str, Any]:
        try:
            return self.engine.close(self.context(s), closing_type, reason)
        except EngineUnavailable:
            # A technical event, not a clinical decision: the app may close it on its own, with neutral wording.
            closing = {"type": closing_type, "text": "L'entretien s'est arrêté avant la fin."}
            if closing_type == "incomplete":
                closing["incomplete_reason"] = reason or "technical_issue"
            return closing

    def _close(self, s: Dict[str, Any], closing: Dict[str, Any]) -> Dict[str, Any]:
        ctx = self.context(s)
        record, errors, summary = None, [], None
        try:
            summary = self.engine.summarize(ctx, closing)
        except EngineUnavailable:
            errors = ["summary_fr en attente : moteur indisponible à la clôture."]
        if summary is not None:
            record = records.build_record(
                record_id=s["record_id"], category=s["category"], profile=s["profile"], exchanges=ctx.exchanges,
                closing=closing, summary=summary,
                source="synthetic" if (self.engine.development or s["profile_source"] == "synthetic") else "real_consented",
                consent_reference=s["consent_reference"],
                generator=f"SanoX patient app ({self.engine.name} engine)")
            errors = records.validate_record(record)
        if record is None:  # no summary: the record is still handed over, marked as waiting for it
            record = records.build_record(
                record_id=s["record_id"], category=s["category"], profile=s["profile"], exchanges=ctx.exchanges,
                closing=closing, summary=None,
                source="synthetic" if (self.engine.development or s["profile_source"] == "synthetic") else "real_consented",
                consent_reference=s["consent_reference"], generator=f"SanoX patient app ({self.engine.name} engine)")
        now = _iso(self.now())
        with self.store.tx() as db:
            queue = {"queue_state": "waiting", "queued_at": now, "ticket": s.get("ticket") or ids.next_id(db, "ticket", "WI-{:04d}")}
            self.store.update(db, s["id"], state="closed", closing=closing, summary=summary, record=record,
                              record_errors=errors, current_question=None, closed_at=now, last_activity_at=now, **queue)
        if self.on_queued:
            self.on_queued(s["id"])
        return self.store.session(s["id"])

    def sweep(self) -> None:
        now = self.now()
        for sid in self.store.stale(("interview",), _iso(now - self.settings.abandon_after)):
            s = self.store.session(sid)
            if s and s["state"] == "interview":
                if self.store.exchanges(sid):
                    self._close(s, self._engine_closing(s, "abandoned", None))
                else:  # nothing was said: there is no consultation to hand over
                    with self.store.tx() as db:
                        self.store.update(db, sid, state="expired", current_question=None, closed_at=_iso(now))
        for sid in self.store.stale(("welcome", "identity"), _iso(now - self.settings.session_ttl)):
            with self.store.tx() as db:
                self.store.update(db, sid, state="expired", closed_at=_iso(now))

    @staticmethod
    def _expect(s: Dict[str, Any], state: str) -> None:
        if s["state"] != state:
            raise ApiError(409, "wrong_state", f"Action impossible à cette étape ({s['state']}).")

    # ------------------------------------------------------------------ what the patient's browser may see
    def view(self, s: Dict[str, Any]) -> Dict[str, Any]:
        profile = s["profile"] or {}
        full_name = str(profile.get("full_name") or "").strip()
        exchanges = self.store.exchanges(s["id"]) if s["state"] in ("interview", "closed") else []
        out: Dict[str, Any] = {
            "state": s["state"],
            "ui_language": s["ui_language"],
            "category_label": records.category_labels().get(s["category"], s["category"]),
            "development": bool(self.engine.development or s["profile_source"] == "synthetic"),
            "consent_version": CONSENT_VERSION,
            "signed_in": s["profile_source"] == "account",
        }
        if s["state"] == "identity":
            gaps = records.identity_gaps(profile)
            out["identity"] = {"first_name": full_name.split(" ")[0] if full_name else None,
                               "age": profile.get("age"), "needs": gaps}
        if s["state"] in ("interview", "closed"):
            turns = []
            for e in exchanges:
                rs = e["answer"]["extracted"][0]["response_status"] if e["answer"]["extracted"] else "answered"
                turns.append({"n": e["n"], "question": e["question"]["text"], "answer": e["answer"]["text"],
                              "response_status": rs})
            out["interview"] = {
                "turns": turns,
                "current": ({"text": s["current_question"]["text"], "kind": s["current_question"].get("kind", "question"),
                             "choices": choices.for_question(s["current_question"], s["category"])}
                            if s["current_question"] else None),
                "can_revise": turns[-1]["n"] if turns and s["state"] == "interview" and turns[-1]["response_status"] == "answered" else None,
                "progress": self.engine.progress(self.context(s)) if s["state"] == "interview" else None,
            }
        if s["state"] == "closed" and s["closing"]:
            out["closing"] = {"type": s["closing"]["type"], "text": s["closing"]["text"]}
            if s["closing"]["type"] in WAITING_CLOSINGS:
                ahead = self.store.ahead_of(s)
                lo, hi = self.settings.minutes_per_patient
                with self.store.tx() as tx:
                    doctor = tx.doc(care.USERS, {}).get(care.assignment(tx, s["id"]).get("doctor_id") or "")
                out["waiting"] = {"called": bool(s["called_at"]), "ahead": ahead,
                                  "minutes": [ahead * lo, ahead * hi] if ahead else None,
                                  "doctor": doctor["name"] if doctor else None}
                out["messages"] = [{"n": m["n"], "author": m["author"], "kind": m["kind"], "text": m["text"]}
                                   for m in self.store.messages(s["id"])]
        return out
