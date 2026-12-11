"""
Development helper: creates a consultation session and prints its QR link.

  python -m sanox_patient.new_session --category cardiology            # synthetic profile from data/train.json
  python -m sanox_patient.new_session --category neurology --no-profile # the patient fills in identity fields

Writes to the same JSON data directory as the API (SANOX_DATA_DIR). The reception page /accueil does the
same through the API and also draws the QR code.
"""

import argparse
import os

import sanox_core

from . import paths, records  # noqa: F401  (paths puts server/ on sys.path)
from .engine import make_engine
from .service import Consultations
from .store import Store


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--category", required=True, choices=records.categories())
    ap.add_argument("--no-profile", action="store_true")
    ap.add_argument("--base-url", default=os.environ.get("SANOX_PUBLIC_URL", "http://localhost:3200"))
    args = ap.parse_args()
    consultations = Consultations(Store(sanox_core.open_store()), make_engine("dev"))
    profile = None if args.no_profile else records.synthetic_profile(args.category)
    token, s = consultations.create(args.category, profile, "none" if args.no_profile else "synthetic")
    print(f"{args.base_url.rstrip('/')}/q/{token}")
    print(f"expire le {s['token_expires_at']} · session {s['id']}")


if __name__ == "__main__":
    main()
