#!/usr/bin/env python3
"""Deterministically render and safely write Sacha Project Integration files."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Mapping

# Isolated Python omits this directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from integration_config import (
        DEFAULT_SPEC_BASE,
        DEFAULT_SPEC_BASE_KIND,
        DOCUMENTATION_POLICIES,
        DOCUMENTATION_WRITE_AUTHORIZATIONS,
        LOAD_POLICIES,
        MAX_DISCOVERY_FILE_BYTES,
        PROJECT_CONFIG,
        ROADMAP_FILE_PATTERN,
        SKILL_ROOT_DECISIONS,
        SetupError,
        _file_state,
        _normalize_documentation,
        _normalize_documentation_template_catalog,
        _normalize_hash,
        _normalize_relative_path,
        _normalize_roadmap_storage,
        _normalize_scm_provider,
        _normalize_spec_storage,
        _normalize_storage_root,
        _parse_ignored_paths,
        _parse_rule_bindings,
        _parse_skill_root_bindings,
        _read_discovery_text,
        _shared_path,
        sha256_bytes,
        shared,
    )
    from skill_assessment import (
        LEGACY_SKILL_LOAD_POLICY_ALIASES,
        PROJECT_SKILL_ADMISSIONS,
        PROJECT_SKILL_SIDE_EFFECTS,
        SKILL_LOAD_POLICIES,
        SKILL_LOAD_POLICY_ORDER,
        _assess_project_skills,
        _canonical_choice,
        _normalize_project_skill_names,
        _normalize_skill_identity,
        _normalize_skill_load_policy,
        _normalize_unavailable_skills,
        _parse_skill_identity,
        _parse_skill_loadings,
        _read_project_skill_evidence_files,
        _reconcile_skill_loadings,
        _required_text,
        _string_list,
    )
    from agents_block import (
        AGENTS_BEGIN,
        AGENTS_END,
        CANONICAL_SKILL,
        LEGACY_AGENTS_MARKERS,
        LEGACY_PROJECT_RULES_HEADING,
        MAX_PROJECT_RULES_BYTES,
        PROJECT_RULES_BEGIN,
        PROJECT_RULES_END,
        PROJECT_RULES_HASH,
        PROJECT_RULES_HEADING,
        _agents_bounds,
        _extract_project_rules,
        _has_legacy_project_rules,
        _merge_agents,
        _normalize_project_rules_content,
        _normalize_project_rules_skill,
        _read_project_rules_sources,
        _reconcile_project_rules,
        render_agents_block,
    )
    from integration_discovery import (
        CONVENTIONAL_RULE_NAMES,
        CONVENTIONAL_SKILL_ROOTS,
        LEGACY_WORKFLOW,
        MAX_DISCOVERY_FILES,
        _discover_git_marker,
        _discover_project_integration,
        _extract_relative_paths,
        _is_valid_git_marker,
        _legacy_source,
        _relative_existing_path,
        _relative_marker_source,
    )
finally:
    del sys.path[0]


@dataclass(frozen=True)
class SetupConfig:
    project_root: Path
    agents_path: str = "AGENTS.md"
    migrate_legacy: bool = False
    legacy_workflow_rule_path: str | None = None
    spec_base_kind: str | None = None
    spec_base: str | None = None
    roadmap_root_kind: str | None = None
    roadmap_root: str | None = None
    human_guide: str | None = None
    documentation_policy: str | None = None
    documentation_root_kind: str | None = None
    documentation_root: str | None = None
    documentation_write_authorization: str | None = None
    documentation_template_catalog_path_kind: str | None = None
    documentation_template_catalog_path: str | None = None
    clear_documentation_template_catalog: bool = False
    rule_paths: tuple[str, ...] = ()
    skill_roots: tuple[str, ...] = ()
    scm_provider: str | None = None
    rule_bindings: tuple[str, ...] = ()
    ignored_rule_candidates: tuple[str, ...] = ()
    skill_root_bindings: tuple[str, ...] = ()
    skill_loadings: tuple[str, ...] = ()
    reconcile_skill_loading: bool = False
    unavailable_skills: tuple[str, ...] = ()
    assess_project_skills: bool = False
    visible_project_skills: tuple[str, ...] = ()
    project_skill_evidence: tuple[str, ...] = ()
    manage_agents: bool = False
    expected_agents_sha256: str | None = None
    expected_project_config_sha256: str | None = None
    project_rules_sources: tuple[tuple[str, bytes], ...] = ()
    remove_project_rules_skills: tuple[str, ...] = ()
    replace_legacy_project_rules: bool = False


def _base_result(
    config_rel: str,
    agents_rel: str,
    manage_agents: bool,
) -> dict[str, object]:
    return {
        "status": "ready",
        "transaction": "dry_run",
        "discovery": {"status": "not_run"},
        "project_config": {"path": config_rel, "action": "unknown"},
        "agents_block": {"path": agents_rel, "enabled": manage_agents, "action": "disabled"},
        "project_rules_reconciliation": {"keep": [], "add": [], "update": [], "remove": []},
        "project_skill_assessments": [],
        "project_skill_candidates": [],
        "skill_policy_decisions_required": [],
        "unassessed_project_skills": [],
        "skill_loading_reconciliation": {
            "keep": [],
            "add": [],
            "replace": [],
            "remove": [],
            "warning": [],
        },
        "changed_files": [],
        "replaced": [],
        "restored": [],
        "restore_failed": [],
        "conflicts": [],
        "warnings": [],
        "recovery_steps": [],
        "cleanup_failed": [],
        "targets": {},
    }


def _target_record(relative: str, existed: bool, pre_hash: str | None) -> dict[str, object]:
    return {
        "path": relative,
        "existed": existed,
        "preimage_sha256": pre_hash,
    }


def _prepare_temp(target: Path, data: bytes) -> Path:
    descriptor, raw_path = tempfile.mkstemp(prefix=".sacha-setup-", suffix=".tmp", dir=target.parent)
    temp_path = Path(raw_path)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if temp_path.read_bytes() != data:
            raise OSError("temporary file validation failed")
        return temp_path
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _create_parent_dirs(root: Path, parent: Path) -> list[Path]:
    missing: list[Path] = []
    cursor = parent
    while cursor != root and not cursor.exists():
        missing.append(cursor)
        cursor = cursor.parent
    created: list[Path] = []
    for path in reversed(missing):
        path.mkdir()
        created.append(path)
    return created


def _cleanup_paths(
    root: Path,
    temp_paths: list[Path],
    created_dirs: list[Path],
) -> list[str]:
    failed: list[str] = []
    for path in temp_paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            failed.append(path.relative_to(root).as_posix())
    for path in reversed(created_dirs):
        try:
            path.rmdir()
        except OSError:
            if path.exists() and not any(path.iterdir()):
                failed.append(path.relative_to(root).as_posix())
    return failed


def run_setup(
    config: SetupConfig,
    *,
    write: bool = False,
    _test_hooks: Mapping[str, Callable[..., None]] | None = None,
) -> dict[str, object]:
    """Discover, render, validate and optionally write integration files.

    ``_test_hooks`` is an internal fault-injection seam and is intentionally not
    exposed by the CLI. Supported hooks are ``before_replace``,
    ``after_replace`` and ``before_restore``.
    """

    hooks = dict(_test_hooks or {})
    root = config.project_root.resolve(strict=False)
    if not root.exists() or not root.is_dir():
        return {
            **_base_result("<invalid>", "<invalid>", config.manage_agents),
            "status": "refused",
            "transaction": "no_write",
            "conflicts": ["project root must already exist and be a directory"],
        }

    try:
        project_config_path = shared.config_path(root, SetupError)
        project_config_state = _file_state(project_config_path)
        config_existed, config_preimage, config_hash = project_config_state
        legacy_sources = {}
        if config_existed:
            if config.migrate_legacy or config.legacy_workflow_rule_path is not None:
                raise SetupError("This project already has .sacha/project.json")
            existing_values = shared.parse_project_config(config_preimage, SetupError)
        else:
            existing_values, legacy_sources = _legacy_source(root, config)
        effective_agents_path = config.agents_path
        if config.agents_path == "AGENTS.md" and existing_values.get("agents_path"):
            effective_agents_path = str(existing_values["agents_path"])
        agents_path, agents_rel = _normalize_relative_path(root, effective_agents_path, "agents_path")
        human_guide = None
        effective_human_guide = config.human_guide or existing_values.get("human_guide")
        if effective_human_guide:
            _, human_guide = _normalize_relative_path(root, str(effective_human_guide), "human_guide")
        existing_documentation = existing_values.get("documentation", {})
        if not isinstance(existing_documentation, dict):
            existing_documentation = {}
        if config.documentation_policy is None:
            documentation_policy = existing_documentation.get("policy")
            documentation_root_kind = existing_documentation.get("root_kind")
            documentation_root = existing_documentation.get("root")
            documentation_write_authorization = existing_documentation.get(
                "write_authorization"
            )
        else:
            documentation_policy = config.documentation_policy
            documentation_root_kind = config.documentation_root_kind
            documentation_root = config.documentation_root
            documentation_write_authorization = config.documentation_write_authorization
        documentation, documentation_warnings = _normalize_documentation(
            root,
            policy=documentation_policy,
            root_kind=documentation_root_kind,
            documentation_root=documentation_root,
            write_authorization=documentation_write_authorization,
        )
        configured_catalog_values = (
            config.documentation_template_catalog_path_kind,
            config.documentation_template_catalog_path,
        )
        if config.clear_documentation_template_catalog and any(
            value is not None for value in configured_catalog_values
        ):
            raise SetupError(
                "clear_documentation_template_catalog cannot be combined with a new catalog binding"
            )
        existing_catalog = existing_documentation.get("template_catalog")
        if documentation["policy"] == "disabled":
            if any(value is not None for value in configured_catalog_values):
                raise SetupError("disabled documentation must not bind a template catalog")
            template_catalog = None
        elif config.clear_documentation_template_catalog:
            template_catalog = None
        elif any(value is not None for value in configured_catalog_values):
            template_catalog = _normalize_documentation_template_catalog(
                root,
                path_kind=config.documentation_template_catalog_path_kind,
                catalog_path=config.documentation_template_catalog_path,
            )
        elif isinstance(existing_catalog, dict):
            template_catalog = _normalize_documentation_template_catalog(
                root,
                path_kind=existing_catalog.get("path_kind"),
                catalog_path=existing_catalog.get("path"),
            )
        else:
            template_catalog = None
        if template_catalog is not None:
            documentation["template_catalog"] = template_catalog
        if config.spec_base_kind is None:
            existing_spec_storage = existing_values.get("spec_storage", {})
            if existing_spec_storage:
                spec_base_kind = existing_spec_storage.get("root_kind")
                spec_base = existing_spec_storage["base"]
                spec_storage_source = "existing-binding"
            else:
                spec_base_kind = DEFAULT_SPEC_BASE_KIND
                spec_base = DEFAULT_SPEC_BASE
                spec_storage_source = "default"
        else:
            spec_base_kind = config.spec_base_kind
            spec_base = config.spec_base
            spec_storage_source = "explicit-input"
        spec_storage, spec_warnings = _normalize_spec_storage(
            root,
            root_kind=spec_base_kind,
            spec_base=spec_base,
        )
        existing_roadmap_storage = existing_values.get("roadmap_storage", {})
        if not isinstance(existing_roadmap_storage, dict):
            existing_roadmap_storage = {}
        if config.roadmap_root_kind is None and config.roadmap_root is None:
            roadmap_root_kind = existing_roadmap_storage.get("root_kind")
            roadmap_root = existing_roadmap_storage.get("root")
            roadmap_storage_source = (
                "existing-binding" if existing_roadmap_storage else "unconfigured"
            )
        else:
            roadmap_root_kind = config.roadmap_root_kind
            roadmap_root = config.roadmap_root
            roadmap_storage_source = "explicit-input"
        roadmap_storage, roadmap_warnings = _normalize_roadmap_storage(
            root,
            root_kind=roadmap_root_kind,
            roadmap_root=roadmap_root,
        )
        expected_agents = _normalize_hash(config.expected_agents_sha256, "expected_agents_sha256")
        expected_config = _normalize_hash(config.expected_project_config_sha256, "expected_project_config_sha256")
        if expected_config is not None and config_hash != expected_config:
            raise SetupError("Project configuration expected SHA-256 is stale")
        effective_scm_provider = config.scm_provider
        if effective_scm_provider is None and existing_values.get("scm_provider"):
            effective_scm_provider = str(existing_values["scm_provider"])
        scm_provider = _normalize_scm_provider(effective_scm_provider)
        if config.rule_bindings:
            rule_bindings = _parse_rule_bindings(root, config.rule_bindings)
        else:
            rule_bindings = _parse_rule_bindings(root, tuple(
                f"{item['path']}::{item['purpose']}::{item['load_policy']}"
                for item in existing_values.get("rule_bindings", ())
                if item["path"] != effective_agents_path.replace("\\", "/")
            ))
        effective_ignored_rules = config.ignored_rule_candidates or tuple(
            existing_values.get("ignored_rule_candidates", ())
        )
        ignored_rule_candidates = _parse_ignored_paths(root, tuple(effective_ignored_rules), "ignore_rule_candidate")
        if config.skill_root_bindings:
            skill_root_bindings = _parse_skill_root_bindings(root, config.skill_root_bindings)
        else:
            skill_root_bindings = _parse_skill_root_bindings(root, tuple(
                f"{item['path']}::{item['decision']}" + (f"::{item['authority']}" if item.get("authority") else "")
                for item in existing_values.get("skill_root_bindings", ())
            ))
        skill_loadings = _parse_skill_loadings(config.skill_loadings)
        unavailable_skills = _normalize_unavailable_skills(config.unavailable_skills)
        existing_skill_loadings = tuple(existing_values.get("skill_loadings", ()))
        skill_loading_dirty = tuple(
            str(item) for item in existing_values.get("skill_loading_dirty", ())
        )
        if agents_path == project_config_path or agents_path in legacy_sources:
            raise SetupError("Project AGENTS must be separate from project configuration and migration sources")
        if config.migrate_legacy and agents_path.is_file() and _agents_bounds(agents_path.read_bytes()) and not config.manage_agents:
            raise SetupError("Migration must update the existing managed AGENTS block with --manage-agents")
    except (OSError, UnicodeError, SetupError) as exc:
        result = _base_result("<invalid>", "<invalid>", config.manage_agents)
        message = str(exc) if isinstance(exc, (SetupError, UnicodeError)) else f"filesystem operation failed: {type(exc).__name__}"
        result.update(status="refused", transaction="no_write", conflicts=[message])
        return result

    result = _base_result(PROJECT_CONFIG, agents_rel, config.manage_agents)
    if config.migrate_legacy:
        result["legacy_migration"] = {"policy": "retain", "sources": [
            path.relative_to(root).as_posix() for path, state in legacy_sources.items() if state[0]
        ]}
    discovery = _discover_project_integration(
        root,
        agents_path=agents_path,
        agents_rel=agents_rel,
        legacy_sources={path.relative_to(root).as_posix() for path in legacy_sources},
        configured_rule_paths=config.rule_paths,
        configured_skill_roots=config.skill_roots,
        human_guide=human_guide,
        scm_provider=scm_provider,
        configured_rule_bindings=rule_bindings,
        ignored_rule_candidates=ignored_rule_candidates,
        configured_skill_root_bindings=skill_root_bindings,
    )
    result["discovery"] = discovery
    result["documentation"] = documentation
    result["warnings"].extend(documentation_warnings)
    result["spec_storage"] = spec_storage
    result["roadmap_storage"] = roadmap_storage
    result["warnings"].extend(spec_warnings)
    result["warnings"].extend(roadmap_warnings)
    selected_project_roots = {
        str(item["path"])
        for item in discovery["skill_root_bindings"]
        if item["decision"] in {"authority", "independent"}
    }
    assessment = _assess_project_skills(
        root,
        discovery,
        config.project_skill_evidence,
        config.visible_project_skills,
        require_complete=(
            config.assess_project_skills
            or any(
                str(item["root"]) in selected_project_roots
                for item in discovery["skills"]
            )
        ),
    )
    result["project_skill_assessments"] = assessment["assessments"]
    result["project_skill_candidates"] = assessment["candidates"]
    result["skill_policy_decisions_required"] = assessment[
        "policy_decisions_required"
    ]
    result["unassessed_project_skills"] = assessment["unassessed"]
    result["conflicts"].extend(assessment["conflicts"])

    requested_skill_loadings: dict[str, dict[str, str]] = {}
    mapping_conflicts: list[str] = []
    for item in skill_loadings:
        if ":" not in item["skill"]:
            mapping_conflicts.append(
                "unprefixed Skill loading cannot add a project Skill; "
                "use project Skill evidence derived from the full body"
            )
            continue
        requested_skill_loadings[item["skill"]] = dict(item)
    for item in assessment["bindings"]:
        if item["skill"] in requested_skill_loadings:
            mapping_conflicts.append(
                f"Skill loading is declared by both provider and project Skill evidence: "
                f"{item['skill']}"
            )
            continue
        requested_skill_loadings[item["skill"]] = dict(item)
    result["conflicts"].extend(mapping_conflicts)
    effective_skill_loadings, skill_loading_reconciliation, skill_loading_blocked = _reconcile_skill_loadings(
        existing_skill_loadings,
        tuple(requested_skill_loadings[key] for key in sorted(requested_skill_loadings)),
        reconcile=config.reconcile_skill_loading,
        unavailable_skills=unavailable_skills,
        dirty_entries=skill_loading_dirty,
    )
    admitted_project_bindings = {
        item["skill"]
        for item in assessment["bindings"]
    }
    for item in effective_skill_loadings:
        if ":" not in item["skill"] and item["skill"] not in admitted_project_bindings:
            skill_loading_reconciliation["warning"].append({
                "skill": item["skill"],
                "reason": "existing_project_skill_mapping_not_reverified_from_current_body",
            })
    result["skill_loading_reconciliation"] = skill_loading_reconciliation
    assessment_blocked = bool(
        assessment["conflicts"]
        or assessment["unassessed"]
        or assessment["policy_decisions_required"]
        or mapping_conflicts
    )
    discovery_blocked = discovery["status"] != "complete"
    targets: list[dict[str, object]] = []
    try:
        project_rules = existing_values.get("project_rules", [])
        if config.manage_agents:
            agents_existed, agents_preimage, agents_hash = _file_state(agents_path)
            result["agents_block"] = {
                "path": agents_rel,
                "enabled": True,
                "action": "refuse",
            }
            result["targets"][agents_rel] = {
                "path": agents_rel,
                "existed": agents_existed,
                "preimage_sha256": agents_hash,
            }
            if expected_agents is not None and expected_agents != agents_hash:
                raise SetupError("Project AGENTS expected SHA-256 is stale")
            existing_project_rules = _extract_project_rules(
                agents_preimage,
                replace_legacy=config.replace_legacy_project_rules,
            )
            legacy_rules = _has_legacy_project_rules(agents_preimage)
            source_skills = {
                _normalize_project_rules_skill(skill)
                for skill, _ in config.project_rules_sources
            }
            if legacy_rules and not source_skills:
                raise SetupError(
                    "Project AGENTS legacy project rules require at least one canonical "
                    "project rules asset with --replace-legacy-project-rules"
                )
            planned_project_rules, project_rules_reconciliation = _reconcile_project_rules(
                existing_project_rules,
                config.project_rules_sources,
                config.remove_project_rules_skills,
            )
            result["project_rules_reconciliation"] = project_rules_reconciliation
            project_rules = sorted(planned_project_rules)
            agents_generated = _merge_agents(
                agents_preimage,
                render_agents_block(planned_project_rules),
            )
            agents_action = "unchanged" if agents_preimage == agents_generated else ("update" if agents_existed else "create")
            result["agents_block"] = {
                "path": agents_rel,
                "enabled": True,
                "action": agents_action,
            }
            result["targets"][agents_rel] = _target_record(agents_rel, agents_existed, agents_hash)
            if agents_action != "unchanged":
                if agents_existed and write and expected_agents is None:
                    raise SetupError("existing Project AGENTS requires expected SHA-256 for write")
                targets.append({
                    "path": agents_path,
                    "relative": agents_rel,
                    "existed": agents_existed,
                    "preimage": agents_preimage,
                    "pre_hash": agents_hash,
                    "generated": agents_generated,
                    "generated_hash": sha256_bytes(agents_generated),
                })
        project_config = {
            "generator": shared.CONFIG_GENERATOR, "schema_version": shared.SCHEMA_VERSION,
            "agents_path": agents_rel, "human_guide": human_guide,
            "scm_provider": discovery["scm"]["provider"],
            "spec_storage": spec_storage, "roadmap_storage": roadmap_storage or None,
            "documentation": {"template_catalog": None, **documentation},
            "rule_bindings": discovery["rule_bindings"],
            "ignored_rule_candidates": discovery["ignored_rule_candidates"],
            "skill_root_bindings": discovery["skill_root_bindings"],
            "skill_loadings": effective_skill_loadings,
            "project_rules": project_rules,
        }
        generated = (json.dumps(project_config, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        shared.parse_project_config(generated, SetupError)
        action = "unchanged" if generated == config_preimage else ("update" if config_existed else "create")
        result["project_config"] = {"path": PROJECT_CONFIG, "action": action, "planned_content": generated.decode("utf-8")}
        result["targets"][PROJECT_CONFIG] = _target_record(PROJECT_CONFIG, config_existed, config_hash)
        if action != "unchanged":
            targets.insert(0, {
                "path": project_config_path, "relative": PROJECT_CONFIG,
                "existed": config_existed, "preimage": config_preimage, "pre_hash": config_hash,
                "generated": generated, "generated_hash": sha256_bytes(generated),
            })
    except (OSError, UnicodeError, SetupError) as exc:
        message = str(exc) if isinstance(exc, (SetupError, UnicodeError)) else f"filesystem operation failed: {type(exc).__name__}"
        result.update(status="refused", transaction="no_write", conflicts=[message])
        return result

    result["changed_files"] = [target["relative"] for target in targets]
    if discovery_blocked or skill_loading_blocked or assessment_blocked:
        decision_conflicts: list[str] = list(result["conflicts"])
        if discovery["status"] == "incomplete":
            decision_conflicts.append("Project Binding discovery or decisions are incomplete")
        elif discovery["status"] == "needs_decision":
            decision_conflicts.append("Project Binding discovery requires explicit decisions")
        if discovery["conflicts"]:
            decision_conflicts.append("Project Binding conflicts require explicit resolution")
        if skill_loading_blocked:
            decision_conflicts.append(
                "managed Skill loading data is invalid; explicit reconciliation is required"
            )
        if assessment["unassessed"]:
            decision_conflicts.append(
                "project Skills require full-body assessment before Skill loading reconciliation"
            )
        if assessment["policy_decisions_required"]:
            decision_conflicts.append(
                "项目 Skill 需要明确的加载策略决定"
            )
        result.update(status="refused", transaction="no_write", conflicts=decision_conflicts)
        return result
    if not write:
        return result
    if not targets:
        result.update(status="ok", transaction="no_changes")
        return result
    def check_sources() -> None:
        shared.config_path(root, SetupError)
        for path, snapshot in legacy_sources.items():
            if _file_state(path) != snapshot:
                raise SetupError("Legacy migration source changed after validation")
        if not any(target["path"] == project_config_path for target in targets):
            if _file_state(project_config_path) != project_config_state:
                raise SetupError("Project configuration changed after validation")

    created_dirs: list[Path] = []
    prepared: dict[str, Path] = {}
    try:
        check_sources()
        for target in targets:
            created_dirs.extend(_create_parent_dirs(root, target["path"].parent))
        for target in targets:
            prepared[target["relative"]] = _prepare_temp(target["path"], target["generated"])
        for target in targets:
            existed, _, current_hash = _file_state(target["path"])
            if existed != target["existed"] or current_hash != target["pre_hash"]:
                raise SetupError("target changed after precondition validation")
    except (OSError, SetupError) as exc:
        message = str(exc) if isinstance(exc, SetupError) else f"filesystem operation failed: {type(exc).__name__}"
        result.update(status="refused", transaction="no_write", conflicts=[message])
        result["cleanup_failed"] = _cleanup_paths(root, list(prepared.values()), created_dirs)
        return result

    replaced_targets: list[dict[str, object]] = []
    try:
        for index, target in enumerate(targets):
            hook = hooks.get("before_replace")
            if hook:
                hook(index, target["relative"], dict(prepared))
            check_sources()
            existed, _, current_hash = _file_state(target["path"])
            if existed != target["existed"] or current_hash != target["pre_hash"]:
                raise SetupError("target changed immediately before replacement")
            temp_path = prepared[target["relative"]]
            shared.change_file(
                target["path"], target["preimage"], target["generated"], SetupError,
                prepared=temp_path, label="project-config",
            )
            prepared.pop(target["relative"], None)
            # Record the replacement before any post-replacement observation.
            # If hashing or an internal seam fails after the atomic change, the target
            # must still enter compensation accounting.
            replaced_targets.append(target)
            result["replaced"].append(target["relative"])
            hook = hooks.get("after_replace")
            if hook:
                hook(index, target["relative"], target["path"])
            if sha256_bytes(target["path"].read_bytes()) != target["generated_hash"]:
                raise OSError("post-replacement hash validation failed")
        check_sources()
    except Exception as exc:  # fault injection deliberately exercises this boundary
        result["conflicts"].append(f"replacement failed: {type(exc).__name__}: {exc}")
        atomic_transaction = exc.transaction if isinstance(exc, shared.AtomicWriteConflict) else "no_write"
        if atomic_transaction == "partial_write":
            result["restore_failed"].append(target["relative"])
            result["recovery_steps"].append(str(exc))
        if not replaced_targets:
            result["cleanup_failed"] = _cleanup_paths(root, list(prepared.values()), created_dirs)
            result.update(
                status="refused" if atomic_transaction == "no_write" else "failed",
                transaction=atomic_transaction,
            )
            return result
        for target in reversed(replaced_targets):
            relative = target["relative"]
            try:
                hook = hooks.get("before_restore")
                if hook:
                    hook(relative)
                existed, _, current_hash = _file_state(target["path"])
                if not existed or current_hash != target["generated_hash"]:
                    raise SetupError("current file no longer matches generated hash; refusing to overwrite concurrent change")
                shared.change_file(
                    target["path"], target["generated"], target["preimage"], SetupError,
                    label="project-config",
                )
                restored_exists, _, restored_hash = _file_state(target["path"])
                if restored_exists != target["existed"] or restored_hash != target["pre_hash"]:
                    raise OSError("compensating restore validation failed")
                result["restored"].append(relative)
            except Exception as restore_exc:
                result["restore_failed"].append(relative)
                try:
                    _, _, current_hash = _file_state(target["path"])
                except (OSError, SetupError):
                    current_hash = None
                result["targets"][relative]["recovery_current_sha256"] = current_hash
                if target["existed"]:
                    step = (
                        f"从可信备份恢复 `{relative}` 到 preimage SHA-256 {target['pre_hash']}；"
                        f"恢复前核对 current SHA-256 {current_hash or 'ABSENT'}。"
                    )
                else:
                    step = (
                        f"仅当 `{relative}` 的 current SHA-256 仍为 {current_hash or 'ABSENT'} "
                        "且确认无并发改动时删除该本次新建文件。"
                    )
                result["recovery_steps"].append(step)
                result["conflicts"].append(f"restore failed for {relative}: {type(restore_exc).__name__}: {restore_exc}")

        result["cleanup_failed"] = _cleanup_paths(root, list(prepared.values()), created_dirs)
        if result["restore_failed"]:
            result.update(status="failed", transaction="partial_write")
        else:
            result.update(status="failed", transaction="rolled_back")
        return result

    result["cleanup_failed"] = _cleanup_paths(root, list(prepared.values()), [])
    result.update(status="ok", transaction="committed")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate Sacha Project Integration files safely.")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--agents-path", default="AGENTS.md")
    parser.add_argument("--migrate-legacy", action="store_true")
    parser.add_argument("--legacy-workflow-rule-path")
    parser.add_argument("--spec-base-kind", choices=tuple(sorted(shared.PATH_KINDS)))
    parser.add_argument(
        "--spec-base",
        help="Spec base input; setup derives the Spec storage root in its plan child directory",
    )
    parser.add_argument("--roadmap-root-kind", choices=tuple(sorted(shared.PATH_KINDS)))
    parser.add_argument(
        "--roadmap-root",
        help="Exact Roadmap storage root; setup preserves it without appending directories",
    )
    parser.add_argument("--human-guide")
    parser.add_argument("--documentation-policy", choices=tuple(sorted(DOCUMENTATION_POLICIES)))
    parser.add_argument("--documentation-root-kind", choices=tuple(sorted(shared.PATH_KINDS)))
    parser.add_argument(
        "--documentation-root",
        help="Exact Project Documentation root; setup preserves it without appending directories",
    )
    parser.add_argument(
        "--documentation-write-authorization",
        choices=tuple(sorted(DOCUMENTATION_WRITE_AUTHORIZATIONS)),
    )
    parser.add_argument(
        "--documentation-template-catalog-path-kind",
        choices=tuple(sorted(shared.PATH_KINDS)),
    )
    parser.add_argument("--documentation-template-catalog-path")
    parser.add_argument("--clear-documentation-template-catalog", action="store_true")
    parser.add_argument("--rule-path", action="append", default=[])
    parser.add_argument("--skill-root", action="append", default=[])
    parser.add_argument("--scm-provider", choices=("git", "svn", "none"))
    parser.add_argument("--rule-binding", action="append", default=[])
    parser.add_argument("--ignore-rule-candidate", action="append", default=[])
    parser.add_argument("--skill-root-binding", action="append", default=[])
    parser.add_argument("--skill-loading", action="append", default=[])
    parser.add_argument("--reconcile-skill-loading", action="store_true")
    parser.add_argument("--unavailable-skill", action="append", default=[])
    parser.add_argument("--assess-project-skills", action="store_true")
    parser.add_argument("--visible-project-skill", action="append", default=[])
    parser.add_argument("--project-skill-evidence", action="append", default=[])
    parser.add_argument("--project-skill-evidence-file", type=Path, action="append", default=[])
    parser.add_argument("--manage-agents", action="store_true")
    parser.add_argument("--expected-agents-sha256")
    parser.add_argument("--expected-project-config-sha256")
    parser.add_argument(
        "--project-rules-file",
        action="append",
        default=[],
        metavar="CANONICAL-SKILL::PATH",
    )
    parser.add_argument("--remove-project-rules-skill", action="append", default=[])
    parser.add_argument("--replace-legacy-project-rules", action="store_true")
    parser.add_argument("--write", "--commit", dest="write", action="store_true")
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args()
    try:
        project_rules_sources = _read_project_rules_sources(args.project_rules_file)
        project_skill_evidence = (
            *args.project_skill_evidence,
            *_read_project_skill_evidence_files(args.project_skill_evidence_file),
        )
        remove_project_rules_skills = tuple(
            _normalize_project_rules_skill(item)
            for item in args.remove_project_rules_skill
        )
    except (OSError, UnicodeError, SetupError) as exc:
        result = _base_result("<invalid>", args.agents_path, args.manage_agents)
        message = str(exc) if isinstance(exc, (SetupError, UnicodeError)) else f"filesystem operation failed: {type(exc).__name__}"
        result.update(status="refused", transaction="no_write", conflicts=[message])
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    config = SetupConfig(
        project_root=args.project_root,
        agents_path=args.agents_path,
        migrate_legacy=args.migrate_legacy,
        legacy_workflow_rule_path=args.legacy_workflow_rule_path,
        spec_base_kind=args.spec_base_kind,
        spec_base=args.spec_base,
        roadmap_root_kind=args.roadmap_root_kind,
        roadmap_root=args.roadmap_root,
        human_guide=args.human_guide,
        documentation_policy=args.documentation_policy,
        documentation_root_kind=args.documentation_root_kind,
        documentation_root=args.documentation_root,
        documentation_write_authorization=args.documentation_write_authorization,
        documentation_template_catalog_path_kind=args.documentation_template_catalog_path_kind,
        documentation_template_catalog_path=args.documentation_template_catalog_path,
        clear_documentation_template_catalog=args.clear_documentation_template_catalog,
        rule_paths=tuple(args.rule_path),
        skill_roots=tuple(args.skill_root),
        scm_provider=args.scm_provider,
        rule_bindings=tuple(args.rule_binding),
        ignored_rule_candidates=tuple(args.ignore_rule_candidate),
        skill_root_bindings=tuple(args.skill_root_binding),
        skill_loadings=tuple(args.skill_loading),
        reconcile_skill_loading=args.reconcile_skill_loading,
        unavailable_skills=tuple(args.unavailable_skill),
        assess_project_skills=args.assess_project_skills,
        visible_project_skills=tuple(args.visible_project_skill),
        project_skill_evidence=project_skill_evidence,
        manage_agents=args.manage_agents,
        expected_agents_sha256=args.expected_agents_sha256,
        expected_project_config_sha256=args.expected_project_config_sha256,
        project_rules_sources=project_rules_sources,
        remove_project_rules_skills=remove_project_rules_skills,
        replace_legacy_project_rules=args.replace_legacy_project_rules,
    )
    result = run_setup(
        config,
        write=args.write,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"ready", "ok"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
