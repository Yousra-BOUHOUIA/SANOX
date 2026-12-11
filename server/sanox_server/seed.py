"""
Demo data for local runs, synthetic only (data/train.json and data/validation.json; never a test file).

    python -m sanox_server.seed            # fills an empty data directory
    python -m sanox_server.seed --reset    # deletes the data directory first (asks for confirmation)

Creates one reception account, one doctor per specialty (two in general medicine and in cardiology, to show that
doctors of the same specialty do not see each other's patients) and, for each doctor, a few waiting patients and
yesterday's consultations, assigned explicitly. Passwords are generated and written only to
server/var/demo_accounts.json (git-ignored); they are never printed.
"""

import argparse
import json
import os
import random
import secrets
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("SANOX_NO_AUTOBUILD", "1")
from sanox_server.app import SERVER_DIR  # noqa: E402  (sets sys.path for the packages below)

import sanox_core  # noqa: E402
from sanox_core.accounts import Accounts  # noqa: E402
from sanox_doctor import reports  # noqa: E402
from sanox_doctor.gemma import GemmaService  # noqa: E402
from sanox_doctor.seed import DOCTORS, clinic_email, load_records, pick  # noqa: E402
from sanox_doctor.store import Store  # noqa: E402

EXTRA_DOCTORS = {"general_medicine": "Dr Rania Belaid", "cardiology": "Dr Omar Khelifi"}
RECEPTION = ("Accueil SanoX", "accueil@sanox.dz")
ACCOUNTS_FILE = SERVER_DIR / "var" / "demo_accounts.json"


def seed(js, seed_value: int = 7, waiting: int = 4, earlier: int = 5):
    rng = random.Random(seed_value)
    records = load_records()
    accounts, out = Accounts(js), []
    store = Store(js)
    gemma = GemmaService(None, reports.context())  # composed headlines; the demo never calls a model

    password = secrets.token_urlsafe(12)
    accounts.create(email=RECEPTION[1], name=RECEPTION[0], role="reception", password=password)
    out.append({"role": "reception", "email": RECEPTION[1], "password": password, "name": RECEPTION[0]})

    staff = [(c, n) for c, n in DOCTORS.items()] + list(EXTRA_DOCTORS.items())
    used = set()
    for category, name in staff:
        password = secrets.token_urlsafe(12)
        user = accounts.create(email=clinic_email(name), name=name, role="doctor", password=password, specialty=category)
        out.append({"role": "doctor", "email": user["email"], "password": password, "name": name, "specialty": category})

        pool = [r for r in records if r["meta"]["record_id"] not in used]
        now_wait, before = pick(pool, category, rng, waiting, earlier)
        now = datetime.now(timezone.utc)
        for i, rec in enumerate(before):
            used.add(rec["meta"]["record_id"])
            at = now - timedelta(days=1 + i // 3, hours=rng.randint(0, 6), minutes=rng.randint(0, 59))
            store.add_consultation(rec, gemma.headline(rec, rec.get("summary_fr")), [], at.isoformat(timespec="seconds"),
                                   "done", doctor_id=user["id"], source="seed", by="seed")
        for i, rec in enumerate(now_wait):
            used.add(rec["meta"]["record_id"])
            at = now - timedelta(minutes=(len(now_wait) - i) * rng.randint(6, 14))
            store.add_consultation(rec, gemma.headline(rec, rec.get("summary_fr")), [], at.isoformat(timespec="seconds"),
                                   doctor_id=user["id"], source="seed", by="seed")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete the data directory first")
    ap.add_argument("--yes", action="store_true", help="do not ask before --reset")
    args = ap.parse_args()
    root = sanox_core.data_dir()
    if args.reset and root.exists():
        if not (root / "meta.json").exists():
            sys.exit(f"{root} ne ressemble pas à un dossier de données SanoX : rien n'est supprimé.")
        if not args.yes and input(f"Supprimer toutes les données de {root} ? (oui/non) ").strip().lower() != "oui":
            sys.exit("Annulé.")
        shutil.rmtree(root)
    js = sanox_core.open_store(root)
    if js.read("users.json", {}):
        sys.exit("Le dossier de données contient déjà des comptes. Utilisez --reset pour repartir de zéro.")
    out = seed(js)
    js.backup("seed")
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    ACCOUNTS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    doctors = sum(1 for a in out if a["role"] == "doctor")
    print(f"{doctors} médecins et 1 compte d'accueil créés. Identifiants : {ACCOUNTS_FILE}")


if __name__ == "__main__":
    main()
