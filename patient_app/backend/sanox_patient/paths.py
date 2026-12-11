import os
import sys
from pathlib import Path

SANOX_ROOT = Path(os.environ.get("SANOX_ROOT") or Path(__file__).resolve().parents[3])
BACKEND_DIR = Path(__file__).resolve().parents[1]  # holds .env and the clinic sheet, wherever the data lives


def data_dir() -> Path:
    """Read when needed, so a SANOX_PATIENT_DATA set in .env is honoured too."""
    return Path(os.environ.get("SANOX_PATIENT_DATA") or BACKEND_DIR / "var")

CONFIG_PATH = SANOX_ROOT / "configs" / "clinical_interview_config.json"
SCHEMA_PATH = SANOX_ROOT / "schemas" / "patient_record_schema.json"
TRAIN_PATH = SANOX_ROOT / "data" / "train.json"  # synthetic profiles for development sessions only

if str(SANOX_ROOT) not in sys.path:
    sys.path.insert(0, str(SANOX_ROOT))

SERVER_DIR = SANOX_ROOT / "server"  # sanox_core: the shared JSON storage and access rules
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
