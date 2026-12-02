"""Project Skill metadata, body evidence, loading policy and reconciliation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Mapping

from integration_config import (
    SetupError,
    _normalize_hash,
    _normalize_relative_path,
    _read_discovery_text,
)

SKILL_LOAD_POLICY_ORDER = (
    "on-demand",
    "change-authorized",
    "review-only",
    "risk-matched",
)
SKILL_LOAD_POLICIES = set(SKILL_LOAD_POLICY_ORDER)
LEGACY_SKILL_LOAD_POLICY_ALIASES = {
    "after-write-authorization": "change-authorized",
}
PROJECT_SKILL_ADMISSIONS = {"schedulable", "support_only", "unavailable"}
PROJECT_SKILL_SIDE_EFFECTS = {
    "read_only",
    "project_generated_state",
    "project_source_write",
    "runtime_state",
    "external_state",
}


def _normalize_skill_identity(value: str) -> str:
    normalized = value.strip()
    if normalized != value or normalized != normalized.casefold() or "_" in normalized:
        raise SetupError("canonical Skill must already be lowercase, hyphenated and without surrounding whitespace")
    if not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*:)?[a-z0-9][a-z0-9-]*", normalized):
        raise SetupError("canonical Skill must be <skill> or <plugin>:<skill>")
    return normalized


def _normalize_skill_load_policy(value: str, *, allow_legacy: bool = False) -> str:
    policy = value.strip()
    if policy != value or policy != policy.casefold():
        raise SetupError(
            "Skill load policy must already be canonical lowercase without surrounding whitespace"
        )
    if allow_legacy:
        policy = LEGACY_SKILL_LOAD_POLICY_ALIASES.get(policy, policy)
    if policy not in SKILL_LOAD_POLICIES:
        raise SetupError(
            "Skill load policy must be on-demand, change-authorized, review-only or risk-matched"
        )
    return policy


def _parse_skill_loadings(values: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    parsed: dict[str, dict[str, str]] = {}
    for value in values:
        parts = value.split("::")
        if len(parts) != 2:
            raise SetupError("skill_loading must be <canonical-skill>::<load-policy>")
        skill = _normalize_skill_identity(parts[0])
        policy = _normalize_skill_load_policy(parts[1])
        if skill in parsed:
            raise SetupError(f"duplicate Skill loading: {skill}")
        parsed[skill] = {"skill": skill, "load_policy": policy}
    return tuple(parsed[key] for key in sorted(parsed))


def _normalize_unavailable_skills(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted({_normalize_skill_identity(value) for value in values}))


def _normalize_project_skill_names(values: tuple[str, ...]) -> tuple[str, ...]:
    normalized: set[str] = set()
    for value in values:
        skill = _normalize_skill_identity(value)
        if ":" in skill:
            raise SetupError("visible project Skill must be an unprefixed project-level Skill")
        normalized.add(skill)
    return tuple(sorted(normalized))


def _required_text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SetupError(f"{label} must be a non-empty string")
    return value.strip()


def _canonical_choice(value: object, label: str, choices: set[str]) -> str:
    normalized = _required_text(value, label)
    if normalized != value or normalized != normalized.casefold() or normalized not in choices:
        raise SetupError(f"{label} must be one of: {', '.join(sorted(choices))}")
    return normalized


def _string_list(value: object, label: str) -> list[str]:
    if not isinstance(value, list):
        raise SetupError(f"{label} must be a JSON array")
    normalized: list[str] = []
    for index, item in enumerate(value):
        text = _required_text(item, f"{label}[{index}]")
        if text in normalized:
            raise SetupError(f"{label} contains a duplicate value: {text}")
        normalized.append(text)
    return normalized





def _assess_project_skills(
    root: Path,
    discovery: Mapping[str, object],
    evidence_values: tuple[str, ...],
    visible_skill_values: tuple[str, ...],
    *,
    require_complete: bool,
) -> dict[str, object]:
    selected_roots = {
        str(item["path"]) for item in discovery["skill_root_bindings"]
        if item["decision"] in {"authority", "independent"}
    }
    selected = [dict(item) for item in discovery["skills"] if item["root"] in selected_roots]
    selected_by_path = {str(item["path"]): item for item in selected}
    selected_by_name: dict[str, list[str]] = {}
    for item in selected:
        selected_by_name.setdefault(str(item["normalized_name"]), []).append(str(item["path"]))
    conflicts = [
        f"project Skill identity is ambiguous across schedulable roots: {name} ({', '.join(sorted(paths))})"
        for name, paths in sorted(selected_by_name.items()) if len(paths) > 1
    ]
    try:
        visible_skills = set(_normalize_project_skill_names(visible_skill_values))
    except SetupError as exc:
        conflicts.append(str(exc))
        visible_skills = set()
    assessments, candidates, bindings, policy_decisions = [], [], [], []
    assessed_paths, assessed_skills = set(), set()
    for index, raw in enumerate(evidence_values):
        try:
            parsed = json.loads(raw)
            required = {"skill", "skill_path", "skill_sha256", "admission", "side_effect"}
            optional = {"required_paths", "load_policy", "reason"}
            if not isinstance(parsed, dict) or not required.issubset(parsed) or set(parsed) - (required | optional):
                raise SetupError(
                    "project Skill evidence requires skill, skill_path, skill_sha256, admission and side_effect; "
                    "only required_paths, load_policy and reason are optional"
                )
            skill = _normalize_skill_identity(_required_text(parsed["skill"], "project Skill evidence skill"))
            if ":" in skill:
                raise SetupError("project Skill evidence skill must be unprefixed")
            path, relative = _normalize_relative_path(
                root, _required_text(parsed["skill_path"], "project Skill evidence skill_path"),
                "project Skill evidence skill_path",
            )
            if relative in assessed_paths or skill in assessed_skills:
                raise SetupError(f"duplicate project Skill evidence: {relative}")
            discovered = selected_by_path.get(relative)
            if discovered is None:
                raise SetupError("project Skill evidence must target a discovered authority or independent Skill")
            if skill != discovered["normalized_name"]:
                raise SetupError("project Skill evidence identity does not match discovered Skill body")
            expected = _normalize_hash(_required_text(parsed["skill_sha256"], "skill_sha256"), "skill_sha256")
            text, current = _read_discovery_text(path, relative)
            if expected != current or current != discovered["sha256"]:
                raise SetupError(f"project Skill evidence SHA-256 is stale: {relative}")
            name, description = _parse_skill_identity(text, relative)
            if name.casefold() != skill:
                raise SetupError("project Skill evidence identity changed after discovery")
            admission = _canonical_choice(parsed["admission"], "admission", PROJECT_SKILL_ADMISSIONS)
            side_effect = _canonical_choice(parsed["side_effect"], "side_effect", PROJECT_SKILL_SIDE_EFFECTS)
            required_paths = []
            for raw_path in _string_list(parsed.get("required_paths", []), "required_paths"):
                target, normalized = _normalize_relative_path(root, raw_path, "project Skill required_path")
                if admission == "schedulable" and not target.exists():
                    raise SetupError(f"schedulable project Skill required path is missing: {normalized}")
                required_paths.append(normalized)
            assessment = {
                "skill": skill, "skill_path": relative, "skill_sha256": current,
                "description": description, "admission": admission, "side_effect": side_effect,
                "required_paths": required_paths,
            }
            if "reason" in parsed:
                assessment["reason"] = _required_text(parsed["reason"], "reason")
            policy = None
            if admission == "schedulable":
                if skill not in visible_skills:
                    raise SetupError(f"project Skill is not visible in the current Runtime: {skill}")
                if not description.strip():
                    raise SetupError(f"schedulable project Skill description is missing: {relative}")
                if "load_policy" in parsed:
                    policy = _normalize_skill_load_policy(_required_text(parsed["load_policy"], "load_policy"))
                    assessment["load_policy"] = policy
            elif "load_policy" in parsed:
                raise SetupError("non-schedulable project Skill evidence cannot declare load_policy")
            assessed_paths.add(relative)
            assessed_skills.add(skill)
            assessments.append(assessment)
            if admission == "schedulable":
                candidates.append(dict(assessment))
                if policy is None:
                    policy_decisions.append({"skill": skill, "description": description, "side_effect": side_effect})
                else:
                    bindings.append({"skill": skill, "load_policy": policy})
        except (KeyError, TypeError, ValueError, SetupError) as exc:
            conflicts.append(f"project Skill evidence item {index}: {exc}")
    return {
        "assessments": sorted(assessments, key=lambda item: item["skill_path"]),
        "candidates": sorted(candidates, key=lambda item: item["skill"]),
        "bindings": tuple(sorted(bindings, key=lambda item: item["skill"])),
        "policy_decisions_required": sorted(policy_decisions, key=lambda item: item["skill"]),
        "unassessed": sorted(set(selected_by_path) - assessed_paths) if require_complete or evidence_values else [],
        "conflicts": conflicts,
    }


def _parse_skill_identity(text: str, relative: str) -> tuple[str, str]:
    frontmatter = re.match(r"\A---\s*\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", text, re.DOTALL)
    if frontmatter is None:
        raise SetupError(f"Skill frontmatter is missing: {relative}")
    try:
        import yaml
    except ImportError as exc:
        raise SetupError("Skill YAML parsing requires PyYAML") from exc

    class UniqueSafeLoader(yaml.SafeLoader):
        pass

    def unique_mapping(loader, node):
        mapping = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=True)
            if not isinstance(key, str) or key in mapping:
                raise SetupError(f"Skill YAML keys must be unique strings: {relative}")
            mapping[key] = loader.construct_object(value_node, deep=True)
        return mapping

    UniqueSafeLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping
    )
    try:
        metadata = yaml.load(frontmatter.group(1), Loader=UniqueSafeLoader)
        def validate_value(value):
            if isinstance(value, dict):
                for child in value.values():
                    validate_value(child)
            elif isinstance(value, list):
                for child in value:
                    validate_value(child)
            elif value is not None and type(value) not in (str, int, float, bool):
                raise SetupError(f"Skill YAML contains an unsupported value: {relative}")
        validate_value(metadata)
    except (yaml.YAMLError, ValueError, TypeError, RecursionError) as exc:
        raise SetupError(f"Skill frontmatter is invalid YAML: {relative}") from exc
    if not isinstance(metadata, dict):
        raise SetupError(f"Skill frontmatter must be a mapping: {relative}")
    name, description = metadata.get("name"), metadata.get("description")
    if not isinstance(name, str) or not name.strip():
        raise SetupError(f"Skill name must be a non-empty string: {relative}")
    if not isinstance(description, str) or not description.strip():
        raise SetupError(f"Skill description must be a non-empty string: {relative}")
    return name, description


def _reconcile_skill_loadings(
    existing: tuple[dict[str, str], ...],
    requested: tuple[dict[str, str], ...],
    *,
    reconcile: bool,
    unavailable_skills: tuple[str, ...],
    dirty_entries: tuple[str, ...],
) -> tuple[tuple[dict[str, str], ...], dict[str, list[dict[str, object]]], bool]:
    existing_map: dict[str, dict[str, str]] = {}
    invalid_existing: list[dict[str, object]] = []
    invalid_existing_skills: set[str] = set()
    for item in existing:
        try:
            skill = _normalize_skill_identity(str(item["skill"]))
            policy = _normalize_skill_load_policy(
                str(item.get("load_policy", "on-demand")),
                allow_legacy="legacy_id" in item,
            )
            normalized = {"skill": skill, "load_policy": policy}
            if (
                skill in existing_map
                and existing_map[skill] != normalized
                and skill not in invalid_existing_skills
            ):
                invalid_existing.append({
                    "entry": skill,
                    "reason": "legacy Skill has multiple load policies; explicit reconciliation is required",
                })
                invalid_existing_skills.add(skill)
            else:
                existing_map[skill] = normalized
        except (KeyError, SetupError) as exc:
            invalid_existing.append({"entry": repr(item), "reason": str(exc)})
    invalid_existing.extend({
        "entry": item,
        "reason": "unparsed managed Skill loading",
    } for item in dirty_entries)

    requested_map = {item["skill"]: dict(item) for item in requested}
    if reconcile:
        desired_map = requested_map
    else:
        desired_map = dict(existing_map)
        desired_map.update(requested_map)

    changes: dict[str, list[dict[str, object]]] = {
        "keep": [],
        "add": [],
        "replace": [],
        "remove": [],
        "warning": [],
    }
    for skill in sorted(set(existing_map) | set(desired_map)):
        before = existing_map.get(skill)
        after = desired_map.get(skill)
        if before is None and after is not None:
            changes["add"].append({"skill": skill, "after": after})
        elif before is not None and after is None:
            changes["remove"].append({"skill": skill, "before": before})
        elif before == after:
            changes["keep"].append({"skill": skill, "value": after})
        else:
            changes["replace"].append({"skill": skill, "before": before, "after": after})
    for item in invalid_existing:
        target = "remove" if reconcile else "warning"
        changes[target].append(item)
    unavailable = set(unavailable_skills)
    for item in desired_map.values():
        if item["skill"] in unavailable:
            changes["warning"].append({
                "skill": item["skill"],
                "reason": "unavailable_in_current_context_fallback_retained",
            })
    blocked = bool(invalid_existing) and not reconcile
    return tuple(desired_map[key] for key in sorted(desired_map)), changes, blocked


def _read_project_skill_evidence_files(paths: list[Path]) -> tuple[str, ...]:
    evidence = []
    for path in paths:
        try:
            value = json.loads(path.expanduser().read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SetupError(f"project Skill evidence file must be UTF-8 JSON: {path}") from exc
        items = value if isinstance(value, list) else [value]
        if any(not isinstance(item, dict) for item in items):
            raise SetupError(f"project Skill evidence file must contain a JSON object or array of objects: {path}")
        evidence.extend(json.dumps(item, ensure_ascii=False) for item in items)
    return tuple(evidence)
