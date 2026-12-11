import os
import sys
from pathlib import Path

os.environ["SANOX_NO_AUTOBUILD"] = "1"
os.environ.pop("SANOX_STAFF_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from sanox_server.app import build  # noqa: E402
from sanox_core.accounts import Accounts  # noqa: E402
from sanox_patient.engine import make_engine  # noqa: E402
from sanox_patient.providers import GuardedEngine  # noqa: E402
from sanox_patient.service import Settings  # noqa: E402
from sanox_doctor import reports  # noqa: E402
from sanox_doctor.gemma import GemmaService  # noqa: E402

PASSWORD = "test-only-" + "password"


@pytest.fixture()
def system(tmp_path):
    """The real SanoX API on a fresh data directory: reception, two cardiologists (A, B), one neurologist."""
    app = build(tmp_path / "data", engine=GuardedEngine(make_engine("dev"), timeout=10), gemma=GemmaService(None, reports.context()),
                settings=Settings(staff_key=None))
    acc: Accounts = app.state.accounts
    people = {
        "reception": acc.create(email="desk@test.local", name="Accueil test", role="reception", password=PASSWORD),
        "A": acc.create(email="a@test.local", name="Dr A", role="doctor", specialty="cardiology", password=PASSWORD),
        "B": acc.create(email="b@test.local", name="Dr B", role="doctor", specialty="cardiology", password=PASSWORD),
        "N": acc.create(email="n@test.local", name="Dr N", role="doctor", specialty="neurology", password=PASSWORD),
    }
    return app, {k: v["id"] for k, v in people.items()}


def login(app, who, route="/api/auth/login"):
    client = TestClient(app)
    email = {"reception": "desk@test.local", "A": "a@test.local", "B": "b@test.local", "N": "n@test.local"}[who]
    if who == "reception":
        route = "/api/staff/login"
    r = client.post(route, json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return client
