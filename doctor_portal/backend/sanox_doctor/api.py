"""
Doctor API. Every route below /api (except login and the intake key route) requires a doctor's session, and every
route that names a consultation or a patient checks, on the server, that it is assigned / linked to that doctor
(sanox_core.care). Anything else answers 404, the same as a record that does not exist, so identifiers cannot be
probed.
"""

import os
import secrets
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from sanox_core import audit, care
from sanox_core.accounts import Accounts, AuthError, SESSION_HOURS, public

from . import intake, paths, pdf, reports
from .gemma import GemmaService, chat_from_env
from .store import Store

import report_generator as rg

COOKIE = "sanox_doctor"


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class ReviewPatch(BaseModel):
    rev: int
    changes: Dict[str, Any]


class RevIn(BaseModel):
    rev: int


def router(store: Store, gemma: GemmaService, accounts: Accounts, *, ingest_key: Optional[str] = None,
           secure_cookies: bool = False) -> APIRouter:
    api = APIRouter()
    ctx = reports.context()
    js = store.js

    def doctor(request: Request) -> Dict[str, Any]:
        user = accounts.user_for(request.cookies.get(COOKIE))
        if not user:
            raise HTTPException(401, "Session expirée. Reconnectez-vous.")
        if user["role"] != "doctor":
            raise HTTPException(403, "Cet espace est réservé aux médecins.")
        return user

    def own(record_id: str, me) -> Dict[str, Any]:
        row = store.consultation(record_id)
        if not row or row["doctor_id"] != me["id"]:
            audit.record(js, "consultation.read", actor=me["id"], target=record_id, outcome="denied")
            raise HTTPException(404, "Consultation introuvable.")
        return row

    def me_out(me) -> Dict[str, Any]:
        return {**public(me), "specialty_label": ctx.category_label(me["specialty"])}

    def review_out(row) -> Dict[str, Any]:
        return {"state": row["review_state"], "rev": row["rev"], "version": row["version"],
                "data": row["review_data"] or {}, "seen_at": row["seen_at"]}

    # --- auth -------------------------------------------------------------------------------------------
    @api.post("/api/auth/login")
    def login(body: LoginIn, response: Response):
        try:
            token, user = accounts.login(body.email, body.password)
        except AuthError as exc:
            audit.record(js, "auth.login", actor=None, outcome="denied", app="doctor")
            raise HTTPException(exc.status, exc.message)
        if user["role"] != "doctor":
            accounts.logout(token)
            raise HTTPException(403, "Cet espace est réservé aux médecins.")
        audit.record(js, "auth.login", actor=user["id"], app="doctor")
        response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=secure_cookies,
                            max_age=SESSION_HOURS * 3600, path="/")
        return me_out(user)

    @api.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        token = request.cookies.get(COOKIE)
        user = accounts.user_for(token)
        accounts.logout(token)
        if user:
            audit.record(js, "auth.logout", actor=user["id"], app="doctor")
        response.delete_cookie(COOKIE, path="/")

    @api.get("/api/me")
    def me(me=Depends(doctor)):
        return {**me_out(me), "preferences": store.preferences(me["id"])}

    @api.put("/api/me/preferences")
    def save_preferences(body: Dict[str, Any] = Body(...), me=Depends(doctor)):
        prefs = store.preferences(me["id"])
        if "section_order" in body:
            prefs["section_order"] = [s for s in body["section_order"] or [] if s in rg.SECTION_TITLES]
        prefs.pop("exam_defaults", None)  # retired setting
        if "expand_abbreviations" in body:
            prefs["expand_abbreviations"] = bool(body["expand_abbreviations"])
        store.save_preferences(me["id"], prefs)
        return prefs

    # --- queue and history ------------------------------------------------------------------------------
    def items(me, patient_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return [reports.queue_item(row, reports.report_for(row, ctx)) for row in store.consultations_for(me["id"], patient_id)]

    def urgent(item) -> bool:
        return item["flags"]["warning_sign"] > 0 or item["closing_type"] == "escalated"

    def waiting_line(all_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Waiting patients: a reported warning sign goes first, then arrival order."""
        rows = [i for i in all_items if i["queue_state"] == "waiting"]
        return sorted(rows, key=lambda i: (not urgent(i), i["arrived_at"]))

    @api.get("/api/queue")
    def queue(me=Depends(doctor)):
        all_items = items(me)
        rows = waiting_line(all_items) + [i for i in all_items if i["queue_state"] == "called"]
        return {"items": rows, "waiting": sum(1 for i in rows if i["queue_state"] == "waiting"),
                "called": next((i for i in rows if i["queue_state"] == "called"), None)}

    @api.post("/api/queue/call-next")
    def call_next(me=Depends(doctor)):
        line = waiting_line(items(me))
        if not line:
            raise HTTPException(409, "Aucun patient en attente.")
        row = own(line[0]["record_id"], me)
        store.call(row["consultation_id"], me["id"])
        audit.record(js, "queue.call", actor=me["id"], target=row["record_id"])
        return {"record_id": row["record_id"], "ticket": row["ticket"]}

    @api.get("/api/consultations")
    def consultations(q: str = "", status: str = "all", me=Depends(doctor)):
        out = items(me)
        needle = q.strip().lower()
        if needle:
            out = [i for i in out if needle in i["ticket"].lower() or needle in i["record_id"].lower()
                   or needle in (i["headline"] or "").lower() or needle in (i.get("patient_name") or "").lower()
                   or needle in (i.get("patient_id") or "").lower()]
        if status == "to_sign":
            out = [i for i in out if i["review_state"] != "signed"]
        elif status == "unseen":
            out = [i for i in out if i["review_state"] == "new"]
        elif status == "urgent":
            out = [i for i in out if urgent(i)]
        elif status in ("completed", "incomplete", "escalated", "abandoned"):  # how the interview ended
            out = [i for i in out if i["closing_type"] == status]
        elif status == "signed":  # the doctor's review, a separate axis from how the interview ended
            out = [i for i in out if i["review_state"] == "signed"]
        return {"items": sorted(out, key=lambda i: i["arrived_at"], reverse=True)}

    # --- my patients ------------------------------------------------------------------------------------
    @api.get("/api/patients")
    def my_patients(q: str = "", me=Depends(doctor)):
        with js.tx() as t:
            ids = care.patients_of(t, me["id"])
            registry = t.doc(care.PATIENTS, {})
        counts: Dict[str, List[Dict[str, Any]]] = {}
        for row in store.consultations_for(me["id"]):
            counts.setdefault(row["patient_id"], []).append(row)
        out = []
        for pid in ids:
            p = (registry.get(pid) or {}).get("profile") or {}
            visits = counts.get(pid, [])
            out.append({"patient_id": pid, "full_name": p.get("full_name"), "age": p.get("age"), "sex": p.get("sex"),
                        "consultations": len(visits), "last_at": max((v["arrived_at"] for v in visits), default=None)})
        needle = q.strip().lower()
        if needle:
            out = [p for p in out if needle in (p["full_name"] or "").lower() or needle in p["patient_id"].lower()]
        return {"items": sorted(out, key=lambda p: p["last_at"] or "", reverse=True)}

    @api.get("/api/patients/{patient_id}")
    def my_patient(patient_id: str, me=Depends(doctor)):
        with js.tx() as t:
            allowed = care.doctor_can_read_patient(t, me["id"], patient_id)
            entry = t.doc(care.PATIENTS, {}).get(patient_id)
        if not allowed or not entry:
            audit.record(js, "patient.read", actor=me["id"], target=patient_id, outcome="denied")
            raise HTTPException(404, "Patient introuvable.")
        audit.record(js, "patient.read", actor=me["id"], target=patient_id)
        return {"patient_id": patient_id, "profile": entry["profile"],
                "consultations": sorted(items(me, patient_id), key=lambda i: i["arrived_at"], reverse=True)}

    # --- one report -------------------------------------------------------------------------------------
    @api.get("/api/reports/{record_id}")
    def get_report(record_id: str, me=Depends(doctor)):
        row = own(record_id, me)
        audit.record(js, "consultation.read", actor=me["id"], target=record_id)
        return {
            "ticket": row["ticket"],
            "arrived_at": row["arrived_at"],
            "queue_state": row["queue_state"],
            "patient_id": row["patient_id"],
            "report": reports.report_for(row, ctx),
            "review": review_out(row),
            "versions": store.versions(record_id),
            "preferences": store.preferences(me["id"]),
        }

    @api.get("/api/reports/{record_id}/interview")
    def get_interview(record_id: str, me=Depends(doctor)):
        """The patient's own words, as written, next to what was extracted from them. Kept apart from the brief:
        the doctor opens it on purpose, and the opening is audited."""
        row = own(record_id, me)
        audit.record(js, "interview.read", actor=me["id"], target=record_id)
        record = row["record"]
        live = store.interview(row["consultation_id"])
        messages = [m for m in live.get("messages", []) if m.get("author") == "patient"]
        return {
            "record_id": record_id,
            "language": record["conversation"].get("language"),
            "closing": record["conversation"].get("closing"),
            "exchanges": [{"n": e["n"], "question": e["question"]["text"], "asks": e["question"].get("asks"),
                           "answer": e["answer"]["text"], "extracted": e["answer"].get("extracted", [])}
                          for e in record["conversation"]["exchanges"]],
            "waiting_room": [{"n": m["n"], "kind": m["kind"], "text": m["text"], "at": m.get("created_at")} for m in messages],
            "record_source": record["meta"].get("source"),
        }

    @api.patch("/api/reports/{record_id}/review")
    def patch_review(record_id: str, body: ReviewPatch, me=Depends(doctor)):
        row = own(record_id, me)
        if row["review_state"] == "signed":
            raise HTTPException(423, "Ce brief est signé. Rouvrez-le pour le modifier.")
        current = row["review_data"] or {}
        merged = {**current}
        for key, value in body.changes.items():
            if key not in reports.REVIEW_KEYS:
                continue
            if key in ("edits", "abbreviation_choices"):
                merged[key] = {**(current.get(key) or {}), **(value or {})}
                merged[key] = {k: v for k, v in merged[key].items() if v not in (None, "")}
            else:
                merged[key] = value
        clean = reports.clean_review(merged, reports.report_for(row, ctx))
        rev = store.update_review(record_id, body.rev, clean)
        if rev is None:
            raise HTTPException(409, "Le brief a été modifié ailleurs. Rechargez la page.")
        if row["review_state"] == "new":
            store.mark_seen(record_id, me["id"])
        audit.record(js, "review.edit", actor=me["id"], target=record_id, fields=sorted(body.changes))
        return {"rev": rev, "data": clean}

    @api.post("/api/reports/{record_id}/seen")
    def seen(record_id: str, me=Depends(doctor)):
        own(record_id, me)
        store.mark_seen(record_id, me["id"])
        return review_out(store.consultation(record_id))

    @api.post("/api/reports/{record_id}/sign")
    def sign(record_id: str, body: RevIn, me=Depends(doctor)):
        row = own(record_id, me)
        review = row["review_data"] or {}
        report = reports.report_for(row, ctx)
        pending = reports.unresolved_abbreviations(report, review, ctx)
        if pending:
            raise HTTPException(422, {"message": "Précisez le sens des abréviations ambiguës avant de signer.",
                                      "abbreviations": pending})
        final = reports.signed_report(report, review, ctx)
        final["signed_by"] = me["name"]
        done = store.sign(record_id, body.rev, me["id"], final)
        if done is None:
            raise HTTPException(409, "Le brief a changé ou est déjà signé. Rechargez la page.")
        audit.record(js, "review.sign", actor=me["id"], target=record_id, version=done["version"])
        return {**done, "state": "signed"}

    @api.post("/api/reports/{record_id}/reopen")
    def reopen(record_id: str, me=Depends(doctor)):
        own(record_id, me)
        rev = store.reopen(record_id)
        if rev is None:
            raise HTTPException(409, "Ce brief n'est pas signé.")
        audit.record(js, "review.reopen", actor=me["id"], target=record_id)
        return {"rev": rev, "state": "seen"}

    @api.get("/api/reports/{record_id}/versions/{version}")
    def get_version(record_id: str, version: int, me=Depends(doctor)):
        own(record_id, me)
        row = store.version(record_id, version)
        if not row:
            raise HTTPException(404, "Version introuvable.")
        return {"version": row["version"], "signed_at": row["signed_at"], "signed_by": row["signed_by_name"],
                "report": row["report"]}

    @api.get("/api/reports/{record_id}/export.pdf")
    def export_pdf(record_id: str, me=Depends(doctor)):
        row = own(record_id, me)
        source = brief_tex(row)
        try:
            data = pdf.compile_pdf(source)
        except pdf.LatexUnavailable as exc:
            raise HTTPException(503, str(exc))
        except pdf.LatexFailed:
            raise HTTPException(500, "La mise en page du PDF a échoué.")
        audit.record(js, "review.export_pdf", actor=me["id"], target=record_id)
        return Response(data, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="brief-{row["ticket"]}.pdf"'})

    def brief_tex(row) -> str:
        """A signed brief is exported exactly as signed; otherwise the current draft, marked as such."""
        signed = None
        if row["review_state"] == "signed" and row["version"]:
            v = store.version(row["record_id"], row["version"])
            report = v["report"]
            signed = {"by": v["signed_by_name"], "at": v["signed_at"], "version": v["version"]}
        else:
            report = rg.apply_review(reports.report_for(row, ctx), row["review_data"] or {})
        return pdf.render_tex(report, ticket=row["ticket"], arrived_at=row["arrived_at"], signed=signed)

    @api.get("/api/abbreviations")
    def abbreviations(me=Depends(doctor)):
        return {"entries": ctx.abbreviations.as_dictionary()}

    # --- intake from another system (the SanoX patient app hands records over in-process) -----------------
    @api.post("/api/records", status_code=201)
    def ingest(record: Dict[str, Any] = Body(...), x_sanox_ingest_key: Optional[str] = Header(None)):
        if not ingest_key or not x_sanox_ingest_key or not secrets.compare_digest(x_sanox_ingest_key, ingest_key):
            raise HTTPException(403, "Clé d'intégration manquante ou invalide.")
        missing = [k for k in ("category", "meta", "patient", "conversation") if k not in record]
        if missing:
            raise HTTPException(422, f"Dossier incomplet : {', '.join(missing)}.")
        if record["category"] not in ctx.config.get("x-categories", {}):
            raise HTTPException(422, f"Spécialité inconnue : {record['category']}.")
        if not (record.get("meta") or {}).get("record_id"):
            raise HTTPException(422, "meta.record_id manquant.")
        if store.consultation(record["meta"]["record_id"]):
            raise HTTPException(409, "Ce dossier a déjà été reçu.")
        headline, issues, summary = intake.prepare(record, gemma, ctx)
        if summary is not None:
            record["summary_fr"] = summary
        else:
            record.pop("summary_fr", None)
        created = store.add_consultation(record, headline, issues)
        audit.record(js, "record.ingest", actor="integration", target=created["record_id"], doctor=created["doctor_id"])
        return {**created, "summary_status": "ready" if record.get("summary_fr") else "pending",
                "summary_issues": issues, "headline": headline}

    return api


def create_app(store: Store, gemma: Optional[GemmaService] = None, ingest_key: Optional[str] = None,
               secure_cookies: bool = False, accounts: Optional[Accounts] = None) -> FastAPI:
    """Stand-alone app for the tests. The running system mounts `router` in sanox_server.app."""
    app = FastAPI(title="SanoX · espace médecin", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.include_router(router(store, gemma or GemmaService(chat_from_env()), accounts or Accounts(store.js),
                              ingest_key=ingest_key if ingest_key is not None else os.environ.get("SANOX_INGEST_KEY"),
                              secure_cookies=secure_cookies))
    return app
