"""
Audit trail: who did what to which consultation, one JSON line per event in audit.jsonl.

Entries name people and objects by identifier only. They never contain answers, names or clinical text.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .jsonstore import JsonStore

AUDIT = "audit.jsonl"


def record(store: JsonStore, action: str, *, actor: Optional[str] = None, target: Optional[str] = None,
           outcome: str = "ok", **details: Any) -> None:
    entry: Dict[str, Any] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": action,
                             "actor": actor or "system", "outcome": outcome}
    if target:
        entry["target"] = target
    entry.update({k: v for k, v in details.items() if v is not None})
    store.append_line(AUDIT, entry)
