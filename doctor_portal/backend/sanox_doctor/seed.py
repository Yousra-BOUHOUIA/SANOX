"""
Demo data for local runs: one doctor account per specialty and a waiting room filled with interviews taken from
data/train.json and data/validation.json (never test.json). Passwords are generated and written to
var/demo_accounts.json, which is the only place they exist in clear.

    python -m sanox_doctor.seed --reset
"""

import argparse
import json
import random
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone

from . import auth, paths, reports
from .gemma import GemmaService, chat_from_env
from .store import Store

SOURCES = ("train.json", "validation.json")
SHOWCASE = {"cardiology": ["REC-000395"]}

DOCTORS = {
    "general_medicine": "Dr Yasmine Haddad",
    "cardiology": "Dr Karim Benali",
    "neurology": "Dr Nadia Ouali",
    "gastroenterology": "Dr Samir Mansouri",
    "pulmonology": "Dr Leïla Cherif",
    "gynecology": "Dr Imane Boudiaf",
    "urology": "Dr Hichem Saadi",
    "dermatology": "Dr Sarah Belkacem",
    "ent": "Dr Walid Kaci",
    "ophthalmology": "Dr Meriem Ziani",
    "orthopedics_rheumatology": "Dr Amine Rahmani",
    "endocrinology": "Dr Lina Bouzid",
}


def clinic_email(name: str) -> str:
    """Clinic address format nom.prenom@sanox.dz, e.g. "Dr Leïla Cherif" -> cherif.leila@sanox.dz."""
    first, last = name.removeprefix("Dr ").split(" ", 1)
    ascii_ = lambda t: unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower().replace(" ", "-")
    return f"{ascii_(last)}.{ascii_(first)}@sanox.dz"


def load_records():
    out = []
    for name in SOURCES:
        with open(paths.SANOX_ROOT / "data" / name, encoding="utf-8") as fh:
            out += json.load(fh)["records"]
    return out


def pick(records, category, rng, waiting=7, earlier=9):
    pool = [r for r in records if r["category"] == category]
    chosen = [r for r in pool if r["meta"]["record_id"] in SHOWCASE.get(category, [])]
    rest = [r for r in pool if r not in chosen]
    rng.shuffle(rest)
    # keep the mix of closings seen in practice, with at least one escalation and one incomplete interview
    for closing in ("escalated", "incomplete", "abandoned"):
        hit = next((r for r in rest if r["conversation"]["closing"]["type"] == closing), None)
        if hit:
            chosen.append(hit)
            rest.remove(hit)
    chosen += rest[: waiting + earlier - len(chosen)]
    return chosen[:waiting], chosen[waiting:waiting + earlier]


def seed(store: Store, gemma: GemmaService, seed_value: int = 7):
    rng = random.Random(seed_value)
    records = load_records()
    accounts = []
    for category, name in DOCTORS.items():
        password = secrets.token_urlsafe(9)
        email = clinic_email(name)
        store.add_doctor(email, name, category, auth.hash_password(password))
        accounts.append({"email": email, "password": password, "name": name, "specialty": category})

        waiting, earlier = pick(records, category, rng)
        now = datetime.now(timezone.utc)
        for i, rec in enumerate(earlier):
            arrived = now - timedelta(days=1 + i // 3, hours=rng.randint(0, 6), minutes=rng.randint(0, 59))
            store.add_consultation(rec, gemma.headline(rec, rec.get("summary_fr")), [], arrived.isoformat(timespec="seconds"), "done")
        for i, rec in enumerate(waiting):
            arrived = now - timedelta(minutes=(len(waiting) - i) * rng.randint(6, 14))
            store.add_consultation(rec, gemma.headline(rec, rec.get("summary_fr")), [], arrived.isoformat(timespec="seconds"))
    return accounts


def main():
    raise SystemExit("Le jeu de démonstration se crée désormais avec : python -m sanox_server.seed --reset (dossier server/).")


if __name__ == "__main__":
    main()
