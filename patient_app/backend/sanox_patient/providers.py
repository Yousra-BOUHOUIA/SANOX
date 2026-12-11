"""
The guard every interview engine runs behind.

An engine (the development rules today, the SIAZ / Gemma pipeline later) is called through `GuardedEngine`, which
adds what the application needs whatever the model is:

- a time limit on every call, so a stuck model cannot freeze a patient's screen;
- a bounded number of retries, only for failures that can pass on their own (time-out, connection);
- a check of every result against schemas/patient_record_schema.json (`question`, `answer`, `closing`,
  `summary_fr`) plus the rules the schema cannot express: the answer text is the patient's text, untouched;
  a waiting-room topic is one the clinic offered;
- one structured log line per failure, with the call, the engine, the time taken and the reason. Never the
  patient's words.

Whatever goes wrong comes out as `EngineUnavailable`. The service already handles it: the patient sees "try again",
their answers stay saved, nothing is invented and nothing is marked completed.

The guard does not decide anything clinical and has no fallback content: there is no canned question, answer or
summary to fall back on, on purpose.
"""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as CallTimeout
from typing import Any, Callable, Dict, List, Optional

import jsonschema

from . import paths
from .engine import CLOSING_TYPES, EngineUnavailable, InterviewContext, InterviewEngine

log = logging.getLogger("sanox.engine")

TRANSIENT = (CallTimeout, TimeoutError, ConnectionError)


class BadOutput(ValueError):
    """The engine answered, but not with something the application may store."""


def _schema_checker(path: List[str]) -> Callable[[Any], None]:
    schema = json.loads((paths.SANOX_ROOT / "schemas" / "patient_record_schema.json").read_text(encoding="utf-8"))
    part: Any = schema
    for key in path:
        part = part[key]
    validator = jsonschema.Draft202012Validator({**part, "$defs": schema.get("$defs", {})})

    def check(value: Any) -> None:
        error = jsonschema.exceptions.best_match(validator.iter_errors(value))
        if error is not None:
            where = "/".join(str(p) for p in error.absolute_path) or "(root)"
            raise BadOutput(f"{'.'.join(path[-1:])} {where}: {error.validator} check failed")
    return check


class GuardedEngine:
    def __init__(self, engine: InterviewEngine, *, timeout: float = 20.0, retries: int = 1,
                 summary_timeout: Optional[float] = None):
        self.inner = engine
        self.name = engine.name
        self.development = engine.development
        self.timeout = timeout
        self.summary_timeout = summary_timeout or timeout * 3
        self.retries = retries
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="sanox-engine")
        self._question = _schema_checker(["$defs", "question"])
        self._answer = _schema_checker(["$defs", "answer"])
        self._closing = _schema_checker(["$defs", "closing"])
        self._summary = _schema_checker(["properties", "summary_fr"])

    # ------------------------------------------------------------------ the contract
    def next_step(self, ctx: InterviewContext) -> Dict[str, Any]:
        def check(out):
            if not isinstance(out, dict) or len(out) != 1 or not ({"question", "closing"} & set(out)):
                raise BadOutput("next_step must return exactly one of question / closing")
            if "question" in out:
                self._question(out["question"])
            else:
                self._closing(out["closing"])
        return self._call("next_step", lambda: self.inner.next_step(ctx), check)

    def read_answer(self, ctx: InterviewContext, question: Dict[str, Any], text: str,
                    response_status: str) -> Dict[str, Any]:
        def check(out):
            self._answer(out)
            if out.get("text") != text:
                raise BadOutput("read_answer changed the patient's text")
        return self._call("read_answer", lambda: self.inner.read_answer(ctx, question, text, response_status), check)

    def close(self, ctx: InterviewContext, closing_type: str, reason: Optional[str] = None) -> Dict[str, Any]:
        def check(out):
            self._closing(out)
            if out.get("type") != closing_type or closing_type not in CLOSING_TYPES:
                raise BadOutput("close returned another closing type than the one asked")
        return self._call("close", lambda: self.inner.close(ctx, closing_type, reason), check)

    def summarize(self, ctx: InterviewContext, closing: Dict[str, Any]) -> Dict[str, Any]:
        return self._call("summarize", lambda: self.inner.summarize(ctx, closing), self._summary,
                          timeout=self.summary_timeout)

    def progress(self, ctx: InterviewContext) -> Dict[str, Optional[int]]:
        def check(out):
            if not isinstance(out, dict) or not isinstance(out.get("answered"), int) \
                    or not (out.get("planned") is None or isinstance(out.get("planned"), int)):
                raise BadOutput("progress must be {answered: int, planned: int | null}")
        return self._call("progress", lambda: self.inner.progress(ctx), check)

    def route_message(self, ctx: InterviewContext, text: str, topics: List[str]) -> Dict[str, Any]:
        def check(out):
            kind = out.get("kind") if isinstance(out, dict) else None
            if kind not in ("practical", "for_doctor"):
                raise BadOutput("route_message kind must be practical or for_doctor")
            if kind == "practical" and out.get("topic") not in topics:
                raise BadOutput("route_message picked a topic the clinic does not offer")
        return self._call("route_message", lambda: self.inner.route_message(ctx, text, topics), check)

    # ------------------------------------------------------------------ the guard
    def _call(self, what: str, fn: Callable[[], Any], check: Callable[[Any], None], *,
              timeout: Optional[float] = None) -> Any:
        limit = timeout or self.timeout
        for attempt in range(self.retries + 1):
            started = time.monotonic()
            try:
                out = self._pool.submit(fn).result(timeout=limit)
                check(out)
                return out
            except EngineUnavailable as exc:
                self._log(what, attempt, started, f"unavailable: {exc}")
                raise
            except TRANSIENT as exc:
                self._log(what, attempt, started, f"{type(exc).__name__} after {limit:.0f}s limit"
                          if isinstance(exc, CallTimeout) else type(exc).__name__)
                if attempt == self.retries:
                    raise EngineUnavailable(f"{what}: no answer from the engine") from exc
            except BadOutput as exc:
                self._log(what, attempt, started, f"bad output: {exc}")
                raise EngineUnavailable(f"{what}: the engine's output failed the checks") from exc
            except Exception as exc:  # noqa: BLE001  a bug in an engine must not reach the patient as a 500
                self._log(what, attempt, started, f"error: {type(exc).__name__}")
                raise EngineUnavailable(f"{what}: engine error") from exc
        raise AssertionError("unreachable")

    def _log(self, what: str, attempt: int, started: float, reason: str) -> None:
        log.warning("engine call failed", extra={"event": "engine.failure", "call": what, "engine": self.name,
                                                 "attempt": attempt + 1, "ms": round((time.monotonic() - started) * 1000),
                                                 "reason": reason})
