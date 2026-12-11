"""
Patient accounts: how SanoX knows who scanned the clinic's single QR code.

First visit: the patient creates their profile on their phone (name, sex, date of birth, phone number, then the
medical questions). Next visits: the phone remembers them (a long-lived HttpOnly cookie) and one tap continues; on
another phone, they type their phone number.

What is stored (patient_accounts.json), per patient_id:
  phone_hash   SHA-256 of the normalised number (the number itself is not kept, only its last two digits for display)
  code_hash    PBKDF2 of a 4-digit code (accounts created before sign-in became phone-only; no longer checked)
  devices      SHA-256 of each remembered-phone token
The profile itself is the schema `patient` object in patients.json (sanox_core.care), shared with the doctor side.

Limits, stated plainly: sign-in is by phone number alone, as the clinic asked. Anyone who knows a patient's number
can open that patient's profile and visits. Unknown numbers are rate-limited (5 per 15 minutes) to slow guessing,
but the real fix is a one-time code sent by SMS, not built in this version. Not for real patient data as is.
"""

import hashlib
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sanox_core import care, ids
from sanox_core.jsonstore import JsonStore

from . import profile_form, records

ACCOUNTS = "patient_accounts.json"
SESSIONS = "patient_sessions.json"
SESSION_HOURS = 6
DEVICE_DAYS = 180
MAX_FAILURES, WINDOW = 5, 15 * 60
PHONE = re.compile(r"^0[5-7][0-9]{8}$")  # Algerian mobile numbers, 10 digits


class PatientError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalise_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("213") and len(digits) == 12:
        digits = "0" + digits[3:]
    if not PHONE.match(digits):
        raise PatientError(422, "bad_phone", "رقم التيليفون ماشي صحيح (10 أرقام، يبدا بـ 05 ولا 06 ولا 07).")
    return digits


def age_from(dob: str, today: Optional[date] = None) -> int:
    born = date.fromisoformat(dob)
    today = today or _now().date()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


