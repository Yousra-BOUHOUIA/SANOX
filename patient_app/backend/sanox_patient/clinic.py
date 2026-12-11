"""
The clinic's information sheet: the ONLY source of answers to practical questions (payment, opening hours,
documents to bring...). SanoX never writes such an answer itself: it shows the clinic's own sentence or, when the
sheet has nothing on the topic, passes the question on.

The sheet is a JSON file named by SANOX_CLINIC_SHEET (a path, relative to patient_app/backend or absolute):

    {"answers": {"payment": "...", "hours": "...", "documents": "..."}}

Without a sheet, every message goes to the doctor.
"""

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Dict

from . import paths

# Topics a sheet may answer. Anything about health, symptoms or treatment is never a "practical" topic.
TOPICS = ("payment", "hours", "documents")


@lru_cache(maxsize=1)
def sheet() -> Dict[str, str]:
    name = os.environ.get("SANOX_CLINIC_SHEET")
    if not name:
        return {}
    path = Path(name)
    if not path.is_absolute():
        path = paths.BACKEND_DIR / path
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: str(v).strip() for k, v in data.get("answers", {}).items() if k in TOPICS and str(v).strip()}
