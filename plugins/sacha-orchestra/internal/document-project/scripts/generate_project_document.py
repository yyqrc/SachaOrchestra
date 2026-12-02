#!/usr/bin/env python3
"""Validate and atomically create or update project documentation."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

# Keep the entrypoint's imports available to callers and support isolated Python.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import document_common
    from document_common import (
        INPUT_SCHEMA_VERSION,
        TRIGGERS,
        CANONICAL_CHANGE_ARCHIVE_PROFILE,
        CANONICAL_CHANGE_ARCHIVE_TEMPLATE,
        CANONICAL_SYSTEM_GUIDE_PROFILE,
        CANONICAL_SYSTEM_GUIDE_TEMPLATE,
        CANONICAL_ROADMAP_PROFILE,
        CANONICAL_ROADMAP_TEMPLATE,
        BUNDLED_GENERATION_POLICY,
        ROADMAP_REQUIRED_HEADINGS,
        BUNDLED_REQUIRED_TOPICS,
        TEMPLATE_PROFILE,
        MAX_TITLE_CHARS,
        MAX_DOCUMENT_CHARS,
        MAX_DOCUMENT_BYTES,
        MAX_CHANGE_ARCHIVE_TEMPLATE_BYTES,
        INTERNAL_REFERENCES,
        DocumentError,
        DocumentWriteConflict,
        parse_project_config,
        _normalized_relative_path,
        _resolve_bound_path,
        _require_directory,
        _resolve_document_root,
        _resolve_bundled_profile_template,
        _resolve_catalog_root,
        _resolve_profile_template,
        _matches_outside_fences,
        _target_path,
        _explicit_target_path,
        _document_preimage,
        _match_publication_format,
        _explicit_template_documentation,
        _replace_and_keep_displaced,
        _change_document,
        _finish_write,
        _write_with_preimage,
        _check_config_unchanged,
        _publication_template,
        _check_template_unchanged,
        _template_result,
        _heading_matches,
        sha256_bytes,
        shared,
    )
    from document_context import (
        MAX_SECTION_CHARS,
        MAX_CONTEXT_ENTRIES,
        CONTEXT_BEGIN,
        CONTEXT_END,
        CONTEXT_HEADING,
        CONTEXT_FIELDS,
        _resolve_context_target,
        _public_text,
        _context_text,
        _parse_context_input,
        _render_context_entry,
        _render_context_block,
        _parse_context_document,
        _merge_context_document,
        _context_preimage,
        _prepare_project_context,
    )
    from document_roadmap import (
        ROADMAP_FILE_NAME,
        LEGACY_ROADMAP_HEADINGS,
        ROADMAP_FORBIDDEN_REFERENCES,
        _resolve_roadmap_root,
        _parse_roadmap_input,
        _roadmap_heading_matches,
        render_roadmap_document,
        parse_roadmap_document,
        _roadmap_target_path,
        _prepare_roadmap,
    )
finally:
    del sys.path[0]


def parse_document_input(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DocumentError("document input root must be an object")
    if value.get("document_type") == "roadmap":
        return _parse_roadmap_input(value)
    if value.get("document_type") == "project-context":
        return _parse_context_input(value)
    if "sections" in value:
        raise DocumentError("document input no longer accepts sections. Use template_profile and rendered_markdown")

    profile_input = {
        "schema_version",
        "document_type",
        "title",
        "trigger",
        "persistent_product_delta",
        "template_profile",
        "rendered_markdown",
    }
    explicit_target = "target_path" in value
    mode_fields = {"mode", "expected_target_sha256"}
    supplied_mode_fields = mode_fields & value.keys()
    if not explicit_target and supplied_mode_fields and supplied_mode_fields != mode_fields:
        raise DocumentError("output_path mode and expected_target_sha256 must be provided together")
    expected_profile_input = profile_input | (
        {"target_path", "template_catalog_path"} | mode_fields
        if explicit_target
        else {"output_path"} | supplied_mode_fields
    )
    if set(value) != expected_profile_input:
        raise DocumentError(
            f"profile document input fields must be exactly {sorted(expected_profile_input)}"
        )
    if value["document_type"] not in ("change-archive", "system-guide"):
        raise DocumentError("template profiles only support change-archive or system-guide")
    profile = value["template_profile"]
    if not isinstance(profile, str) or TEMPLATE_PROFILE.fullmatch(profile) is None:
        raise DocumentError("template_profile is invalid")
    rendered = value["rendered_markdown"]
    if not isinstance(rendered, str) or not rendered.strip():
        raise DocumentError("rendered_markdown must not be empty")
    if len(rendered) > MAX_DOCUMENT_CHARS:
        raise DocumentError(f"document content exceeds {MAX_DOCUMENT_CHARS} characters")
    target = None
    if explicit_target:
        if value["trigger"] != "human-request":
            raise DocumentError("explicit target requires a Human request")
        target = _normalized_relative_path(value["target_path"], "target_path")
        if target.suffix.casefold() != ".md":
            raise DocumentError("target_path must end in .md")

    label = "explicit target" if explicit_target else "output target"
    mode = value.get("mode", "create")
    if mode not in ("create", "update"):
        raise DocumentError(f"{label} mode must be create or update")
    if not explicit_target and mode == "update" and value["trigger"] != "human-request":
        raise DocumentError(f"{label} update requires a Human request")
    expected_hash = value.get("expected_target_sha256")
    if expected_hash is not None and (
        not isinstance(expected_hash, str)
        or re.fullmatch(r"[0-9A-Fa-f]{64}", expected_hash) is None
    ):
        raise DocumentError(f"{label} expected_target_sha256 must be null or a 64-character SHA-256")
    if mode == "create" and expected_hash is not None:
        raise DocumentError(f"{label} create must not provide expected_target_sha256")
    if mode == "update" and expected_hash is None:
        raise DocumentError(f"{label} update requires expected_target_sha256")

    parsed = _parse_publication_fields(value, target=target)
    if explicit_target:
        catalog = value["template_catalog_path"]
        parsed["template_catalog_path"] = (
            None if catalog is None else _normalized_relative_path(catalog, "template_catalog_path").as_posix()
        )
    parsed.update(
        mode=mode,
        expected_target_sha256=None if expected_hash is None else expected_hash.upper(),
        template_profile=profile,
        rendered_markdown=rendered.strip() + "\n",
    )
    return parsed


def _parse_publication_fields(
    value: dict[str, Any], *, target: PurePosixPath | None = None,
) -> dict[str, Any]:
    if value["schema_version"] != INPUT_SCHEMA_VERSION:
        raise DocumentError(f"document input schema_version must be {INPUT_SCHEMA_VERSION}")
    if value["trigger"] not in TRIGGERS:
        raise DocumentError("trigger must be human-request or goal-closeout")
    if not isinstance(value["persistent_product_delta"], bool):
        raise DocumentError("persistent_product_delta must be boolean")

    title = value["title"]
    if (
        not isinstance(title, str)
        or not title.strip()
        or len(title.strip()) > MAX_TITLE_CHARS
        or any(token in title for token in ("\n", "\r", "#", "`"))
    ):
        raise DocumentError("title is empty, unsafe or too long")
    title = title.strip()
    for pattern in INTERNAL_REFERENCES:
        if pattern.search(title):
            raise DocumentError("title contains an internal or machine-local reference")
    path_field = "target_path"
    if target is None:
        path_field = "output_path"
        target = _normalized_relative_path(value[path_field], path_field)
        if target.suffix.casefold() != ".md":
            raise DocumentError("output_path must end in .md")
    return {
        "schema_version": INPUT_SCHEMA_VERSION,
        "document_type": value["document_type"],
        "title": title,
        "trigger": value["trigger"],
        "persistent_product_delta": value["persistent_product_delta"],
        path_field: target.as_posix(),
    }


def _authorize(
    documentation: dict[str, str | None],
    document: dict[str, Any],
    *,
    per_write_confirmed: bool,
    write: bool,
) -> None:
    policy = documentation["policy"]
    if policy == "disabled":
        raise DocumentError("Project documentation policy is disabled")
    trigger = document["trigger"]
    if policy == "on-request" and trigger != "human-request":
        raise DocumentError("on-request policy requires a Human request")
    if trigger == "goal-closeout" and (
        policy != "required-at-closeout"
        or (document["document_type"] != "change-archive" and not document["persistent_product_delta"])
    ):
        raise DocumentError(
            "goal-closeout requires required-at-closeout policy and either a change archive "
            "or a persistent product delta"
        )
    authorization = documentation["write_authorization"]
    bounded_closeout = authorization == "bounded-closeout" and trigger == "goal-closeout"
    if write and not bounded_closeout and not per_write_confirmed:
        raise DocumentError("this document requires explicit per-write confirmation")


def render_profile_document(
    document: dict[str, Any],
    template: dict[str, Any],
) -> bytes:
    text = str(document["rendered_markdown"])
    is_roadmap = document["document_type"] == "roadmap"
    forbidden_references = ROADMAP_FORBIDDEN_REFERENCES if is_roadmap else INTERNAL_REFERENCES
    for pattern in forbidden_references:
        if pattern.search(text):
            raise DocumentError("rendered_markdown contains an internal or machine-local reference")
    heading_matches = (
        _roadmap_heading_matches(text)
        if is_roadmap
        else list(_matches_outside_fences(
            text, re.compile(r"(?m)^(?P<heading>#{1,6})(?P<rest> [^\r\n]+)\r?$")
        ))
    )
    if (
        not heading_matches
        or heading_matches[0]["heading"] != "#"
        or heading_matches[0]["rest"][1:] != document["title"]
    ):
        raise DocumentError("rendered_markdown title must equal title")
    if next(_matches_outside_fences(text, re.compile(r"<!--|-->|生成说明")), None):
        raise DocumentError("rendered_markdown still contains template-author instructions")
    placeholder_pattern = re.compile(r"\{[^{}\r\n]+\}")
    placeholders = {match[0] for match in _matches_outside_fences(template["text"], placeholder_pattern)}
    if any(match[0] in placeholders for match in _matches_outside_fences(text, placeholder_pattern)):
        raise DocumentError("rendered_markdown still contains template placeholders")
    for index, match in enumerate(heading_matches):
        level = len(match["heading"])
        section_end = len(text)
        body_start = match.end()
        body_parts = []
        for following in heading_matches[index + 1:]:
            if len(following["heading"]) <= level:
                section_end = following.start()
                break
            body_parts.append(text[body_start:following.start()])
            body_start = following.end()
        body_parts.append(text[body_start:section_end])
        section_body = "".join(body_parts)
        substantive = re.sub(r"(?m)^\s*(?:---+|\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?)\s*$", "", section_body)
        if not substantive.strip():
            raise DocumentError("rendered_markdown contains a heading without substantive content")
    data = text.encode("utf-8")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentError(f"generated document exceeds {MAX_DOCUMENT_BYTES} bytes")
    return data


def generate_project_document(
    *,
    project_root: Path,
    document_input: Any,
    write: bool = False,
    per_write_confirmed: bool = False,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": "refused",
        "transaction": "no_write",
        "document_type": None,
        "target": None,
        "sha256": None,
        "conflicts": [],
    }
    write_started = False
    try:
        project = project_root.resolve(strict=False)
        if not project.is_dir():
            raise DocumentError("project root must exist and be a directory")
        document = parse_document_input(document_input)
        explicit_target = "target_path" in document
        project_config_hash: str | None = None
        if explicit_target:
            documentation = _explicit_template_documentation(document)
        else:
            path = shared.config_path(project, DocumentError)
            try:
                config_bytes = path.read_bytes()
            except FileNotFoundError:
                raise DocumentError("Missing .sacha/project.json. Run setup-project.") from None
            project_config_hash = sha256_bytes(config_bytes)
            documentation = parse_project_config(config_bytes)
        if document["document_type"] == "roadmap":
            commit = _prepare_roadmap(
                result, project, documentation, document, project_config_hash,
                write=write, per_write_confirmed=per_write_confirmed,
                render_profile=render_profile_document,
            )
            if not write:
                return result
            write_started = True
            return commit()
        if not explicit_target:
            _authorize(
                documentation,
                document,
                per_write_confirmed=per_write_confirmed,
                write=write,
            )
        if document["document_type"] == "project-context":
            commit = _prepare_project_context(
                result, project, documentation, document, project_config_hash,
                write=write, per_write_confirmed=per_write_confirmed,
            )
            if not write:
                return result
            write_started = True
            return commit()

        updating = document["mode"] == "update"
        if explicit_target:
            target = _explicit_target_path(project, document["target_path"])
            original = _document_preimage(
                target, "explicit target",
                mode=document["mode"],
                expected_sha256=document["expected_target_sha256"],
            )
        else:
            root = _resolve_document_root(project, documentation)
            target = _target_path(root, document["output_path"], allow_existing=updating)
            original = None
            if updating:
                original = _document_preimage(
                    target, "output target", mode="update",
                    expected_sha256=document["expected_target_sha256"],
                )
        document_template = _publication_template(project, documentation, document)
        generated = render_profile_document(document, document_template)
        parsed_sections = [
            re.sub(r"[ \t]+#+[ \t]*\Z", "", match["rest"]).strip(" \t")
            for match in _heading_matches(generated.decode("utf-8"))
            if match["heading"] == "##"
        ]
        generated = _match_publication_format(generated, original)
        generated_hash = sha256_bytes(generated)
        result.update(
            status="ready",
            transaction="dry_run",
            document_type=document["document_type"],
            target=str(target),
            sha256=generated_hash,
            parsed={"title": document["title"], "sections": parsed_sections},
            template=_template_result(document_template),
        )
        if explicit_target or "mode" in document_input:
            result.update(
                mode=document["mode"],
                preimage_sha256=(
                    None if original is None else sha256_bytes(original)
                ),
            )
        if not write:
            return result
        write_started = True
        _check_config_unchanged(project, project_config_hash)
        _check_template_unchanged(project, documentation, document, document_template)
        if explicit_target:
            target = _explicit_target_path(project, document["target_path"])
            current = _document_preimage(
                target, "explicit target",
                mode=document["mode"],
                expected_sha256=document["expected_target_sha256"],
            )
            if current != original:
                raise DocumentError("explicit target changed after validation")
            return _write_with_preimage(result, target, current, generated)

        root = _resolve_document_root(project, documentation)
        current_target = _target_path(root, document["output_path"], allow_existing=updating)
        current = None
        if updating:
            if current_target != target:
                raise DocumentError("output target changed after validation")
            current = _document_preimage(
                current_target, "output target", mode="update",
                expected_sha256=document["expected_target_sha256"],
            )
            if current != original:
                raise DocumentError("output target changed after validation")

        def validate_publication(written: bytes) -> None:
            rendered = render_profile_document(document, document_template)
            if written != _match_publication_format(rendered, current):
                raise DocumentError("post-write profile document validation failed")

        target = current_target
        if updating:
            return _write_with_preimage(
                result, target, current, generated,
                hash_error="post-write SHA-256 validation failed", validate=validate_publication,
            )

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=".sacha-document-",
                suffix=".tmp",
                dir=target.parent,
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(generated)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temp_path, target)
        except FileExistsError as exc:
            raise DocumentError("output target already exists; overwrite is forbidden") from exc
        except OSError as exc:
            raise DocumentError(f"atomic new-file creation failed: {type(exc).__name__}") from exc
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass

        return _finish_write(
            result, target, None, generated,
            hash_error="post-write SHA-256 validation failed", validate=validate_publication,
        )
    except DocumentWriteConflict as exc:
        result.update(status="failed", transaction=exc.transaction)
        result["conflicts"].append(str(exc))
        return result
    except (OSError, UnicodeError, json.JSONDecodeError, DocumentError) as exc:
        if write_started:
            result.update(status="failed", transaction="no_write")
        result["conflicts"].append(
            str(exc)
            if isinstance(exc, (DocumentError, UnicodeError, json.JSONDecodeError))
            else f"filesystem operation failed: {type(exc).__name__}"
        )
        return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate and safely create or update project documentation."
    )
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--input-json", required=True, type=Path)
    parser.add_argument("--per-write-confirmed", action="store_true")
    parser.add_argument("--write", action="store_true")
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args()
    try:
        document_input = json.loads(args.input_json.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        result = {
            "status": "refused",
            "transaction": "no_write",
            "conflicts": [f"cannot read document input: {type(exc).__name__}"],
        }
    else:
        result = generate_project_document(
            project_root=args.project_root,
            document_input=document_input,
            write=args.write,
            per_write_confirmed=args.per_write_confirmed,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"ready", "ok"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
