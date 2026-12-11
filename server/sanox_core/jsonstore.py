"""
JSON file storage shared by the patient and doctor applications.

Every file lives under one data directory. Business code never opens these files: it goes through a transaction,

    with store.tx() as tx:
        users = tx.doc("users.json", {})
        users[uid] = {...}
        tx.changed("users.json")

which holds the store lock (one thread and one process at a time), reads each file once, and writes the files it
changed when the block ends without error. Writes are atomic (temporary file, fsync, rename), so a crash leaves
either the old or the new file, never half of one. If a file cannot be parsed, the newest backup that can is used
instead and the event is logged; the damaged file is kept next to it for inspection.

Limits, by design for this phase: a transaction that changes several files writes them one after the other, so a
crash in between can leave the earlier files written. Callers order their writes so that this is harmless (the
record before the index that points to it). Moving to a database later means reimplementing this module only.
"""

import copy
import json
import logging
import os
import secrets
import shutil
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Set

log = logging.getLogger("sanox.storage")

STORAGE_VERSION = 1
LOCK_STALE_SECONDS = 30
BACKUPS_KEPT = 12


class StorageError(RuntimeError):
    """The data directory cannot be read or written safely."""


class _ProcessLock:
    """A lock file shared by every process using the data directory (the API, the seed and CLI tools)."""

    def __init__(self, path: Path):
        self.path = path

    def acquire(self, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {time.time():.0f}".encode())
                os.close(fd)
                return
            except (FileExistsError, PermissionError):  # Windows: a lock file being deleted refuses access
                try:
                    if time.time() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
                        log.warning("removing stale storage lock %s", self.path)
                        self.path.unlink(missing_ok=True)
                        continue
                except (FileNotFoundError, PermissionError):
                    pass
                if time.monotonic() > deadline:
                    raise StorageError("Le stockage est occupé par un autre processus.")
                time.sleep(0.01)

    def release(self) -> None:
        self.path.unlink(missing_ok=True)


class Tx:
    def __init__(self, store: "JsonStore"):
        self._store = store
        self._docs: Dict[str, Any] = {}
        self._dirty: Set[str] = set()
        self._deleted: Set[str] = set()

    def doc(self, name: str, default: Any = None) -> Any:
        """The file's content for this transaction (a private copy: changes stay local until `changed`)."""
        if name not in self._docs:
            value = self._store._load(name)
            self._docs[name] = copy.deepcopy(default) if value is None else value
        return self._docs[name]

    def put(self, name: str, value: Any) -> None:
        self._docs[name] = value
        self._dirty.add(name)
        self._deleted.discard(name)

    def changed(self, *names: str) -> None:
        for name in names:
            if name not in self._docs:
                raise StorageError(f"{name} was not read in this transaction")
            self._dirty.add(name)

    def delete(self, name: str) -> None:
        self._docs.pop(name, None)
        self._dirty.discard(name)
        self._deleted.add(name)

    def _commit(self) -> None:
        for name in sorted(self._dirty):  # sorted: per-record files ("records/...") before the indexes that name them
            self._store._write(name, self._docs[name])
        for name in self._deleted:
            self._store._remove(name)
        if self._dirty or self._deleted:
            self._store._bump_generation()


class JsonStore:
    def __init__(self, root: Path, validators: Optional[Dict[str, Callable[[Any], List[str]]]] = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._thread_lock = threading.RLock()
        self._process_lock = _ProcessLock(self.root / ".lock")
        self._depth = 0
        self._cache: Dict[str, tuple] = {}  # name -> (mtime_ns, size, parsed)
        self._gen: Optional[str] = None     # last value of .generation this handle saw or wrote
        self._validators = validators or {}
        self.writes = 0
        with self.tx() as tx:
            meta = tx.doc("meta.json", {})
            if not meta:
                tx.put("meta.json", {"storage_version": STORAGE_VERSION, "created_at": _now()})
            elif meta.get("storage_version") != STORAGE_VERSION:
                raise StorageError(f"Version de stockage {meta.get('storage_version')} inattendue (attendu {STORAGE_VERSION}).")

    # ------------------------------------------------------------------ public API
    @contextmanager
    def tx(self) -> Iterator[Tx]:
        with self._thread_lock:
            outer = self._depth == 0
            if outer:
                self._process_lock.acquire()
                self._sync_generation()
            self._depth += 1
            try:
                tx = Tx(self)
                yield tx
                tx._commit()
            finally:
                self._depth -= 1
                if outer:
                    self._process_lock.release()

    def read(self, name: str, default: Any = None) -> Any:
        """A private copy of one file, read under the lock."""
        with self.tx() as tx:
            return tx.doc(name, default)

    def list(self, folder: str) -> List[str]:
        d = self.root / folder
        return sorted(f"{folder}/{p.name}" for p in d.glob("*.json")) if d.is_dir() else []

    def append_line(self, name: str, entry: Dict[str, Any]) -> None:
        """Append-only JSON Lines (audit trail). Each line is written in one call and flushed."""
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._thread_lock:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
                os.fsync(fh.fileno())

    def backup(self, label: str = "") -> Path:
        """Copies every JSON file into backups/<timestamp>/ and keeps the newest BACKUPS_KEPT copies."""
        with self.tx():
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f") + (f"-{label}" if label else "")
            target = self.root / "backups" / stamp
            for src in self._data_files():
                dst = target / src.relative_to(self.root)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            older = sorted((self.root / "backups").iterdir())
            for old in older[:-BACKUPS_KEPT]:
                shutil.rmtree(old, ignore_errors=True)
            return target

    # ------------------------------------------------------------------ internals
    def _sync_generation(self) -> None:
        """Another handle (another process) wrote since we last looked: forget what we cached. File times alone
        are not enough, as two quick writes of the same size can share a timestamp."""
        try:
            gen = (self.root / ".generation").read_text(encoding="ascii")
        except FileNotFoundError:
            gen = None
        if gen != self._gen:
            self._cache.clear()
            self._gen = gen

    def _bump_generation(self) -> None:
        gen = secrets.token_hex(8)
        tmp = self.root / f".generation.{os.getpid()}.{secrets.token_hex(3)}.tmp"
        tmp.write_text(gen, encoding="ascii")
        for attempt in range(20):
            try:
                os.replace(tmp, self.root / ".generation")
                break
            except PermissionError:
                if attempt == 19:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.02)
        self._gen = gen

    def _data_files(self) -> List[Path]:
        return [p for p in self.root.rglob("*.json") if "backups" not in p.relative_to(self.root).parts]

    def _path(self, name: str) -> Path:
        path = (self.root / name).resolve()
        if self.root.resolve() not in path.parents:
            raise StorageError(f"Chemin refusé : {name}")
        return path

    def _load(self, name: str) -> Any:
        path = self._path(name)
        try:
            st = path.stat()
        except FileNotFoundError:
            return None
        cached = self._cache.get(name)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return copy.deepcopy(cached[2])
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            value = self._recover(name, path, exc)
            st = path.stat()
        self._cache[name] = (st.st_mtime_ns, st.st_size, value)
        return copy.deepcopy(value)

    def _recover(self, name: str, path: Path, exc: Exception) -> Any:
        log.error("storage file %s is damaged (%s); looking for a backup", name, exc)
        backups = self.root / "backups"
        for snap in sorted(backups.iterdir(), reverse=True) if backups.is_dir() else []:
            candidate = snap / name
            if candidate.is_file():
                try:
                    value = json.loads(candidate.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                shutil.copy2(path, path.with_suffix(path.suffix + f".damaged-{secrets.token_hex(3)}"))
                self._write(name, value)
                log.error("storage file %s restored from backup %s", name, snap.name)
                return value
        raise StorageError(f"Le fichier {name} est endommagé et aucune sauvegarde lisible n'existe.")

    def _write(self, name: str, value: Any) -> None:
        validate = self._validators.get(name.split("/")[0]) or self._validators.get(name)
        if validate:
            errors = validate(value)
            if errors:
                raise StorageError(f"{name} refusé : {'; '.join(errors[:3])}")
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(value, ensure_ascii=False, indent=1)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(20):  # Windows refuses the rename while a reader holds the file
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 19:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.02)
        st = path.stat()
        self._cache[name] = (st.st_mtime_ns, st.st_size, json.loads(data))
        self.writes += 1

    def _remove(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
        self._cache.pop(name, None)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
