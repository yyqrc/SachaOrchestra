"""Validate skill metadata shared by the Codex and Antigravity source trees."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import yaml


ANTIGRAVITY_SWITCH = "disable-model-invocation"
ALLOWED_FIELDS = {"name", "description", "license", "allowed-tools", "metadata", ANTIGRAVITY_SWITCH}
FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)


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
