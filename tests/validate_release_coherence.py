"""Validate machine-readable release identity and executable entrypoints.

The release phase also checks the version fields in EVOLUTION.md. Markdown
contracts, Skill prose, and Runtime behavior require separate evidence.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path, PureWindowsPath


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "sacha-orchestra"
MANIFEST = PLUGIN / ".codex-plugin" / "plugin.json"
AGENT_PLUGIN_MANIFEST = PLUGIN / "plugin.json"
MARKETPLACE = ROOT / ".agents" / "plugins" / "marketplace.json"
EVOLUTION = ROOT / "EVOLUTION.md"
SKILLS = PLUGIN / "skills"
PUBLIC_SKILLS = (
    "100x", "call-agent", "copy", "crazy", "cure", "day1", "decode", "delta", "echo", "executor", "explore", "funnel", "gap", "ggo", "halt",
    "handoff", "invariant", "map", "no-comments", "pick", "planner", "prove", "pure", "repro", "reviewer",
    "ripple", "roadmap", "roast", "root", "sacha-feedback", "setup-agents", "setup-project",
    "sharpen", "sketch", "sswarm", "stage", "steal", "trim", "unslop", "using-sacha", "why",
)

SETUP_PROJECT_SCRIPT = (
    PLUGIN / "skills" / "setup-project" / "scripts" / "generate_project_integration.py"
)
SETUP_AGENTS_SCRIPT = (
    PLUGIN / "skills" / "setup-agents" / "scripts" / "setup_agents.py"
)
SETUP_AGENT_ASSETS = SETUP_AGENTS_SCRIPT.parents[1] / "assets"
INTERNAL = PLUGIN / "internal"
DOCUMENTATION_ROOT = INTERNAL / "document-project"
DOCUMENTATION_SCRIPT = DOCUMENTATION_ROOT / "scripts" / "generate_project_document.py"

REQUIRED_ENTRYPOINTS = (
    PLUGIN / "README.md",
    PLUGIN / "core" / "invariants.md",
    PLUGIN / "core" / "interaction.md",
    SETUP_PROJECT_SCRIPT,
    SETUP_PROJECT_SCRIPT.with_name("integration_config.py"),
    SETUP_PROJECT_SCRIPT.with_name("integration_discovery.py"),
    SETUP_PROJECT_SCRIPT.with_name("skill_assessment.py"),
    SETUP_PROJECT_SCRIPT.with_name("agents_block.py"),
    SETUP_PROJECT_SCRIPT.parents[1] / "references" / "project-skill-evidence.md",
    SETUP_AGENTS_SCRIPT,
    SETUP_AGENT_ASSETS / "sacha-executor.toml",
    SETUP_AGENT_ASSETS / "sacha-researcher.toml",
    SETUP_AGENT_ASSETS / "sacha-reviewer.toml",
    SETUP_AGENT_ASSETS / "agy" / "sacha-explorer" / "agent.md",
    SETUP_AGENT_ASSETS / "agy" / "sacha-reviewer" / "agent.md",
    DOCUMENTATION_SCRIPT,
    DOCUMENTATION_SCRIPT.with_name("document_common.py"),
    DOCUMENTATION_SCRIPT.with_name("document_roadmap.py"),
    DOCUMENTATION_SCRIPT.with_name("document_context.py"),
    PLUGIN / "adapters" / "codex" / "scripts" / "agy_acp.py",
    PLUGIN / "scripts" / "acp_common.py",
    PLUGIN / "scripts" / "omp_acp.py",
    PLUGIN / "scripts" / "cbc_acp.py",
    PLUGIN / "adapters" / "antigravity" / "scripts" / "codex_exec.py",
    PLUGIN / "adapters" / "antigravity" / "scripts" / "codex_queue.py",
    PLUGIN / "adapters" / "antigravity" / "scripts" / "codex_app_server.py",
    SETUP_PROJECT_SCRIPT.with_name("resolve_provider_queries.py"),
    PLUGIN / "scripts" / "template_catalog.py",
    PLUGIN / "scripts" / "project_integration.py",
    INTERNAL / "manager" / "WORKFLOW.md",
    INTERNAL / "closeout" / "WORKFLOW.md",
    DOCUMENTATION_ROOT / "WORKFLOW.md",
    DOCUMENTATION_ROOT / "assets" / "change-archive.md",
    DOCUMENTATION_ROOT / "assets" / "project-context.json",
    DOCUMENTATION_ROOT / "assets" / "roadmap.json",
    DOCUMENTATION_ROOT / "assets" / "roadmap.md",
    DOCUMENTATION_ROOT / "assets" / "system-guide.md",
    PLUGIN / "adapters" / "codex" / "runtime-adapter.md",
    PLUGIN / "adapters" / "antigravity" / "runtime-adapter.md",
    PLUGIN / "adapters" / "external-agents.md",
    PLUGIN / "rules" / "AGENTS.md",
    *(SKILLS / name / entrypoint for name in PUBLIC_SKILLS
      for entrypoint in ("SKILL.md", "agents/openai.yaml")),
)


def valid_codex_skills_directory(value: object) -> bool:
    if not isinstance(value, str) or not value.strip() or Path(value).anchor or PureWindowsPath(value).anchor:
        return False
    try:
        directory = (PLUGIN / value).resolve(strict=True)
        return directory == PLUGIN.resolve() / SKILLS.name and directory.is_dir()
    except (OSError, RuntimeError, ValueError):
        return False


def load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--phase", choices=("candidate", "release"), required=True)
    args = parser.parse_args()

    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    version = args.version
    manifest = load_json(MANIFEST)
    agent_plugin_manifest = load_json(AGENT_PLUGIN_MANIFEST)
    marketplace = load_json(MARKETPLACE)

    check(
        isinstance(manifest, dict)
        and isinstance(agent_plugin_manifest, dict)
        and manifest.get("version") == version
        and agent_plugin_manifest.get("version") == version,
        "Deployment manifest versions do not match --version",
    )
    check(
        isinstance(manifest, dict) and manifest.get("name") == "sacha-orchestra",
        "Codex manifest identity is invalid",
    )
    check(
        isinstance(manifest, dict) and valid_codex_skills_directory(manifest.get("skills")),
        "Codex manifest skills must point to the existing skills directory inside the plugin",
    )
    check(
        isinstance(agent_plugin_manifest, dict)
        and agent_plugin_manifest.get("$schema")
        == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
        and agent_plugin_manifest.get("name") == "sacha-orchestra",
        "Agent Plugins manifest identity or schema is invalid",
    )

    marketplace_plugins = marketplace.get("plugins", []) if isinstance(marketplace, dict) else []
    check(
        isinstance(marketplace, dict)
        and marketplace.get("name") == "sacha"
        and marketplace.get("interface", {}).get("displayName") == "Sacha"
        and len(marketplace_plugins) == 1
        and marketplace_plugins[0].get("name") == "sacha-orchestra"
        and marketplace_plugins[0].get("source")
        == {"source": "local", "path": "./plugins/sacha-orchestra"},
        "Marketplace identity or local plugin source is invalid",
    )

    for entrypoint in REQUIRED_ENTRYPOINTS:
        if not entrypoint.is_file():
            failures.append(f"Required production entrypoint is missing: {entrypoint.relative_to(ROOT)}")
        elif entrypoint.suffix == ".py":
            try:
                compile(entrypoint.read_text(encoding="utf-8"), str(entrypoint), "exec")
            except SyntaxError as exc:
                failures.append(f"Python entrypoint syntax is invalid: {entrypoint.name}: {exc}")

    extensions = agent_plugin_manifest.get("extensions", {}) if isinstance(agent_plugin_manifest, dict) else {}
    openai_extension = extensions.get("com.openai") if isinstance(extensions, dict) else None
    manifest_has_hooks = any(
        isinstance(candidate, dict) and "hooks" in candidate
        for candidate in (manifest, agent_plugin_manifest, openai_extension)
    )
    check(
        not manifest_has_hooks and not (PLUGIN / "hooks").exists(),
        "Plugin adds an unapproved Hook surface",
    )
    if args.phase == "release":
        try:
            evolution_lines = EVOLUTION.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            failures.append("EVOLUTION.md cannot be read as UTF-8")
        else:
            for label, field in (("当前发布版本", "release version"), ("当前源码版本", "source version")):
                version_line = f"- {label}：`{version}`"
                check(
                    any(line.startswith(version_line) for line in evolution_lines),
                    f"EVOLUTION.md {field} does not match --version",
                )

        tag = f"v{version}"
        tag_type = git("cat-file", "-t", f"refs/tags/{tag}")
        check(
            tag_type.returncode == 0 and tag_type.stdout.strip() == "tag",
            "Annotated release tag is missing",
        )
        tag_commit = git("rev-parse", f"{tag}^{{}}")
        head_commit = git("rev-parse", "HEAD")
        check(
            tag_commit.returncode == 0
            and head_commit.returncode == 0
            and tag_commit.stdout.strip() == head_commit.stdout.strip(),
            "Release tag does not resolve to HEAD",
        )

    print(f"release_coherence_status={'pass' if not failures else 'fail'}")
    print(f"release_coherence_failures={len(failures)}")
    for failure in failures:
        print(f"FAIL: {failure}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
