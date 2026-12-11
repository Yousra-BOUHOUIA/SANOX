"""
Kept so the old command still works. The patient routes are served by the single SanoX API:

    uvicorn sanox_server.app:app --app-dir server --port 8000
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "server"))

from sanox_server.app import app  # noqa: E402,F401
