"""Shared workflow-rule fields and path checks for the two project generators."""

from __future__ import annotations

import importlib.util
import os
import re
from functools import lru_cache
from pathlib import Path, PurePosixPath


GENERATOR_MARKER = "<!-- Generator: sacha-orchestra:setup-project -->"
LEGACY_SCHEMA_VERSION = 3
SCHEMA_VERSION = 4
DOCUMENTATION_POLICIES = {"disabled", "on-request", "required-at-closeout"}
WRITE_AUTHORIZATIONS = {"bounded-closeout", "per-write-confirmation"}
PATH_KINDS = {"project-relative", "external-absolute"}
ROADMAP_FILE_PATTERN = "<YYYY-MM-DD>-<short-slug>-roadmap.md"
CONTEXT_FILE_NAME = "CONTEXT.md"
MACHINE_ABSOLUTE_PATH = re.compile(
    r"(?:^|[\s`'\"(\[{=:;,])(?:[A-Za-z]:[\\/]|\\\\|//|/(?!/)|~[\\/]|file:[/]+)",
    re.IGNORECASE,
)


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
        or any(token in normalized for token in ("\n", "\r", "`"))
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


def schema_versions(text: str) -> list[str]:
    return re.findall(r"<!-- Schema Version: ([0-9]+) -->", text)


def compact_values(text: str, label: str) -> list[str]:
    return re.findall(rf"(?m)^- {re.escape(label)}：`([^`]+)`\r?$", text)


def section(text: str, heading: str, *, stop_at_h2: bool = False) -> str | None:
    end = r"^## |" if stop_at_h2 else ""
    match = re.search(rf"(?ms)^{re.escape(heading)}\s*\n(.*?)(?=^### |{end}\Z)", text)
    return None if match is None else match.group(1).strip()


def documentation_fields(section: str, *, for_refresh: bool = False) -> list[tuple[str, str]]:
    value = r"[^`]+" if for_refresh else r"[^`\r\n]+"
    return re.findall(
        rf"(?m)^- (policy|root kind|root|portability|write authorization) = `({value})`\r?$",
        section,
    )


def compact_documentation(text: str):
    return re.search(
        r"(?m)^- 项目文档：`([^`]+)`"
        r"(?: -> `([^`]+)`；write = `([^`]+)`)?\r?$",
        text,
    )


def catalog_bindings(text: str) -> list[tuple[str, str]]:
    return re.findall(
        r"(?m)^- document-template catalog：path kind = `([^`]+)`；"
        r"path = `([^`]+)`(?:；manifest sha256 = `[^`]+`)?\r?$",
        text,
    )


def storage_classification(root: str, *, for_refresh: bool = False) -> tuple[str, str]:
    # The setup reader has historically also recognized legacy external spellings.
    external = (
        MACHINE_ABSOLUTE_PATH.search(root)
        if for_refresh
        else re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|//|/)", root)
    )
    return ("external-absolute", "non-portable") if external else ("project-relative", "portable")


def path_separator(value: str) -> str:
    return "\\" if re.match(r"^(?:[A-Za-z]:\\|\\\\)", value) else "/"


def spec_base_from_storage_root(root: str, error: type[RuntimeError], label: str) -> str:
    storage = root.rstrip("/\\")
    parts = [part for part in re.split(r"[/\\]+", storage) if part]
    if not parts or parts[-1].casefold() != "plan":
        raise error(f"{label} must end in plan")
    return re.sub(r"[/\\][^/\\]+$", "", storage)


def context_path(spec_storage_root: str, error: type[RuntimeError], label: str) -> str:
    base = spec_base_from_storage_root(spec_storage_root, error, label)
    return f"{base}{path_separator(spec_storage_root)}{CONTEXT_FILE_NAME}"
