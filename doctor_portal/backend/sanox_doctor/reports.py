"""Glue between stored consultations, report_generator and the doctor's review."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import paths
import report_generator as rg

REVIEW_KEYS = ("headline", "edits", "section_order", "note", "exam_items", "abbreviation_choices")


def context() -> rg.ClinicalContext:
    return rg.load_context(str(paths.CONFIG_PATH), str(paths.SCHEMA_PATH))


def report_for(row, ctx: Optional[rg.ClinicalContext] = None) -> Dict[str, Any]:
    ctx = ctx or context()
    report = rg.build_report(row["record"], ctx, headline=row["headline"])
    stored_issues = row["summary_issues"] or []
    if stored_issues and report["summary_status"] == "pending":
        report["summary_issues"] = stored_issues
    return without_conversation(report)


PRIVATE_KEYS = ("original", "original_rtl", "exchange")


def without_conversation(report: Dict[str, Any]) -> Dict[str, Any]:
    """The doctor reads the clinical summary, not the patient's chat: the transcript and the verbatim answers
    never leave the server."""
    report["transcript"] = []
    for item in list(rg.iter_facts(report)) + report["attention"]:
        for key in PRIVATE_KEYS:
            item.pop(key, None)
    return report


def queue_item(row, report: Dict[str, Any]) -> Dict[str, Any]:
    kinds = [a["kind"] for a in report["attention"]]
    arrived = datetime.fromisoformat(row["arrived_at"])
    return {
        "record_id": row["record_id"],
        "ticket": row["ticket"],
        "arrived_at": row["arrived_at"],
        "wait_minutes": max(0, int((datetime.now(timezone.utc) - arrived).total_seconds() // 60)),
        "queue_state": row["queue_state"],
        "review_state": row["review_state"],
        "headline": report["headline"]["text"],
        "patient_name": report["header"].get("full_name"),
        "patient_id": report["header"].get("patient_id"),
        "age_sex": report["header"]["age_sex"],
        "closing_type": report["header"]["closing_type"],
        "closing_label": report["header"]["closing_label"],
        "summary_status": report["summary_status"],
        "flags": {
            "warning_sign": kinds.count("warning_sign"),
            "patient_question": kinds.count("patient_question"),
            "discrepancy": kinds.count("discrepancy"),
            "to_clarify": kinds.count("to_clarify"),
        },
    }


def clean_review(data: Dict[str, Any], report: Dict[str, Any]) -> Dict[str, Any]:
    """Keeps only what the interface may change, and only for facts and sections that exist."""
    fact_ids = {f["id"] for f in rg.iter_facts(report)}
    out: Dict[str, Any] = {}
    if isinstance(data.get("headline"), str) and data["headline"].strip():
        out["headline"] = data["headline"].strip()[:400]
    edits = data.get("edits") or {}
    out["edits"] = {k: str(v).strip()[:2000] for k, v in edits.items() if k in fact_ids and v is not None and str(v).strip()}
    order = [s for s in data.get("section_order") or [] if s in rg.SECTION_TITLES]
    if order:
        out["section_order"] = list(dict.fromkeys(order))
    out["note"] = str(data.get("note") or "")[:8000]
    out["exam_items"] = [str(x).strip()[:120] for x in data.get("exam_items") or [] if str(x).strip()][:40]
    choices = data.get("abbreviation_choices") or {}
    out["abbreviation_choices"] = {str(k): str(v) for k, v in choices.items() if v}
    return out


def unresolved_abbreviations(report: Dict[str, Any], review: Dict[str, Any], ctx: rg.ClinicalContext) -> List[Dict[str, Any]]:
    """Ambiguous abbreviations anywhere in the signed text (generated or written by the doctor) without a choice."""
    texts = [review.get("headline") or report["headline"]["text"], review.get("note") or ""]
    texts += list((review.get("edits") or {}).values()) + review.get("exam_items", [])
    found = {a["abbreviation"]: a for a in report["abbreviations"] if a["ambiguous"]}
    for t in texts:
        for abbr in ctx.abbreviations.find(t):
            entry = ctx.abbreviations.describe(abbr, report["category"])
            if entry["ambiguous"]:
                found.setdefault(abbr, entry)
    choices = review.get("abbreviation_choices") or {}
    return [a for k, a in found.items() if not choices.get(k)]


def signed_report(report: Dict[str, Any], review: Dict[str, Any], ctx: rg.ClinicalContext) -> Dict[str, Any]:
    final = rg.apply_review(report, review)
    extra_texts = [final["headline"]["text"], final.get("doctor_note") or ""] + list(final.get("exam_items") or [])
    known = {a["abbreviation"] for a in final["abbreviations"]}
    for t in extra_texts + list((review.get("edits") or {}).values()):
        for abbr in ctx.abbreviations.find(t):
            if abbr not in known:
                known.add(abbr)
                final["abbreviations"].append({**ctx.abbreviations.describe(abbr, report["category"]), "where": ["doctor"]})
    return final
