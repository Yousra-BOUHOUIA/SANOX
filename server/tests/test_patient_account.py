"""The clinic's single QR: a patient signs up once, fills their profile by tapping, and starts a visit."""

from fastapi.testclient import TestClient

from conftest import login

NEW = {"full_name": "Amina Test", "sex": "female", "date_of_birth": "1990-04-12", "phone": "0550 12 34 56"}


def sign_up(app, **over):
    phone = TestClient(app)
    r = phone.post("/api/account/register", json={**NEW, **over})
    assert r.status_code == 201, r.text
    return phone, r.json()


def test_sign_up_checks_what_it_is_given(system):
    app, _ = system
    c = TestClient(app)
    assert c.post("/api/account/register", json={**NEW, "phone": "12345"}).json()["detail"]["code"] == "bad_phone"
    assert c.post("/api/account/register", json={**NEW, "full_name": "Amina"}).json()["detail"]["code"] == "bad_name"
    sign_up(app)
    assert c.post("/api/account/register", json=NEW).status_code == 409  # same number
    raw = (app.state.store.root / "patient_accounts.json").read_text(encoding="utf-8")
    assert "0550123456" not in raw  # only a hash of the number and its last two digits


def test_profile_by_taps_becomes_the_schema_profile(system):
    app, _ = system
    phone, form = sign_up(app)
    assert {"chronic", "allergies", "cycle", "pregnancy"} <= {s["key"] for s in form["steps"]} and not form["complete"]
    phone.put("/api/account/profile/chronic", json={"choices": ["diabete"], "other": "La goutte"})
    phone.put("/api/account/profile/allergies", json={"choices": ["none"]})
    phone.put("/api/account/profile/surgeries", json={"skip": True})
    phone.put("/api/account/profile/tobacco", json={"choices": ["non"]})
    phone.put("/api/account/profile/cycle", json={"choices": ["menopause"]})
    assert phone.put("/api/account/profile/allergies", json={"choices": ["none", "penicilline"]}).status_code == 422
    assert phone.put("/api/account/profile/chronic", json={"choices": ["made_up"]}).status_code == 422
    pid = next(iter(app.state.store.read("patient_accounts.json")))
    p = app.state.store.read("patients.json")[pid]["profile"]
    assert [i["condition"] for i in p["medical_history"]["items"]] == ["Diabète", "La goutte"]
    assert p["allergies"] == {"status": "none", "items": []}
    assert p["surgical_history"]["status"] == "unknown"
    assert p["lifestyle"]["items"] == [{"aspect": "Tabac", "details": "Non-fumeur"}]
    assert p["female_profile"]["menopause"] is True and p["age"] >= 30 and "_form" not in p


def test_phone_number_signs_in_and_unknown_numbers_are_rate_limited(system):
    app, _ = system
    phone, _ = sign_up(app)
    phone.post("/api/account/logout")
    assert phone.get("/api/account").status_code == 401
    assert phone.get("/api/account/remembered").json()["patient"] == {"first_name": "Amina", "phone_end": "56"}
    assert phone.post("/api/account/login", json={}).status_code == 200  # the remembered phone: one tap
    other = TestClient(app)
    assert other.get("/api/account/remembered").json()["patient"] is None
    assert other.get("/api/account").status_code == 401
    assert other.post("/api/account/login", json={"phone": "0550 12 34 56"}).status_code == 200  # another phone: the number
    guesser = TestClient(app)
    tries = [guesser.post("/api/account/login", json={"phone": f"066100000{i}"}).status_code for i in range(6)]
    assert tries[:5] == [404] * 5 and tries[-1] == 429
    phone.post("/api/account/logout", params={"forget": "true"})
    assert phone.get("/api/account/remembered").json()["patient"] is None


