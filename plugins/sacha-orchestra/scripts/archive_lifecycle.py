"""Persist Codex auto-archive intent independently for each desktop thread."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import time
import uuid


@contextmanager
def _file_lock(path: Path, timeout: float = 20.0):
    """Use a stable sidecar inode; closing the handle releases the OS lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            def acquire():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

        deadline = time.monotonic() + timeout
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out acquiring archive lifecycle lock {path}") from exc
                time.sleep(0.05)
        yield


def _atomic_write(path: Path, record: dict) -> None:
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _valid_pending(record: dict) -> bool:
    return (
        isinstance(record.get("turn_id"), str) and bool(record["turn_id"])
        and _number(record.get("archive_after"))
    )


class ArchiveLifecycle:
    """Absent = no intent; running = one send owns intent; pending = due for sweep.

    All per-thread read/modify/write and related RPCs use lock(thread_id). A
    running record is never swept, even if its owner crashed. The generation
    prevents late completion or cleanup from modifying a newer/cancelled intent.
    """

    def __init__(self, legacy_file: Path):
        self.legacy = legacy_file
        self.root = legacy_file.with_name(legacy_file.name + ".d")

    def _path(self, thread_id: str) -> Path:
        key = hashlib.sha256(thread_id.encode("utf-8")).hexdigest()
        return self.root / (key + ".json")

    def lock(self, thread_id: str, timeout: float = 20.0):
        return _file_lock(self._path(thread_id).with_suffix(".lock"), timeout)

    def _read_path(self, path: Path) -> dict | None:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        if not (
            isinstance(record, dict) and record.get("version") == 1
            and isinstance(record.get("thread_id"), str) and record["thread_id"]
            and self._path(record["thread_id"]) == path
            and isinstance(record.get("generation"), str) and record["generation"]
            and (record.get("state") == "running" or
                 (record.get("state") == "pending" and _valid_pending(record)))
        ):
            raise ValueError(f"Invalid archive lifecycle record {path}")
        return record

    def read(self, thread_id: str) -> dict | None:
        return self._read_path(self._path(thread_id))

    def clear(self, thread_id: str) -> None:
        self._path(thread_id).unlink(missing_ok=True)

    def begin(self, thread_id: str, *, requested: bool, inherit: bool) -> str | None:
        """Call under lock; retire the previous intent before starting a turn."""
        previous = self.read(thread_id) if inherit else None
        if not requested and not (previous and previous["state"] == "pending"):
            self.clear(thread_id)
            return None
        generation = uuid.uuid4().hex
        _atomic_write(self._path(thread_id), {
            "version": 1, "thread_id": thread_id, "generation": generation, "state": "running",
        })
        return generation

    def owns(self, thread_id: str, generation: str) -> bool:
        record = self.read(thread_id)
        return bool(record and record["state"] == "running" and record["generation"] == generation)

    def complete(self, thread_id: str, generation: str, turn_id: str, now: float, delay: float) -> float | None:
        """Call under lock; return None if cancelled or superseded."""
        if not self.owns(thread_id, generation):
            return None
        archive_after = now + delay
        _atomic_write(self._path(thread_id), {
            "version": 1, "thread_id": thread_id, "generation": generation, "state": "pending",
            "turn_id": turn_id, "completed_at": now, "archive_after": archive_after,
        })
        return archive_after

    def abandon(self, thread_id: str, generation: str, warnings: list[str]) -> None:
        """Retire unfinished intent, never a completed or newer record."""
        try:
            with self.lock(thread_id):
                if self.owns(thread_id, generation):
                    self.clear(thread_id)
        except (OSError, ValueError) as exc:
            warnings.append(f"Could not retire archive intent for {thread_id}: {exc}")

    def pending(self, warnings: list[str]) -> list[dict]:
        """Snapshot candidates; callers must recheck under the per-thread lock."""
        entries = []
        for path in self.root.glob("*.json"):
            try:
                record = self._read_path(path)
                if record and record["state"] == "pending":
                    entries.append(record)
            except (OSError, ValueError) as exc:
                warnings.append(f"Could not read archive lifecycle record {path}: {exc}")
        return sorted(entries, key=lambda e: (e["archive_after"], e["thread_id"]))

    def migrate(self, warnings: list[str]) -> None:
        """Import v1 once, retaining the original as a backup. Stop old clients first.

        No new client starts its mutation until migration finishes. Partial
        imports can be retried without overwriting any already imported record.
        """
        if not self.legacy.exists():
            return
        with _file_lock(self.root / ".migration.lock"):
            if not self.legacy.exists():
                return
            try:
                data = json.loads(self.legacy.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("entries"), list):
                    raise ValueError("Expected a version 1 archive queue")
            except ValueError as exc:
                warnings.append(f"Could not read pending archive queue {self.legacy}: {exc}; retaining backup")
                self.legacy.replace(self.legacy.with_name(self.legacy.name + ".invalid-" + uuid.uuid4().hex))
                return
            for item in data["entries"]:
                if not (isinstance(item, dict) and isinstance(item.get("thread_id"), str)
                        and item["thread_id"] and _valid_pending(item)):
                    warnings.append("Skipped invalid entry in legacy pending archive queue")
                    continue
                tid = item["thread_id"]
                with self.lock(tid):
                    if self._path(tid).exists():
                        continue
                    _atomic_write(self._path(tid), {
                        "version": 1, "thread_id": tid, "generation": uuid.uuid4().hex, "state": "pending",
                        "turn_id": item["turn_id"], "completed_at": item.get("completed_at"),
                        "archive_after": float(item["archive_after"]),
                    })
            self.legacy.replace(self.legacy.with_name(self.legacy.name + ".migrated-" + uuid.uuid4().hex))
