"""
The whole system through its HTTP API: reception opens a consultation, the patient answers on their phone,
the assigned doctor reads it; nobody else can. Synthetic data only; no model is called.
"""

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import sanox_core
from sanox_core import care, record_file
from sanox_core.jsonstore import JsonStore, StorageError
from sanox_patient import records

from conftest import PASSWORD, login


def open_consultation(desk, category="cardiology", **extra):
    r = desk.post("/api/staff/sessions", json={"category": category, "profile": "synthetic", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def patient_answers(app, token, steps=40):
    """Consent, identity confirmation, then answers that mix answered / refused / skipped until SanoX closes."""
    phone = TestClient(app)
    r = phone.post("/api/entry", json={"token": token})
    phone.post("/api/session/consent", json={"accept": True, "version": r.json()["consent_version"]})
    v = phone.post("/api/session/identity", json={"confirm": True}).json()
    said = []
    for i in range(steps):
        if v["state"] == "closed":
            break
        action = ("answer", "refuse", "skip")[i % 3]
        text = {"answer": f"3andi wja3 f sdri men {i + 2} iyam", "refuse": "ma nheb nqoul", "skip": "Passer"}[action]
        said.append(text)
        v = phone.post("/api/interview/answer", json={"client_msg_id": f"e2e-{i:06d}", "text": text, "action": action}).json()
    return phone, v, said


# ---------------------------------------------------------------------------- authentication
def test_login_wrong_password_logout_and_expired_session(system):
    app, ids = system
    c = TestClient(app)
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/auth/login", json={"email": "a@test.local", "password": "wrong-password"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "nobody@test.local", "password": PASSWORD}).status_code == 401
    c = login(app, "A")
    assert c.get("/api/me").json()["id"] == ids["A"]
    c.post("/api/auth/logout")
    assert c.get("/api/me").status_code == 401

    c = login(app, "A")
    js = app.state.store
    with js.tx() as tx:  # the session's end date passes
        sessions = tx.doc("auth_sessions.json")
        for s in sessions.values():
            s["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(timespec="seconds")
        tx.changed("auth_sessions.json")
    assert c.get("/api/me").status_code == 401


def test_passwords_and_tokens_are_never_stored_in_clear(system):
    app, _ = system
    login(app, "A")
    raw = (app.state.store.root / "users.json").read_text(encoding="utf-8")
    assert PASSWORD not in raw and "pbkdf2_sha256$" in raw
    c = login(app, "B")
    token = c.cookies.get("sanox_doctor")
    assert token and token not in (app.state.store.root / "auth_sessions.json").read_text(encoding="utf-8")


def test_repeated_wrong_passwords_are_slowed_down(system):
    app, _ = system
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"email": "b@test.local", "password": "nope-nope"}).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


def test_roles_are_kept_apart(system):
    app, _ = system
    doctor, desk = login(app, "A"), login(app, "reception")
    assert desk.get("/api/queue").status_code == 401          # reception has no doctor session
    assert doctor.get("/api/staff/sessions").status_code == 401  # a doctor is not reception
    r = TestClient(app).post("/api/auth/login", json={"email": "desk@test.local", "password": PASSWORD})
    assert r.status_code == 403
    for path in ("/api/queue", "/api/consultations", "/api/patients", "/api/reports/REC-000001", "/api/staff/sessions"):
        assert TestClient(app).get(path).status_code == 401, path


# ---------------------------------------------------------------------------- the full scenario
def test_patient_to_the_right_doctor_and_no_one_else(system):
    app, ids = system
    desk = login(app, "reception")
    s = open_consultation(desk)
    a = app.state.consultations.store.js.read("assignments.json")[s["session_id"]]
    assert a["doctor_id"] == ids["A"] and a["status"] == "assigned"  # least loaded, ties by account id

    phone, v, said = patient_answers(app, s["token"])
    assert v["state"] == "closed" and v["closing"]["type"] in ("completed", "escalated")
    assert v["waiting"]["doctor"] == "Dr A"

    # what was stored follows the contract
    c = app.state.consultations.store.session(s["session_id"])
    record = c["record"]
    assert not records.validate_record(record) or "summary_fr" not in record
    assert "patient_id" not in record["meta"] and record["meta"]["record_id"] == c["record_id"]
    assert record["patient"]["patient_id"] == c["patient_id"]
    statuses = {e["answer"]["extracted"][0]["response_status"] for e in record["conversation"]["exchanges"] if e["answer"]["extracted"]}
    assert {"refused", "skipped"} <= statuses

    # doctor A: it is in the queue, the brief opens, the patient's own words are there verbatim
    doc_a = login(app, "A")
    queue = doc_a.get("/api/queue").json()
    assert [i["record_id"] for i in queue["items"]] == [c["record_id"]]
    rep = doc_a.get(f"/api/reports/{c['record_id']}")
    assert rep.status_code == 200 and rep.json()["report"]["summary_status"] in ("ready", "pending")
    interview = doc_a.get(f"/api/reports/{c['record_id']}/interview").json()
    assert [e["answer"] for e in interview["exchanges"]] == said
    assert doc_a.get("/api/patients").json()["items"][0]["patient_id"] == c["patient_id"]
    assert doc_a.get(f"/api/patients/{c['patient_id']}").status_code == 200

    # doctor B (same specialty) and doctor N (other specialty): nothing, even by guessing the identifiers
    for who in ("B", "N"):
        other = login(app, who)
        assert other.get("/api/queue").json()["items"] == []
        assert other.get("/api/consultations").json()["items"] == []
        assert other.get("/api/patients").json()["items"] == []
        for path in (f"/api/reports/{c['record_id']}", f"/api/reports/{c['record_id']}/interview",
                     f"/api/patients/{c['patient_id']}", f"/api/reports/{c['record_id']}/export.pdf"):
            assert other.get(path).status_code == 404, (who, path)
        assert other.post(f"/api/reports/{c['record_id']}/seen").status_code == 404
        assert other.patch(f"/api/reports/{c['record_id']}/review", json={"rev": 0, "changes": {}}).status_code == 404
        assert other.post(f"/api/reports/{c['record_id']}/sign", json={"rev": 0}).status_code == 404

    # A calls the patient in: the patient's phone shows it
    assert doc_a.post("/api/queue/call-next").json()["record_id"] == c["record_id"]
    assert phone.get("/api/session").json()["waiting"]["called"] is True

    audit = [json.loads(l) for l in (app.state.store.root / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(e["action"] == "consultation.read" and e["outcome"] == "denied" for e in audit)
    assert not any("3andi" in json.dumps(e, ensure_ascii=False) for e in audit)  # no clinical text in the audit
    with app.state.store.tx() as tx:
        assert care.integrity_issues(tx) == []


def test_returning_patient_goes_back_to_their_doctor(system):
    app, ids = system
    desk = login(app, "reception")
    first = open_consultation(desk)
    patient_answers(app, first["token"])
    pid = app.state.consultations.store.session(first["session_id"])["patient_id"]
    again = desk.post("/api/staff/sessions", json={"category": "cardiology", "patient_id": pid}).json()
    a = app.state.store.read("assignments.json")[again["session_id"]]
    assert a["doctor_id"] == ids["A"] and a["method"] == "care_team"  # B has fewer patients, but A is the doctor
    assert [p["full_name"] for p in desk.get("/api/staff/patients", params={"q": pid}).json()]


def test_reception_reassigns_and_access_follows(system):
    app, ids = system
    desk = login(app, "reception")
    s = open_consultation(desk)
    patient_answers(app, s["token"])
    rid = app.state.consultations.store.session(s["session_id"])["record_id"]
    doc_a, doc_b = login(app, "A"), login(app, "B")
    assert desk.post(f"/api/staff/sessions/{s['session_id']}/assign", json={"doctor_id": ids["N"]}).status_code == 422
    assert desk.post(f"/api/staff/sessions/{s['session_id']}/assign", json={"doctor_id": ids["B"]}).status_code == 200
    assert doc_a.get(f"/api/reports/{rid}").status_code == 404
    assert doc_b.get(f"/api/reports/{rid}").status_code == 200
    history = app.state.store.read("assignments.json")[s["session_id"]]["history"]
    assert [h["doctor_id"] for h in history] == [ids["A"], ids["B"]]


def test_specialty_without_a_doctor_stays_unassigned(system):
    app, _ = system
    desk = login(app, "reception")
    s = open_consultation(desk, "dermatology")
    assert app.state.store.read("assignments.json")[s["session_id"]]["status"] == "unassigned"
    phone, v, _ = patient_answers(app, s["token"])
    assert v["waiting"]["doctor"] is None
    for who in ("A", "B", "N"):
        assert login(app, who).get("/api/consultations").json()["items"] == []


def test_model_unavailable_never_completes_a_consultation(tmp_path):
    from sanox_server.app import build
    from sanox_patient.engine import make_engine
    from sanox_patient.service import Settings
    from sanox_doctor import reports
    from sanox_doctor.gemma import GemmaService
    app = build(tmp_path / "d", engine=make_engine("pipeline"), gemma=GemmaService(None, reports.context()),
                settings=Settings(staff_key=None))
    app.state.accounts.create(email="desk@test.local", name="Accueil", role="reception", password=PASSWORD)
    desk = login(app, "reception")
    s = open_consultation(desk)
    phone = TestClient(app)
    r = phone.post("/api/entry", json={"token": s["token"]})
    phone.post("/api/session/consent", json={"accept": True, "version": r.json()["consent_version"]})
    r = phone.post("/api/session/identity", json={"confirm": True})
    assert r.status_code == 503
    c = app.state.consultations.store.session(s["session_id"])
    assert c["state"] == "interview" and c["closing"] is None and c["record"] is None


# ---------------------------------------------------------------------------- storage
def test_corrupt_file_is_restored_from_the_latest_backup(tmp_path):
    js = sanox_core.open_store(tmp_path / "s")
    with js.tx() as tx:
        tx.put("preferences.json", {"U-0001": {"section_order": ["record"]}})
    js.backup()
    (tmp_path / "s" / "preferences.json").write_text("{ broken", encoding="utf-8")
    fresh = sanox_core.open_store(tmp_path / "s")
    assert fresh.read("preferences.json") == {"U-0001": {"section_order": ["record"]}}
    assert list((tmp_path / "s").glob("preferences.json.damaged-*"))


def test_corrupt_file_without_backup_is_an_error_not_an_empty_file(tmp_path):
    js = sanox_core.open_store(tmp_path / "s")
    (tmp_path / "s" / "users.json").write_text("not json", encoding="utf-8")
    with pytest.raises(StorageError):
        sanox_core.open_store(tmp_path / "s").read("users.json")


def test_invalid_data_is_refused_before_it_is_written(tmp_path):
    js = sanox_core.open_store(tmp_path / "s")
    with pytest.raises(StorageError):
        with js.tx() as tx:
            tx.put("users.json", {"U-1": {"id": "U-1", "email": "x@y.z", "role": "doctor", "specialty": "cardiology",
                                          "password_hash": "plain"}})
    assert js.read("users.json") is None
    with pytest.raises(StorageError):
        record_file("../../etc/passwd")
    with pytest.raises(StorageError):
        with js.tx() as tx:
            tx.put("records/REC-1.json", {"meta": {}})


def test_failed_transaction_writes_nothing(tmp_path):
    js = sanox_core.open_store(tmp_path / "s")
    with pytest.raises(RuntimeError):
        with js.tx() as tx:
            tx.put("preferences.json", {"a": 1})
            raise RuntimeError("stop")
    assert js.read("preferences.json") is None


def test_concurrent_writers_do_not_lose_updates(tmp_path):
    js = sanox_core.open_store(tmp_path / "s")
    other = JsonStore(tmp_path / "s")  # a second handle, as another process would have

    def bump(store):
        for _ in range(25):
            with store.tx() as tx:
                c = tx.doc("counters.json", {})
                c["n"] = c.get("n", 0) + 1
                tx.changed("counters.json")

    errors = []

    def run(store):
        try:
            bump(store)
        except Exception as exc:  # noqa: BLE001  (a thread's exception would otherwise be lost)
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(s,)) for s in (js, js, other, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and js.read("counters.json")["n"] == 100
