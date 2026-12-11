"""
End-to-end API tests with the development adapter and synthetic data only (data/train.json profiles).
Time is controlled through Settings.clock, so expiry and abandonment are tested without waiting.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from sanox_patient import records
from sanox_patient.api import create_api
from sanox_patient.engine import EngineUnavailable, make_engine
from sanox_patient.service import Consultations, Settings
from sanox_patient.store import Store
from sanox_core import open_store

KEY = {"X-Sanox-Staff-Key": "staff-test-key"}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    c = Consultations(Store(open_store(tmp_path / "p")), make_engine("dev"),
                      Settings(staff_key="staff-test-key", clock=clock,
                               qr_ttl=timedelta(hours=4), session_ttl=timedelta(hours=8), abandon_after=timedelta(minutes=30)))
    app = create_api(c)
    return c, app, clock


def new_session(app, category="cardiology", profile="synthetic"):
    r = TestClient(app).post("/api/staff/sessions", json={"category": category, "profile": profile}, headers=KEY)
    assert r.status_code == 201, r.text
    return r.json()


def enter(app, token):
    phone = TestClient(app)
    r = phone.post("/api/entry", json={"token": token})
    return phone, r


def to_interview(app, category="cardiology", profile="synthetic", identity=None):
    s = new_session(app, category, profile)
    phone, r = enter(app, s["token"])
    v = phone.post("/api/session/consent", json={"accept": True, "version": r.json()["consent_version"]}).json()
    assert v["state"] == "identity"
    v = phone.post("/api/session/identity", json=identity or {"confirm": True}).json()
    assert v["state"] == "interview", v
    return phone, s, v


def answer(phone, i, text, action="answer"):
    return phone.post("/api/interview/answer", json={"client_msg_id": f"msg-{i:08d}", "text": text, "action": action})


def staff_view(app, sid):
    """What storage holds for this consultation (the tests look inside; reception's own route shows far less)."""
    c = app.state.consultations
    s = c.store.session(sid)
    return {"record": s["record"], "record_errors": s["record_errors"],
            "record_valid": s["record"] is not None and not s["record_errors"] and "summary_fr" in s["record"],
            "messages": c.store.messages(sid), "state": s["state"]}


def test_reception_route_never_shows_what_the_patient_said(env):
    _, app, _ = env
    s = new_session(app)
    body = TestClient(app).get(f"/api/staff/sessions/{s['session_id']}", headers=KEY).json()
    assert set(body) == {"state", "record_id", "closing", "record_valid", "called_at"}


# ------------------------------------------------------------------ QR entry
def test_qr_is_single_use_and_resumable_on_the_same_phone(env):
    _, app, _ = env
    s = new_session(app)
    phone, r = enter(app, s["token"])
    assert r.status_code == 200 and r.json()["state"] == "welcome"
    cookie = r.cookies.get("sanox_patient")
    assert cookie and s["token"] not in cookie  # the cookie is a separate secret, not the QR token
    assert phone.post("/api/entry", json={"token": s["token"]}).status_code == 200  # same phone: resume
    other, r2 = enter(app, s["token"])
    assert r2.status_code == 409 and r2.json()["detail"]["code"] == "qr_used"
    assert other.get("/api/session").status_code == 401


def test_invalid_and_expired_qr(env):
    _, app, clock = env
    assert enter(app, "not-a-real-token-at-all")[1].json()["detail"]["code"] == "qr_invalid"
    s = new_session(app)
    clock.advance(hours=5)
    r = enter(app, s["token"])[1]
    assert r.status_code == 410 and r.json()["detail"]["code"] == "qr_expired"


def test_no_session_without_cookie_and_staff_routes_need_the_key(env):
    _, app, _ = env
    assert TestClient(app).get("/api/session").status_code == 401
    assert TestClient(app).post("/api/staff/sessions", json={"category": "cardiology"}).status_code == 401
    assert TestClient(app).post("/api/staff/sessions", json={"category": "astrology"}, headers=KEY).status_code == 422


def test_staff_routes_hidden_without_a_configured_key(tmp_path):
    c = Consultations(Store(open_store(tmp_path / "x")), make_engine("dev"), Settings(staff_key=None))
    assert TestClient(create_api(c)).post("/api/staff/sessions", json={"category": "cardiology"}, headers=KEY).status_code == 401


# ------------------------------------------------------------------ consent and identity
def test_declined_consent_records_nothing(env):
    _, app, _ = env
    s = new_session(app)
    phone, r = enter(app, s["token"])
    v = phone.post("/api/session/consent", json={"accept": False, "version": r.json()["consent_version"]}).json()
    assert v["state"] == "declined"
    assert staff_view(app, s["session_id"])["record"] is None
    assert phone.post("/api/session/identity", json={"confirm": True}).status_code == 409


def test_outdated_consent_version_is_refused(env):
    _, app, _ = env
    phone, _ = enter(app, new_session(app)["token"])
    r = phone.post("/api/session/consent", json={"accept": True, "version": "old"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "consent_outdated"


def test_identity_shows_first_name_only_and_wrong_patient_stops(env):
    _, app, _ = env
    s = new_session(app)
    phone, r = enter(app, s["token"])
    v = phone.post("/api/session/consent", json={"accept": True, "version": r.json()["consent_version"]}).json()
    assert v["identity"]["needs"] == [] and " " not in (v["identity"]["first_name"] or "")
    assert "patient" not in v and "profile" not in str(v)
    v = phone.post("/api/session/identity", json={"not_me": True}).json()
    assert v["state"] == "wrong_patient" and staff_view(app, s["session_id"])["record"] is None


def test_identity_form_when_the_clinic_has_no_profile(env):
    _, app, _ = env
    s = new_session(app, "gynecology", None)
    phone, r = enter(app, s["token"])
    v = phone.post("/api/session/consent", json={"accept": True, "version": r.json()["consent_version"]}).json()
    assert set(v["identity"]["needs"]) == {"full_name", "sex", "age"}
    bad = phone.post("/api/session/identity", json={"full_name": "Lina B", "sex": "female", "age": 29})
    assert bad.status_code == 422  # a woman's profile needs cycle, menopause and pregnancy (schema female_profile)
    ok = phone.post("/api/session/identity", json={"full_name": "Lina B", "sex": "female", "age": 29, "female_profile": {
        "cycle": "regular", "menopause": False, "pregnancy": "unknown"}})
    assert ok.json()["state"] == "interview"


# ------------------------------------------------------------------ interview
def test_full_interview_completes_with_a_schema_valid_record(env):
    _, app, _ = env
    phone, s, v = to_interview(app, "dermatology")
    texts = ["3andi boutons rouges f yeddi", "depuis 5 jours", "ça gratte bzaf", "la", "manarafch", "non", "rien"]
    i = 0
    while v["state"] == "interview":
        r = answer(phone, i, texts[i % len(texts)] if i != 2 else "", "skip" if i == 2 else "answer") if i == 2 \
            else answer(phone, i, texts[i % len(texts)])
        if i == 2:
            assert r.status_code == 422  # empty text is refused even for a skip: the button label is sent
            r = answer(phone, i, "Passer", "skip")
        v = r.json()
        i += 1
        assert i < 40
    assert v["closing"]["type"] in ("completed", "escalated")
    st = staff_view(app, s["session_id"])
    assert st["record_valid"], st["record_errors"]
    rec = st["record"]
    assert rec["meta"]["record_id"].startswith("REC-") and "patient_id" not in rec["meta"]
    assert rec["conversation"]["exchanges"][0]["answer"]["text"] == texts[0]  # original wording kept verbatim
    statuses = {e["answer"]["extracted"][0]["response_status"] for e in rec["conversation"]["exchanges"]}
    assert {"answered", "skipped"} <= statuses
    assert rec["conversation"]["language"] in ("darja", "mixed")
    assert not records.validate_record(rec)


def test_red_flag_escalates(env):
    _, app, _ = env
    phone, s, _ = to_interview(app, "cardiology")
    answer(phone, 0, "3ayan chwiya")
    v = answer(phone, 1, "oui, douleur thoracique très forte").json()
    assert v["state"] == "closed" and v["closing"]["type"] == "escalated"
    assert staff_view(app, s["session_id"])["record"]["conversation"]["closing"]["escalation_reason"]


def test_two_refusals_in_a_row_close_as_incomplete(env):
    _, app, _ = env
    phone, s, _ = to_interview(app, "neurology")
    answer(phone, 0, "rani nhess b dwakha")
    answer(phone, 1, "Je préfère ne pas répondre", "refuse")
    v = answer(phone, 2, "Je préfère ne pas répondre", "refuse").json()
    assert v["closing"]["type"] == "incomplete"
    rec = staff_view(app, s["session_id"])["record"]
    assert rec["conversation"]["closing"]["incomplete_reason"] == "patient_refused"
    assert len(rec["summary_fr"]["refused_information"]) == 2


def test_patient_stop_is_incomplete_not_completed(env):
    _, app, _ = env
    phone, s, _ = to_interview(app)
    answer(phone, 0, "راني عيان شوية")
    v = phone.post("/api/interview/stop").json()
    assert v["closing"]["type"] == "incomplete"
    assert staff_view(app, s["session_id"])["record"]["conversation"]["closing"]["incomplete_reason"] == "patient_discontinued"
    assert answer(phone, 1, "encore").status_code == 409


def test_duplicate_submission_is_recorded_once(env):
    _, app, _ = env
    phone, _, _ = to_interview(app)
    first = answer(phone, 0, "3andi wja3 f rassi").json()
    again = answer(phone, 0, "3andi wja3 f rassi").json()
    assert len(first["interview"]["turns"]) == len(again["interview"]["turns"]) == 1


def test_mixed_scripts_are_stored_verbatim(env):
    _, app, _ = env
    phone, s, _ = to_interview(app)
    text = "عندي وجع f sadri depuis hier,\nw ki nemchi yzid 😕"
    answer(phone, 0, text)
    phone.post("/api/interview/stop")
    rec = staff_view(app, s["session_id"])["record"]
    assert rec["conversation"]["exchanges"][0]["answer"]["text"] == text
    assert rec["conversation"]["language"] == "mixed"


def test_revise_only_the_latest_answer(env):
    _, app, _ = env
    phone, s, _ = to_interview(app)
    answer(phone, 0, "wja3 f kerchi")
    v = answer(phone, 1, "depuis 2 jours").json()
    assert v["interview"]["can_revise"] == 2
    assert phone.post("/api/interview/revise", json={"n": 1, "client_msg_id": "rev-00000001", "text": "x"}).status_code == 409
    v = phone.post("/api/interview/revise", json={"n": 2, "client_msg_id": "rev-00000002", "text": "depuis 3 semaines"}).json()
    assert v["interview"]["turns"][-1]["answer"] == "depuis 3 semaines" and len(v["interview"]["turns"]) == 2


def test_answer_validation(env):
    _, app, _ = env
    phone, _, _ = to_interview(app)
    assert answer(phone, 0, "   ").status_code == 422
    assert answer(phone, 1, "a" * 2001).json()["detail"]["code"] == "answer_too_long"
    assert phone.post("/api/interview/answer", json={"client_msg_id": "short", "text": "ok"}).status_code == 422
    assert phone.post("/api/interview/answer", json={"client_msg_id": "msg-12345678", "text": "ok", "action": "diagnose"}).status_code == 422


# ------------------------------------------------------------------ recovery and abandonment
def test_refresh_returns_the_same_conversation(env):
    _, app, _ = env
    phone, _, _ = to_interview(app)
    answer(phone, 0, "kheddit")
    v = phone.get("/api/session").json()
    assert v["state"] == "interview" and v["interview"]["turns"][0]["answer"] == "kheddit" and v["interview"]["current"]
    assert "asks" not in str(v) and "extracted" not in str(v)  # no technical fields reach the phone


def test_idle_interview_is_closed_as_abandoned_never_completed(env):
    _, app, clock = env
    phone, s, _ = to_interview(app)
    answer(phone, 0, "rani mrid")
    clock.advance(minutes=31)
    v = phone.get("/api/session").json()
    assert v["state"] == "closed" and v["closing"]["type"] == "abandoned"
    assert staff_view(app, s["session_id"])["record_valid"]


def test_idle_before_any_answer_expires_without_a_record(env):
    _, app, clock = env
    phone, s, _ = to_interview(app)
    clock.advance(minutes=31)
    assert phone.get("/api/session").json()["state"] == "expired"
    assert staff_view(app, s["session_id"])["record"] is None


def test_engine_outage_keeps_answers_and_recovers(env):
    c, app, _ = env
    phone, _, _ = to_interview(app)
    real = c.engine.next_step

    def down(ctx):
        raise EngineUnavailable("down")

    c.engine.next_step = down
    r = answer(phone, 0, "3andi skhana")
    assert r.status_code == 503
    v = phone.get("/api/session").json()
    assert v["interview"]["turns"][0]["answer"] == "3andi skhana" and v["interview"]["current"] is None
    c.engine.next_step = real
    v = phone.post("/api/interview/retry").json()
    assert v["interview"]["current"]


def test_pipeline_engine_is_reported_unavailable(tmp_path):
    c = Consultations(Store(open_store(tmp_path / "p")), make_engine("pipeline"), Settings(staff_key="staff-test-key"))
    app = create_api(c)
    s = new_session(app)
    phone, r = enter(app, s["token"])
    phone.post("/api/session/consent", json={"accept": True, "version": r.json()["consent_version"]})
    r = phone.post("/api/session/identity", json={"confirm": True})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "interview_unavailable"
    assert TestClient(app).get("/api/health").json() == {"ok": True, "engine": "pipeline", "development": False}


def test_questions_are_in_darija_and_specialty_in_french(env):
    _, app, _ = env
    v = enter(app, new_session(app, "cardiology")["token"])[1].json()
    assert v["ui_language"] == "ar" and v["category_label"] == "Cardiologie"  # specialty stays in French
    phone, _, v = to_interview(app, "dermatology")
    assert any("؀" <= ch <= "ۿ" for ch in v["interview"]["current"]["text"])


# ------------------------------------------------------------------ waiting room
@pytest.fixture
def sheet(monkeypatch):
    from sanox_patient import clinic
    monkeypatch.setenv("SANOX_CLINIC_SHEET", "clinic_sheet.example.json")
    clinic.sheet.cache_clear()
    yield clinic.sheet()
    clinic.sheet.cache_clear()


def finished(app, category="cardiology"):
    phone, s, _ = to_interview(app, category)
    answer(phone, 0, "3andi kohba")
    v = phone.post("/api/interview/stop").json()
    assert v["closing"]["type"] == "incomplete"
    return phone, s, v


def chat(phone, i, text):
    return phone.post("/api/messages", json={"client_msg_id": f"chat-{i:07d}", "text": text})


def test_queue_counts_earlier_patients_of_the_same_specialty(env):
    _, app, clock = env
    first = new_session(app, "cardiology")
    clock.advance(minutes=1)
    new_session(app, "dermatology")  # another doctor's queue
    clock.advance(minutes=1)
    phone, s, v = finished(app, "cardiology")
    assert v["waiting"] == {"called": False, "ahead": 1, "minutes": [10, 20], "doctor": None}
    TestClient(app).post(f"/api/staff/sessions/{first['session_id']}/called", headers=KEY)
    assert phone.get("/api/session").json()["waiting"]["ahead"] == 0
    TestClient(app).post(f"/api/staff/sessions/{s['session_id']}/called", headers=KEY)
    assert phone.get("/api/session").json()["waiting"]["called"] is True


def test_practical_question_is_answered_only_from_the_clinic_sheet(env, sheet):
    _, app, _ = env
    phone, s, _ = finished(app)
    v = chat(phone, 1, "Est-ce que je peux payer par carte ?").json()
    assert v["messages"][-2] == {"n": 1, "author": "patient", "kind": "practical", "text": "Est-ce que je peux payer par carte ?"}
    assert v["messages"][-1]["kind"] == "clinic_answer" and v["messages"][-1]["text"] == sheet["payment"]


def test_medical_question_goes_to_the_doctor_and_is_never_answered(env, sheet):
    _, app, _ = env
    phone, s, _ = finished(app)
    v = chat(phone, 1, "nqder nchreb doliprane w ana nestanna ?").json()
    assert [m["kind"] for m in v["messages"]] == ["for_doctor", "forwarded"] and v["messages"][1]["text"] == ""
    v = chat(phone, 2, "Je peux payer par carte si j'ai mal ?").json()  # health word wins over the practical one
    assert v["messages"][-1]["kind"] == "forwarded"
    staff = staff_view(app, s["session_id"])
    assert staff["messages"][0]["text"] == "nqder nchreb doliprane w ana nestanna ?"


def test_without_a_sheet_practical_questions_are_passed_on(env):
    _, app, _ = env
    phone, _, _ = finished(app)
    assert chat(phone, 1, "Je peux payer par carte ?").json()["messages"][-1]["kind"] == "forwarded"


def test_warning_sign_while_waiting_shows_the_emergency_reply(env, sheet):
    _, app, _ = env
    phone, _, _ = finished(app)
    assert chat(phone, 1, "daba 3andi douleur thoracique").json()["messages"][-1]["kind"] == "urgent"


def test_messages_are_idempotent_and_closed_after_escalation(env, sheet):
    _, app, _ = env
    phone, _, _ = finished(app)
    chat(phone, 1, "rani hna")
    assert len(chat(phone, 1, "rani hna").json()["messages"]) == 2
    esc, _, _ = to_interview(app)
    answer(esc, 0, "3ayan")
    assert answer(esc, 1, "douleur thoracique").json()["closing"]["type"] == "escalated"
    r = chat(esc, 1, "wach ndir ?")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "messages_closed"
    assert "waiting" not in esc.get("/api/session").json()


def test_reception_desk_lists_the_day_in_order_of_arrival(env):
    _, app, clock = env
    waiting_phone, waiting, _ = finished(app, "cardiology")
    waiting_phone.post("/api/messages", json={"client_msg_id": "m-00000001", "text": "nqder nchreb doliprane ?"})
    clock.advance(minutes=2)
    urgent_phone, urgent, _ = to_interview(app, "neurology")
    answer(urgent_phone, 0, "douleur thoracique très forte")
    clock.advance(minutes=2)
    fresh = new_session(app, "dermatology", None)
    desk = TestClient(app).get("/api/staff/sessions", headers=KEY).json()
    assert [r["session_id"] for r in desk] == [waiting["session_id"], urgent["session_id"], fresh["session_id"]]
    assert desk[0]["state"] == "closed" and desk[0]["closing"] in ("completed", "incomplete") and desk[0]["doctor_messages"] == 1
    assert desk[0]["full_name"] and desk[0]["category_label"] == "Cardiologie"
    assert desk[1]["closing"] == "escalated"
    assert desk[2]["state"] == "new" and desk[2]["full_name"] is None
    TestClient(app).post(f"/api/staff/sessions/{waiting['session_id']}/called", headers=KEY)
    assert TestClient(app).get("/api/staff/sessions", headers=KEY).json()[0]["called_at"]
    clock.advance(days=1)
    assert TestClient(app).get("/api/staff/sessions", headers=KEY).json() == []
    assert TestClient(app).get("/api/staff/sessions").status_code == 401
