"""
Final interview engine: DEFERRED. Not connected in this version.

Selecting it (SANOX_INTERVIEW_ENGINE=pipeline) makes the interview endpoints answer 503 "interview_unavailable";
the patient sees a clear message and nothing is recorded as completed.

How to connect it later, method by method, reusing the existing project code unchanged:

  next_step(ctx)
      dec = ConversationController(router, SiazDecisionEngine(model_dir=SIAZ_DIR), RulesLayer(router)).decide(
                ctx.category, ctx.exchanges, ctx.profile, language_style)
      - dec["closing"] is not None  -> {"closing": dec["closing"]}
      - otherwise Gemma Task 1:  kit.task1_messages(category, language_style, profile, dec["d_state"], exchanges,
                                                    directive=dec["directive"])
                                  -> parse_task1 -> {"question": {...}}
      (SANOX_NOTEBOOKS/elhal_shared/pipeline.py, src/system1_siaz.py, src/system1_router.py)

  read_answer(ctx, question, text, response_status)
      Gemma Task 2: kit.task2_messages(category, question, text, profile) -> parse_task2 -> answer_object(text, rep2)
      refused / skipped answers are written directly as extracted items, without a model call.

  close(ctx, type, reason)
      src.system1_siaz.build_schema_valid_closing(type, language_style=..., incomplete_reason=..., ...)

  summarize(ctx, closing)
      Gemma Task 3: kit.task3_messages(category, profile, closing, exchanges) -> parse_task3, then the
      doctor portal's GemmaService.check_summary rules (schema + specialty allowlist + verbatim quotes).

Configuration it will need (environment): SANOX_OLLAMA_URL, SANOX_GEMMA_MODEL, SANOX_SIAZ_DIR.
"""

from typing import Any, Dict, Optional, List

from .engine import EngineUnavailable, InterviewContext

NOT_CONNECTED = ("Le moteur d'entretien final (règles + SIAZ + Gemma) n'est pas encore connecté. "
                 "Utilisez SANOX_INTERVIEW_ENGINE=dev pour le développement.")


class PipelineInterviewEngine:
    name = "pipeline"
    development = False

    def next_step(self, ctx: InterviewContext) -> Dict[str, Any]:
        raise EngineUnavailable(NOT_CONNECTED)

    def read_answer(self, ctx: InterviewContext, question: Dict[str, Any], text: str, response_status: str) -> Dict[str, Any]:
        raise EngineUnavailable(NOT_CONNECTED)

    def close(self, ctx: InterviewContext, closing_type: str, reason: Optional[str] = None) -> Dict[str, Any]:
        raise EngineUnavailable(NOT_CONNECTED)

    def summarize(self, ctx: InterviewContext, closing: Dict[str, Any]) -> Dict[str, Any]:
        raise EngineUnavailable(NOT_CONNECTED)

    def progress(self, ctx: InterviewContext) -> Dict[str, Optional[int]]:
        return {"answered": len(ctx.exchanges), "planned": None}

    def route_message(self, ctx: InterviewContext, text: str, topics: List[str]) -> Dict[str, Any]:
        # To connect: a short classification prompt (practical topic / for the doctor) plus screen_red_flags_fast.
        raise EngineUnavailable(NOT_CONNECTED)
