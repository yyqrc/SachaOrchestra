"""Project Context terminology input, managed block and document updates."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from document_common import (
    INPUT_SCHEMA_VERSION,
    INTERNAL_REFERENCES,
    MAX_DOCUMENT_BYTES,
    TRIGGERS,
    DocumentError,
    _check_config_unchanged,
    _normalized_relative_path,
    _require_directory,
    _write_with_preimage,
    sha256_bytes,
    shared,
)


MAX_SECTION_CHARS = 8000
MAX_CONTEXT_ENTRIES = 32
CONTEXT_BEGIN = "<!-- BEGIN SACHA PROJECT CONTEXT: terminology -->"
CONTEXT_END = "<!-- END SACHA PROJECT CONTEXT: terminology -->"
CONTEXT_HEADING = "## 项目术语（Sacha 托管）"
CONTEXT_FIELDS = (
    ("definition", "定义"),
    ("excluded_meanings", "明确排除"),
    ("scope", "适用边界"),
    ("evidence", "依据"),
    ("consumers", "任务外消费者"),
)


def _resolve_context_target(
    project_root: Path,
    documentation: dict[str, str | None],
) -> Path:
    raw = str(documentation["context_path"])
    candidate = Path(raw)
    if candidate.name.casefold() != shared.CONTEXT_FILE_NAME.casefold():
        raise DocumentError("Project Context path must target CONTEXT.md")
    if documentation["context_path_kind"] == "external-absolute":
        target = shared.resolve_external_path(project_root, raw, "Project Context path", DocumentError, file_target=True)
    else:
        pure = _normalized_relative_path(raw, "Project Context path")
        target = shared.resolve_inside_project(project_root, pure, "Project Context path", DocumentError)
    _require_directory(target.parent, "Spec base")
    return target


def _public_text(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise DocumentError(f"{label} must be text")
    normalized = value.strip()
    if not normalized:
        raise DocumentError(f"{label} must not be empty")
    if len(normalized) > MAX_SECTION_CHARS:
        raise DocumentError(f"{label} exceeds {MAX_SECTION_CHARS} characters")
    if re.search(r"(?m)^#{1,6}\s", normalized):
        raise DocumentError(f"{label} must not add Markdown headings")
    for pattern in INTERNAL_REFERENCES:
        if pattern.search(normalized):
            raise DocumentError(f"{label} contains an internal or machine-local reference")
    return normalized


def _context_text(value: Any, label: str, *, max_chars: int = 2000) -> str:
    normalized = _public_text(value, label)
    if len(normalized) > max_chars or any(token in normalized for token in ("\n", "\r", "`")):
        raise DocumentError(f"{label} must be one line without backticks and at most {max_chars} characters")
    return normalized


def _parse_context_input(value: dict[str, Any]) -> dict[str, Any]:
    expected = {
        "schema_version",
        "document_type",
        "trigger",
        "persistent_product_delta",
        "expected_target_sha256",
        "entries",
    }
    if set(value) != expected:
        raise DocumentError(f"project-context input fields must be exactly {sorted(expected)}")
    if value["schema_version"] != INPUT_SCHEMA_VERSION:
        raise DocumentError(f"document input schema_version must be {INPUT_SCHEMA_VERSION}")
    if value["trigger"] not in TRIGGERS:
        raise DocumentError("trigger must be human-request or goal-closeout")
    if value["persistent_product_delta"] is not True:
        raise DocumentError("project-context requires persistent_product_delta true")
    expected_hash = value["expected_target_sha256"]
    if expected_hash is not None and (
        not isinstance(expected_hash, str)
        or re.fullmatch(r"[0-9A-Fa-f]{64}", expected_hash) is None
    ):
        raise DocumentError("expected_target_sha256 must be null or a 64-character SHA-256")
    entries = value["entries"]
    if not isinstance(entries, list) or not entries or len(entries) > MAX_CONTEXT_ENTRIES:
        raise DocumentError(f"project-context entries must contain 1-{MAX_CONTEXT_ENTRIES} items")
    parsed_entries: list[dict[str, str]] = []
    seen: set[str] = set()
    expected_entry_fields = {"term", *(key for key, _ in CONTEXT_FIELDS)}
    for index, item in enumerate(entries):
        if not isinstance(item, dict) or set(item) != expected_entry_fields:
            raise DocumentError(
                f"entries[{index}] fields must be exactly {sorted(expected_entry_fields)}"
            )
        term = _context_text(item["term"], f"entries[{index}].term", max_chars=120)
        if any(token in term for token in ("#", "<!--", "-->")):
            raise DocumentError(f"entries[{index}].term contains unsafe Markdown syntax")
        identity = term.casefold()
        if identity in seen:
            raise DocumentError(f"duplicate project-context term: {term}")
        seen.add(identity)
        parsed = {"term": term}
        for key, _ in CONTEXT_FIELDS:
            parsed[key] = _context_text(item[key], f"entries[{index}].{key}")
        parsed_entries.append(parsed)
    return {
        "schema_version": INPUT_SCHEMA_VERSION,
        "document_type": "project-context",
        "trigger": value["trigger"],
        "persistent_product_delta": True,
        "expected_target_sha256": None if expected_hash is None else expected_hash.upper(),
        "entries": parsed_entries,
    }


def _render_context_entry(entry: dict[str, str]) -> str:
    lines = [f"### {entry['term']}"]
    lines.extend(f"- {label}：{entry[key]}" for key, label in CONTEXT_FIELDS)
    return "\n".join(lines)


def _render_context_block(entries: dict[str, dict[str, str]]) -> str:
    bodies = [
        _render_context_entry(entries[key])
        for key in sorted(entries, key=lambda item: (item.casefold(), item))
    ]
    return f"{CONTEXT_BEGIN}\n{CONTEXT_HEADING}\n\n" + "\n\n".join(bodies) + f"\n{CONTEXT_END}"


def _parse_context_document(data: bytes) -> tuple[str, dict[str, dict[str, str]], tuple[int, int] | None]:
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentError(f"project context exceeds {MAX_DOCUMENT_BYTES} bytes")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError("project context must be UTF-8") from exc
    begin_count = text.count(CONTEXT_BEGIN)
    end_count = text.count(CONTEXT_END)
    if begin_count == 0 and end_count == 0:
        return text, {}, None
    if begin_count != 1 or end_count != 1:
        raise DocumentError("project context contains duplicate or broken managed markers")
    start = text.find(CONTEXT_BEGIN)
    finish = text.find(CONTEXT_END, start)
    if finish < start:
        raise DocumentError("project context managed markers are out of order")
    finish += len(CONTEXT_END)
    block = text[start:finish]
    normalized_block = block.replace("\r\n", "\n")
    prefix = f"{CONTEXT_BEGIN}\n{CONTEXT_HEADING}\n\n"
    suffix = f"\n{CONTEXT_END}"
    if not normalized_block.startswith(prefix) or not normalized_block.endswith(suffix):
        raise DocumentError("project context managed block structure is invalid")
    body = normalized_block[len(prefix) : -len(suffix)]
    chunks = re.split(r"\n\n(?=### )", body) if body else []
    entries: dict[str, dict[str, str]] = {}
    for chunk in chunks:
        lines = chunk.splitlines()
        if not lines or not lines[0].startswith("### "):
            raise DocumentError("project context term heading is invalid")
        term = _context_text(lines[0][4:], "existing term", max_chars=120)
        if len(lines) != 1 + len(CONTEXT_FIELDS):
            raise DocumentError(f"project context term structure is invalid: {term}")
        entry = {"term": term}
        for line, (key, label) in zip(lines[1:], CONTEXT_FIELDS):
            marker = f"- {label}："
            if not line.startswith(marker):
                raise DocumentError(f"project context field is invalid: {term}/{label}")
            entry[key] = _context_text(line[len(marker) :], f"existing.{term}.{key}")
        identity = term.casefold()
        if identity in entries:
            raise DocumentError(f"duplicate project-context term: {term}")
        entries[identity] = entry
    return text, entries, (start, finish)


def _merge_context_document(
    original: bytes | None,
    incoming: list[dict[str, str]],
) -> tuple[bytes, list[str]]:
    if original is None:
        text, entries, span = "# 项目上下文\n", {}, None
    else:
        text, entries, span = _parse_context_document(original)
    changed_existing: list[str] = []
    for entry in incoming:
        identity = entry["term"].casefold()
        if identity in entries and entries[identity] != entry:
            changed_existing.append(entries[identity]["term"])
        entries[identity] = entry
    block = _render_context_block(entries)
    newline = "\r\n" if original is not None and b"\r\n" in original else "\n"
    if newline != "\n":
        block = block.replace("\n", newline)
    if span is None:
        separator = newline if text.endswith(("\n", "\r")) else newline * 2
        merged = text + separator + block + newline
    else:
        merged = text[: span[0]] + block + text[span[1] :]
        if not merged.endswith("\n"):
            merged += "\n"
    generated = merged.encode("utf-8")
    if original is not None and original.startswith(b"\xef\xbb\xbf"):
        generated = b"\xef\xbb\xbf" + generated
    if len(generated) > MAX_DOCUMENT_BYTES:
        raise DocumentError(f"project context exceeds {MAX_DOCUMENT_BYTES} bytes")
    _parse_context_document(generated)
    return generated, changed_existing


def _context_preimage(target: Path, expected_sha256: str | None) -> bytes | None:
    if target.exists():
        if not target.is_file():
            raise DocumentError("project context target is not a file")
        original = target.read_bytes()
        actual = sha256_bytes(original)
        if expected_sha256 is None:
            raise DocumentError("existing project context requires expected_target_sha256")
        if actual != expected_sha256:
            raise DocumentError("project context preimage SHA-256 changed")
        return original
    if expected_sha256 is not None:
        raise DocumentError("project context target is absent but expected_target_sha256 was provided")
    return None


def _prepare_project_context(
    result: dict[str, Any],
    project: Path,
    documentation: dict[str, Any],
    document: dict[str, Any],
    project_config_hash: str | None,
    *,
    write: bool,
    per_write_confirmed: bool,
) -> Callable[[], dict[str, Any]]:
    target = _resolve_context_target(project, documentation)
    original = _context_preimage(target, document["expected_target_sha256"])
    generated, changed_existing = _merge_context_document(
        original,
        document["entries"],
    )
    if write and changed_existing and not per_write_confirmed:
        raise DocumentError(
            "updating an existing project context definition requires explicit per-write confirmation"
        )
    generated_hash = sha256_bytes(generated)
    original_hash = None if original is None else sha256_bytes(original)
    _, parsed_entries, _ = _parse_context_document(generated)
    result.update(
        status="ready",
        transaction="dry_run",
        document_type="project-context",
        target=str(target),
        sha256=generated_hash,
        preimage_sha256=original_hash,
        changed_existing_terms=changed_existing,
        parsed={"terms": [entry["term"] for entry in parsed_entries.values()]},
    )

    def commit() -> dict[str, Any]:
        _check_config_unchanged(project, project_config_hash)
        target = _resolve_context_target(project, documentation)
        current = _context_preimage(target, document["expected_target_sha256"])
        if current != original:
            raise DocumentError("project context changed after validation")
        generated, changed_existing = _merge_context_document(
            current,
            document["entries"],
        )
        if write and changed_existing and not per_write_confirmed:
            raise DocumentError(
                "updating an existing project context definition requires explicit per-write confirmation"
            )
        return _write_with_preimage(
            result, target, current, generated,
            hash_error="post-write project context SHA-256 validation failed", validate=_parse_context_document,
        )

    return commit
