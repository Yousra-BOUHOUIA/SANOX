"""
Who may see whom: patients, the care team (doctor <-> patient links) and consultation assignments.

Files
  patients.json        patient_id -> {"patient_id", "profile" (schema `patient` object), "source", "created_at"}
  care_team.json       {"links": [{"doctor_id", "patient_id", "since", "by"}]}   a doctor's patients
  consultations.json   consultation_id -> the consultation's state (see sanox_patient.store for the fields)
  assignments.json     consultation_id -> {"doctor_id" | null, "status", "method", "assigned_at", "history": [...]}

Assignment rule (SANOX_ASSIGNMENT, default "care_team_then_least_loaded"):
  1. a doctor chosen by reception, if any (must be an active doctor of the consultation's specialty);
  2. otherwise the patient's own doctor in that specialty (care team);
  3. otherwise the active doctor of that specialty with the fewest open consultations today, ties by account id;
  4. no doctor in that specialty: the consultation stays "unassigned" until reception assigns it.
  With SANOX_ASSIGNMENT=manual, steps 2-3 are skipped.
Assigning a consultation adds the doctor <-> patient link, so the patient joins that doctor's patients.

A doctor reads a consultation only if it is assigned to them, and a patient only if they are linked to them. Every
doctor route checks this on the server (`doctor_can_read_*`); nothing relies on the interface hiding records.
"""

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .jsonstore import Tx

PATIENTS = "patients.json"
CARE_TEAM = "care_team.json"
CONSULTATIONS = "consultations.json"
ASSIGNMENTS = "assignments.json"
USERS = "users.json"

CLOSED_OUT = ("declined", "wrong_patient", "expired")   # never reached the waiting room
MODES = ("care_team_then_least_loaded", "manual")


class CareError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mode() -> str:
    m = os.environ.get("SANOX_ASSIGNMENT", MODES[0])
    return m if m in MODES else MODES[0]


# ---------------------------------------------------------------------- patients and care team
def upsert_patient(tx: Tx, profile: Dict[str, Any], source: str) -> str:
    patients = tx.doc(PATIENTS, {})
    pid = profile["patient_id"]
    entry = patients.get(pid) or {"patient_id": pid, "source": source, "created_at": _now()}
    entry["profile"] = profile
    entry["updated_at"] = _now()
    patients[pid] = entry
    tx.changed(PATIENTS)
    return pid


def link(tx: Tx, doctor_id: str, patient_id: str, by: str) -> bool:
    care = tx.doc(CARE_TEAM, {"links": []})
    if any(l["doctor_id"] == doctor_id and l["patient_id"] == patient_id for l in care["links"]):
        return False
    if patient_id not in tx.doc(PATIENTS, {}):
        raise CareError(422, "unknown_patient", f"Patient inconnu : {patient_id}")
    if not _doctor(tx, doctor_id):
        raise CareError(422, "unknown_doctor", "Médecin inconnu.")
    care["links"].append({"doctor_id": doctor_id, "patient_id": patient_id, "since": _now(), "by": by})
    tx.changed(CARE_TEAM)
    return True


def patients_of(tx: Tx, doctor_id: str) -> List[str]:
    return [l["patient_id"] for l in tx.doc(CARE_TEAM, {"links": []})["links"] if l["doctor_id"] == doctor_id]


def doctors_of(tx: Tx, patient_id: str) -> List[str]:
    return [l["doctor_id"] for l in tx.doc(CARE_TEAM, {"links": []})["links"] if l["patient_id"] == patient_id]


# ---------------------------------------------------------------------- assignment
def _doctor(tx: Tx, doctor_id: Optional[str]) -> Optional[Dict[str, Any]]:
    u = tx.doc(USERS, {}).get(doctor_id or "")
    return u if u and u["role"] == "doctor" and u.get("active", True) else None


def open_load(tx: Tx, doctor_id: str, day: str) -> int:
    """Consultations of the day assigned to this doctor and not yet seen to the end."""
    cons = tx.doc(CONSULTATIONS, {})
    n = 0
    for cid, a in tx.doc(ASSIGNMENTS, {}).items():
        c = cons.get(cid)
        if a.get("doctor_id") == doctor_id and c and c["created_at"][:10] == day \
                and c["state"] not in CLOSED_OUT and c.get("queue_state") != "done":
            n += 1
    return n


def choose_doctor(tx: Tx, category: str, patient_id: Optional[str], requested: Optional[str]) -> Tuple[Optional[str], str]:
    if requested:
        doc = _doctor(tx, requested)
        if not doc or doc["specialty"] != category:
            raise CareError(422, "bad_doctor", "Ce médecin n'existe pas ou n'exerce pas cette spécialité.")
        return requested, "reception"
    if mode() == "manual":
        return None, "unassigned"
    candidates = [u for u in tx.doc(USERS, {}).values()
                  if u["role"] == "doctor" and u.get("active", True) and u["specialty"] == category]
    if not candidates:
        return None, "unassigned"
    if patient_id:
        own = [u["id"] for u in candidates if u["id"] in doctors_of(tx, patient_id)]
        if own:
            return sorted(own)[0], "care_team"
    day = _now()[:10]
    best = min(candidates, key=lambda u: (open_load(tx, u["id"], day), u["id"]))
    return best["id"], "least_loaded"


