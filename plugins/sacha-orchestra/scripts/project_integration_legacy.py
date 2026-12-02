"""Read the 1.x Markdown/state pair during explicit project migration only."""

import json
import re
from pathlib import PurePosixPath

GENERATOR_MARKER = "<!-- Generator: sacha-orchestra:setup-project -->"
LEGACY_SCHEMA_VERSION = 3
SCHEMA_VERSION = 4
ROADMAP_FILE_PATTERN = "<YYYY-MM-DD>-<short-slug>-roadmap.md"
MACHINE_ABSOLUTE_PATH = re.compile(
    r"(?:^|[\s`'\"(\[{=:;,])(?:[A-Za-z]:[\\/]|\\\\|//|/(?!/)|~[\\/]|file:[/]+)",
    re.IGNORECASE,
)


LEGACY_IGNORED_RULE_CANDIDATES_MARKER = "Sacha ignored rule candidates"
WORKFLOW_STATE_GENERATOR = "sacha-orchestra:setup-project"
WORKFLOW_STATE_SCHEMA_VERSION = 1
SPEC_DIRECTORY_PATTERN = "<YYYY-MM-DD>-<short-slug>/"
SPEC_FILE_NAME = "spec.md"

def schema_versions(text: str) -> list[str]:
    return re.findall(r"<!-- Schema Version: ([0-9]+) -->", text)


def compact_values(text: str, label: str) -> list[str]:
    return re.findall(rf"(?m)^- {re.escape(label)}：`([^`]+)`\r?$", text)


def section(text: str, heading: str, *, stop_at_h2: bool = False) -> str | None:
    end = r"^## |" if stop_at_h2 else ""
    match = re.search(rf"(?ms)^{re.escape(heading)}\s*\n(.*?)(?=^### |{end}\Z)", text)
    return None if match is None else match.group(1).strip()


