"""Shared fixtures for project setup and skill loading tests."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
SETUP_SCRIPT = (
    ROOT
    / "plugins"
    / "sacha-orchestra"
    / "skills"
    / "setup-project"
    / "scripts"
    / "generate_project_integration.py"
)
RESOLVER_SCRIPT = SETUP_SCRIPT.with_name("resolve_provider_queries.py")


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


generator = load_module("sacha_project_setup", SETUP_SCRIPT)
resolver = load_module("sacha_provider_resolver", RESOLVER_SCRIPT)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


class ProjectTestCase(unittest.TestCase):
    def setUp(self) -> None:
        # Standalone fixture projects must not inherit the plugin repository's Git marker.
        temporary = tempfile.TemporaryDirectory(prefix="sacha-project-tests-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    @staticmethod
    def config(project: Path, **overrides):
        values = {
            "project_root": project,
            "manage_agents": True,
            "scm_provider": "none",
            "spec_base_kind": "project-relative",
            "spec_base": "docs",
            "documentation_policy": "disabled",
        }
        values.update(overrides)
        return generator.SetupConfig(**values)

    def apply_setup(self, config, **kwargs):
        return generator.run_setup(config, write=True, **kwargs)

    @staticmethod
    def create_project_skill(
        project: Path,
        name: str,
        body: str,
        *,
        root: str = ".agents/skills",
    ) -> Path:
        skill = project / root / name / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(
            "\n".join(
                (
                    "---",
                    f"name: {name}",
                    "description: Project-local test Skill.",
                    "---",
                    "",
                    body.strip(),
                    "",
                )
            ),
            encoding="utf-8",
        )
        return skill

    @staticmethod
    def project_skill_evidence(
        project: Path, skill: Path, *, admission="schedulable", side_effect="read_only",
        required_paths=None, reason=None, skill_sha256=None, load_policy=None,
    ) -> str:
        value = {
            "skill": skill.parent.name, "skill_path": skill.relative_to(project).as_posix(),
            "skill_sha256": skill_sha256 or digest(skill),
            "admission": admission, "side_effect": side_effect,
        }
        if required_paths is not None:
            value["required_paths"] = required_paths
        if reason is not None:
            value["reason"] = reason
        if load_policy is not None:
            value["load_policy"] = load_policy
        return json.dumps(value, ensure_ascii=False)

    def create_project(self, name: str) -> Path:
        project = self.root / name
        project.mkdir()
        return project

    @staticmethod
    def write_json(path: Path, value, **kwargs):
        return path.write_text(json.dumps(value, **kwargs), encoding="utf-8")

    @staticmethod
    def setup_cli_command(project: Path):
        return [sys.executable, "-B", str(SETUP_SCRIPT), "--project-root", str(project),
                "--scm-provider", "none", "--spec-base-kind", "project-relative",
                "--spec-base", "docs", "--documentation-policy", "disabled"]
