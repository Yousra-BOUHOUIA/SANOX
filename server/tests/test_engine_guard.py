"""The guard around the interview engine: time limits, retries, schema checks, the patient's text kept verbatim."""
import time

import pytest

from sanox_patient.dev_engine import DevInterviewEngine
from sanox_patient.engine import EngineUnavailable, InterviewContext
from sanox_patient.providers import GuardedEngine

PROFILE = {"patient_id": "P-1", "full_name": "Test", "age": 40, "sex": "female"}


def ctx():
    return InterviewContext(category="cardiology", profile=PROFILE)


class Wrapped(DevInterviewEngine):
    """The real development engine with one call replaced."""

    def __init__(self, **over):
        super().__init__()
        self.calls = 0
        for name, fn in over.items():
            setattr(self, name, self._counted(fn))

    def _counted(self, fn):
        def run(*a, **k):
            self.calls += 1
            return fn(*a, **k)
        return run


def test_real_engine_passes_every_check():
    g = GuardedEngine(DevInterviewEngine(), timeout=5)
    c = ctx()
    step = g.next_step(c)
    q = step["question"]
    ans = g.read_answer(c, q, "عندي وجع في صدري", "answered")
    assert ans["text"] == "عندي وجع في صدري"
    closing = g.close(c, "incomplete", "patient_refused")
    assert closing["type"] == "incomplete"
    assert set(g.progress(c)) >= {"answered", "planned"}


def test_stuck_engine_times_out_and_is_retried_once():
    def slow(c):
        time.sleep(1)
        return {"question": {}}
    inner = Wrapped(next_step=slow)
    g = GuardedEngine(inner, timeout=0.1, retries=1)
    with pytest.raises(EngineUnavailable):
        g.next_step(ctx())
    assert inner.calls == 2


def test_connection_error_recovers_on_retry():
    real = DevInterviewEngine()
    tries = []

    def flaky(c):
        tries.append(1)
        if len(tries) == 1:
            raise ConnectionError("model server restarting")
        return real.next_step(c)
    g = GuardedEngine(Wrapped(next_step=flaky), timeout=5, retries=1)
    assert "question" in g.next_step(ctx()) and len(tries) == 2


@pytest.mark.parametrize("bad", [
    {},                                                        # neither question nor closing
    {"question": {"text": "", "asks": "onset", "kind": "question", "profile_fields_used": []}},  # empty text
    {"question": {"text": "x"}},                               # missing required fields
    {"closing": {"type": "finished"}},                         # unknown closing type
    {"question": {}, "closing": {}},                           # both
])
def test_malformed_next_step_is_refused_without_retry(bad):
    inner = Wrapped(next_step=lambda c: bad)
    with pytest.raises(EngineUnavailable):
        GuardedEngine(inner, timeout=5, retries=3).next_step(ctx())
    assert inner.calls == 1


def test_engine_may_not_rewrite_what_the_patient_said():
    real = DevInterviewEngine()
    q = real.next_step(ctx())["question"]

    def rewrite(c, question, text, status):
        out = real.read_answer(c, question, text, status)
        return {**out, "text": "douleur thoracique"}
    with pytest.raises(EngineUnavailable):
        GuardedEngine(Wrapped(read_answer=rewrite), timeout=5).read_answer(ctx(), q, "وجع في صدري", "answered")


def test_waiting_room_topic_must_be_one_the_clinic_offers():
    g = GuardedEngine(Wrapped(route_message=lambda c, t, topics: {"kind": "practical", "topic": "prescriptions"}))
    with pytest.raises(EngineUnavailable):
        g.route_message(ctx(), "...", ["hours", "parking"])


def test_bug_in_engine_becomes_unavailable_and_log_has_no_patient_text(caplog):
    def boom(c, question, text, status):
        raise KeyError(text)
    q = DevInterviewEngine().next_step(ctx())["question"]
    with caplog.at_level("WARNING", logger="sanox.engine"), pytest.raises(EngineUnavailable):
        GuardedEngine(Wrapped(read_answer=boom), timeout=5).read_answer(ctx(), q, "سري جدا", "answered")
    rec = caplog.records[-1]
    assert rec.call == "read_answer" and rec.reason == "error: KeyError"
    assert "سري جدا" not in caplog.text
