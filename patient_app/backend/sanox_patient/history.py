"""
A signed-in patient's own consultations: what they see on their home screen and in "my visits".

Read-only. A patient sees only consultations started from their account, and of each one only what concerns them:
which doctor, when, where it stands, and the answers they themselves gave. Never the doctor's brief, edits or notes.
An old consultation is shown as it was recorded: the record keeps the profile as it was that day, so a later profile
change never rewrites it.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sanox_core import care, record_file, review_file

from . import records
from .store import Store

NOT_STARTED = ("welcome", "consent", "identity")


def _status(c: Dict[str, Any]) -> str:
    """The patient-facing status. Interview completion and the doctor's review are two separate things."""
    if c["state"] in NOT_STARTED:
        return "not_started"
    if c["state"] == "interview":
        return "in_progress"
    if c["state"] in care.CLOSED_OUT:
        return "abandoned"
    return (c.get("closing") or {}).get("type") or "incomplete"


def _review(js, record_id: Optional[str]) -> str:
    """none: not opened yet; seen: the doctor read it; validated: the doctor signed it."""
    if not record_id:
        return "none"
    state = (js.read(review_file(record_id), None) or {}).get("state")
    return {"seen": "seen", "signed": "validated"}.get(state, "none")


def _row(js, tx, cid: str, c: Dict[str, Any], users: Dict[str, Any], labels: Dict[str, str], today: str) -> Dict[str, Any]:
    doctor_id = care.assignment(tx, cid).get("doctor_id")
    doctor = users.get(doctor_id) or {}
    status = _status(c)
    return {
        "id": cid,
        "date": c["created_at"],
        "doctor": doctor.get("name"),
        "doctor_id": doctor_id,
        "specialty": labels.get(c["category"], c["category"]),
        "status": status,
        "review": _review(js, c.get("record_id")) if status not in ("not_started", "in_progress") else "none",
        "called": bool(c.get("called_at")),
        "ticket": c.get("ticket"),
        # Today's unfinished visit, not yet called in: the patient can pick it up where they stopped.
        "resumable": status in ("not_started", "in_progress") and c["created_at"][:10] == today and not c.get("called_at"),
    }


def history(store: Store, patient_id: str) -> List[Dict[str, Any]]:
    js = store.js
    today = datetime.now(timezone.utc).isoformat()[:10]
    labels = records.category_labels()
    with js.tx() as tx:
        users = tx.doc(care.USERS, {})
        cons = tx.doc(care.CONSULTATIONS, {})
        out = [_row(js, tx, cid, c, users, labels, today) for cid, c in cons.items()
               if c.get("patient_id") == patient_id and c.get("profile_source") == "account"]
    return sorted(out, key=lambda r: r["date"], reverse=True)


def visit(store: Store, patient_id: str, consultation_id: str) -> Optional[Dict[str, Any]]:
    """One of the patient's own consultations with the answers they gave, or None (absent or not theirs)."""
    js = store.js
    today = datetime.now(timezone.utc).isoformat()[:10]
    with js.tx() as tx:
        c = tx.doc(care.CONSULTATIONS, {}).get(consultation_id)
        if not c or c.get("patient_id") != patient_id or c.get("profile_source") != "account":
            return None
        row = _row(js, tx, consultation_id, c, tx.doc(care.USERS, {}), records.category_labels(), today)
    record = js.read(record_file(c["record_id"]), None) if c.get("record_id") else None
    exchanges = (record or {}).get("conversation", {}).get("exchanges") if record else store.exchanges(consultation_id)
    answers = []
    for e in exchanges or []:
        extracted = e["answer"].get("extracted") or []
        answers.append({"n": e["n"], "question": e["question"]["text"], "answer": e["answer"]["text"],
                        "status": (extracted[0].get("response_status") if extracted else None) or "answered"})
    return {**row, "answers": answers}
