import json

import pytest
from fastapi.testclient import TestClient

from sanox_doctor import auth, pdf
from sanox_doctor.api import create_app
from sanox_doctor.gemma import GemmaService
from sanox_doctor.store import Store
from sanox_core import open_store

from conftest import record
from test_gemma import FakeGemma

PASSWORD = "test-only-" + "cardio"


@pytest.fixture()
def setup(tmp_path, ctx):
    store = Store(open_store(tmp_path / "t"))
    store.add_doctor("benali.karim@sanox.dz", "Dr Test Cardio", "cardiology", auth.hash_password(PASSWORD))
    store.add_doctor("ouali.nadia@sanox.dz", "Dr Test Neuro", "neurology", auth.hash_password(PASSWORD))
    for rid in ("REC-000395",):
        rec = record(rid)
        store.add_consultation(rec, {"text": "Femme de 76 ans, essoufflement, depuis 3 mois", "source": "composed"}, [])
    fake = FakeGemma()
    app = create_app(store, GemmaService(fake, ctx), ingest_key="k-test")
    return TestClient(app), store, fake


def login(client, email="benali.karim@sanox.dz"):
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()


def test_login_and_session(setup):
    client, _, _ = setup
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": "benali.karim@sanox.dz", "password": "nope"}).status_code == 401
    me = login(client)
    assert me["specialty_label"] == "Cardiologie" and me["name"] == "Dr Test Cardio"
    assert client.get("/api/me").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401


def test_queue_and_call_next(setup):
    client, _, _ = setup
    login(client)
    q = client.get("/api/queue").json()
    assert q["waiting"] == 1 and q["items"][0]["headline"].startswith("Femme de 76 ans")
    assert q["items"][0]["flags"]["patient_question"] == 1
    called = client.post("/api/queue/call-next").json()
    assert called["record_id"] == "REC-000395"
    assert client.get("/api/queue").json()["called"]["record_id"] == "REC-000395"
    assert client.post("/api/queue/call-next").status_code == 409


def test_other_specialty_cannot_open_the_report(setup):
    client, _, _ = setup
    login(client, "ouali.nadia@sanox.dz")
    assert client.get("/api/reports/REC-000395").status_code == 404
    assert client.get("/api/queue").json()["items"] == []


def test_edit_persist_sign_reopen(setup):
    client, _, _ = setup
    login(client)
    data = client.get("/api/reports/REC-000395").json()
    assert data["review"]["state"] == "new" and data["review"]["rev"] == 0

    r = client.patch("/api/reports/REC-000395/review",
                     json={"rev": 0, "changes": {"edits": {"chief_complaint:1": "Dyspnée d'effort", "nope:9": "x"},
                                                  "section_order": ["record", "reported", "bogus"], "note": "DG à préciser"}})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["edits"] == {"chief_complaint:1": "Dyspnée d'effort"}
    assert r.json()["data"]["section_order"] == ["record", "reported"]

    stale = client.patch("/api/reports/REC-000395/review", json={"rev": 0, "changes": {"note": "x"}})
    assert stale.status_code == 409

    again = client.get("/api/reports/REC-000395").json()
    assert again["review"]["state"] == "seen" and again["review"]["rev"] == 1
    assert again["review"]["data"]["edits"]["chief_complaint:1"] == "Dyspnée d'effort"

    blocked = client.post("/api/reports/REC-000395/sign", json={"rev": 1})
    assert blocked.status_code == 422
    assert [a["abbreviation"] for a in blocked.json()["detail"]["abbreviations"]] == ["DG"]

    r = client.patch("/api/reports/REC-000395/review", json={"rev": 1, "changes": {"abbreviation_choices": {"DG": "diagnostic"}}})
    assert r.status_code == 200
    signed = client.post("/api/reports/REC-000395/sign", json={"rev": 2})
    assert signed.status_code == 200, signed.text
    assert signed.json()["version"] == 1

    assert client.patch("/api/reports/REC-000395/review", json={"rev": 3, "changes": {"note": "x"}}).status_code == 423
    v = client.get("/api/reports/REC-000395/versions/1").json()
    fact = next(f for s in v["report"]["sections"] for f in s.get("facts", []) if f["id"] == "chief_complaint:1")
    assert fact["summary"] == "Dyspnée d'effort" and fact["generated"] == "Essoufflement"
    assert v["report"]["signed_by"] == "Dr Test Cardio"
    assert v["report"]["abbreviation_choices"] == {"DG": "diagnostic"}

    reopened = client.post("/api/reports/REC-000395/reopen").json()
    assert reopened["state"] == "seen"
    assert client.patch("/api/reports/REC-000395/review", json={"rev": reopened["rev"], "changes": {"note": "suite"}}).status_code == 200
    assert client.post("/api/reports/REC-000395/sign", json={"rev": reopened["rev"] + 1}).json()["version"] == 2
    assert len(client.get("/api/reports/REC-000395").json()["versions"]) == 2


