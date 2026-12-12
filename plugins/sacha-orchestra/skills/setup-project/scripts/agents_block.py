"""Managed AGENTS blocks and provider rule merging."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Mapping

from integration_config import (
    PROJECT_CONFIG,
    SetupError,
)

AGENTS_BEGIN = "<!-- sacha-orchestra:begin -->"
AGENTS_END = "<!-- sacha-orchestra:end -->"
LEGACY_AGENTS_MARKERS = ("<!-- BEGIN SACHA ORCHESTRA MANAGED BLOCK -->", "<!-- END SACHA ORCHESTRA MANAGED BLOCK -->")
PROJECT_RULES_BEGIN = "<!-- BEGIN SACHA PROJECT RULES: "
PROJECT_RULES_END = "<!-- END SACHA PROJECT RULES: "
PROJECT_RULES_HASH = "<!-- SOURCE SHA-256: "
PROJECT_RULES_HEADING = "## 领域工程规则"
LEGACY_PROJECT_RULES_HEADING = "## 领域工程纪律（由 provider project-rules 注入，marker 托管）"
MAX_PROJECT_RULES_BYTES = 128 * 1024
CANONICAL_SKILL = re.compile(r"^[a-z0-9][a-z0-9-]*:[a-z0-9][a-z0-9-]*$")


def _normalize_project_rules_skill(value: str) -> str:
    skill = value.strip()
    if not CANONICAL_SKILL.fullmatch(skill):
        raise SetupError("project rules source must use canonical plugin:skill identity")
    return skill


def _normalize_project_rules_content(content: bytes) -> bytes:
    if len(content) > MAX_PROJECT_RULES_BYTES:
        raise SetupError(f"project rules content exceeds {MAX_PROJECT_RULES_BYTES} bytes")
    text = content.decode("utf-8")
    if "\x00" in text:
        raise SetupError("project rules content contains NUL")
    reserved = (
        AGENTS_BEGIN,
        AGENTS_END,
        *LEGACY_AGENTS_MARKERS,
        PROJECT_RULES_BEGIN,
        PROJECT_RULES_END,
        PROJECT_RULES_HASH,
    )
    if any(marker in text for marker in reserved):
        raise SetupError("project rules content contains a reserved managed marker")
    normalized = text.strip("\r\n")
    if not normalized.strip():
        raise SetupError("project rules content must not be empty")
    return normalized.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _agents_bounds(preimage: bytes) -> tuple[int, int] | None:
    pairs = ((AGENTS_BEGIN, AGENTS_END), LEGACY_AGENTS_MARKERS)
    markers = [(start.encode(), end.encode()) for start, end in pairs]
    found = [(start, end) for start, end in markers if start in preimage or end in preimage]
    if not found:
        return None
    if len(found) != 1 or any(preimage.count(marker) != 1 for marker in found[0]):
        raise SetupError("Project AGENTS contains duplicate or broken managed markers")
    start, end = found[0]
    first, last = preimage.index(start), preimage.index(end) + len(end)
    if last <= first:
        raise SetupError("Project AGENTS managed markers are out of order")
    return first, last


def _extract_project_rules(
    preimage: bytes | None,
    *,
    replace_legacy: bool = False,
) -> dict[str, bytes]:
    if preimage is None:
        return {}
    bounds = _agents_bounds(preimage)
    if not bounds:
        return {}
    managed = preimage[bounds[0]:bounds[1]].decode("utf-8")
    if LEGACY_PROJECT_RULES_HEADING in managed:
        if not replace_legacy:
            raise SetupError(
                "Project AGENTS contains unattributed legacy project rules; "
                "read and reassign them with canonical source plus --replace-legacy-project-rules"
            )
        if PROJECT_RULES_BEGIN in managed or PROJECT_RULES_END in managed:
            raise SetupError("Project AGENTS mixes legacy and canonical project rules")
    rules: dict[str, bytes] = {}
    cursor = 0
    while True:
        begin = managed.find(PROJECT_RULES_BEGIN, cursor)
        if begin < 0:
            break
        header_end = managed.find(" -->", begin)
        if header_end < 0:
            raise SetupError("Project AGENTS contains a broken project rules marker")
        skill = _normalize_project_rules_skill(
            managed[begin + len(PROJECT_RULES_BEGIN):header_end]
        )
        content_start = header_end + len(" -->")
        if managed.startswith("\r\n", content_start):
            content_start += 2
        elif managed.startswith("\n", content_start):
            content_start += 1
        else:
            raise SetupError("Project AGENTS project rules marker must end its line")
        first_line_end = managed.find("\n", content_start)
        if first_line_end >= 0:
            first_line = managed[content_start:first_line_end].rstrip("\r")
            if first_line.startswith(PROJECT_RULES_HASH):
                if not first_line.endswith(" -->"):
                    raise SetupError("Project AGENTS contains a broken project rules source hash")
                content_start = first_line_end + 1
        end_marker = f"{PROJECT_RULES_END}{skill} -->"
        content_end = managed.find(end_marker, content_start)
        if content_end < 0:
            raise SetupError("Project AGENTS contains an unclosed project rules marker")
        if skill in rules:
            raise SetupError(f"Project AGENTS contains duplicate project rules source: {skill}")
        raw_content = managed[content_start:content_end].rstrip("\r\n").encode("utf-8")
        normalized_content = _normalize_project_rules_content(raw_content)
        rules[skill] = normalized_content
        cursor = content_end + len(end_marker)
    if managed.count(PROJECT_RULES_BEGIN) != len(rules) or managed.count(PROJECT_RULES_END) != len(rules):
        raise SetupError("Project AGENTS contains unmatched project rules markers")
    return rules


def _has_legacy_project_rules(preimage: bytes | None) -> bool:
    """Return whether the validated managed block contains unattributed legacy rules."""
    if preimage is None:
        return False
    bounds = _agents_bounds(preimage)
    return bool(bounds and LEGACY_PROJECT_RULES_HEADING.encode("utf-8") in preimage[bounds[0]:bounds[1]])


def _reconcile_project_rules(
    existing: Mapping[str, bytes],
    sources: tuple[tuple[str, bytes], ...],
    remove_skills: tuple[str, ...],
) -> tuple[dict[str, bytes], dict[str, list[str]]]:
    planned = dict(existing)
    reconciliation = {"keep": [], "add": [], "update": [], "remove": []}
    removals = {_normalize_project_rules_skill(item) for item in remove_skills}
    source_map: dict[str, bytes] = {}
    for raw_skill, raw_content in sources:
        skill = _normalize_project_rules_skill(raw_skill)
        if skill in source_map:
            raise SetupError(f"duplicate project rules source: {skill}")
        source_map[skill] = _normalize_project_rules_content(raw_content)
    overlap = removals & set(source_map)
    if overlap:
        raise SetupError(f"project rules source cannot be updated and removed together: {sorted(overlap)[0]}")
    for skill in sorted(removals):
        if skill in planned:
            del planned[skill]
            reconciliation["remove"].append(skill)
    for skill, content in sorted(source_map.items()):
        if skill not in planned:
            reconciliation["add"].append(skill)
        elif planned[skill] == content:
            reconciliation["keep"].append(skill)
        else:
            reconciliation["update"].append(skill)
        planned[skill] = content
    reconciliation["keep"].extend(
        skill for skill in sorted(planned)
        if skill not in source_map and skill not in reconciliation["keep"]
    )
    return planned, reconciliation


def render_agents_block(project_rules: Mapping[str, bytes] | None = None) -> bytes:
    text = f"""{AGENTS_BEGIN}
