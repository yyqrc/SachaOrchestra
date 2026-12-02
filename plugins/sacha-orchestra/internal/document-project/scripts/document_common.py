"""Shared configuration, templates and write transactions for project documents."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator


_shared_path = Path(__file__).resolve().parents[3] / "scripts" / "project_integration.py"
_shared_spec = importlib.util.spec_from_file_location("sacha_project_integration_shared", _shared_path)
assert _shared_spec is not None and _shared_spec.loader is not None
shared = importlib.util.module_from_spec(_shared_spec)
_shared_spec.loader.exec_module(shared)

sha256_bytes = shared.sha256_bytes


INPUT_SCHEMA_VERSION = "1"
TRIGGERS = {"human-request", "goal-closeout"}
CANONICAL_CHANGE_ARCHIVE_PROFILE = "canonical-change-archive-v1"
CANONICAL_CHANGE_ARCHIVE_TEMPLATE = (
    Path(__file__).resolve().parents[1] / "assets" / "change-archive.md"
)
CANONICAL_SYSTEM_GUIDE_PROFILE = "canonical-system-guide-v1"
CANONICAL_SYSTEM_GUIDE_TEMPLATE = (
    Path(__file__).resolve().parents[1] / "assets" / "system-guide.md"
)
CANONICAL_ROADMAP_PROFILE = "canonical-roadmap-v1"
CANONICAL_ROADMAP_TEMPLATE = (
    Path(__file__).resolve().parents[1] / "assets" / "roadmap.md"
)
BUNDLED_GENERATION_POLICY = {
    "minimum_section_count": 0,
    "minimum_word_count": 0,
    "output_gate": (
        "不得残留花括号占位符",
        "不得残留模板生成说明",
        "不得存在无实质正文的标题",
    ),
}
ROADMAP_REQUIRED_HEADINGS = (
    "目标与预期结果",
    "当前状态",
    "路线原则",
    "阶段路线",
    "各阶段对应的实施规格",
    "待决定事项",
    "待查明的问题",
    "排除范围",
    "主要项目位置与依据",
)
BUNDLED_REQUIRED_TOPICS = {
    "change-archive": ("背景或触发原因", "目标", "实际结果与范围", "关键约束或根因", "验证结论与未验证边界"),
    "system-guide": ("系统用途与边界", "主数据流或执行流", "权威基准", "当前限制或验证边界"),
    "roadmap": ROADMAP_REQUIRED_HEADINGS,
}
TEMPLATE_PROFILE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_TITLE_CHARS = 120
MAX_DOCUMENT_CHARS = 24000
MAX_DOCUMENT_BYTES = 64 * 1024
MAX_CHANGE_ARCHIVE_TEMPLATE_BYTES = 64 * 1024
INTERNAL_REFERENCES = (
    re.compile(r"(?<![A-Za-z0-9_.-])\.codex(?:[\\/]|$)", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9_.-])(?:execution-report|review)\.md\b", re.IGNORECASE),
    re.compile(r"\bsource_thread_id\b", re.IGNORECASE),
    re.compile(r"<codex_delegation\b", re.IGNORECASE),
    re.compile(r"\bSO-[A-Z0-9][A-Z0-9-]{5,}\b"),
    re.compile(r"(?:^|[\s`'\"(\[{=:;,])(?:[A-Za-z]:[\\/]|\\\\[^\s\\/`'\")\]]+[\\/])", re.IGNORECASE),
)


class DocumentError(RuntimeError):
    """A safe refusal that must not create or overwrite a publication document."""


class DocumentWriteConflict(DocumentError):
    def __init__(self, transaction: str, message: str):
        super().__init__(message)
        self.transaction = transaction


def parse_project_config(data: bytes) -> dict[str, Any]:
    config = shared.parse_project_config(data, DocumentError)
    documentation = dict(config["documentation"])
    if documentation["template_catalog"] is None:
        del documentation["template_catalog"]
    return {
        **documentation,
        "context_path": config["spec_storage"]["context_path"],
        "context_path_kind": config["spec_storage"]["root_kind"],
        "roadmap_storage": config["roadmap_storage"],
    }


def _normalized_relative_path(raw: Any, label: str) -> PurePosixPath:
    return shared.relative_path(raw, label, DocumentError)


def _resolve_bound_path(
    project: Path, raw: str, kind: str, label: str, *, check_lexical_root: bool = True,
) -> Path:
    if kind == "project-relative":
        pure = _normalized_relative_path(raw, label)
        return shared.resolve_inside_project(project, pure, label, DocumentError)
    if kind == "external-absolute":
        return shared.resolve_external_path(
            project, raw, label, DocumentError, check_lexical_root=check_lexical_root,
        )
    raise DocumentError(f"{label} kind is invalid")


def _require_directory(path: Path, label: str) -> Path:
    try:
        if not path.is_dir():
            raise DocumentError(f"{label} is absent or unreachable")
    except OSError as exc:
        raise DocumentError(f"{label} is unreachable") from exc
    return path


def _resolve_document_root(project_root: Path, documentation: dict[str, Any]) -> Path:
    if documentation["policy"] == "disabled":
        raise DocumentError("Project documentation is disabled")
    label = "Project Documentation root"
    root = _resolve_bound_path(project_root, str(documentation["root"]), documentation["root_kind"], label)
    return _require_directory(root, label)


def _resolve_bundled_profile_template(document_type: str, profile: str) -> dict[str, Any]:
    if document_type == "change-archive":
        expected_profile, target = (
            CANONICAL_CHANGE_ARCHIVE_PROFILE,
            CANONICAL_CHANGE_ARCHIVE_TEMPLATE,
        )
    elif document_type == "system-guide":
        expected_profile, target = (
            CANONICAL_SYSTEM_GUIDE_PROFILE,
            CANONICAL_SYSTEM_GUIDE_TEMPLATE,
        )
    elif document_type == "roadmap":
        expected_profile, target = (
            CANONICAL_ROADMAP_PROFILE,
            CANONICAL_ROADMAP_TEMPLATE,
        )
    else:
        raise DocumentError("selected template profile has an unsupported document type")
    if profile != expected_profile:
        raise DocumentError("selected template profile requires a bound project catalog")
    try:
        data = target.read_bytes()
        text = data.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise DocumentError("bundled fallback template is unreachable or not UTF-8") from exc
    if len(data) > MAX_CHANGE_ARCHIVE_TEMPLATE_BYTES:
        raise DocumentError("bundled fallback template exceeds 65536 bytes")
    headings = tuple(re.findall(r"(?m)^(#{1,6}) ([^\r\n]+)\r?$", text))
    if not headings or headings[0][0] != "#":
        raise DocumentError("bundled fallback template must start with a title")
    return {
        "source": "bundled-fallback",
        "profile": expected_profile,
        "version": "1",
        "path_kind": "plugin-bundled",
        "path": str(target),
        "sha256": sha256_bytes(data),
        "text": text,
        "headings": headings,
        "generation_policy": BUNDLED_GENERATION_POLICY,
        "required_topics": BUNDLED_REQUIRED_TOPICS[document_type],
        "optional_sections": (),
    }


def _resolve_catalog_root(
    project_root: Path,
    documentation: dict[str, Any],
) -> tuple[Path, dict[str, Any], dict[str, Any], bytes, dict[str, Path]]:
    catalog = documentation.get("template_catalog")
    if not isinstance(catalog, dict):
        raise DocumentError("Project Integration has no bound template catalog")
    root = _resolve_bound_path(
        project_root, str(catalog["path"]), catalog["path_kind"], "template catalog path", check_lexical_root=False,
    )
    manifest, manifest_data, paths = shared.load_template_catalog(root, DocumentError)
    return root, catalog, manifest, manifest_data, paths


def _resolve_profile_template(
    project_root: Path,
    documentation: dict[str, Any],
    *,
    document_type: str,
    profile: str,
) -> dict[str, Any]:
    if "template_catalog" not in documentation:
        return _resolve_bundled_profile_template(document_type, profile)
    root, catalog, manifest, _, paths = _resolve_catalog_root(project_root, documentation)
    manifest_matches = [item for item in manifest["profiles"] if item.get("id") == profile]
    if len(manifest_matches) != 1:
        raise DocumentError("selected template profile metadata is absent or duplicated")
    manifest_profile = manifest_matches[0]
    if manifest_profile.get("document_type") != document_type:
        raise DocumentError("selected template profile has the wrong document type")
    version_match = re.search(r"-v([1-9][0-9]*)$", profile)
    if version_match is None:
        raise DocumentError("selected template profile version is invalid")
    target = paths[profile]
    try:
        if not target.is_file():
            raise DocumentError("selected template profile file is absent")
        data = target.read_bytes()
    except OSError as exc:
        raise DocumentError("selected template profile file is unreachable") from exc
    if len(data) > MAX_CHANGE_ARCHIVE_TEMPLATE_BYTES:
        raise DocumentError("selected template profile exceeds 65536 bytes")
    actual_hash = sha256_bytes(data)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError("selected template profile must be UTF-8") from exc
    headings = tuple(re.findall(r"(?m)^(#{1,6}) ([^\r\n]+)\r?$", text))
    if not headings or headings[0][0] != "#":
        raise DocumentError("selected template profile must start with a title")
    return {
        "document_type": document_type,
        "profile": profile,
        "file": manifest_profile["template"],
        "version": version_match.group(1),
        "source": "project-catalog",
        "path_kind": catalog["path_kind"],
        "path": str(target),
        "sha256": actual_hash,
        "text": text,
        "headings": headings,
        "manifest_profile": manifest_profile,
        "generation_policy": manifest["generation_policy"],
        "required_topics": tuple(manifest_profile["required_topics"]),
        "optional_sections": tuple(manifest_profile["optional_sections"]),
    }


def _matches_outside_fences(text: str, pattern: re.Pattern[str]) -> Iterator[re.Match[str]]:
    """Match outside backtick and tilde fences, keeping original text offsets."""
    prose_start = 0
    open_fence = None
    for line in re.finditer(r"(?m)^ {0,3}(?P<fence>`{3,}|~{3,})(?P<rest>[^\r\n]*)", text):
        marker = line["fence"]
        rest = line["rest"]
        if open_fence is not None:
            if marker.startswith(open_fence) and not rest.strip(" \t"):
                open_fence = None
                prose_start = line.end()
        elif marker.startswith("~") or "`" not in rest:
            yield from pattern.finditer(text, prose_start, line.start())
            open_fence = marker
    if open_fence is None:
        yield from pattern.finditer(text, prose_start)


def _heading_matches(text: str) -> list[re.Match[str]]:
    pattern = re.compile(r"(?m)^ {0,3}(?P<heading>#{1,6})(?=[ \t\r\n]|$)(?P<rest>[^\r\n]*)")
    return list(_matches_outside_fences(text, pattern))


def _target_path(root: Path, output_path: str, *, allow_existing: bool = False) -> Path:
    pure = _normalized_relative_path(output_path, "output_path")
    target = root.joinpath(*pure.parts)
    parent = target.parent.resolve(strict=False)
    try:
        parent.relative_to(root)
    except ValueError as exc:
        raise DocumentError("output parent escapes Project Documentation root") from exc
    if not parent.is_dir():
        raise DocumentError("output parent directory does not exist")
    if target.is_symlink():
        raise DocumentError("output target must not be a symbolic link")
    if target.exists():
        if not allow_existing:
            raise DocumentError("output target already exists; overwrite is forbidden")
        if not target.resolve(strict=False).is_relative_to(root):
            raise DocumentError("output target escapes Project Documentation root")
    # Replace through the checked parent instead of following a directory alias again.
    return parent / target.name if allow_existing else target


def _explicit_target_path(project_root: Path, target_path: str) -> Path:
    pure = _normalized_relative_path(target_path, "target_path")
    if pure.suffix.casefold() != ".md":
        raise DocumentError("target_path must end in .md")
    target = project_root.joinpath(*pure.parts)
    parent = target.parent.resolve(strict=False)
    try:
        parent.relative_to(project_root)
    except ValueError as exc:
        raise DocumentError("explicit target parent escapes project root") from exc
    if not parent.is_dir():
        raise DocumentError("explicit target parent directory does not exist")
    if target.is_symlink():
        raise DocumentError("explicit target must not be a symbolic link")
    if target.exists():
        resolved = target.resolve(strict=False)
        try:
            resolved.relative_to(project_root)
        except ValueError as exc:
            raise DocumentError("explicit target escapes project root") from exc
    return target


def _document_preimage(
    target: Path,
    label: str,
    *,
    mode: str,
    expected_sha256: str | None,
) -> bytes | None:
    if mode == "create":
        if target.exists():
            raise DocumentError(f"{label} create target already exists")
        return None
    if not target.is_file():
        raise DocumentError(f"{label} update target is absent or not a file")
    original = target.read_bytes()
    if sha256_bytes(original) != expected_sha256:
        raise DocumentError(f"{label} preimage SHA-256 changed")
    return original


def _match_publication_format(generated: bytes, original: bytes | None) -> bytes:
    if original is None:
        return generated
    formatted = generated
    body = original[3:] if original.startswith(b"\xef\xbb\xbf") else original
    if b"\r\n" in body and b"\n" not in body.replace(b"\r\n", b""):
        formatted = formatted.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if original.startswith(b"\xef\xbb\xbf"):
        formatted = b"\xef\xbb\xbf" + formatted
    if len(formatted) > MAX_DOCUMENT_BYTES:
        raise DocumentError(f"generated document exceeds {MAX_DOCUMENT_BYTES} bytes")
    return formatted


def _explicit_template_documentation(document: dict[str, Any]) -> dict[str, Any]:
    catalog = document.get("template_catalog_path")
    if catalog is None:
        return {}
    return {
        "template_catalog": {
            "path_kind": "project-relative",
            "path": catalog,
        }
    }


def _replace_and_keep_displaced(target: Path, incoming: Path, backup: Path) -> Path:
    return shared.replace_and_keep_displaced(target, incoming, backup, DocumentError)


def _change_document(target: Path, before: bytes | None, after: bytes | None) -> None:
    try:
        shared.change_file(target, before, after, DocumentError, replace=_replace_and_keep_displaced)
    except shared.AtomicWriteConflict as exc:
        raise DocumentWriteConflict(exc.transaction, str(exc)) from exc


def _finish_write(
    result: dict[str, Any], target: Path, original: bytes | None, generated: bytes,
    *, hash_error: str | None = None, validate: Callable[[bytes], object] | None = None,
) -> dict[str, Any]:
    try:
        written = target.read_bytes()
        if hash_error is not None:
            if sha256_bytes(written) != sha256_bytes(generated):
                raise DocumentError(hash_error)
        elif written != generated:
            raise DocumentError("post-write explicit target validation failed")
        if validate is not None:
            validate(written)
    except (OSError, DocumentError) as exc:
        result.update(status="failed", transaction="partial_write")
        result["conflicts"].append(str(exc))
        try:
            _change_document(target, generated, original)
        except (OSError, DocumentError) as rollback_error:
            result["conflicts"].append(str(rollback_error))
        else:
            result["transaction"] = "rolled_back"
    else:
        result.update(status="ok", transaction="committed")
    return result


def _write_with_preimage(
    result: dict[str, Any], target: Path, current: bytes | None, generated: bytes,
    *, hash_error: str | None = None, validate: Callable[[bytes], object] | None = None,
) -> dict[str, Any]:
    if current == generated:
        result.update(status="ok", transaction="no_changes")
        return result
    _change_document(target, current, generated)
    return _finish_write(result, target, current, generated, hash_error=hash_error, validate=validate)


def _check_config_unchanged(project: Path, expected_hash: str | None) -> None:
    if expected_hash is not None:
        path = shared.config_path(project, DocumentError)
        if sha256_bytes(path.read_bytes()) != expected_hash:
            raise DocumentError("Project Integration changed after validation")


def _publication_template(project: Path, documentation: dict[str, Any], document: dict[str, Any]):
    return _resolve_profile_template(
        project, documentation, document_type=document["document_type"], profile=document["template_profile"],
    )


def _check_template_unchanged(
    project: Path, documentation: dict[str, Any], document: dict[str, Any], original: dict[str, Any],
) -> None:
    current = _publication_template(project, documentation, document)
    if any(current.get(key) != original.get(key) for key in ("sha256", "manifest_profile", "generation_policy")):
        raise DocumentError(f"{document['document_type']} template changed after validation")


def _template_result(template: dict[str, Any]) -> dict[str, Any]:
    summary = {key: template[key] for key in ("source", "profile", "version", "path_kind", "path")}
    if "required_topics" in template:
        summary["required_topics"] = list(template["required_topics"])
    return summary