class Patients:
    def __init__(self, store: JsonStore):
        self.js = store
        self._failures: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ sign-up and sign-in
    def register(self, *, full_name: str, sex: str, date_of_birth: str, phone: str) -> Tuple[str, str, str]:
        """Returns (patient_id, session token, device token)."""
        name = " ".join(str(full_name or "").split())[:120]
        if len(name) < 3 or " " not in name:
            raise PatientError(422, "bad_name", "اكتب الاسم واللقب.")
        if sex not in ("female", "male"):
            raise PatientError(422, "bad_sex", "اختار الجنس.")
        try:
            age = age_from(date_of_birth)
        except (TypeError, ValueError):
            raise PatientError(422, "bad_dob", "تاريخ الميلاد ماشي صحيح.")
        if not 0 <= age <= 120:
            raise PatientError(422, "bad_dob", "تاريخ الميلاد ماشي صحيح.")
        phone = normalise_phone(phone)
        with self.js.tx() as tx:
            accounts = tx.doc(ACCOUNTS, {})
            if any(a["phone_hash"] == _sha(phone) for a in accounts.values()):
                raise PatientError(409, "phone_taken", "هاد الرقم عندو ملف من قبل. ادخل بالرقم تاعك.")
            pid = f"P-{800000 + ids.next_number(tx, 'patient')}"
            profile = records.complete_profile({"patient_id": pid, "full_name": name, "sex": sex, "age": age,
                                                "date_of_birth": date_of_birth}, pid)
            if sex == "female":
                profile["female_profile"] = {"cycle": "unknown", "menopause": False, "pregnancy": {"status": "unknown"}}
            errors = records.validate_profile(profile)
            if errors:
                raise PatientError(422, "bad_profile", errors[0])
            care.upsert_patient(tx, profile, "self_reported")
            device = secrets.token_urlsafe(32)
            accounts[pid] = {"patient_id": pid, "phone_hash": _sha(phone), "phone_end": phone[-2:],
                             "devices": [_sha(device)],
                             "created_at": _now().isoformat(timespec="seconds"), "form": {}}
            tx.changed(ACCOUNTS)
            token = self._open_session(tx, pid)
        return pid, token, device

    def login(self, phone: str, client: str) -> Tuple[str, str, str]:
        """Guesses are counted per caller (unknown numbers), so one person trying numbers is slowed down."""
        phone = normalise_phone(phone)
        self._check(client)
        accounts = self.js.read(ACCOUNTS, {})
        acc = next((a for a in accounts.values() if a["phone_hash"] == _sha(phone)), None)
        if not acc:
            self._fail(client)
            raise PatientError(404, "unknown_phone", "ما لقينا حتى ملف بهاد الرقم. إلا هي أول مرة، حلّ ملف جديد.")
        return self._signed_in(acc["patient_id"], new_device=True)

    def remembered(self, device: Optional[str]) -> Optional[Dict[str, Any]]:
        """The patient this phone remembers: first name only, to greet them and offer to continue."""
        acc = self._by_device(device)
        if not acc:
            return None
        profile = self.profile(acc["patient_id"])
        return {"first_name": profile["full_name"].split(" ")[0], "phone_end": acc["phone_end"]}

    def login_device(self, device: Optional[str]) -> Tuple[str, str, str]:
        acc = self._by_device(device)
        if not acc:
            raise PatientError(401, "unknown_device", "هاد التيليفون ما يعرفكش. ادخل بالرقم تاعك.")
        return self._signed_in(acc["patient_id"], new_device=False, device=device)

    def forget_device(self, device: Optional[str]) -> None:
        if not device:
            return
        with self.js.tx() as tx:
            for a in tx.doc(ACCOUNTS, {}).values():
                if _sha(device) in a["devices"]:
                    a["devices"].remove(_sha(device))
                    tx.changed(ACCOUNTS)

    def from_session(self, token: Optional[str]) -> str:
        s = self.js.read(SESSIONS, {}).get(_sha(token or ""))
        if not token or not s or s["expires_at"] <= _now().isoformat(timespec="seconds"):
            raise PatientError(401, "no_account_session", "ادخل للحساب تاعك.")
        return s["patient_id"]

    def logout(self, token: Optional[str]) -> None:
        with self.js.tx() as tx:
            if tx.doc(SESSIONS, {}).pop(_sha(token or ""), None):
                tx.changed(SESSIONS)

    # ------------------------------------------------------------------ profile
    def profile(self, pid: str) -> Dict[str, Any]:
        return self.js.read(care.PATIENTS, {})[pid]["profile"]

    def form(self, pid: str) -> Dict[str, Any]:
        profile = self.profile(pid)
        answers = self.js.read(ACCOUNTS, {}).get(pid, {}).get("form", {})
        steps = profile_form.steps_for({**profile, "_form": answers})
        return {"first_name": profile["full_name"].split(" ")[0], "full_name": profile["full_name"],
                "sex": profile["sex"], "age": profile.get("age"), "steps": steps,
                "complete": all(s["key"] in answers for s in steps)}

    def answer(self, pid: str, key: str, choices: List[str], other: Optional[str], skipped: bool) -> Dict[str, Any]:
        with self.js.tx() as tx:
            entry = tx.doc(care.PATIENTS, {})[pid]
            acc = tx.doc(ACCOUNTS, {})[pid]
            try:
                updated = profile_form.apply({**entry["profile"], "_form": acc.get("form", {})}, key, choices, other, skipped)
            except ValueError as exc:
                raise PatientError(422, "bad_answer", str(exc))
            acc["form"] = updated["_form"]
            profile = profile_form.schema_profile(updated)
            errors = records.validate_profile(profile)
            if errors:
                raise PatientError(422, "bad_answer", errors[0])
            care.upsert_patient(tx, profile, "self_reported")
            tx.changed(ACCOUNTS)
        return self.form(pid)

    # ------------------------------------------------------------------ internals
    def _by_device(self, device: Optional[str]) -> Optional[Dict[str, Any]]:
        if not device:
            return None
        return next((a for a in self.js.read(ACCOUNTS, {}).values() if _sha(device) in a["devices"]), None)

    def _open_session(self, tx, pid: str) -> str:
        sessions = tx.doc(SESSIONS, {})
        now = _now().isoformat(timespec="seconds")
        for h in [h for h, s in sessions.items() if s["expires_at"] < now]:
            del sessions[h]
        token = secrets.token_urlsafe(32)
        sessions[_sha(token)] = {"patient_id": pid, "created_at": now,
                                 "expires_at": (_now() + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")}
        tx.changed(SESSIONS)
        return token

    def _signed_in(self, pid: str, *, new_device: bool, device: Optional[str] = None) -> Tuple[str, str, str]:
        with self.js.tx() as tx:
            acc = tx.doc(ACCOUNTS, {})[pid]
            if new_device:
                device = secrets.token_urlsafe(32)
                acc["devices"] = (acc["devices"] + [_sha(device)])[-5:]
                tx.changed(ACCOUNTS)
            token = self._open_session(tx, pid)
        with self._lock:
            self._failures.pop(pid, None)
        return pid, token, device

    def _check(self, key: str) -> None:
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if time.monotonic() - t < WINDOW]
            self._failures[key] = recent
            if len(recent) >= MAX_FAILURES:
                raise PatientError(429, "too_many", "بزاف المحاولات. عاود من بعد 15 دقيقة ولا قصد الاستقبال.")

    def _fail(self, key: str) -> None:
        with self._lock:
            self._failures.setdefault(key, []).append(time.monotonic())
