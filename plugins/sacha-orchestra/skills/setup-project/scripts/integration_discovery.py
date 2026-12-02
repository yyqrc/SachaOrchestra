"""Project rules, Skill roots, SCM and legacy integration discovery."""

from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path, PurePosixPath

from integration_config import (
    PROJECT_CONFIG,
    SetupError,
    _file_state,
    _normalize_relative_path,
    _read_discovery_text,
    _shared_path,
    shared,
)
from skill_assessment import (
    _parse_skill_identity,
)
from agents_block import (
    _agents_bounds,
)
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from generate_project_integration import SetupConfig

LEGACY_WORKFLOW = "docs/workflow-rule.md"
CONVENTIONAL_SKILL_ROOTS = (".agents/skills", ".codex/skills", ".claude/skills")
CONVENTIONAL_RULE_NAMES = ("TEAM.md", "PROJECT.md", "EditorTools.md")
MAX_DISCOVERY_FILES = 256


def _is_valid_git_marker(path: Path) -> bool:
    try:
        if path.is_dir():
            return (path / "HEAD").is_file() and (
                (path / "objects").is_dir() or (path / "commondir").is_file()
            )
        if not path.is_file() or path.stat().st_size > 4096:
            return False
        text = path.read_text(encoding="utf-8").strip()
        if not text.casefold().startswith("gitdir:"):
            return False
        git_dir = Path(text.split(":", 1)[1].strip())
        if not git_dir.is_absolute():
            git_dir = path.parent / git_dir
        git_dir = git_dir.resolve()
        return git_dir.is_dir() and (git_dir / "HEAD").is_file() and (
            (git_dir / "objects").is_dir() or (git_dir / "commondir").is_file()
        )
    except (OSError, UnicodeError):
        return False


def _discover_git_marker(root: Path) -> Path | None:
    for directory in (root, *root.parents):
        candidate = directory / ".git"
        if _is_valid_git_marker(candidate):
            return candidate
    return None


def _relative_marker_source(root: Path, marker: Path) -> str:
    return Path(os.path.relpath(marker, root)).as_posix()


def _relative_existing_path(root: Path, path: Path) -> tuple[Path, str]:
    resolved = path.resolve(strict=False)
    try:
        relative = resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise SetupError("discovery path escapes project root") from exc
    return resolved, relative


def _extract_relative_paths(text: str) -> tuple[str, ...]:
    paths: set[str] = set()
    tokens = re.findall(r"`([^`\r\n]+)`", text)
    tokens.extend(re.findall(r"\[[^\]]+\]\(([^)\s#]+)", text))
    tokens.extend(re.findall(r"\*\*([^*\r\n]+)\*\*", text))
    for raw in tokens:
        normalized = raw.strip().strip("<>").split("#", 1)[0].replace("\\", "/")
        if (
            not normalized
            or "://" in normalized
            or normalized.startswith("#")
            or "<" in normalized
            or ">" in normalized
            or "*" in normalized
        ):
            continue
        paths.add(normalized.rstrip("/"))
    return tuple(sorted(paths))


def _legacy_source(root: Path, config: SetupConfig) -> tuple[dict, dict[Path, tuple]]:
    path_input = config.legacy_workflow_rule_path
    candidate, _ = _normalize_relative_path(root, config.agents_path, "agents_path")
    if path_input is None and candidate.is_file():
        text = candidate.read_bytes()
        bounds = _agents_bounds(text)
        if bounds:
            block = text[bounds[0]:bounds[1]].decode("utf-8")
            if not config.migrate_legacy and f"读取 `{PROJECT_CONFIG}`" in block:
                raise SetupError("Managed AGENTS references a missing .sacha/project.json; restore the configuration")
            match = re.search(r"读取 `([^`]+\.md)`。沿用已有授权", block)
            if match:
                path_input = match[1]
    path, _ = _normalize_relative_path(root, path_input or LEGACY_WORKFLOW, "legacy_workflow_rule_path")
    state_path, _ = _normalize_relative_path(
        root, path.with_suffix(".state.json").relative_to(root).as_posix(), "legacy workflow state",
    )
    snapshots = {source: _file_state(source) for source in (path, state_path)}
    workflow = snapshots[path][1]
    state = snapshots[state_path][1]
    if workflow is None and state is None:
        if config.migrate_legacy or path_input is not None:
            raise SetupError("No legacy workflow rule found for migration")
        return {}, snapshots
    if workflow is None:
        raise SetupError("legacy workflow state exists without its workflow rule")
    if not config.migrate_legacy:
        raise SetupError("Legacy project integration found. Run setup with --migrate-legacy.")
    module_path = _shared_path.with_name("project_integration_legacy.py")
    spec = importlib.util.spec_from_file_location("sacha_project_integration_legacy", module_path)
    assert spec is not None and spec.loader is not None
    legacy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(legacy)
    return legacy.parse_legacy(workflow, state, SetupError), snapshots


