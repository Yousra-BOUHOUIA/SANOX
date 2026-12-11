"""
Doctor-side persistence on the shared JSON store (server/sanox_core).

The doctor reads the same consultations the patient side writes: consultations.json (queue state, ticket,
headline), records/<record_id>.json (the schema record, never edited by the doctor), assignments.json (who may
read it). Everything the doctor does lives in reviews/<record_id>.json, with frozen signed versions, so a doctor's
edit never overwrites the record. Preferences are in preferences.json.

Rows returned to the API are plain dicts:
  consultation_id, record_id, ticket, category, arrived_at, queue_state, patient_id, doctor_id,
  record, headline, summary_issues, review_state, rev, version, review_data, seen_at
"""

import copy
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sanox_core import JsonStore, Tx, care, ids, record_file, review_file
from sanox_core.accounts import USERS

CONS = care.CONSULTATIONS
PREFS = "preferences.json"
NEW_REVIEW = {"state": "new", "rev": 0, "data": {}, "seen_at": None, "seen_by": None, "version": 0,
              "updated_at": None, "versions": []}


def new_review() -> Dict[str, Any]:
    return copy.deepcopy(NEW_REVIEW)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, store: JsonStore):
        self.js = store

    # --- doctors (tests and seed; logins go through sanox_core.accounts) -----------------------------------
    def add_doctor(self, email: str, name: str, specialty: str, password_hash: str) -> str:
        with self.js.tx() as t:
            users = t.doc(USERS, {})
            uid = ids.next_id(t, "user", "U-{:04d}")
            users[uid] = {"id": uid, "email": email.strip().lower(), "name": name, "role": "doctor",
                          "specialty": specialty, "active": True, "password_hash": password_hash, "created_at": now_iso()}
            t.changed(USERS)
            return uid

    def doctor(self, doctor_id: str) -> Optional[Dict[str, Any]]:
        return self.js.read(USERS, {}).get(doctor_id)

    # --- consultations -----------------------------------------------------------------------------------
    def add_consultation(self, record: Dict[str, Any], headline: Optional[Dict[str, Any]], issues: List[str],
                         arrived_at: Optional[str] = None, queue_state: str = "waiting", *,
                         doctor_id: Optional[str] = None, source: str = "ingest", by: str = "system") -> Dict[str, Any]:
        """A finished record that did not come through this app's interview (seed data, external intake)."""
        rid = record["meta"]["record_id"]
        at = arrived_at or now_iso()
        with self.js.tx() as t:
            cons = t.doc(CONS, {})
            if any(c.get("record_id") == rid for c in cons.values()):
                raise ValueError(f"{rid} already stored")
            profile = record.get("patient") or {}
            pid = care.upsert_patient(t, profile, record["meta"].get("source", "synthetic")) if profile.get("patient_id") else None
            cid = str(uuid.uuid4())
            t.put(record_file(rid), record)
            t.put(review_file(rid), new_review())
            cons[cid] = {"id": cid, "category": record["category"], "state": "closed", "source": source,
                         "patient_id": pid, "profile": profile, "profile_source": record["meta"].get("source"),
                         "record_id": rid, "closing": record["conversation"].get("closing"), "record_errors": [],
                         "created_at": at, "last_activity_at": at, "closed_at": at, "queued_at": at,
                         "queue_state": queue_state, "called_at": at if queue_state != "waiting" else None,
                         "ticket": ids.next_id(t, "ticket", "WI-{:04d}"), "headline": headline,
                         "summary_issues": issues, "token_hash": None, "secret_hash": None}
            t.changed(CONS)
            chosen, method = care.choose_doctor(t, record["category"], pid, doctor_id)
            care.assign(t, cid, chosen, by=by, method="seed" if source == "seed" and not doctor_id else method)
            return {"record_id": rid, "ticket": cons[cid]["ticket"], "consultation_id": cid, "doctor_id": chosen}

    def set_intake(self, consultation_id: str, *, headline: Dict[str, Any], issues: List[str],
                   summary: Optional[Dict[str, Any]] = None) -> None:
        """Called once a live interview is queued: the doctor-side headline and, if one was generated, summary_fr."""
        with self.js.tx() as t:
            c = t.doc(CONS, {})[consultation_id]
            rec = t.doc(record_file(c["record_id"]))
            if summary is not None:
                rec["summary_fr"] = summary
                t.changed(record_file(c["record_id"]))
            elif "summary_fr" in rec:  # failed the checks: never shown as if it were valid
                del rec["summary_fr"]
                t.changed(record_file(c["record_id"]))
            if t.doc(review_file(c["record_id"])) is None:
                t.put(review_file(c["record_id"]), new_review())
            c["headline"], c["summary_issues"] = headline, issues
            t.changed(CONS)

    def _row(self, t: Tx, cid: str, c: Dict[str, Any]) -> Dict[str, Any]:
        review = t.doc(review_file(c["record_id"])) or new_review()
        return {"consultation_id": cid, "record_id": c["record_id"], "ticket": c.get("ticket") or "—",
                "category": c["category"], "arrived_at": c.get("queued_at") or c["created_at"],
                "queue_state": c.get("queue_state") or "waiting", "patient_id": c.get("patient_id"),
                "doctor_id": care.assignment(t, cid).get("doctor_id"),
                "record": t.doc(record_file(c["record_id"])), "headline": c.get("headline"),
                "summary_issues": c.get("summary_issues") or [], "review_state": review["state"],
                "rev": review["rev"], "version": review["version"], "review_data": review["data"],
                "seen_at": review["seen_at"], "closing_type": (c.get("closing") or {}).get("type")}

    def consultations_for(self, doctor_id: str, patient_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Queued consultations assigned to this doctor (the only ones they may read)."""
        with self.js.tx() as t:
            out = []
            for cid, c in t.doc(CONS, {}).items():
                if not c.get("queued_at") or not care.doctor_can_read_consultation(t, doctor_id, cid):
                    continue
                if patient_id and c.get("patient_id") != patient_id:
                    continue
                out.append(self._row(t, cid, c))
            return sorted(out, key=lambda r: r["arrived_at"])

    def consultation(self, record_id: str) -> Optional[Dict[str, Any]]:
        with self.js.tx() as t:
            for cid, c in t.doc(CONS, {}).items():
                if c.get("record_id") == record_id and c.get("queued_at"):
                    return self._row(t, cid, c)
        return None

    def interview(self, consultation_id: str) -> Dict[str, Any]:
        from sanox_core import interview_file
        return self.js.read(interview_file(consultation_id), {"exchanges": [], "messages": []})

    def call(self, consultation_id: str, doctor_id: str) -> Dict[str, Any]:
        with self.js.tx() as t:
            return care.call_in(t, consultation_id, doctor_id)

    # --- reviews -----------------------------------------------------------------------------------------
    def _review(self, t: Tx, record_id: str) -> Dict[str, Any]:
        r = t.doc(review_file(record_id))
        if r is None:
            r = new_review()
            t.put(review_file(record_id), r)
        return r

    def update_review(self, record_id: str, expected_rev: int, data: Dict[str, Any]) -> Optional[int]:
        """Optimistic write: returns the new rev, or None when someone saved in between."""
        with self.js.tx() as t:
            r = self._review(t, record_id)
            if r["rev"] != expected_rev or r["state"] == "signed":
                return None
            r.update(data=data, rev=r["rev"] + 1, updated_at=now_iso())
            t.changed(review_file(record_id))
            return r["rev"]

    def mark_seen(self, record_id: str, doctor_id: str) -> None:
        with self.js.tx() as t:
            r = self._review(t, record_id)
            if r["state"] == "new":
                r["state"] = "seen"
            r["seen_at"] = r["seen_at"] or now_iso()
            r["seen_by"] = r["seen_by"] or doctor_id
            t.changed(review_file(record_id))

    def sign(self, record_id: str, expected_rev: int, doctor_id: str, report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self.js.tx() as t:
            r = self._review(t, record_id)
            if r["rev"] != expected_rev or r["state"] == "signed":
                return None
            signed_at = now_iso()
            r["version"] += 1
            r["versions"].append({"version": r["version"], "signed_by": doctor_id, "signed_at": signed_at, "report": report})
            r.update(state="signed", rev=r["rev"] + 1, seen_at=r["seen_at"] or signed_at,
                     seen_by=r["seen_by"] or doctor_id, updated_at=signed_at)
            t.changed(review_file(record_id))
            return {"version": r["version"], "signed_at": signed_at, "rev": r["rev"]}

    def reopen(self, record_id: str) -> Optional[int]:
        with self.js.tx() as t:
            r = self._review(t, record_id)
            if r["state"] != "signed":
                return None
            r.update(state="seen", rev=r["rev"] + 1, updated_at=now_iso())
            t.changed(review_file(record_id))
            return r["rev"]

    def _signer(self, users: Dict[str, Any], uid: str) -> str:
        return (users.get(uid) or {}).get("name", "—")

    def versions(self, record_id: str) -> List[Dict[str, Any]]:
        with self.js.tx() as t:
            users = t.doc(USERS, {})
            return [{"version": v["version"], "signed_at": v["signed_at"], "signed_by": self._signer(users, v["signed_by"])}
                    for v in self._review(t, record_id)["versions"]]

    def version(self, record_id: str, version: int) -> Optional[Dict[str, Any]]:
        with self.js.tx() as t:
            users = t.doc(USERS, {})
            v = next((v for v in self._review(t, record_id)["versions"] if v["version"] == version), None)
            return None if v is None else {**v, "signed_by_name": self._signer(users, v["signed_by"])}

    # --- preferences -------------------------------------------------------------------------------------
    def preferences(self, doctor_id: str) -> Dict[str, Any]:
        return self.js.read(PREFS, {}).get(doctor_id, {})

    def save_preferences(self, doctor_id: str, data: Dict[str, Any]) -> None:
        with self.js.tx() as t:
            prefs = t.doc(PREFS, {})
            prefs[doctor_id] = data
            t.changed(PREFS)