def documentation_fields(section: str) -> list[tuple[str, str]]:
    return re.findall(
        r"(?m)^- (policy|root kind|root|portability|write authorization) = `([^`\r\n]+)`\r?$",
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


def storage_classification(root: str) -> tuple[str, str]:
    external = MACHINE_ABSOLUTE_PATH.search(root)
    return ("external-absolute", "non-portable") if external else ("project-relative", "portable")


def _parse_workflow_state(data: bytes, SetupError) -> tuple[str, ...]:
    try:
        value = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SetupError("managed workflow state is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise SetupError("managed workflow state must be a JSON object")
    if value.get("generator") != WORKFLOW_STATE_GENERATOR:
        raise SetupError("workflow state generator is missing or unknown")
    if value.get("schemaVersion") != WORKFLOW_STATE_SCHEMA_VERSION:
        raise SetupError("workflow state schema version is unsupported")
    ignored = value.get("ignoredRuleCandidates")
    if not isinstance(ignored, list) or not all(isinstance(item, str) for item in ignored):
        raise SetupError("workflow state 的 `ignoredRuleCandidates` 必须是字符串列表")
    return tuple(ignored)


def parse_legacy(
    data: bytes,
    workflow_state: bytes | None,
    SetupError,
) -> dict[str, object]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SetupError("legacy workflow rule must be UTF-8") from exc
    if text.count(GENERATOR_MARKER) != 1:
        raise SetupError("legacy workflow rule is not uniquely managed by setup-project")
    versions = schema_versions(text)
    if len(versions) != 1:
        raise SetupError("managed workflow rule must declare exactly one schema version")
    schema_version = int(versions[0])
    if schema_version not in {LEGACY_SCHEMA_VERSION, SCHEMA_VERSION}:
        raise SetupError(
            f"managed workflow rule must use Schema Version {LEGACY_SCHEMA_VERSION} or {SCHEMA_VERSION}"
        )
    for name in ("Unresolved", "Conflicts"):
        if section(text, f"### {name}", stop_at_h2=True) not in (None, "- 无"):
            raise SetupError(f"Legacy project integration has unresolved {name.lower()}; resolve it before migration")

    def backtick_value(label: str) -> str | None:
        match = re.search(rf"(?m)^- {re.escape(label)}：`([^`]+)`", text)
        return None if match is None else match.group(1)

    scm_match = re.search(r"(?m)^- provider = `([^`]+)`\r?$", text)
    scm_provider = None
    if scm_match and scm_match.group(1) in {"git", "svn", "none"}:
        scm_provider = scm_match.group(1)
    if scm_provider is None:
        scm_line = re.search(r"(?m)^- SCM：(.+?)\r?$", text)
        if scm_line:
            scm_sources = re.findall(r"`([^`]+)`", scm_line.group(1))
            if any(PurePosixPath(source.replace("\\", "/")).name == ".git" for source in scm_sources):
                scm_provider = "git"
            elif any(PurePosixPath(source.replace("\\", "/")).name == ".svn" for source in scm_sources):
                scm_provider = "svn"
            elif scm_line.group(1).strip() == "未配置":
                scm_provider = "none"

    rule_bindings = []
    for line in (section(text, "### Rule bindings", stop_at_h2=True) or "").splitlines():
        if not line.strip() or line.strip() == "- 无":
            continue
        flat = re.fullmatch(r"- `([^`]+)`：purpose = (.*?)；load policy = `([^`]+)`", line)
        if flat:
            path, purpose, policy = flat.groups()
            rule_bindings.append(dict(path=path, purpose=purpose, load_policy=policy))
            continue
        grouped = re.fullmatch(r"- `([^`]+)`：(.+)", line)
        if not grouped:
            raise SetupError("Legacy Rule bindings contain an unrecognized entry")
        policy, entries = grouped.groups()
        for entry in re.split(r"；(?=`[^`]+` = )", entries):
            pair = re.fullmatch(r"`([^`]+)` = (.+)", entry)
            if not pair:
                raise SetupError("Legacy Rule bindings contain an unrecognized entry")
            path, purpose = pair.groups()
            rule_bindings.append(dict(path=path, purpose=purpose, load_policy=policy))
    ignored_rule_candidates = []
    ignored_rule_metadata = re.search(
        rf"(?m)^<!-- {re.escape(LEGACY_IGNORED_RULE_CANDIDATES_MARKER)}: (.+) -->\r?$",
        text,
    )
    if ignored_rule_metadata:
        try:
            parsed_ignored_rules = json.loads(ignored_rule_metadata.group(1))
        except json.JSONDecodeError as exc:
            raise SetupError("受管的旧版忽略规则 metadata 格式错误") from exc
        if not isinstance(parsed_ignored_rules, list) or not all(
            isinstance(item, str) for item in parsed_ignored_rules
        ):
            raise SetupError("受管的旧版忽略规则 metadata 必须是字符串列表")
        ignored_rule_candidates = parsed_ignored_rules
    else:
        ignored_rule_section = re.search(r"(?ms)^### Ignored rule candidates\s*\n(.*?)(?=^### )", text)
        if ignored_rule_section:
            ignored_rule_candidates = re.findall(r"(?m)^- `([^`]+)`\r?$", ignored_rule_section.group(1))
        ignored_rule_line = re.search(
            r"(?m)^- Setup (?:refresh exclusions|忽略)：(.+?)\r?$",
            text,
        )
        if ignored_rule_line and not ignored_rule_candidates:
            ignored_rule_candidates = re.findall(r"`([^`]+)`", ignored_rule_line.group(1))
    if workflow_state is not None:
        ignored_rule_candidates = list(_parse_workflow_state(workflow_state, SetupError))

    skill_root_bindings = []
    for line in (section(text, "### Skill roots", stop_at_h2=True) or "").splitlines():
        if not line.strip() or line.strip() == "- 无":
            continue
        entry = re.fullmatch(r"- `([^`]+)`：`([^`]+)`(?:；authority = `([^`]+)`)?", line)
        if not entry:
            raise SetupError("Legacy Skill roots contain an unrecognized entry")
        path, decision, authority = entry.groups()
        skill_root_bindings.append(dict(path=path, decision=decision, authority=authority))

    skill_loadings = []
    skill_loading_dirty = []
    if schema_version == SCHEMA_VERSION:
        loading_section = re.search(r"(?ms)^### Skill loading\s*\n(.*?)(?=^### )", text)
        if loading_section:
            current_policy: str | None = None
            for line in loading_section.group(1).splitlines():
                if not line.strip() or line.strip() == "- 无":
                    continue
                policy_match = re.fullmatch(r"- `([^`]+)`", line)
                if policy_match:
                    current_policy = policy_match.group(1)
                    continue
                skill_match = re.fullmatch(r"[ \t]+- `([^`]+)`", line)
                if skill_match and current_policy is not None:
                    skill_loadings.append({
                        "skill": skill_match.group(1),
                        "load_policy": current_policy,
                    })
                    continue
                skill_loading_dirty.append(line.strip())
    else:
        capability_section = re.search(r"(?ms)^### Capability bindings\s*\n(.*?)(?=^### )", text)
        if capability_section:
            for line in capability_section.group(1).splitlines():
                stripped = line.strip()
                if not stripped or stripped == "- 无":
                    continue
                grouped = re.fullmatch(r"- `([^`]+)`：(.+)", stripped)
                if grouped:
                    pairs = re.findall(r"`([^`]+)` -> `([^`]+)`", grouped.group(2))
                    if pairs:
                        skill_loadings.extend({
                            "legacy_id": capability_id,
                            "skill": skill,
                            "load_policy": grouped.group(1),
                        } for capability_id, skill in pairs)
                        continue
                match = re.fullmatch(
                    r"- `([^`]+)` -> `([^`]+)`；load policy = `([^`]+)`"
                    r"(?:；fallback = `discoverable-domain-skill-or-native-role`)?",
                    stripped,
                )
                if match is None:
                    skill_loading_dirty.append(stripped)
                    continue
                skill_loadings.append({
                    "legacy_id": match.group(1),
                    "skill": match.group(2),
                    "load_policy": match.group(3),
                })
    legacy_documentation = section(text, "### Project documentation", stop_at_h2=True)
    fields = documentation_fields(legacy_documentation or "")
    if len(fields) != len(dict(fields)):
        raise SetupError("Legacy documentation contains duplicate fields")
    documentation: dict[str, object] = {
        key.replace(" ", "_"): None if value == "none" else value
        for key, value in fields
    }
    compact = compact_documentation(text)
    if compact:
        policy, root, authorization = compact.groups()
        root_kind, portability = (
            storage_classification(root) if root else (None, "not-applicable")
        )
        documentation = {
            "policy": policy,
            "root_kind": root_kind,
            "root": root,
            "portability": portability,
            "write_authorization": authorization,
        }
    catalogs = catalog_bindings(text)
    if len(catalogs) > 1:
        raise SetupError("Legacy template catalog binding is duplicated")
    if catalogs:
        path_kind, path = catalogs[0]
        documentation["template_catalog"] = {"path_kind": path_kind, "path": path}
    spec_storage: dict[str, str | None] = {}
    spec_roots = compact_values(text, "Spec")
    if len(spec_roots) > 1:
        raise SetupError("Legacy Spec storage root is duplicated")
    if spec_roots:
        root = spec_roots[0]
        kind, portability = storage_classification(root)
        spec_storage = {
            "root_kind": kind, "root": root, "portability": portability,
            "directory_pattern": SPEC_DIRECTORY_PATTERN, "file_name": SPEC_FILE_NAME,
        }
    roadmap_storage: dict[str, str | None] = {}
    roadmap_roots = compact_values(text, "Roadmap")
    roadmap_patterns = compact_values(text, "Roadmap 文件")
    if len(roadmap_roots) > 1 or len(roadmap_patterns) > 1:
        raise SetupError("Legacy Roadmap root or file pattern is duplicated")
    if roadmap_roots:
        if roadmap_patterns and roadmap_patterns[0] != ROADMAP_FILE_PATTERN:
            raise SetupError("managed Roadmap file pattern is unsupported")
        root = roadmap_roots[0]
        kind, portability = storage_classification(root)
        roadmap_storage = {
            "root_kind": kind, "root": root, "portability": portability,
            "file_pattern": ROADMAP_FILE_PATTERN,
        }
    elif roadmap_patterns:
        raise SetupError("managed Roadmap file pattern exists without a Roadmap root")
    if not spec_storage:
        raise SetupError("legacy workflow rule is missing the Spec storage root")
    storage_root = spec_storage["root"].rstrip("/\\")
    base, count = re.subn(r"[/\\]plan$", "", storage_root, flags=re.IGNORECASE)
    if not count or not base:
        raise SetupError("legacy Spec storage root must be the plan child of a base directory")
    spec_storage["base"] = base
    context = re.findall(r"(?m)^- 项目 Context：`([^`\r\n]+)`(?:（[^\r\n]*）)?\r?$", text)
    if context and context != [storage_root[:-4] + "CONTEXT.md"]:
        raise SetupError("Legacy Project Context is inconsistent with the Spec base")
    return {
        "schema_version": schema_version,
        "agents_path": backtick_value("Project AGENTS"),
        "human_guide": backtick_value("Human Guide"),
        "scm_provider": scm_provider,
        "rule_bindings": tuple(rule_bindings),
        "ignored_rule_candidates": tuple(ignored_rule_candidates),
        "skill_root_bindings": tuple(skill_root_bindings),
        "skill_loadings": tuple(skill_loadings),
        "skill_loading_dirty": tuple(skill_loading_dirty),
        "documentation": documentation,
        "spec_storage": spec_storage,
        "roadmap_storage": roadmap_storage,
    }