def test_pdf_source_includes_review_and_no_chat(setup, monkeypatch):
    client, _, _ = setup
    login(client)
    client.patch("/api/reports/REC-000395/review", json={"rev": 0, "changes": {"edits": {"chief_complaint:1": "Dyspnée d'effort"},
                                                                         "note": "TA à 16 & 100% observance"}})
    sources = []
    monkeypatch.setattr(pdf, "compile_pdf", lambda src: sources.append(src) or b"%PDF-1.7 test")
    r = client.get("/api/reports/REC-000395/export.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert 'filename="brief-' in r.headers["content-disposition"]
    tex = sources[0]
    assert "Dyspnée d'effort" + "\\textsuperscript{*}" in tex
    assert r"TA à 16 \& 100\% observance" in tex
    assert "ينقص" not in tex and r"\section{Dossier du patient}" in tex
    assert tex.index("Dossier du patient") < tex.index("Signes rapportés par le patient") < tex.index("{Chronologie}")


def test_pdf_without_latex_engine(setup, monkeypatch):
    client, _, _ = setup
    login(client)
    monkeypatch.setattr(pdf, "engine", lambda: None)
    r = client.get("/api/reports/REC-000395/export.pdf")
    assert r.status_code == 503 and "LaTeX" in r.json()["detail"]


def test_queue_puts_warning_signs_first(tmp_path, ctx):
    store = Store(open_store(tmp_path / "q"))
    store.add_doctor("benali.karim@sanox.dz", "Dr Test", "cardiology", auth.hash_password(PASSWORD))
    store.add_consultation(record("REC-000395"), {"text": "a", "source": "composed"}, [], "2026-12-09T08:00:00+00:00")
    store.add_consultation(record("REC-000774"), {"text": "b", "source": "composed"}, [], "2026-12-09T09:00:00+00:00")
    client = TestClient(create_app(store, GemmaService(None, ctx), ingest_key="k"))
    login(client)
    assert [i["record_id"] for i in client.get("/api/queue").json()["items"]] == ["REC-000774", "REC-000395"]
    assert client.post("/api/queue/call-next").json()["record_id"] == "REC-000774"


def test_preferences(setup):
    client, _, _ = setup
    login(client)
    out = client.put("/api/me/preferences", json={"section_order": ["record", "chronology", "x"]}).json()
    assert out == {"section_order": ["record", "chronology"]}
    assert client.get("/api/me").json()["preferences"]["section_order"] == ["record", "chronology"]


def test_ingest_from_the_interview(setup):
    client, store, fake = setup
    rec = record("REC-000395")
    fake.summary = rec.pop("summary_fr")
    rec["meta"]["record_id"] = "REC-NEW-1"
    assert client.post("/api/records", json=rec).status_code == 403
    r = client.post("/api/records", json=rec, headers={"X-Sanox-Ingest-Key": "k-test"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["summary_status"] == "ready" and body["headline"]["source"] == "gemma"
    stored = store.consultation("REC-NEW-1")["record"]
    assert stored["summary_fr"] == fake.summary
    assert client.post("/api/records", json=rec, headers={"X-Sanox-Ingest-Key": "k-test"}).status_code == 409


def test_ingest_keeps_record_when_summary_is_rejected(setup):
    client, store, fake = setup
    rec = record("REC-000395")
    bad = rec.pop("summary_fr")
    bad["text"] += " ينقص عليا النفس"
    fake.summary = bad
    rec["meta"]["record_id"] = "REC-NEW-2"
    body = client.post("/api/records", json=rec, headers={"X-Sanox-Ingest-Key": "k-test"}).json()
    assert body["summary_status"] == "pending" and body["summary_issues"]
    assert "summary_fr" not in store.consultation("REC-NEW-2")["record"]
    login(client)
    rep = client.get("/api/reports/REC-NEW-2").json()["report"]
    assert rep["summary_status"] == "pending" and rep["summary_issues"] == body["summary_issues"]


def test_doctor_never_receives_the_chat(setup):
    client, _, _ = setup
    login(client)
    body = client.get("/api/reports/REC-000395").text
    assert '"transcript":[]' in body.replace(" ", "")
    assert "ينقص" not in body and '"original"' not in body
