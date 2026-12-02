"""Shared setup validation, configuration normalization and file snapshots."""

from __future__ import annotations

import hashlib
import importlib.util
import re
from pathlib import Path

_shared_path = Path(__file__).resolve().parents[3] / "scripts" / "project_integration.py"
_shared_spec = importlib.util.spec_from_file_location("sacha_project_integration_shared", _shared_path)
assert _shared_spec is not None and _shared_spec.loader is not None
shared = importlib.util.module_from_spec(_shared_spec)
_shared_spec.loader.exec_module(shared)

PROJECT_CONFIG = shared.PROJECT_CONFIG
LOAD_POLICIES = {"always", "role-entry", "on-demand"}
DOCUMENTATION_POLICIES = shared.DOCUMENTATION_POLICIES
DOCUMENTATION_WRITE_AUTHORIZATIONS = shared.WRITE_AUTHORIZATIONS
DEFAULT_SPEC_BASE_KIND = "project-relative"
DEFAULT_SPEC_BASE = "docs"
ROADMAP_FILE_PATTERN = shared.ROADMAP_FILE_PATTERN
SKILL_ROOT_DECISIONS = {"authority", "mirror", "independent", "ignore"}
MAX_DISCOVERY_FILE_BYTES = 256 * 1024


class SetupError(RuntimeError):
    """A safe refusal that must not write target files."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def _file_state(path: Path) -> tuple[bool, bytes | None, str | None]:
    if not path.exists():
        return False, None, None
    if not path.is_file():
        raise SetupError("target path exists but is not a regular file")
    data = path.read_bytes()
    return True, data, sha256_bytes(data)


def _normalize_relative_path(root: Path, raw: str, label: str) -> tuple[Path, str]:
    pure = shared.relative_path(raw, label, SetupError, inside_root=True)
    return shared.resolve_inside_project(root, pure, label, SetupError), pure.as_posix()


def _normalize_hash(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    normalized = value.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{64}", normalized):
        raise SetupError(f"{label} must be a 64-character SHA-256")
    return normalized


def _normalize_scm_provider(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().casefold()
    if normalized not in {"git", "svn", "none"}:
        raise SetupError("scm_provider must be git, svn or none")
    return normalized


def _normalize_documentation(
    root: Path,
    *,
    policy: str | None,
    root_kind: str | None,
    documentation_root: str | None,
    write_authorization: str | None,
) -> tuple[dict[str, str | None], list[dict[str, str]]]:
    if policy not in DOCUMENTATION_POLICIES:
        raise SetupError(
            "documentation_policy must be disabled, on-request or required-at-closeout"
        )
    if policy == "disabled":
        if any(value is not None for value in (root_kind, documentation_root, write_authorization)):
            raise SetupError("disabled documentation must not define a root or write authorization")
        return {
            "policy": policy,
            "root_kind": None,
            "root": None,
            "portability": "not-applicable",
            "write_authorization": None,
        }, []
    if root_kind not in shared.PATH_KINDS:
        raise SetupError(
            "enabled documentation requires root_kind project-relative or external-absolute"
        )
    if write_authorization not in DOCUMENTATION_WRITE_AUTHORIZATIONS:
        raise SetupError(
            "enabled documentation requires write authorization bounded-closeout or per-write-confirmation"
        )
    if documentation_root is None:
        raise SetupError("enabled documentation requires documentation_root")
    location, warnings = _normalize_storage_root(
        root,
        root_kind=root_kind,
        configured_root=documentation_root,
        label="documentation_root",
    )
    return {
        "policy": policy,
        **location,
        "write_authorization": write_authorization,
    }, warnings


def _normalize_documentation_template_catalog(
    root: Path,
    *,
    path_kind: str | None,
    catalog_path: str | None,
) -> dict[str, object] | None:
    if path_kind is None and catalog_path is None:
        return None
    if path_kind is None or catalog_path is None:
        raise SetupError(
            "documentation template catalog requires path_kind and path"
        )
    label = "documentation_template_catalog"
    if path_kind not in shared.PATH_KINDS:
        raise SetupError(f"{label} path_kind must be project-relative or external-absolute")
    if path_kind == "project-relative":
        target, normalized_path = _normalize_relative_path(root, catalog_path, f"{label}_path")
    else:
        if any(token in catalog_path for token in ("\n", "\r", "`")):
            raise SetupError(f"{label} path contains unsafe characters")
        target = shared.resolve_external_path(
            root, catalog_path, f"{label} path", SetupError, check_lexical_root=False,
        )
        normalized_path = str(Path(catalog_path))
    shared.load_template_catalog(target, SetupError)
    return {
        "path_kind": str(path_kind),
        "path": normalized_path,
        "portability": "portable" if path_kind == "project-relative" else "non-portable",
    }


def _normalize_storage_root(
    root: Path,
    *,
    root_kind: str,
    configured_root: str,
    label: str,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    warnings: list[dict[str, str]] = []
    if root_kind == "project-relative":
        _, normalized_root = _normalize_relative_path(
            root, configured_root, label
        )
        return {
            "root_kind": root_kind,
            "root": normalized_root,
            "portability": "portable",
        }, warnings

    raw_root = configured_root.strip()
    if raw_root != configured_root or any(
        token in raw_root for token in ("\n", "\r", "`")
    ):
        raise SetupError(
            f"external {label} must be single-line without surrounding whitespace"
        )
    shared.resolve_external_path(root, raw_root, label, SetupError)
    external = Path(raw_root)
    try:
        if not external.is_dir():
            warnings.append({
                "kind": f"{label}_unreachable",
                "path": raw_root,
                "reason": f"external {label} is absent or not a directory",
            })
    except OSError:
        warnings.append({
            "kind": f"{label}_unreachable",
            "path": raw_root,
            "reason": f"external {label} cannot be inspected",
        })
    return {
        "root_kind": root_kind,
        "root": raw_root,
        "portability": "non-portable",
    }, warnings


def _normalize_spec_storage(
    root: Path,
    *,
    root_kind: str | None,
    spec_base: str | None,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    if root_kind not in shared.PATH_KINDS:
        raise SetupError(
            "spec_base_kind must be project-relative or external-absolute"
        )
    if spec_base is None:
        raise SetupError("spec_base is required")
    base, base_warnings = _normalize_storage_root(
        root,
        root_kind=root_kind,
        configured_root=spec_base,
        label="spec_base",
    )
    spec_base = base["root"].rstrip("/\\")
    spec_storage_root, context = shared.spec_paths(spec_base)
    location, storage_warnings = _normalize_storage_root(
        root,
        root_kind=root_kind,
        configured_root=spec_storage_root,
        label="spec_storage_root",
    )
    warnings = base_warnings or storage_warnings
    return {
        **location,
        "base": spec_base,
        "context_path": context,
        "directory_pattern": shared.SPEC_DIRECTORY_PATTERN,
        "file_name": shared.SPEC_FILE_NAME,
    }, warnings


def _normalize_roadmap_storage(
    root: Path,
    *,
    root_kind: str | None,
    roadmap_root: str | None,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    if root_kind is None and roadmap_root is None:
        return {}, []
    if root_kind not in shared.PATH_KINDS:
        raise SetupError(
            "roadmap_root_kind must be project-relative or external-absolute"
        )
    if roadmap_root is None:
        raise SetupError("roadmap_root is required")
    location, warnings = _normalize_storage_root(
        root,
        root_kind=root_kind,
        configured_root=roadmap_root,
        label="roadmap_root",
    )
    return {
        **location,
        "file_pattern": ROADMAP_FILE_PATTERN,
    }, warnings


def _parse_rule_bindings(root: Path, values: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    parsed: dict[str, dict[str, str]] = {}
    for value in values:
        parts = value.split("::")
        if len(parts) != 3:
            raise SetupError("rule_binding must be <path>::<purpose>::<load-policy>")
        _, path = _normalize_relative_path(root, parts[0], "rule_binding path")
        purpose = parts[1].strip()
        policy = parts[2].strip().casefold()
        if (
            not purpose
            or any(token in purpose for token in ("\n", "\r", "`"))
            or shared.MACHINE_ABSOLUTE_PATH.search(purpose)
        ):
            raise SetupError("rule_binding purpose must be single-line text without backticks or machine absolute paths")
        if policy not in LOAD_POLICIES:
            raise SetupError("rule_binding load policy must be always, role-entry or on-demand")
        if path in parsed:
            raise SetupError(f"duplicate rule binding: {path}")
        parsed[path] = {"path": path, "purpose": purpose, "load_policy": policy}
    return tuple(parsed[path] for path in sorted(parsed))


def _parse_ignored_paths(root: Path, values: tuple[str, ...], label: str) -> tuple[str, ...]:
    parsed: set[str] = set()
    for value in values:
        _, path = _normalize_relative_path(root, value, label)
        parsed.add(path)
    return tuple(sorted(parsed))


def _parse_skill_root_bindings(root: Path, values: tuple[str, ...]) -> tuple[dict[str, str | None], ...]:
    parsed: dict[str, dict[str, str | None]] = {}
    for value in values:
        parts = value.split("::")
        if len(parts) not in {2, 3}:
            raise SetupError("skill_root_binding must be <path>::<decision>[::<authority-path>]")
        _, path = _normalize_relative_path(root, parts[0], "skill_root_binding path")
        decision = parts[1].strip().casefold()
        if decision not in SKILL_ROOT_DECISIONS:
            raise SetupError("skill root decision must be authority, mirror, independent or ignore")
        authority: str | None = None
        if decision == "mirror":
            if len(parts) != 3:
                raise SetupError("mirror skill root binding requires an authority path")
            _, authority = _normalize_relative_path(root, parts[2], "mirror authority path")
            if authority == path:
                raise SetupError("mirror skill root cannot reference itself")
        elif len(parts) != 2:
            raise SetupError("only mirror skill root binding accepts an authority path")
        if path in parsed:
            raise SetupError(f"duplicate skill root binding: {path}")
        parsed[path] = {"path": path, "decision": decision, "authority": authority}
    return tuple(parsed[path] for path in sorted(parsed))


def _read_discovery_text(path: Path, relative: str) -> tuple[str, str]:
    if not path.is_file():
        raise SetupError(f"discovery path is not a regular file: {relative}")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise SetupError(f"cannot read discovery file {relative}: {type(exc).__name__}") from exc
    if len(data) > MAX_DISCOVERY_FILE_BYTES:
        raise SetupError(f"discovery file exceeds {MAX_DISCOVERY_FILE_BYTES} bytes: {relative}")
    try:
        return data.decode("utf-8-sig"), sha256_bytes(data)
    except UnicodeDecodeError as exc:
        raise SetupError(f"discovery file is not UTF-8: {relative}") from exc
