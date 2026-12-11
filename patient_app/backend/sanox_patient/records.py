"""Building and validating schema 1.0.0 records. The schema file is read, never modified."""

import json
import random
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional

import jsonschema

from . import paths

LIST_SECTIONS = ("medical_history", "medications", "allergies", "surgical_history", "family_history", "lifestyle",
                 "previous_diagnoses", "hospitalization_history", "ongoing_follow_up")

ARABIC = re.compile(r"[؀-ۿ]")
LATIN_WORD = re.compile(r"[A-Za-zÀ-ÿ]{2,}")
ARABIZI = re.compile(r"\b\w*[379]\w*[A-Za-z]\w*\b|\b(?:rani|raho|ana|wach|kifach|bzaf|chwiya|ma3labalich|mlih)\b", re.I)


@lru_cache(maxsize=1)
def schema() -> Dict[str, Any]:
    return json.loads(paths.SCHEMA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _validator() -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(schema())


def categories() -> List[str]:
    return list(schema()["properties"]["category"]["enum"])


@lru_cache(maxsize=1)
def category_labels() -> Dict[str, str]:
    cfg = json.loads(paths.CONFIG_PATH.read_text(encoding="utf-8"))
    return {k: v.get("label", k) for k, v in cfg["x-categories"].items()}


def validate_record(record: Dict[str, Any]) -> List[str]:
    return [f"{'/'.join(map(str, e.path)) or '(racine)'}: {e.message}"[:300]
            for e in sorted(_validator().iter_errors(record), key=lambda e: list(map(str, e.path)))]


def validate_profile(profile: Dict[str, Any]) -> List[str]:
    """Checks a `patient` object on its own, against the schema's patient definition."""
    sub = dict(schema()["properties"]["patient"])
    sub["$defs"] = schema()["$defs"]
    return [f"{'/'.join(map(str, e.path)) or 'patient'}: {e.message}"[:300]
            for e in jsonschema.Draft202012Validator(sub).iter_errors(profile)]


def identity_gaps(profile: Dict[str, Any]) -> List[str]:
    """Which of the identity fields the schema requires are still missing. Medical lists are not asked to the
    patient on a phone: when the clinic did not provide them they are recorded as status 'unknown'."""
    gaps = []
    if not str(profile.get("full_name") or "").strip():
        gaps.append("full_name")
    if profile.get("sex") not in ("female", "male"):
        gaps.append("sex")
    if profile.get("age") is None and not profile.get("date_of_birth"):
        gaps.append("age")
    if profile.get("sex") == "female" and "female_profile" not in profile:
        gaps.append("female_profile")
    return gaps


def complete_profile(profile: Dict[str, Any], patient_id: str) -> Dict[str, Any]:
    """Fills only what the schema requires and nobody provided, with the schema's own 'not known' value."""
    out = dict(profile)
    out.setdefault("patient_id", patient_id)
    for key in LIST_SECTIONS:
        out.setdefault(key, {"status": "unknown", "items": []})
    return out


def synthetic_profile(category: str, seed: Optional[int] = None) -> Dict[str, Any]:
    """DEVELOPMENT ONLY: a synthetic profile from data/train.json (never test data)."""
    valid = _valid_training_profiles()
    pool = [r for r in valid if r["category"] == category] or valid
    return json.loads(json.dumps(random.Random(seed).choice(pool)["patient"]))


@lru_cache(maxsize=1)
def _valid_training_profiles() -> List[Dict[str, Any]]:
    data = json.loads(paths.TRAIN_PATH.read_text(encoding="utf-8"))
    records = data["records"] if isinstance(data, dict) else data
    # About half of the dataset profiles do not pass the schema themselves; only valid ones are used.
    return [{"category": r["category"], "patient": r["patient"]} for r in records
            if not validate_profile(complete_profile(r["patient"], "P-000"))]


def conversation_language(exchanges: List[Dict[str, Any]]) -> str:
    """Schema enum darja / french / mixed, from the patient's own answers (Darja by default)."""
    texts = [ex["answer"]["text"] for ex in exchanges if ex["answer"]["text"].strip()]
    if not texts:
        return "darja"
    has_ar = any(ARABIC.search(t) for t in texts)
    latin = [t for t in texts if LATIN_WORD.search(t)]
    arabizi = any(ARABIZI.search(t) for t in latin)
    french = any(not ARABIZI.search(t) for t in latin)
    if (has_ar or arabizi) and french:
        return "mixed"
    if has_ar or arabizi:
        return "darja"
    return "french"


def build_record(*, record_id: str, category: str, profile: Dict[str, Any], exchanges: List[Dict[str, Any]],
                 closing: Dict[str, Any], summary: Optional[Dict[str, Any]], source: str,
                 consent_reference: Optional[str], generator: str) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "record_id": record_id,
        "source": source,
        # Required by the schema (train / validation / test). A live intake belongs to no training split; "test"
        # keeps it out of any training set and matches what the pipeline notebook writes. See README, open points.
        "split": "test",
        "generator": generator,
    }
    if source == "real_consented" and consent_reference:
        meta["consent_reference"] = consent_reference
    record = {
        "schema_version": schema()["properties"]["schema_version"]["const"],
        "category": category,
        "meta": meta,
        "patient": profile,
        "conversation": {"language": conversation_language(exchanges), "exchanges": exchanges, "closing": closing},
        "summary_fr": summary,
    }
    if summary is None:  # the French summary is still to come: the record is kept, flagged as incomplete
        del record["summary_fr"]
    return record
