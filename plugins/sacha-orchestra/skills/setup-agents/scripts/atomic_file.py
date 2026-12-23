"""Atomic file replacement helpers for setup-agents."""

from __future__ import annotations

import ctypes
import errno
import os
import stat
import sys
import tempfile
from pathlib import Path


class AtomicWriteConflict(RuntimeError):
    def __init__(self, transaction: str, message: str):
        super().__init__(message)
        self.transaction = transaction


def replace_and_keep_displaced(target: Path, incoming: Path, backup: Path, failure) -> Path:
    """Install incoming and retain the object actually displaced by this operation."""
    if os.name == "nt":
        replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
        replace.argtypes = [ctypes.c_wchar_p] * 3 + [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        replace.restype = ctypes.c_int
        if not replace(str(target), str(incoming), str(backup), 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
        return backup

    libc = ctypes.CDLL(None, use_errno=True)
    paths = (os.fsencode(target), os.fsencode(incoming))
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        # AT_FDCWD and RENAME_EXCHANGE; both operands already exist.
        status = libc.renameat2(-100, paths[0], -100, paths[1], 2)
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        status = libc.renamex_np(*paths, 2)  # RENAME_SWAP
    else:
        raise failure("filesystem runtime does not provide atomic exchange")
    if status != 0:
        error = ctypes.get_errno()
        if error in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise failure(f"atomic file exchange is unsupported for {target} ({os.strerror(error)})")
        raise OSError(error, os.strerror(error))
    return incoming


def _matches_file(path: Path, expected: bytes) -> bool:
    info = path.lstat()
    return (
        stat.S_ISREG(info.st_mode)
        and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        and path.read_bytes() == expected
    )


def change_file(target: Path, before: bytes | None, after: bytes | None, failure, *,
                replace=None, prepared: Path | None = None, label="document") -> None:
    """Create, replace or undo a write without discarding a concurrent save."""
    if before is not None and not _matches_file(target, before):
        raise failure(f"{label} changed before write")
    if replace is None:
        def replace(path, incoming, backup):
            return replace_and_keep_displaced(path, incoming, backup, failure)

    directory = Path(tempfile.mkdtemp(prefix=f".sacha-{label}-", dir=target.parent))
    incoming = directory / "incoming"
    previous = directory / "previous"
    during_restore = directory / "during-restore"
    keep_files = False
    try:
        if prepared is not None:
            if not _matches_file(prepared, after):
                raise failure(f"prepared {label} content changed before write")
            os.replace(prepared, incoming)
        elif after is not None:
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(incoming, flags, 0o600), "wb") as handle:
                handle.write(after)
                handle.flush()
                os.fsync(handle.fileno())
        if before is None:
            os.link(incoming, target)
            return

        if after is None:
            # Capture first; a checked path must never be unlinked by name later.
            target.rename(previous)
            displaced = previous
        else:
            displaced = replace(target, incoming, previous)
        keep_files = True
        if not _matches_file(displaced, before):
            if after is None:
                # A newer file at target takes precedence over this recovery.
                os.link(displaced, target, follow_symlinks=False)
            else:
                if not _matches_file(target, after):
                    raise OSError("target changed again before recovery")
                replaced = replace(target, displaced, during_restore)
                if not _matches_file(replaced, after):
                    raise OSError("another save occurred during recovery")
            keep_files = False
            raise AtomicWriteConflict("rolled_back", f"concurrent save restored at {label} target")
        keep_files = False
    except OSError as exc:
        # ReplaceFileW can leave the original at the backup name even on failure.
        if keep_files or os.path.lexists(previous) or os.path.lexists(during_restore):
            keep_files = True
            raise AtomicWriteConflict(
                "partial_write", f"{exc}; inspect {target} and preserved files in {directory}"
            ) from exc
        raise
    finally:
        if not keep_files:
            try:
                for path in (incoming, previous, during_restore):
                    path.unlink(missing_ok=True)
                directory.rmdir()
            except OSError as exc:
                raise AtomicWriteConflict(
                    "partial_write", f"could not finish cleanup; inspect {target} and {directory}: {exc}"
                ) from exc
