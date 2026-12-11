"""
Staff accounts (doctors and reception) and their login sessions.

Passwords are hashed with PBKDF2-SHA256 (240 000 iterations, 16-byte salt). A login gives a random token in an
HttpOnly cookie; only its SHA-256 is stored, so a copy of auth_sessions.json does not let anyone log in.
Repeated wrong passwords for one address are slowed down (429) for a few minutes.
"""

import hashlib
import hmac
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from .jsonstore import JsonStore, Tx
from . import ids

ITERATIONS = 240_000
SESSION_HOURS = 12
ROLES = ("doctor", "reception")
MAX_FAILURES = 5
FAILURE_WINDOW = 15 * 60

USERS = "users.json"
SESSIONS = "auth_sessions.json"


class AuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(candidate.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def public(user: Dict[str, Any]) -> Dict[str, Any]:
    return {k: user[k] for k in ("id", "email", "name", "role", "specialty") if k in user}


def validate_users(users: Any) -> List[str]:
    errors = []
    if not isinstance(users, dict):
        return ["users.json doit être un objet"]
    emails = set()
    for uid, u in users.items():
        if u.get("id") != uid:
            errors.append(f"{uid}: identifiant incohérent")
        if u.get("role") not in ROLES:
            errors.append(f"{uid}: rôle inconnu {u.get('role')}")
        if u.get("role") == "doctor" and not u.get("specialty"):
            errors.append(f"{uid}: spécialité manquante")
        if not str(u.get("password_hash", "")).startswith("pbkdf2_sha256$"):
            errors.append(f"{uid}: mot de passe non haché")
        email = str(u.get("email", "")).lower()
        if "@" not in email or email in emails:
            errors.append(f"{uid}: adresse e-mail absente ou en double")
        emails.add(email)
    return errors


class Accounts:
    def __init__(self, store: JsonStore):
        self.store = store
        self._failures: Dict[str, List[float]] = {}
        self._flock = threading.Lock()

    # ------------------------------------------------------------------ users
    def create(self, *, email: str, name: str, role: str, password: str, specialty: Optional[str] = None,
               tx: Optional[Tx] = None) -> Dict[str, Any]:
        if role not in ROLES:
            raise ValueError(f"unknown role {role}")
        if len(password) < 10:
            raise ValueError("password too short (10 characters minimum)")

        def run(t: Tx) -> Dict[str, Any]:
            users = t.doc(USERS, {})
            if any(u["email"] == email.strip().lower() for u in users.values()):
                raise ValueError(f"{email} already exists")
            uid = ids.next_id(t, "user", "U-{:04d}")
            users[uid] = {"id": uid, "email": email.strip().lower(), "name": name.strip(), "role": role,
                          "specialty": specialty if role == "doctor" else None, "active": True,
                          "password_hash": hash_password(password), "created_at": _now().isoformat(timespec="seconds")}
            t.changed(USERS)
            return users[uid]

        if tx is not None:
            return run(tx)
        with self.store.tx() as t:
            return run(t)

    def get(self, user_id: str) -> Optional[Dict[str, Any]]:
        return self.store.read(USERS, {}).get(user_id)

    def doctors(self, specialty: Optional[str] = None) -> List[Dict[str, Any]]:
        return [u for u in self.store.read(USERS, {}).values()
                if u["role"] == "doctor" and u.get("active", True) and (specialty is None or u["specialty"] == specialty)]

    # ------------------------------------------------------------------ sessions
    def login(self, email: str, password: str) -> tuple:
        key = email.strip().lower()
        self._check_rate(key)
        user = next((u for u in self.store.read(USERS, {}).values() if u["email"] == key), None)
        if not user or not user.get("active", True) or not check_password(password, user["password_hash"]):
            self._fail(key)
            raise AuthError(401, "Adresse e-mail ou mot de passe incorrect.")
        with self._flock:
            self._failures.pop(key, None)
        token = secrets.token_urlsafe(32)
        expires = _now() + timedelta(hours=SESSION_HOURS)
        with self.store.tx() as t:
            sessions = t.doc(SESSIONS, {})
            now = _now().isoformat(timespec="seconds")
            for h in [h for h, s in sessions.items() if s["expires_at"] < now]:
                del sessions[h]
            sessions[_token_hash(token)] = {"user_id": user["id"], "created_at": now,
                                            "expires_at": expires.isoformat(timespec="seconds")}
            t.changed(SESSIONS)
        return token, user

    def user_for(self, token: Optional[str]) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        s = self.store.read(SESSIONS, {}).get(_token_hash(token))
        if not s or s["expires_at"] <= _now().isoformat(timespec="seconds"):
            return None
        user = self.get(s["user_id"])
        return user if user and user.get("active", True) else None

    def logout(self, token: Optional[str]) -> None:
        if not token:
            return
        with self.store.tx() as t:
            sessions = t.doc(SESSIONS, {})
            if sessions.pop(_token_hash(token), None):
                t.changed(SESSIONS)

    def _check_rate(self, key: str) -> None:
        with self._flock:
            recent = [t for t in self._failures.get(key, []) if time.monotonic() - t < FAILURE_WINDOW]
            self._failures[key] = recent
            if len(recent) >= MAX_FAILURES:
                raise AuthError(429, "Trop de tentatives. Réessayez dans quelques minutes.")

    def _fail(self, key: str) -> None:
        with self._flock:
            self._failures.setdefault(key, []).append(time.monotonic())