def test_visit_goes_to_the_chosen_doctor_with_the_full_profile(system):
    app, ids = system
    phone, _ = sign_up(app)
    phone.put("/api/account/profile/chronic", json={"choices": ["hta"]})
    doctors = phone.get("/api/clinic").json()["doctors"]
    assert {d["name"] for d in doctors} == {"Dr A", "Dr B", "Dr N"}
    v = phone.post("/api/account/visit", json={"doctor_id": ids["B"]}).json()
    assert v["state"] == "welcome"
    v = phone.post("/api/session/consent", json={"accept": True, "version": v["consent_version"]}).json()
    assert v["state"] == "interview"  # signed in: no identity screen
    current = v["interview"]["current"]
    assert current["choices"] and "وجع في الصدر (douleur thoracique)" in current["choices"]["options"]
    v = phone.post("/api/interview/answer", json={"client_msg_id": "tap-000001", "text": current["choices"]["options"][-1]}).json()
    assert v["interview"]["turns"][0]["answer"] == current["choices"]["options"][-1]
    again = phone.post("/api/account/visit", json={"doctor_id": ids["B"]}).json()
    assert again["state"] == "interview"  # same day, same doctor: the visit is resumed, not duplicated
    phone.post("/api/interview/stop")

    rid = app.state.consultations.store.session(
        next(c for c in app.state.store.read("consultations.json"))
    )["record_id"]
    doc_b = login(app, "B")
    rep = doc_b.get(f"/api/reports/{rid}")
    assert rep.status_code == 200
    pid = rep.json()["patient_id"]
    assert doc_b.get(f"/api/patients/{pid}").json()["profile"]["medical_history"]["items"][0]["condition"] == "Hypertension artérielle"
    assert rep.json()["report"]["header"]["full_name"] == "Amina Test"
    assert doc_b.get("/api/queue").json()["items"][0]["patient_name"] == "Amina Test"
    assert [i["record_id"] for i in doc_b.get("/api/consultations", params={"q": "amina"}).json()["items"]] == [rid]
    assert login(app, "A").get(f"/api/reports/{rid}").status_code == 404


def test_patient_sees_own_visits_and_the_doctors_progress_never_anyone_elses(system):
    app, ids = system
    phone, _ = sign_up(app)
    v = phone.post("/api/account/visit", json={"doctor_id": ids["B"]}).json()
    [row] = phone.get("/api/account/consultations").json()["items"]
    assert (row["status"], row["resumable"], row["doctor"]) == ("not_started", True, "Dr B")

    v = phone.post("/api/session/consent", json={"accept": True, "version": v["consent_version"]}).json()
    phone.post("/api/interview/answer", json={"client_msg_id": "tap-000001", "text": "rassi yoja3ni"})
    assert phone.get("/api/account/consultations").json()["items"][0]["status"] == "in_progress"
    phone.post("/api/interview/stop")

    [row] = phone.get("/api/account/consultations").json()["items"]
    assert (row["status"], row["review"], row["resumable"]) == ("incomplete", "none", False)
    detail = phone.get(f"/api/account/consultations/{row['id']}").json()
    assert detail["answers"][0]["answer"] == "rassi yoja3ni"  # verbatim
    assert "report" not in detail and "summary_fr" not in str(detail)  # the doctor's side stays the doctor's

    doc_b = login(app, "B")
    rid = doc_b.get("/api/queue").json()["items"][0]["record_id"]
    doc_b.post(f"/api/reports/{rid}/seen")
    assert phone.get("/api/account/consultations").json()["items"][0]["review"] == "seen"
    rev = doc_b.get(f"/api/reports/{rid}").json()["review"]["rev"]
    assert doc_b.post(f"/api/reports/{rid}/sign", json={"rev": rev}).status_code == 200
    assert phone.get("/api/account/consultations").json()["items"][0]["review"] == "validated"
    by = lambda status: [i["record_id"] for i in doc_b.get("/api/consultations", params={"status": status}).json()["items"]]
    assert rid in by("incomplete") and rid in by("signed")
    assert rid not in by("escalated") and rid not in by("completed") and rid not in by("to_sign")

    other, _ = sign_up(app, phone="0661 22 33 44", full_name="Other Test")
    assert other.get("/api/account/consultations").json()["items"] == []
    assert other.get(f"/api/account/consultations/{row['id']}").status_code == 404
    assert TestClient(app).get("/api/account/consultations").status_code == 401
