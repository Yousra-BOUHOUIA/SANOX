import os
import sys
from pathlib import Path

SANOX_ROOT = Path(os.environ.get("SANOX_ROOT") or Path(__file__).resolve().parents[3])
NOTEBOOK_SHARED = SANOX_ROOT / "SANOX_notebooks"
DATA_DIR = Path(os.environ.get("SANOX_PORTAL_DATA") or Path(__file__).resolve().parents[1] / "var")

CONFIG_PATH = SANOX_ROOT / "configs" / "clinical_interview_config.json"
SCHEMA_PATH = SANOX_ROOT / "schemas" / "patient_record_schema.json"

for p in (SANOX_ROOT, NOTEBOOK_SHARED):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

SERVER_DIR = SANOX_ROOT / "server"  # sanox_core: the shared JSON storage and access rules
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
