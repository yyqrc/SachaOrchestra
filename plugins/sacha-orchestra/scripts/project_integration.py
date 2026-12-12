"""Shared project configuration and path checks for the project generators."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys
import tempfile
from functools import lru_cache
from pathlib import Path, PurePosixPath


PROJECT_CONFIG = ".sacha/project.json"
CONFIG_GENERATOR = "sacha-orchestra:setup-project"
LEGACY_WORKFLOW_MARKER = f"<!-- Generator: {CONFIG_GENERATOR} -->"
SCHEMA_VERSION = 2
IMPLEMENTATION_POLICIES = ("strict", "adaptive")
DOCUMENTATION_POLICIES = {"disabled", "on-request", "required-at-closeout"}
WRITE_AUTHORIZATIONS = {"bounded-closeout", "per-write-confirmation"}
PATH_KINDS = {"project-relative", "external-absolute"}
SPEC_DIRECTORY_PATTERN = "<YYYY-MM-DD>-<short-slug>/"
SPEC_FILE_NAME = "spec.md"
ROADMAP_FILE_PATTERN = "<YYYY-MM-DD>-<short-slug>-roadmap.md"
CONTEXT_FILE_NAME = "CONTEXT.md"
MACHINE_ABSOLUTE_PATH = re.compile(
    r"(?:^|[\s`'\"(\[{=:;,])(?:[A-Za-z]:[\\/]|\\\\|//|/(?!/)|~[\\/]|file:[/]+)",
    re.IGNORECASE,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


@lru_cache(maxsize=1)
def _template_catalog_loader():
    path = Path(__file__).with_name("template_catalog.py")
    spec = importlib.util.spec_from_file_location("sacha_template_catalog", path)
    if spec is None or spec.loader is None:
        raise OSError("template catalog module cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.load_template_catalog


def load_template_catalog(root: Path, error: type[RuntimeError]):
    try:
        return _template_catalog_loader()(root)
    except (ImportError, OSError, ValueError) as exc:
        raise error(str(exc)) from exc


def relative_path(raw: str, label: str, error: type[RuntimeError], *, inside_root=False) -> PurePosixPath:
    if not isinstance(raw, str):
        raise error(f"{label} must be text")
    normalized = raw.replace("\\", "/").strip()
    pure = PurePosixPath(normalized)
    if (
        not normalized
        or pure.is_absolute()
        or re.match(r"^[A-Za-z]:", normalized)
        or normalized.startswith("//")
        or any(part in {"", ".", ".."} for part in pure.parts)
        or any(token in normalized for token in ("\n", "\r", "\0", "`"))
    ):
        hint = " inside project root" if inside_root else ""
        raise error(f"{label} must be a normalized relative path{hint}")
    return pure


def resolve_inside_project(project: Path, path: PurePosixPath, label: str, error: type[RuntimeError]) -> Path:
    target = project.joinpath(*path.parts).resolve(strict=False)
    if not target.is_relative_to(project):
        raise error(f"{label} escapes project root")
    return target


def resolve_external_path(
    project: Path, raw: str, label: str, error: type[RuntimeError],
    *, file_target: bool = False, check_lexical_root: bool = True,
) -> Path:
    source = Path(raw)
    if not source.is_absolute():
        raise error(f"external {label} must be an absolute path")
    lexical = Path(os.path.abspath(raw)) if check_lexical_root else None
    if file_target and lexical is not None:
        lexical = lexical.parent
    if lexical is not None and lexical == Path(lexical.anchor):
        raise error(f"external {label} must not be stored at a filesystem or drive root")
    target = source.resolve(strict=False)
    boundary = target.parent if file_target else target
    if boundary == Path(boundary.anchor):
        raise error(f"external {label} must not resolve to a filesystem or drive root")
    if target.is_relative_to(project):
        raise error(f"{label} inside the project must be project-relative")
    return target


def path_separator(value: str) -> str:
    return "\\" if re.match(r"^(?:[A-Za-z]:\\|\\\\)", value) else "/"


def spec_paths(base: str) -> tuple[str, str]:
    sep = path_separator(base)
    return f"{base}{sep}plan", f"{base}{sep}{CONTEXT_FILE_NAME}"


def config_path(project: Path, error: type[RuntimeError]) -> Path:
    target = project / PROJECT_CONFIG
    for path, kind in ((target.parent, stat.S_ISDIR), (target, stat.S_ISREG)):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not kind(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise error(f"Project configuration path must not redirect: {path}")
    return target


def json_object(data: bytes, error: type[RuntimeError], label: str) -> dict:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise error(f"{label} contains duplicate JSON keys")
        return result

    try:
        value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    except (UnicodeError, ValueError) as exc:
        raise error(f"{label} must be valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise error(f"{label} must be a JSON object")
    return value


def parse_project_config(data: bytes, error: type[RuntimeError]) -> dict:
    config = json_object(data, error, "Project configuration")

    def fields(value, names, label):
        if not isinstance(value, dict) or set(value) != set(names.split()):
            raise error(f"Project configuration has invalid {label} fields")

    def string(value, label):
        if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\0"):
            raise error(f"Project configuration has invalid {label}")

    def location(value, label):
        kind = value["root_kind"]
        if kind not in ("project-relative", "external-absolute"):
            raise error(f"Project configuration has invalid {label} root kind")
        if value["portability"] != ("portable" if kind == "project-relative" else "non-portable"):
            raise error(f"Project configuration has inconsistent {label} portability")
        string(value["root"], f"{label} root")

    def entries(key, names, nullable=()):
        items = config[key]
        if not isinstance(items, list):
            raise error(f"Project configuration has invalid {key}")
        identifier = names.split()[0]
        seen = set()
        for item in items:
            fields(item, names, key)
            for name, value in item.items():
                if name not in nullable or value is not None:
                    string(value, f"{key}.{name}")
            value = item[identifier]
            if value in seen:
                raise error(f"Project configuration has a duplicate {key} identity")
            seen.add(value)

    version = config.get("schema_version")
    if config.get("generator") != CONFIG_GENERATOR or type(version) is not int or version != SCHEMA_VERSION:
        raise error("Project configuration must use the managed JSON schema version 2")
    policy_field = " implementation_policy" if "implementation_policy" in config else ""
    if policy_field and config["implementation_policy"] not in IMPLEMENTATION_POLICIES:
        raise error("Project configuration has invalid implementation_policy")
    fields(config, "generator schema_version agents_path human_guide scm_provider spec_storage "
           "roadmap_storage documentation rule_bindings ignored_rule_candidates skill_root_bindings "
           "skill_loadings project_rules" + policy_field, "top-level")
    relative_path(config["agents_path"], "Project AGENTS", error)
    if config["human_guide"] is not None:
        relative_path(config["human_guide"], "Human Guide", error)
    if config["scm_provider"] not in (None, "git", "svn", "none"):
        raise error("Project configuration has invalid SCM provider")
    spec = config["spec_storage"]
    fields(spec, "base root_kind root portability context_path directory_pattern file_name", "Spec")
    location(spec, "Spec")
    string(spec["base"], "Spec base")
    if (spec["root"], spec["context_path"]) != spec_paths(spec["base"]):
        raise error("Project configuration Spec and Context paths are inconsistent with Spec base")
    if spec["directory_pattern"] != SPEC_DIRECTORY_PATTERN or spec["file_name"] != SPEC_FILE_NAME:
        raise error("Project configuration has an unsupported Spec path pattern")
    roadmap = config["roadmap_storage"]
    if roadmap is not None:
        fields(roadmap, "root_kind root portability file_pattern", "Roadmap")
        location(roadmap, "Roadmap")
        if roadmap["file_pattern"] != ROADMAP_FILE_PATTERN:
            raise error("Project configuration has an unsupported Roadmap file pattern")
    doc = config["documentation"]
    fields(doc, "policy root_kind root portability write_authorization template_catalog", "documentation")
    if doc["policy"] == "disabled":
        if any(doc[key] is not None for key in ("root_kind", "root", "write_authorization", "template_catalog")) or doc["portability"] != "not-applicable":
            raise error("Disabled documentation contains an active root, authorization or template catalog")
    else:
        if doc["policy"] not in ("on-request", "required-at-closeout") or doc["write_authorization"] not in ("bounded-closeout", "per-write-confirmation"):
            raise error("Project configuration has invalid documentation policy or write authorization")
        location(doc, "documentation")
        catalog = doc["template_catalog"]
        if catalog is not None:
            fields(catalog, "path_kind path portability", "template catalog")
            if catalog["path_kind"] not in ("project-relative", "external-absolute"):
                raise error("Project configuration has invalid template catalog path kind")
            if catalog["portability"] != ("portable" if catalog["path_kind"] == "project-relative" else "non-portable"):
                raise error("Project configuration has inconsistent template catalog portability")
            string(catalog["path"], "template catalog path")
    entries("rule_bindings", "path purpose load_policy")
    entries("skill_root_bindings", "path decision authority", nullable=("authority",))
    entries("skill_loadings", "skill load_policy")
    for key in ("ignored_rule_candidates", "project_rules"):
        if not isinstance(config[key], list):
            raise error(f"Project configuration has invalid {key}")
        for value in config[key]:
            string(value, key)
    return config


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
