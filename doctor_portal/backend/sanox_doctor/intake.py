"""
Doctor-side intake of a finished interview: checks or requests the French summary, writes the queue headline.

Used in-process when the patient app queues a consultation (sanox_server) and by POST /api/records.
A summary that fails the checks is never shown as if it were valid: the record stays without summary_fr and the
reasons are kept (summary_issues), so the brief shows "synthèse en attente".
"""

from typing import Any, Dict, List, Optional, Tuple

import report_generator as rg

from .gemma import GemmaService


def checked_summary(record: Dict[str, Any], gemma: GemmaService, ctx) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    summary = record.get("summary_fr")
    if isinstance(summary, dict) and not rg.summary_fr_errors(summary, ctx, record["category"]):
        return summary, []
    result = gemma.summarize(record)
    return result.summary, result.issues


def prepare(record: Dict[str, Any], gemma: GemmaService, ctx) -> Tuple[Dict[str, Any], List[str], Optional[Dict[str, Any]]]:
    """Returns (headline, issues, summary or None). Never raises because the model is missing or wrong."""
    summary, issues = checked_summary(record, gemma, ctx)
    headline = gemma.headline(record, summary)
    return headline, issues, summary
