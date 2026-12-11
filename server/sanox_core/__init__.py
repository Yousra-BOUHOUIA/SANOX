"""Shared SanoX storage and domain rules: used by the patient API and the doctor API alike."""

import os
import re
from pathlib import Path
from typing import Any, List

from .jsonstore import JsonStore, StorageError, Tx  # noqa: F401
from .accounts import validate_users

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "var" / "data"
STATES = ("new", "welcome", "identity", "interview", "closed", "declined", "wrong_patient", "expired")
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def data_dir() -> Path:
    return Path(os.environ.get("SANOX_DATA_DIR") or DEFAULT_DATA_DIR)


def safe_id(value: str) -> str:
    if not SAFE_ID.match(value or "") or value in (".", ".."):
        raise StorageError(f"Identifiant refusé : {value!r}")
    return value


def record_file(record_id: str) -> str:
    return f"records/{safe_id(record_id)}.json"


def review_file(record_id: str) -> str:
    return f"reviews/{safe_id(record_id)}.json"


def interview_file(consultation_id: str) -> str:
    return f"interviews/{safe_id(consultation_id)}.json"


def _validate_consultations(cons: Any) -> List[str]:
    if not isinstance(cons, dict):
        return ["consultations.json doit être un objet"]
    errors = []
    for cid, c in cons.items():
        if c.get("id") != cid:
            errors.append(f"{cid}: identifiant incohérent")
        if c.get("state") not in STATES:
            errors.append(f"{cid}: état inconnu {c.get('state')}")
        if not c.get("category"):
            errors.append(f"{cid}: spécialité manquante")
        if c.get("queue_state") not in (None, "waiting", "called", "done"):
            errors.append(f"{cid}: file d'attente inconnue {c.get('queue_state')}")
    return errors


def _validate_record(record: Any) -> List[str]:
    """Structural minimum for any stored record. Full schema validation happens before, in the services, and its
    result is kept with the consultation (a record waiting for its French summary is stored, flagged as such)."""
    if not isinstance(record, dict):
        return ["le dossier doit être un objet"]
    missing = [k for k in ("schema_version", "category", "meta", "patient", "conversation") if k not in record]
    if missing or not (record.get("meta") or {}).get("record_id"):
        return [f"dossier incomplet : {', '.join(missing) or 'meta.record_id'}"]
    return []


def open_store(root: Path = None) -> JsonStore:
    return JsonStore(root or data_dir(), validators={
        "users.json": validate_users,
        "consultations.json": _validate_consultations,
        "records": _validate_record,
    })
