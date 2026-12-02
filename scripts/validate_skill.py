"""Validate skill metadata shared by the Codex and Antigravity source trees."""

from __future__ import annotations

import argparse
import re
from pathlib import Path, PureWindowsPath

import yaml


ANTIGRAVITY_SWITCH = "disable-model-invocation"
ALLOWED_FIELDS = {"name", "description", "license", "allowed-tools", "metadata", ANTIGRAVITY_SWITCH}
FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)


class UniqueKeySafeLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        fields = super().construct_mapping(node, deep=deep)
        if len(fields) != len(node.value):
            raise ValueError("duplicate YAML keys")
        return fields


def validate_openai_yaml(path: Path, fields: dict) -> None:
    if not path.exists():
        return
    metadata = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader)
    if not isinstance(metadata, dict):
        raise ValueError("agents/openai.yaml root must be a mapping")
    interface = metadata.get("interface")
    if not isinstance(interface, dict):
        raise ValueError("agents/openai.yaml interface must be a mapping")
    for key in ("display_name", "short_description"):
        if not isinstance(interface.get(key), str) or not interface[key].strip():
            raise ValueError(f"agents/openai.yaml interface.{key} must be a non-empty string")
    for key in ("icon_small", "icon_large"):
        if key not in interface:
            continue
        value = interface[key]
        field = f"agents/openai.yaml interface.{key}"
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
        if Path(value).anchor or PureWindowsPath(value).anchor:
            raise ValueError(f"{field} must be a relative path")
        skill_root = path.parent.parent.resolve()
        try:
            icon = (skill_root / value).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise ValueError(f"{field} must resolve to a file inside the skill directory") from exc
        if icon == skill_root or not icon.is_relative_to(skill_root):
            raise ValueError(f"{field} must resolve inside the skill directory")
        if not icon.is_file():
            raise ValueError(f"{field} must point to an existing file")
    policy = metadata.get("policy", {})
    if not isinstance(policy, dict):
        raise ValueError("agents/openai.yaml policy must be a mapping")
    if "allow_implicit_invocation" in policy and not isinstance(policy["allow_implicit_invocation"], bool):
        raise ValueError("agents/openai.yaml policy.allow_implicit_invocation must be a boolean")
    explicit_only = fields.get(ANTIGRAVITY_SWITCH) is True
    if explicit_only != (policy.get("allow_implicit_invocation") is False):
        raise ValueError(
            "disable-model-invocation: true and policy.allow_implicit_invocation: false must agree"
        )


def read_fields(frontmatter: str) -> dict:
    loader = yaml.SafeLoader(frontmatter)
    try:
        node = loader.get_single_node()
        if not isinstance(node, yaml.MappingNode):
            raise ValueError("frontmatter must be a YAML mapping")
        fields = loader.construct_document(node)
        if len(fields) != len(node.value):
            raise ValueError("duplicate frontmatter keys")
        unknown = fields.keys() - ALLOWED_FIELDS
        if unknown:
            raise ValueError("unknown frontmatter keys: " + ", ".join(sorted(map(repr, unknown))))
        for key, value in node.value:
            if key.value == ANTIGRAVITY_SWITCH:
                # YAML 1.1 also parses on/yes as true. Require portable spelling.
                if fields[ANTIGRAVITY_SWITCH] is not True or value.value != "true":
                    raise ValueError(f"{ANTIGRAVITY_SWITCH} must be the YAML boolean true")
        return fields
    finally:
        loader.dispose()


def has_unfinished_todo(body: str) -> bool:
    fence = None
    for line in body.splitlines():
        marker = re.match(r"^[ \t]*(?:(?:[-+*]|\d+[.)])[ \t]+)?(`{3,}|~{3,})(.*)$", line)
        if marker:
            delimiter, suffix = marker.groups()
            if fence is None:
                fence = delimiter
            elif delimiter.startswith(fence) and not suffix.strip():
                fence = None
        elif fence is None and re.fullmatch(r"[ ]{0,3}\[TODO:[^\n]*\][ \t]*", line):
            return True
    return False


def validate_skill(skill_root: Path) -> None:
    source = (skill_root / "SKILL.md").read_text(encoding="utf-8")
    header = FRONTMATTER.match(source)
    if header is None:
        raise ValueError("missing or malformed YAML frontmatter")
    fields = read_fields(header.group(1))
    name = fields.get("name")
    if not isinstance(name, str) or len(name) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("name must be non-empty hyphen-case, at most 64 characters")
    if name != skill_root.name:
        raise ValueError("name must match the skill directory")
    description = fields.get("description")
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > 1024:
        raise ValueError("description must be non-empty text, at most 1024 characters")
    if "<" in description or ">" in description or description.lstrip().startswith("[TODO:"):
        raise ValueError("description contains markup or an unfinished placeholder")
    if has_unfinished_todo(source[header.end():]):
        raise ValueError("skill instructions contain an unfinished placeholder")
    validate_openai_yaml(skill_root / "agents" / "openai.yaml", fields)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_roots", type=Path, nargs="+")
    failed = False
    for root in parser.parse_args().skill_roots:
        try:
            validate_skill(root)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            failed = True
            print(f"{root}: {exc}")
        else:
            print(f"{root}: Skill is valid")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
