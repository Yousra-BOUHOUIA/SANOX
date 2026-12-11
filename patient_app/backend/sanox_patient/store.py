"""
Patient-side persistence on the shared JSON store (server/sanox_core). Same methods as the former SQLite store, so
the consultation service did not change.

A patient session *is* the consultation: one entry in consultations.json. Its live interview (exchanges and
waiting-room messages) is in interviews/<id>.json, the finished schema record in records/<record_id>.json, and
the assignment to a doctor in assignments.json (sanox_core.care).

Consultation fields
  id, category, state, profile (working copy of the schema `patient` object), profile_source, patient_id,
  token_hash, token_expires_at, claimed_at, secret_hash, consent_*, identity_at, current_question, closing,
  summary, record_id, record_errors, engine, ui_language, created_at, last_activity_at, closed_at,
  called_at, queue_state (waiting | called | done), queued_at, ticket, headline, summary_issues, source.
"""

from typing import Any, Dict, List, Optional

from sanox_core import JsonStore, Tx, care, ids, interview_file, record_file

CONS = care.CONSULTATIONS
RECORD_FIELDS = ("record",)  # stored in records/, not in the index


class Store:
    def __init__(self, store: JsonStore):
        self.js = store

    def tx(self):
        return self.js.tx()

    # ------------------------------------------------------------------ consultations
    def insert_session(self, values: Dict[str, Any], tx: Optional[Tx] = None) -> None:
        def run(t: Tx) -> None:
            cons = t.doc(CONS, {})
            entry = {"claimed_at": None, "secret_hash": None, "consent_version": None, "consent_at": None,
                     "identity_at": None, "current_question": None, "closing": None, "summary": None,
                     "record_id": None, "record_errors": None, "closed_at": None, "called_at": None,
                     "queue_state": None, "queued_at": None, "ticket": None, "headline": None,
                     "summary_issues": [], "source": "intake", "patient_id": None, **values}
            cons[values["id"]] = entry
            t.changed(CONS)
        if tx is not None:
            run(tx)
        else:
            with self.js.tx() as t:
                run(t)

    def _with_record(self, c: Optional[Dict[str, Any]], tx: Tx) -> Optional[Dict[str, Any]]:
        if c is None:
            return None
        c["record"] = tx.doc(record_file(c["record_id"])) if c.get("record_id") and c["state"] == "closed" else None
        return c

    def session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self.js.tx() as t:
            return self._with_record(t.doc(CONS, {}).get(session_id), t)

    def session_by_token(self, token_hash: str) -> Optional[Dict[str, Any]]:
        with self.js.tx() as t:
            return self._with_record(next((c for c in t.doc(CONS, {}).values() if c.get("token_hash") == token_hash), None), t)

    def update(self, tx: Tx, session_id: str, **values: Any) -> None:
        cons = tx.doc(CONS, {})
        c = cons[session_id]
        record = values.pop("record", None) if "record" in values else ...
        if record is not ... and record is not None:
            tx.put(record_file(values.get("record_id") or c["record_id"]), record)
        c.update(values)
        tx.changed(CONS)

    # ------------------------------------------------------------------ interview
    def _interview(self, tx: Tx, session_id: str) -> Dict[str, Any]:
        return tx.doc(interview_file(session_id), {"exchanges": [], "messages": []})

    def exchanges(self, session_id: str) -> List[Dict[str, Any]]:
        with self.js.tx() as t:
            return self._interview(t, session_id)["exchanges"]

    def add_exchange(self, tx: Tx, session_id: str, n: int, question: Dict[str, Any], answer: Dict[str, Any],
                     client_msg_id: str, now: str) -> None:
        iv = self._interview(tx, session_id)
        iv["exchanges"].append({"n": n, "question": question, "answer": answer, "client_msg_id": client_msg_id,
                                "created_at": now})
        tx.changed(interview_file(session_id))

    def replace_answer(self, tx: Tx, session_id: str, n: int, answer: Dict[str, Any], client_msg_id: str) -> None:
        iv = self._interview(tx, session_id)
        for e in iv["exchanges"]:
            if e["n"] == n:
                e.setdefault("revisions", []).append({"answer": e["answer"], "client_msg_id": e["client_msg_id"]})
                e["answer"], e["client_msg_id"] = answer, client_msg_id
        tx.changed(interview_file(session_id))

    def seen_message(self, session_id: str, client_msg_id: str) -> bool:
        return any(e["client_msg_id"] == client_msg_id for e in self.exchanges(session_id))

    # ------------------------------------------------------------------ waiting room
    def messages(self, session_id: str) -> List[Dict[str, Any]]:
        with self.js.tx() as t:
            return [{k: m.get(k) for k in ("n", "author", "kind", "topic", "text", "created_at")}
                    for m in self._interview(t, session_id)["messages"]]

    def chat_seen(self, session_id: str, client_msg_id: str) -> bool:
        with self.js.tx() as t:
            return any(m.get("client_msg_id") == client_msg_id for m in self._interview(t, session_id)["messages"])

    def add_messages(self, tx: Tx, session_id: str, items: List[Dict[str, Any]], now: str) -> None:
        iv = self._interview(tx, session_id)
        n = max((m["n"] for m in iv["messages"]), default=0)
        for m in items:
            n += 1
            iv["messages"].append({"n": n, "author": m["author"], "kind": m["kind"], "topic": m.get("topic"),
                                   "text": m.get("text") or "", "client_msg_id": m.get("client_msg_id"), "created_at": now})
        tx.changed(interview_file(session_id))

    def doctor_messages(self, session_id: str) -> int:
        return sum(1 for m in self.messages(session_id) if m["author"] == "patient" and m["kind"] == "for_doctor")

    # ------------------------------------------------------------------ queries
    def day(self, date: str) -> List[Dict[str, Any]]:
        """Every consultation started on this date (YYYY-MM-DD, UTC) at the desk, in order of arrival."""
        with self.js.tx() as t:
            rows = [c for c in t.doc(CONS, {}).values() if c["created_at"][:10] == date and c.get("source") != "seed"]
            return [self._with_record(c, t) for c in sorted(rows, key=lambda c: c["created_at"])]

    def ahead_of(self, s: Dict[str, Any]) -> int:
        with self.js.tx() as t:
            return care.ahead_of(t, s["id"])

    def next_record_number(self, tx: Tx, session_id: str) -> int:
        c = tx.doc(CONS, {})[session_id]
        if c.get("record_number"):
            return c["record_number"]
        c["record_number"] = ids.next_number(tx, "record")
        tx.changed(CONS)
        return c["record_number"]

    def stale(self, states: tuple, before: str) -> List[str]:
        with self.js.tx() as t:
            return [cid for cid, c in t.doc(CONS, {}).items() if c["state"] in states and c["last_activity_at"] < before]
