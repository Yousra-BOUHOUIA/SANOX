"""Sequential identifiers, kept in counters.json and taken inside the caller's transaction."""

from .jsonstore import Tx

COUNTERS = "counters.json"


def next_number(tx: Tx, name: str) -> int:
    counters = tx.doc(COUNTERS, {})
    counters[name] = counters.get(name, 0) + 1
    tx.changed(COUNTERS)
    return counters[name]


def next_id(tx: Tx, name: str, pattern: str) -> str:
    return pattern.format(next_number(tx, name))