def assign(tx: Tx, consultation_id: str, doctor_id: Optional[str], *, by: str, method: str) -> Dict[str, Any]:
    cons = tx.doc(CONSULTATIONS, {})
    c = cons.get(consultation_id)
    if not c:
        raise CareError(404, "not_found", "Consultation introuvable.")
    if doctor_id is not None:
        doc = _doctor(tx, doctor_id)
        if not doc or doc["specialty"] != c["category"]:
            raise CareError(422, "bad_doctor", "Ce médecin n'existe pas ou n'exerce pas cette spécialité.")
    assignments = tx.doc(ASSIGNMENTS, {})
    a = assignments.get(consultation_id) or {"history": []}
    now = _now()
    a.update({"doctor_id": doctor_id, "status": "assigned" if doctor_id else "unassigned", "method": method,
              "assigned_at": now if doctor_id else None})
    a["history"].append({"doctor_id": doctor_id, "at": now, "by": by, "method": method})
    assignments[consultation_id] = a
    tx.changed(ASSIGNMENTS)
    if doctor_id and c.get("patient_id"):
        link(tx, doctor_id, c["patient_id"], by)
    return a


def assignment(tx: Tx, consultation_id: str) -> Dict[str, Any]:
    return tx.doc(ASSIGNMENTS, {}).get(consultation_id) or {"doctor_id": None, "status": "unassigned", "history": []}


def patient_known(tx: Tx, consultation_id: str, patient_id: str, by: str = "system") -> None:
    """The patient's identity is settled (identity step): link them to the consultation's doctor."""
    a = assignment(tx, consultation_id)
    if a.get("doctor_id"):
        link(tx, a["doctor_id"], patient_id, by)


# ---------------------------------------------------------------------- access checks (server side, every request)
def doctor_can_read_consultation(tx: Tx, doctor_id: str, consultation_id: str) -> bool:
    return assignment(tx, consultation_id).get("doctor_id") == doctor_id


def doctor_can_read_patient(tx: Tx, doctor_id: str, patient_id: str) -> bool:
    return patient_id in patients_of(tx, doctor_id)


# ---------------------------------------------------------------------- the queue
def ahead_of(tx: Tx, consultation_id: str) -> int:
    """Patients waiting for the same doctor (or the same specialty while unassigned) who arrived earlier today."""
    cons = tx.doc(CONSULTATIONS, {})
    me = cons[consultation_id]
    mine = assignment(tx, consultation_id).get("doctor_id")
    n = 0
    for cid, c in cons.items():
        if cid == consultation_id or c["created_at"] >= me["created_at"] or c["created_at"][:10] != me["created_at"][:10] \
                or c.get("called_at") or c["state"] in CLOSED_OUT or c.get("queue_state") == "done":
            continue
        other = assignment(tx, cid).get("doctor_id")
        if (mine and other == mine) or (not mine and not other and c["category"] == me["category"]):
            n += 1
    return n


def call_in(tx: Tx, consultation_id: str, by: str) -> Dict[str, Any]:
    """The patient is called into the room. The doctor's previous call for that queue is marked done."""
    cons = tx.doc(CONSULTATIONS, {})
    c = cons.get(consultation_id)
    if not c:
        raise CareError(404, "not_found", "Consultation introuvable.")
    if c.get("called_at"):
        return c
    doctor_id = assignment(tx, consultation_id).get("doctor_id")
    for cid, other in cons.items():
        if other.get("queue_state") == "called" and cid != consultation_id \
                and assignment(tx, cid).get("doctor_id") == doctor_id and (doctor_id or other["category"] == c["category"]):
            other["queue_state"] = "done"
    c["called_at"] = _now()
    c["queue_state"] = "called"
    c["called_by"] = by
    tx.changed(CONSULTATIONS)
    return c


def integrity_issues(tx: Tx) -> List[str]:
    """Cross-file checks, run at start-up and by the tests."""
    issues = []
    users, patients = tx.doc(USERS, {}), tx.doc(PATIENTS, {})
    cons, assignments = tx.doc(CONSULTATIONS, {}), tx.doc(ASSIGNMENTS, {})
    for l in tx.doc(CARE_TEAM, {"links": []})["links"]:
        if l["doctor_id"] not in users:
            issues.append(f"care_team: médecin inconnu {l['doctor_id']}")
        if l["patient_id"] not in patients:
            issues.append(f"care_team: patient inconnu {l['patient_id']}")
    for cid, a in assignments.items():
        if cid not in cons:
            issues.append(f"assignments: consultation inconnue {cid}")
        elif a.get("doctor_id") and (a["doctor_id"] not in users or users[a["doctor_id"]].get("specialty") != cons[cid]["category"]):
            issues.append(f"assignments: médecin invalide pour {cid}")
    for cid, c in cons.items():
        if c.get("patient_id") and c["patient_id"] not in patients:
            issues.append(f"consultations: patient inconnu pour {cid}")
        if c.get("queued_at") and not c.get("record_id"):
            issues.append(f"consultations: {cid} en file sans dossier")
    return issues