## Sacha Orchestra 接入

- 现状或可行性若能直接核实，按当前问题回答。用户转而要求准备方案或实施改动时，区分已查明的现状与这次新增或改动的操作。新操作的作用对象、结果或验收仍有实质取舍，或确需正式规划、协调、独立评审或恢复时，优先使用 `using-sacha` 入口，按入口卡读取必要规则。可以直接处理的任务按项目规则继续，按需使用领域技能并完成必要验证。
- 规划或实施前（含直接修改），沿用本次明确选择或仍有效的交接决定，否则读取项目根 `{PROJECT_CONFIG}` 的 `implementation_policy`。确认未设置该项时，普通、可回退的局部工作用 `adaptive`，其余用 `strict`。配置缺失、无效或无法核实时从严。`adaptive` 可在既定设计和验收内调整局部做法，`strict` 先固定关键步骤再实施。高风险部分始终从严，具体边界见 Sacha 共同规则中的“实施策略”。
- 其他项目接入信息按需从同一配置读取。委派和交接时带上生效策略及局部限制。临时选择不回写，不扩大授权或降低评审要求。只询问缺少的决定或授权。
{AGENTS_END}"""
    body = text.encode("utf-8")
    if project_rules:
        entries: list[str] = []
        for skill, content in sorted(project_rules.items()):
            normalized_skill = _normalize_project_rules_skill(skill)
            rules_text = _normalize_project_rules_content(content).decode("utf-8")
            entries.append(
                f"{PROJECT_RULES_BEGIN}{normalized_skill} -->\n"
                f"{rules_text}\n"
                f"{PROJECT_RULES_END}{normalized_skill} -->"
            )
        insert = ("\n\n" + PROJECT_RULES_HEADING + "\n\n" + "\n\n".join(entries) + "\n").encode("utf-8")
        end = AGENTS_END.encode("utf-8")
        body = body.replace(end, insert + end, 1)
    return body


def _merge_agents(preimage: bytes | None, managed_block: bytes) -> bytes:
    if preimage is None:
        return managed_block + b"\n"
    bounds = _agents_bounds(preimage)
    if bounds is None:
        separator = b"" if not preimage else (b"\n" if preimage.endswith(b"\n") else b"\n\n")
        return preimage + separator + managed_block + b"\n"
    start, finish = bounds
    return preimage[:start] + managed_block + preimage[finish:]


def _read_project_rules_sources(values: list[str]) -> tuple[tuple[str, bytes], ...]:
    sources: list[tuple[str, bytes]] = []
    for value in values:
        parts = value.split("::", 1)
        if len(parts) != 2:
            raise SetupError("project-rules-file must be <canonical-skill>::<path>")
        skill = _normalize_project_rules_skill(parts[0])
        path = Path(parts[1]).resolve(strict=False)
        if not path.is_file():
            raise SetupError(f"project rules file is not a regular file: {path}")
        skill_name = skill.split(":", 1)[1]
        if (
            path.name != "project-rules.md"
            or path.parent.name != "assets"
            or path.parent.parent.name != skill_name
            or path.parent.parent.parent.name != "skills"
        ):
            raise SetupError(
                "project rules file must be the canonical "
                "skills/<skill>/assets/project-rules.md asset"
            )
        sources.append((skill, path.read_bytes()))
    return tuple(sources)