def _discover_project_integration(
    root: Path,
    *,
    agents_path: Path,
    agents_rel: str,
    legacy_sources: set[str],
    configured_rule_paths: tuple[str, ...],
    configured_skill_roots: tuple[str, ...],
    human_guide: str | None,
    scm_provider: str | None,
    configured_rule_bindings: tuple[dict[str, str], ...],
    ignored_rule_candidates: tuple[str, ...],
    configured_skill_root_bindings: tuple[dict[str, str | None], ...],
) -> dict[str, object]:
    rule_paths: dict[str, dict[str, object]] = {}
    skill_roots: dict[str, dict[str, object]] = {}
    unresolved: list[dict[str, str]] = []
    conflicts: list[dict[str, object]] = []
    files_seen = 0

    def add_rule(path: Path, *, required: bool, source: str, depth: int) -> None:
        try:
            resolved, relative = _relative_existing_path(root, path)
        except SetupError as exc:
            unresolved.append({"path": "<invalid>", "reason": str(exc)})
            return
        if relative in legacy_sources:
            return
        if resolved.is_file():
            entry = rule_paths.setdefault(relative, {"path": resolved, "sources": set(), "depth": depth})
            entry["sources"].add(source)
            entry["depth"] = min(int(entry["depth"]), depth)
        elif resolved.exists():
            unresolved.append({"kind": "rule", "path": relative, "reason": "rule_candidate_not_file"})
        elif required:
            unresolved.append({"kind": "rule", "path": relative, "reason": "configured_rule_missing"})

    def add_skill_root(path: Path, *, required: bool, source: str) -> None:
        try:
            resolved, relative = _relative_existing_path(root, path)
        except SetupError as exc:
            unresolved.append({"path": "<invalid>", "reason": str(exc)})
            return
        if resolved.is_dir():
            entry = skill_roots.setdefault(relative, {"path": resolved, "sources": set()})
            entry["sources"].add(source)
        elif resolved.exists() or required:
            unresolved.append({"kind": "skill_root", "path": relative, "reason": "configured_skill_root_missing_or_not_directory"})

    add_rule(agents_path, required=False, source="configured_project_agents", depth=0)
    if human_guide:
        human_path, _ = _normalize_relative_path(root, human_guide, "human_guide")
        add_rule(human_path, required=False, source="configured_human_guide", depth=1)
    for name in CONVENTIONAL_RULE_NAMES:
        add_rule(root / name, required=False, source="conventional_rule_name", depth=1)
    for item in configured_rule_bindings:
        add_rule(root / item["path"], required=True, source="rule_binding", depth=1)
    for name in ignored_rule_candidates:
        add_rule(root / name, required=False, source="ignored_rule_candidate", depth=2)
    for raw in configured_rule_paths:
        try:
            path, _ = _normalize_relative_path(root, raw, "rule_path")
            add_rule(path, required=True, source="explicit_rule_path", depth=1)
        except SetupError as exc:
            unresolved.append({"path": "<invalid>", "reason": str(exc)})
    for raw in configured_skill_roots:
        try:
            path, _ = _normalize_relative_path(root, raw, "skill_root")
            add_skill_root(path, required=True, source="explicit_skill_root")
        except SetupError as exc:
            unresolved.append({"path": "<invalid>", "reason": str(exc)})
    for raw in CONVENTIONAL_SKILL_ROOTS:
        path, _ = _normalize_relative_path(root, raw, "skill_root")
        add_skill_root(path, required=False, source="conventional_skill_root")
    for item in configured_skill_root_bindings:
        add_skill_root(root / item["path"], required=True, source="skill_root_binding")

    agents_text = ""
    if agents_path.is_file():
        try:
            agents_text, _ = _read_discovery_text(agents_path, agents_rel)
        except SetupError as exc:
            unresolved.append({"path": agents_rel, "reason": str(exc)})
    for raw in _extract_relative_paths(agents_text):
        try:
            referenced, referenced_rel = _normalize_relative_path(root, raw, "Project AGENTS path")
        except SetupError:
            continue
        if referenced_rel.endswith(".md") and referenced.exists():
            add_rule(referenced, required=False, source="project_agents_path", depth=1)
        if referenced.is_dir() and "skills" in PurePosixPath(referenced_rel).parts:
            add_skill_root(referenced, required=False, source="project_agents_path")
        elif referenced_rel.endswith("/SKILL.md") and referenced.is_file():
            add_skill_root(referenced.parent.parent, required=False, source="project_agents_path")

    first_hop_rules = [
        (entry["path"], relative)
        for relative, entry in sorted(rule_paths.items())
        if int(entry["depth"]) == 1 and relative != human_guide
    ]
    for first_path, first_rel in first_hop_rules:
        try:
            first_text, _ = _read_discovery_text(first_path, first_rel)
        except SetupError as exc:
            unresolved.append({"kind": "rule", "path": first_rel, "reason": str(exc)})
            continue
        if shared.LEGACY_WORKFLOW_MARKER in first_text:
            continue
        for raw in _extract_relative_paths(first_text):
            candidates = [first_path.parent / raw, root / raw]
            referenced = next((item for item in candidates if item.exists()), candidates[0])
            try:
                resolved, referenced_rel = _relative_existing_path(root, referenced)
            except SetupError:
                continue
            if referenced_rel == human_guide:
                add_rule(resolved, required=False, source="human_guide_path", depth=2)
            elif referenced_rel.endswith(".md") and resolved.is_file():
                add_rule(resolved, required=False, source=f"second_hop:{first_rel}", depth=2)
            if resolved.is_dir() and "skills" in PurePosixPath(referenced_rel).parts:
                add_skill_root(resolved, required=False, source=f"first_hop:{first_rel}")

    scanned_rules: list[dict[str, str]] = []
    rule_candidates: list[dict[str, object]] = []
    scanned_skills: list[dict[str, str]] = []
    if len(rule_paths) > MAX_DISCOVERY_FILES:
        unresolved.append({
            "kind": "budget",
            "path": agents_rel,
            "reason": f"discovery exceeds {MAX_DISCOVERY_FILES} rule files",
        })
    for relative, entry in sorted(rule_paths.items())[:MAX_DISCOVERY_FILES]:
        path = entry["path"]
        if relative == human_guide:
            rule_candidates.append({
                "path": relative,
                "sources": sorted(entry["sources"]),
                "suggested_purpose": "human guide path",
                "suggested_load_policy": "on-demand",
                "human_guide": True,
                "sha256": None,
            })
            continue
        try:
            text, digest = _read_discovery_text(path, relative)
            if relative != agents_rel and shared.LEGACY_WORKFLOW_MARKER in text:
                continue
            files_seen += 1
            scanned_rules.append({"path": relative, "sha256": digest})
            if relative == agents_rel:
                purpose, policy = "project instructions", "always"
            else:
                purpose, policy = "project rule", "on-demand"
            rule_candidates.append({
                "path": relative,
                "sources": sorted(entry["sources"]),
                "suggested_purpose": purpose,
                "suggested_load_policy": policy,
                "human_guide": relative == human_guide,
                "sha256": digest,
            })
        except SetupError as exc:
            unresolved.append({"kind": "rule", "path": relative, "reason": str(exc)})
    root_binding_map = {item["path"]: item for item in configured_skill_root_bindings}
    for root_rel, root_entry in sorted(skill_roots.items()):
        binding = root_binding_map.get(root_rel)
        if binding is not None and binding["decision"] == "ignore":
            continue
        skill_root = root_entry["path"]
        try:
            child_dirs = sorted(path for path in skill_root.iterdir() if path.is_dir())
        except OSError as exc:
            unresolved.append({"kind": "skill_root", "path": root_rel, "reason": f"skill_root_scan_failed:{type(exc).__name__}"})
            continue
        for child in child_dirs:
            skill_path = child / "SKILL.md"
            if not skill_path.exists():
                continue
            try:
                resolved, relative = _relative_existing_path(root, skill_path)
                files_seen += 1
                if files_seen > MAX_DISCOVERY_FILES:
                    raise SetupError(f"discovery exceeds {MAX_DISCOVERY_FILES} Skill files")
                text, digest = _read_discovery_text(resolved, relative)
                name, _ = _parse_skill_identity(text, relative)
                scanned_skills.append({"root": root_rel, "path": relative, "name": name, "normalized_name": name.casefold(), "sha256": digest})
            except SetupError as exc:
                unresolved.append({"kind": "skill", "path": skill_path.relative_to(root).as_posix(), "reason": str(exc)})
            except OSError as exc:
                unresolved.append({"kind": "skill", "path": skill_path.relative_to(root).as_posix(), "reason": f"skill_scan_failed:{type(exc).__name__}"})

    scm_evidence = []
    git_marker = _discover_git_marker(root)
    if git_marker is not None:
        scm_evidence.append({"provider": "git", "source": _relative_marker_source(root, git_marker)})
    svn_marker = root / ".svn"
    if svn_marker.is_dir():
        scm_evidence.append({"provider": "svn", "source": ".svn"})
    evidence_providers = {item["provider"] for item in scm_evidence}
    selected_provider = scm_provider
    if selected_provider is None and len(evidence_providers) == 1:
        selected_provider = next(iter(evidence_providers))
    if len(evidence_providers) > 1 and selected_provider not in evidence_providers:
        conflicts.append({"kind": "scm", "reason": "multiple_root_providers", "providers": sorted(evidence_providers)})
    elif selected_provider in {"git", "svn"} and selected_provider not in evidence_providers:
        conflicts.append({"kind": "scm", "reason": "selected_provider_has_no_root_evidence", "provider": selected_provider})
    elif selected_provider == "none" and evidence_providers:
        conflicts.append({"kind": "scm", "reason": "none_conflicts_with_root_evidence", "providers": sorted(evidence_providers)})
    elif selected_provider is None:
        unresolved.append({"kind": "scm", "path": ".", "reason": "provider_requires_explicit_none_or_root_evidence"})

    rule_binding_map = {item["path"]: item for item in configured_rule_bindings}
    ignored_rule_set = set(ignored_rule_candidates)
    candidate_paths = {item["path"] for item in rule_candidates}
    if set(rule_binding_map) & ignored_rule_set:
        conflicts.append({"kind": "rule_binding", "reason": "candidate_both_bound_and_ignored", "paths": sorted(set(rule_binding_map) & ignored_rule_set)})
    for path in sorted((set(rule_binding_map) | ignored_rule_set) - candidate_paths):
        unresolved.append({"kind": "rule_binding", "path": path, "reason": "decision_path_not_discovered"})
    default_agents_binding = {"path": agents_rel, "purpose": "project instructions", "load_policy": "always"}
    effective_rule_bindings = {agents_rel: default_agents_binding, **rule_binding_map}
    for item in rule_candidates:
        path = str(item["path"])
        if path == agents_rel or item["human_guide"]:
            continue
        if path not in effective_rule_bindings and path not in ignored_rule_set:
            unresolved.append({"kind": "rule_binding", "path": path, "reason": "rule_candidate_requires_binding_or_ignore"})

    groups: list[dict[str, object]] = []
    by_name: dict[str, list[dict[str, str]]] = {}
    for skill in scanned_skills:
        by_name.setdefault(skill["normalized_name"], []).append(skill)
    for name, members in sorted(by_name.items()):
        hashes = {item["sha256"] for item in members}
        roots = sorted({item["root"] for item in members})
        relation = "single"
        if len(members) > 1 and len(hashes) == 1 and len(roots) > 1:
            relation = "mirror_candidate"
        elif len(members) > 1:
            relation = "content_conflict"
        groups.append({"name": name, "relation": relation, "roots": roots, "members": members})

    root_inventories: dict[str, dict[str, str]] = {}
    for skill in scanned_skills:
        inventory = root_inventories.setdefault(skill["root"], {})
        name = skill["normalized_name"]
        if name in inventory:
            conflicts.append({"kind": "skill_content", "name": name, "reason": "duplicate_skill_name_in_root", "roots": [skill["root"]]})
        inventory[name] = skill["sha256"]
    discovered_roots = set(skill_roots)
    for path in sorted(set(root_binding_map) - discovered_roots):
        unresolved.append({"kind": "skill_root_binding", "path": path, "reason": "decision_path_not_discovered"})
    for path in sorted(discovered_roots - set(root_binding_map)):
        unresolved.append({"kind": "skill_root_binding", "path": path, "reason": "skill_root_requires_decision"})
    for path, binding in sorted(root_binding_map.items()):
        if binding["decision"] == "mirror":
            authority = binding["authority"]
            authority_binding = root_binding_map.get(str(authority))
            if authority_binding is None or authority_binding["decision"] != "authority":
                conflicts.append({"kind": "skill_root_binding", "path": path, "reason": "mirror_authority_not_confirmed", "authority": authority})
                continue
            if root_inventories.get(path, {}) != root_inventories.get(str(authority), {}):
                conflicts.append({"kind": "skill_root_binding", "path": path, "reason": "mirror_content_not_identical", "authority": authority})
    for group in groups:
        if group["relation"] != "content_conflict":
            continue
        undecided_roots = [root_path for root_path in group["roots"] if root_path not in root_binding_map]
        mirror_roots = [root_path for root_path in group["roots"] if root_binding_map.get(root_path, {}).get("decision") == "mirror"]
        if undecided_roots or mirror_roots:
            conflicts.append({"kind": "skill_content", "name": group["name"], "reason": "same_name_different_content", "roots": group["roots"]})

    decision_reasons = {
        "provider_requires_explicit_none_or_root_evidence",
        "rule_candidate_requires_binding_or_ignore",
        "skill_root_requires_decision",
    }
    hard_unresolved = [item for item in unresolved if item.get("reason") not in decision_reasons]
    if hard_unresolved:
        status = "incomplete"
    elif unresolved or conflicts:
        status = "needs_decision"
    else:
        status = "complete"
    public_rule_candidates = [
        {key: value for key, value in item.items() if key != "sha256"}
        for item in rule_candidates
    ]
    public_groups = [
        {
            **group,
            "members": [
                {key: value for key, value in member.items() if key != "sha256"}
                for member in group["members"]
            ],
        }
        for group in groups
    ]
    return {
        "status": status,
        "agents_path": agents_rel,
        "project_config_path": PROJECT_CONFIG,
        "scm": {"provider": selected_provider, "evidence": scm_evidence},
        "rule_candidates": public_rule_candidates,
        "rule_bindings": [effective_rule_bindings[path] for path in sorted(effective_rule_bindings)],
        "ignored_rule_candidates": sorted(ignored_rule_set),
        "rule_files": [{"path": item["path"]} for item in scanned_rules],
        "skill_roots": [{"path": path, "sources": sorted(skill_roots[path]["sources"])} for path in sorted(skill_roots)],
        "skill_groups": public_groups,
        "skill_root_bindings": [root_binding_map[path] for path in sorted(root_binding_map)],
        "skills": scanned_skills,
        "unresolved": unresolved,
        "conflicts": conflicts,
    }
