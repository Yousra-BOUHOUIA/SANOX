import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sanox_doctor import paths, reports  # noqa: E402

RECORDS = None


def records():
    global RECORDS
    if RECORDS is None:
        RECORDS = []
        for name in ("train.json", "validation.json"):
            with open(paths.SANOX_ROOT / "data" / name, encoding="utf-8") as fh:
                RECORDS += json.load(fh)["records"]
    return RECORDS


def record(record_id):
    return copy.deepcopy(next(r for r in records() if r["meta"]["record_id"] == record_id))


@pytest.fixture(scope="session")
def ctx():
    return reports.context()
