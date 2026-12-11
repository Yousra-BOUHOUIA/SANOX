"""
The contract between the patient application and whatever runs the interview.

The application owns sessions, persistence, record assembly and validation. The engine owns every clinical
decision: which question comes next, when the interview stops (completed / escalated / incomplete), how an answer
is read, and the French summary. The frontend never decides any of these.

Everything an engine receives and returns uses the objects of schemas/patient_record_schema.json:
`question`, `answer`, `closing` and `summary_fr`. That is what lets the final pipeline
(rules -> SIAZ -> Gemma, see pipeline_engine.py) replace the development adapter without touching the app.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

CLOSING_TYPES = ("completed", "escalated", "incomplete", "abandoned")
RESPONSE_STATUSES = ("answered", "refused", "skipped")


class EngineUnavailable(RuntimeError):
    """The configured engine cannot run (model server down, weights missing, not connected yet)."""


@dataclass
class InterviewContext:
    category: str                      # predefined by the appointment, never changed during the interview
    profile: Dict[str, Any]            # schema `patient` object
    exchanges: List[Dict[str, Any]] = field(default_factory=list)  # schema `exchange` objects so far
    ui_language: str = "ar"            # language of the screens: Darija ("ar"). Answers can be in any language.


class InterviewEngine(Protocol):
    name: str
    development: bool                  # True for adapters that must never see real patients

    def next_step(self, ctx: InterviewContext) -> Dict[str, Any]:
        """Returns {"question": <schema question>} or {"closing": <schema closing>}."""

    def read_answer(self, ctx: InterviewContext, question: Dict[str, Any], text: str,
                    response_status: str) -> Dict[str, Any]:
        """Returns the schema `answer` object. `text` is stored exactly as the patient wrote it."""

    def close(self, ctx: InterviewContext, closing_type: str, reason: Optional[str] = None) -> Dict[str, Any]:
        """Closing for events the engine did not decide: the patient stops (incomplete) or leaves (abandoned)."""

    def summarize(self, ctx: InterviewContext, closing: Dict[str, Any]) -> Dict[str, Any]:
        """Returns the schema `summary_fr` object for the finished conversation."""

    def progress(self, ctx: InterviewContext) -> Dict[str, Optional[int]]:
        """{"answered": n, "planned": m or None}. Indicative only; never a promise of when the interview ends."""

    def route_message(self, ctx: InterviewContext, text: str, topics: List[str]) -> Dict[str, Any]:
        """A message sent while waiting, after the interview. Returns {"kind": "practical", "topic": t} only when the
        message is clearly about one of `topics` (answered from the clinic sheet), else {"kind": "for_doctor"}.
        Adds "red_flag": <phrase> when it reports a warning sign. Never answers a medical question."""


def make_engine(name: str) -> InterviewEngine:
    if name == "dev":
        from .dev_engine import DevInterviewEngine
        return DevInterviewEngine()
    if name == "pipeline":
        from .pipeline_engine import PipelineInterviewEngine
        return PipelineInterviewEngine()
    raise ValueError(f"Unknown interview engine '{name}' (expected 'dev' or 'pipeline').")
