"""Roadmap input, rendering, validation and document updates."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from document_common import (
    INPUT_SCHEMA_VERSION,
    INTERNAL_REFERENCES,
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENT_CHARS,
    MAX_TITLE_CHARS,
    ROADMAP_REQUIRED_HEADINGS,
    TEMPLATE_PROFILE,
    DocumentError,
    _check_config_unchanged,
    _check_template_unchanged,
    _document_preimage,
    _heading_matches as _roadmap_heading_matches,
    _matches_outside_fences,
    _normalized_relative_path,
    _publication_template,
    _require_directory,
    _resolve_bound_path,
    _template_result,
    _write_with_preimage,
    sha256_bytes,
)


ROADMAP_FILE_NAME = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-z0-9][a-z0-9-]{0,63}-roadmap\.md$"
)
LEGACY_ROADMAP_HEADINGS = {
    "目标与完成形态": "目标与预期结果",
    "Spec 映射": "各阶段对应的实施规格",
    "决策前沿": "待决定事项",
    "Unknown": "待查明的问题",
}
ROADMAP_FORBIDDEN_REFERENCES = tuple(
    pattern
    for index, pattern in enumerate(INTERNAL_REFERENCES)
    if index not in {1, len(INTERNAL_REFERENCES) - 1}
)


def _resolve_roadmap_root(project_root: Path, documentation: dict[str, Any]) -> Path:
    storage = documentation.get("roadmap_storage")
    if not isinstance(storage, dict):
        raise DocumentError("Project Integration Roadmap root is missing")
    label = "Roadmap root"
    root = _resolve_bound_path(project_root, str(storage.get("root")), storage.get("root_kind"), label)
    return _require_directory(root, label)


def _parse_roadmap_input(value: dict[str, Any]) -> dict[str, Any]:
    expected = {
        "schema_version",
        "document_type",
        "title",
        "trigger",
        "output_path",
        "mode",
        "expected_target_sha256",
        "template_profile",
        "rendered_markdown",
    }
    if set(value) != expected:
        raise DocumentError(f"roadmap input fields must be exactly {sorted(expected)}")
    if value["schema_version"] != INPUT_SCHEMA_VERSION:
        raise DocumentError(f"roadmap input schema_version must be {INPUT_SCHEMA_VERSION}")
    if value["document_type"] != "roadmap":
        raise DocumentError("roadmap input document_type must be roadmap")
    if value["trigger"] != "human-request":
        raise DocumentError("roadmap requires a Human request")
    title = value["title"]
    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title.strip()) > MAX_TITLE_CHARS
        or any(token in title for token in ("\n", "\r", "#", "`"))
    ):
        raise DocumentError("roadmap title is empty, unsafe or too long")
    output = _normalized_relative_path(value["output_path"], "roadmap output_path")
    if len(output.parts) != 1 or ROADMAP_FILE_NAME.fullmatch(output.name) is None:
        raise DocumentError(
            "roadmap output_path must be <YYYY-MM-DD>-<short-slug>-roadmap.md"
        )
    mode = value["mode"]
    if mode not in {"create", "update"}:
        raise DocumentError("roadmap mode must be create or update")
    expected_hash = value["expected_target_sha256"]
    if expected_hash is not None and (
        not isinstance(expected_hash, str)
        or re.fullmatch(r"[0-9A-Fa-f]{64}", expected_hash) is None
    ):
        raise DocumentError(
            "roadmap expected_target_sha256 must be null or a 64-character SHA-256"
        )
    if mode == "create" and expected_hash is not None:
        raise DocumentError("roadmap create must not provide expected_target_sha256")
    if mode == "update" and expected_hash is None:
        raise DocumentError("roadmap update requires expected_target_sha256")
    profile = value["template_profile"]
    if not isinstance(profile, str) or TEMPLATE_PROFILE.fullmatch(profile) is None:
        raise DocumentError("roadmap template_profile is invalid")
    rendered = value["rendered_markdown"]
    if not isinstance(rendered, str) or not rendered.strip():
        raise DocumentError("roadmap rendered_markdown must not be empty")
    if len(rendered) > MAX_DOCUMENT_CHARS:
        raise DocumentError(f"roadmap content exceeds {MAX_DOCUMENT_CHARS} characters")
    return {
        "schema_version": INPUT_SCHEMA_VERSION,
        "document_type": "roadmap",
        "title": title.strip(),
        "trigger": "human-request",
        "output_path": output.as_posix(),
        "mode": mode,
        "expected_target_sha256": (
            None if expected_hash is None else expected_hash.upper()
        ),
        "template_profile": profile,
        "rendered_markdown": rendered,
    }


def render_roadmap_document(document: dict[str, Any]) -> bytes:
    data = str(document["rendered_markdown"]).encode("utf-8")
    parse_roadmap_document(
        data, expected_title=document["title"], creating=document.get("mode") == "create"
    )
    return data


def parse_roadmap_document(
    data: bytes, *, expected_title: str | None = None, creating: bool = False
) -> dict[str, Any]:
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentError(f"roadmap exceeds {MAX_DOCUMENT_BYTES} bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentError("roadmap must be UTF-8") from exc
    for pattern in ROADMAP_FORBIDDEN_REFERENCES:
        if pattern.search(text):
            raise DocumentError("roadmap contains a Sacha-internal reference")
    title_match = re.match(r"\A# ([^\r\n]+)\r?\n", text)
    if title_match is None:
        raise DocumentError("roadmap title is missing")
    title = title_match.group(1)
    heading_matches = _roadmap_heading_matches(text)
    if (
        (expected_title is not None and title != expected_title)
        or sum(match["heading"] == "#" for match in heading_matches) != 1
    ):
        raise DocumentError("roadmap must have exactly one title matching title")
    if next(_matches_outside_fences(text, re.compile(r"<!--|-->")), None) or "{{" in text or "}}" in text:
        raise DocumentError("roadmap contains comments or unresolved placeholders")
    section_matches = [match for match in heading_matches if match["heading"] == "##"]
    supplied_headings = [
        re.sub(r"[ \t]+#+[ \t]*\Z", "", match["rest"]).strip(" \t")
        for match in section_matches
    ]
    # Compare heading names without rewriting the original Markdown.
    headings = [LEGACY_ROADMAP_HEADINGS.get(heading, heading) for heading in supplied_headings]
    positions: list[int] = []
    for heading in ROADMAP_REQUIRED_HEADINGS:
        if headings.count(heading) != 1:
            raise DocumentError(f"roadmap required heading is missing or duplicated: {heading}")
        if creating and heading not in supplied_headings:
            raise DocumentError(f"roadmap create requires the current heading: {heading}")
        positions.append(headings.index(heading))
    if positions != sorted(positions):
        raise DocumentError("roadmap required headings are out of order")
    for index, match in enumerate(section_matches):
        section_end = (
            section_matches[index + 1].start()
            if index + 1 < len(section_matches)
            else len(text)
        )
        if not text[match.end() : section_end].strip():
            raise DocumentError(
                f"roadmap heading has no substantive content: {supplied_headings[index]}"
            )
    return {
        "title": title,
        "sections": supplied_headings,
    }


def _roadmap_target_path(root: Path, output_path: str) -> Path:
    pure = _normalized_relative_path(output_path, "roadmap output_path")
    if len(pure.parts) != 1 or ROADMAP_FILE_NAME.fullmatch(pure.name) is None:
        raise DocumentError(
            "roadmap output_path must be <YYYY-MM-DD>-<short-slug>-roadmap.md"
        )
    return root / pure.name


def _prepare_roadmap(
    result: dict[str, Any],
    project: Path,
    documentation: dict[str, Any],
    document: dict[str, Any],
    project_config_hash: str | None,
    *,
    write: bool,
    per_write_confirmed: bool,
    render_profile: Callable[[dict[str, Any], dict[str, Any]], bytes],
) -> Callable[[], dict[str, Any]]:
    if write and not per_write_confirmed:
        raise DocumentError("roadmap write requires explicit per-write confirmation")
    root = _resolve_roadmap_root(project, documentation)
    target = _roadmap_target_path(root, document["output_path"])
    original = _document_preimage(
        target, "roadmap",
        mode=document["mode"],
        expected_sha256=document["expected_target_sha256"],
    )
    rendered = document["rendered_markdown"]
    if original is not None and original.endswith(b"\r\n"):
        ending_start = len(original.rstrip(b"\r\n"))
        line_breaks = original[ending_start:].decode("ascii")
        # Preserve spaces on the last content line as well as the original line breaks.
        document["rendered_markdown"] = rendered.lstrip().rstrip("\r\n") + line_breaks
    else:
        document["rendered_markdown"] = rendered.strip() + "\n"
    document_template = _publication_template(project, documentation, document)
    generated = render_profile(document, document_template)
    if generated != render_roadmap_document(document):
        raise DocumentError("roadmap profile rendering changed Roadmap semantics")
    parsed = parse_roadmap_document(generated)
    generated_hash = sha256_bytes(generated)
    original_hash = None if original is None else sha256_bytes(original)
    result.update(
        status="ready",
        transaction="dry_run",
        document_type="roadmap",
        target=str(target),
        sha256=generated_hash,
        preimage_sha256=original_hash,
        mode=document["mode"],
        parsed=parsed,
        template=_template_result(document_template),
    )

    def commit() -> dict[str, Any]:
        _check_config_unchanged(project, project_config_hash)
        current_root = _resolve_roadmap_root(project, documentation)
        current_target = _roadmap_target_path(
            current_root,
            document["output_path"],
        )
        current = _document_preimage(
            current_target, "roadmap",
            mode=document["mode"],
            expected_sha256=document["expected_target_sha256"],
        )
        if current != original:
            raise DocumentError("roadmap changed after validation")
        _check_template_unchanged(project, documentation, document, document_template)
        return _write_with_preimage(
            result, current_target, current, generated,
            hash_error="post-write roadmap SHA-256 validation failed", validate=parse_roadmap_document,
        )

    return commit
