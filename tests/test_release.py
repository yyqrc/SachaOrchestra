from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests import validate_release_coherence


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release.py"
SPEC = importlib.util.spec_from_file_location("release_script", SCRIPT)
assert SPEC and SPEC.loader
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


def unittest_modules(commands: list[tuple[str, ...]]) -> set[str]:
    return {
        command[4]
        for command in commands
        if len(command) == 5 and command[1:4] == ("-B", "-m", "unittest")
    }


def validation_scripts(commands: list[tuple[str, ...]]) -> list[str]:
    return [
        command[2]
        for command in commands
        if len(command) >= 3 and command[1] == "-B" and command[2] != "-m"
    ]


class ReleaseScriptTests(unittest.TestCase):
    def git(self, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def init_release_repo(self, root: Path, remote: Path, validator_exit: int = 0) -> None:
        self.git(root, "init", "-b", "main")
        self.git(root, "config", "user.name", "Release Test")
        self.git(root, "config", "user.email", "release-test@example.invalid")
        (root / "tests").mkdir()
        (root / "tests" / "validate_release_coherence.py").write_text(
            f"raise SystemExit({validator_exit})\n", encoding="utf-8"
        )
        (root / "candidate.txt").write_text("base\n", encoding="utf-8")
        self.git(root, "add", ".")
        self.git(root, "commit", "-m", "base")
        self.git(remote, "init", "--bare")
        self.git(root, "remote", "add", "origin", str(remote))
        self.git(root, "push", "-u", "origin", "main")
        (root / "candidate.txt").write_text("release\n", encoding="utf-8")
        self.git(root, "add", "candidate.txt")

    def test_tree_hashes_detects_missing_extra_and_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as left_dir, tempfile.TemporaryDirectory() as right_dir:
            left = Path(left_dir)
            right = Path(right_dir)
            (left / "same.txt").write_text("same", encoding="utf-8")
            (right / "same.txt").write_text("same", encoding="utf-8")
            self.assertEqual(release.tree_hashes(left), release.tree_hashes(right))
            (right / "same.txt").write_text("different", encoding="utf-8")
            self.assertNotEqual(release.tree_hashes(left), release.tree_hashes(right))
            (right / "extra.txt").write_text("extra", encoding="utf-8")
            self.assertNotEqual(release.tree_hashes(left), release.tree_hashes(right))

    def test_windows_codex_cli_prefers_exe_and_falls_back_to_cmd(self) -> None:
        for exe_available in (True, False):
            with self.subTest(exe_available=exe_available):
                paths = {"codex.cmd": r"C:\Tools\codex.cmd"}
                if exe_available:
                    paths["codex.exe"] = r"C:\Tools\codex.exe"
                lookup = mock.Mock(side_effect=lambda *names: next(paths[name] for name in names if name in paths))
                with mock.patch.object(release.sys, "platform", "win32"), mock.patch.dict(
                    release.sys.modules, {"acp_common": mock.Mock(find_program=lookup)}
                ):
                    self.assertEqual(release.codex_cli(), paths["codex.exe" if exe_available else "codex.cmd"])
                    lookup.assert_called_once_with("codex.exe", "codex.cmd")

    def test_codex_cli_missing_is_reported(self) -> None:
        with mock.patch.dict(release.sys.modules, {"acp_common": mock.Mock(find_program=lambda *names: None)}), self.assertRaises(
            release.ReleaseError
        ):
            release.codex_cli()

    def test_publish_requires_explicit_review_disposition(self) -> None:
        parser = release.parser()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(
                [
                    "publish",
                    "--version",
                    "0.11.0",
                    "--message",
                    "release",
                    "--candidate-path",
                    "candidate.txt",
                ]
            )
        args = parser.parse_args(
            [
                "publish",
                "--version",
                "0.11.0",
                "--review",
                "reused",
                "--message",
                "release",
                "--candidate-path",
                "candidate.txt",
            ]
        )
        self.assertEqual(args.review, "reused")

    def test_prepare_runs_validations_and_reports_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            self.git(root, "config", "user.name", "Release Test")
            self.git(root, "config", "user.email", "release-test@example.invalid")
            (root / "candidate.txt").write_text("candidate\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            command = (release.current_python(), "-c", "print('validated')")
            with mock.patch.object(release, "ROOT", root), mock.patch.object(
                release, "validation_commands", return_value=[command]
            ):
                output = io.StringIO()
                with redirect_stdout(output):
                    release.prepare("0.1.0", ["candidate.txt"])
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["status"], "pass")
            self.assertRegex(payload["tree"], r"^[0-9a-f]{40}$")
            self.assertGreaterEqual(payload["duration_seconds"], 0)
            self.assertEqual(payload["validation"][0]["stdout"], "validated")
            self.assertGreaterEqual(payload["validation"][0]["duration_seconds"], 0)

    def test_staged_text_returns_none_for_binary_blob(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            (root / "asset.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff")
            self.git(root, "add", "asset.png")
            with mock.patch.object(release, "ROOT", root):
                self.assertIsNone(release.staged_text("asset.png", ""))

    def test_deployment_metadata_change_only_runs_release_coherence(self) -> None:
        for path in (
            "plugins/sacha-orchestra/plugin.json",
            "plugins/sacha-orchestra/.codex-plugin/plugin.json",
            ".agents/plugins/marketplace.json",
        ):
            with self.subTest(path=path):
                commands = release.validation_commands(
                    "0.1.0", [path], deltas={path: ("{}\n", '{"version":"0.1.0"}\n')}
                )
                self.assertEqual(validation_scripts(commands), ["tests/validate_release_coherence.py"])

    def test_added_packaged_resource_only_runs_release_coherence(self) -> None:
        path = "plugins/sacha-orchestra/assets/new.md"
        commands = release.validation_commands(
            "0.1.0", [path], deltas={path: (None, "resource\n")}
        )
        self.assertEqual(validation_scripts(commands), ["tests/validate_release_coherence.py"])

    def test_real_release_coherence_checks_both_hosts_in_isolation(self) -> None:
        source = SCRIPT.parents[1]
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            plugin = root / "plugins" / "sacha-orchestra"
            shutil.copytree(source / "plugins" / "sacha-orchestra", plugin)
            marketplace = root / ".agents" / "plugins" / "marketplace.json"
            marketplace.parent.mkdir(parents=True)
            shutil.copy2(source / ".agents" / "plugins" / "marketplace.json", marketplace)
            validator = root / "tests" / "validate_release_coherence.py"
            validator.parent.mkdir()
            shutil.copy2(source / "tests" / validator.name, validator)
            manifests = (plugin / "plugin.json", plugin / ".codex-plugin" / "plugin.json")
            version = json.loads(manifests[0].read_text(encoding="utf-8"))["version"]

            def validate() -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [release.current_python(), "-B", str(validator), "--version", version,
                     "--phase", "candidate"],
                    cwd=root, capture_output=True, text=True, encoding="utf-8",
                )

            result = validate()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for manifest in manifests:
                original = manifest.read_text(encoding="utf-8")
                fields = [("version", "999.0.0"), ("name", "wrong-plugin"), ("hooks", {})]
                if manifest == manifests[1]:
                    fields.extend(("skills", value) for value in (
                        None, "./missing-skills/", "./README.md", "./core/", "../../tests", str(plugin / "skills"),
                    ))
                for field, value in fields:
                    with self.subTest(manifest=manifest.relative_to(root), field=field):
                        data = json.loads(original)
                        data[field] = value
                        manifest.write_text(json.dumps(data), encoding="utf-8")
                        try:
                            result = validate()
                            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                            self.assertIn("release_coherence_status=fail", result.stdout)
                            if field == "skills":
                                self.assertIn("Codex manifest skills must point to", result.stdout)
                        finally:
                            manifest.write_text(original, encoding="utf-8")
            for path in (
                "adapters/codex/scripts/agy_acp.py",
                "scripts/acp_common.py",
                "scripts/omp_acp.py",
                "scripts/cbc_acp.py",
                "adapters/antigravity/scripts/codex_exec.py",
                "adapters/antigravity/scripts/codex_queue.py",
                "adapters/antigravity/scripts/codex_app_server.py",
                "internal/document-project/scripts/generate_project_document.py",
                "internal/document-project/scripts/document_common.py",
                "internal/document-project/scripts/document_roadmap.py",
                "internal/document-project/scripts/document_context.py",
                "skills/setup-project/scripts/resolve_provider_queries.py",
                "scripts/template_catalog.py",
                "scripts/project_integration.py",
            ):
                script = plugin / path
                original = script.read_bytes()
                try:
                    with self.subTest(path=path, defect="missing"):
                        script.unlink()
                        result = validate()
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn("Required production entrypoint is missing", result.stdout)
                        self.assertIn(script.name, result.stdout)
                    with self.subTest(path=path, defect="invalid syntax"):
                        script.write_bytes(b"def broken(:\n")
                        result = validate()
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn(f"Python entrypoint syntax is invalid: {script.name}", result.stdout)
                finally:
                    script.write_bytes(original)
            skill_roots = sorted(path for path in (plugin / "skills").iterdir() if (path / "SKILL.md").is_file())
            self.assertEqual(32, len(skill_roots))
            assets = (
                "README.md",
                "adapters/antigravity/runtime-adapter.md",
                "adapters/external-agents.md",
                "scripts/omp_readonly_guard.mjs",
                "internal/document-project/assets/project-context.json",
                "skills/setup-project/references/project-skill-evidence.md",
                "skills/setup-agents/assets/sacha-executor.toml",
                "skills/setup-agents/assets/sacha-researcher.toml",
                "skills/setup-agents/assets/sacha-reviewer.toml",
                "skills/setup-agents/assets/agy/sacha-explorer/agent.md",
                "skills/setup-agents/assets/agy/sacha-reviewer/agent.md",
            )
            required = [plugin / path for path in assets]
            required.extend(skill / name for skill in skill_roots for name in ("SKILL.md", "agents/openai.yaml"))
            for entry in required:
                path = entry.relative_to(plugin).as_posix()
                with self.subTest(path=path, defect="missing"):
                    original = entry.read_bytes()
                    try:
                        entry.unlink()
                        result = validate()
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn("Required production entrypoint is missing", result.stdout)
                        self.assertIn(path, result.stdout.replace("\\", "/"))
                    finally:
                        entry.write_bytes(original)

    def test_release_coherence_checks_evolution_versions_only_in_release(self) -> None:
        validator = validate_release_coherence
        version = json.loads(validator.MANIFEST.read_text(encoding="utf-8"))["version"]

        def git(*args: str) -> subprocess.CompletedProcess[str]:
            output = "tag" if args[0] == "cat-file" else "abc123"
            return subprocess.CompletedProcess(args, 0, stdout=output)

        def validate(phase: str) -> tuple[int, str]:
            stdout = io.StringIO()
            argv = ["validate_release_coherence.py", "--version", version, "--phase", phase]
            with mock.patch.object(sys, "argv", argv), redirect_stdout(stdout):
                status = validator.main()
            return status, stdout.getvalue()

        with tempfile.TemporaryDirectory() as root, mock.patch.object(validator, "git", git):
            evolution = Path(root) / "EVOLUTION.md"
            with mock.patch.object(validator, "EVOLUTION", evolution):
                for release_version, source_version, mismatch in (
                    (version, version, None),
                    ("0.0.0", version, "release version"),
                    (version, "0.0.0", "source version"),
                ):
                    with self.subTest(mismatch=mismatch):
                        evolution.write_text(
                            f"- 当前发布版本：`{release_version}`。发布说明。\n"
                            f"- 当前源码版本：`{source_version}`。\n",
                            encoding="utf-8",
                        )
                        candidate, output = validate("candidate")
                        self.assertEqual(0, candidate, output)
                        result, output = validate("release")
                        if mismatch is None:
                            self.assertEqual(0, result, output)
                        else:
                            self.assertEqual(1, result, output)
                            self.assertIn("release_coherence_failures=1", output)
                            self.assertIn(f"EVOLUTION.md {mismatch} does not match --version", output)

                evolution.unlink()
                result, output = validate("release")
                self.assertEqual(1, result, output)
                self.assertIn("EVOLUTION.md cannot be read as UTF-8", output)

    def test_unmapped_production_script_is_rejected(self) -> None:
        for path in ("scripts/new_producer.py", "scripts/new_producer.cjs"):
            with self.subTest(path=path), self.assertRaises(release.ReleaseError):
                release.validation_commands("0.1.0", [path], deltas={path: (None, "new script\n")})

    def test_production_schema_selects_its_direct_test(self) -> None:
        cases = {
            "plugins/sacha-orchestra/internal/document-project/assets/project-context.json": {
                "tests.test_project_context",
            },
            "plugins/sacha-orchestra/internal/document-project/assets/roadmap.json": {
                "tests.test_roadmap_document",
            },
            "plugins/sacha-orchestra/internal/document-project/assets/roadmap.md": {
                "tests.test_roadmap_document",
            },
            "tests/test_project_context.py": {"tests.test_project_context"},
            "tests/test_roadmap_document.py": {"tests.test_roadmap_document"},
            "scripts/validate_skill.py": {"tests.test_skill_validation"},
            "tests/test_skill_validation.py": {"tests.test_skill_validation"},
            "scripts/release.py": {"tests.test_release", "tests.test_skill_validation", "tests.test_cli_contracts"},
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                commands = release.validation_commands(
                    "0.1.0",
                    [path],
                    deltas={path: ("before\n", "after\n")},
                )
                self.assertEqual(expected, unittest_modules(commands))

    def test_additional_production_assets_select_direct_tests(self) -> None:
        cases = {
            "plugins/sacha-orchestra/skills/setup-agents/assets/sacha-executor.toml": {
                "tests.test_setup_agents"
            },
            "plugins/sacha-orchestra/skills/setup-agents/assets/agy/sacha-explorer/agent.md": {
                "tests.test_setup_agents", "tests.test_cbc_acp", "tests.test_omp_acp"
            },
            "plugins/sacha-orchestra/skills/setup-agents/assets/agy/sacha-reviewer/agent.md": {
                "tests.test_setup_agents", "tests.test_cbc_acp", "tests.test_omp_acp"
            },
            "plugins/sacha-orchestra/internal/document-project/assets/change-archive.md": {
                "tests.test_document_project"
            },
            "plugins/sacha-orchestra/internal/document-project/assets/system-guide.md": {
                "tests.test_document_project"
            },
            "plugins/sacha-orchestra/internal/document-project/scripts/generate_project_document.py": {
                "tests.test_document_project",
                "tests.test_roadmap_document",
                "tests.test_project_context",
            },
            "plugins/sacha-orchestra/scripts/template_catalog.py": {
                "tests.test_setup_project",
                "tests.test_document_project",
                "tests.test_roadmap_document",
            },
            "plugins/sacha-orchestra/scripts/project_integration.py": {
                "tests.test_setup_project",
                "tests.test_document_project",
                "tests.test_roadmap_document",
                "tests.test_project_context",
                "tests.test_skill_loading",
            },
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                commands = release.validation_commands(
                    "0.1.0", [path], deltas={path: ("before\n", "after\n")}
                )
                self.assertEqual(unittest_modules(commands), expected)

    def test_setup_project_modules_select_both_setup_and_skill_loading_tests(self) -> None:
        for name in (
            "generate_project_integration.py", "integration_config.py", "integration_discovery.py",
            "skill_assessment.py", "agents_block.py", "resolve_provider_queries.py",
        ):
            with self.subTest(module=name):
                path = "plugins/sacha-orchestra/skills/setup-project/scripts/" + name
                self.assertEqual(
                    ["tests.test_setup_project", "tests.test_skill_loading"],
                    release.narrow_test_modules([path], set()),
                )

    def test_codex_external_acp_helpers_have_release_tests(self) -> None:
        adapter = SCRIPT.parents[1] / "plugins" / "sacha-orchestra" / "adapters" / "codex"
        self.assertTrue((adapter / "runtime-adapter.md").is_file())
        executable_helpers = [
            path.relative_to(adapter).as_posix()
            for path in adapter.rglob("*")
            if path.is_file() and path.suffix in {".js", ".mjs", ".cjs", ".py", ".ps1"}
        ]
        self.assertEqual(sorted(executable_helpers), ["scripts/agy_acp.py"])
        helper = "plugins/sacha-orchestra/adapters/codex/scripts/agy_acp.py"
        self.assertEqual(release.narrow_test_modules([helper], set()), ["tests.test_agy_acp", "tests.test_cli_contracts"])
        helper = "plugins/sacha-orchestra/scripts/acp_common.py"
        self.assertEqual(
            release.narrow_test_modules([helper], set()),
            ["tests.test_agy_acp", "tests.test_cbc_acp", "tests.test_cli_contracts", "tests.test_codex_app_server", "tests.test_codex_exec", "tests.test_codex_queue", "tests.test_omp_acp"],
        )
        helper = "plugins/sacha-orchestra/scripts/omp_acp.py"
        self.assertEqual(release.narrow_test_modules([helper], set()), ["tests.test_cli_contracts", "tests.test_omp_acp"])
        helper = "plugins/sacha-orchestra/scripts/omp_readonly_guard.mjs"
        self.assertEqual(release.narrow_test_modules([helper], set()), ["tests.test_cli_contracts", "tests.test_omp_acp"])
        helper = "plugins/sacha-orchestra/scripts/cbc_acp.py"
        self.assertEqual(release.narrow_test_modules([helper], set()), ["tests.test_cbc_acp", "tests.test_cli_contracts"])
        path = "plugins/sacha-orchestra/adapters/codex/runtime-adapter.md"
        commands = release.validation_commands(
            "0.1.0", [path], deltas={path: ("before\n", "after\n")}
        )
        self.assertEqual(unittest_modules(commands), set())

    def test_antigravity_codex_helpers_have_release_tests(self) -> None:
        adapter = SCRIPT.parents[1] / "plugins" / "sacha-orchestra" / "adapters" / "antigravity"
        helper = adapter / "scripts" / "codex_exec.py"
        self.assertTrue(helper.is_file())
        path = "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_exec.py"
        self.assertEqual(
            release.narrow_test_modules([path], set()), ["tests.test_cli_contracts", "tests.test_codex_exec", "tests.test_codex_queue"],
        )
        helper = adapter / "scripts" / "codex_queue.py"
        self.assertTrue(helper.is_file())
        path = "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_queue.py"
        self.assertEqual(release.narrow_test_modules([path], set()), ["tests.test_cli_contracts", "tests.test_codex_queue"])
        helper = adapter / "scripts" / "codex_app_server.py"
        self.assertTrue(helper.is_file())
        path = "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_app_server.py"
        self.assertEqual(release.narrow_test_modules([path], set()), ["tests.test_codex_app_server"])

    def test_shared_project_test_support_selects_all_consumers(self) -> None:
        path = "tests/project_test_support.py"
        commands = release.validation_commands(
            "0.1.0",
            [path],
            deltas={path: ("before\n", "after\n")},
        )
        self.assertEqual(
            unittest_modules(commands),
            {
                "tests.test_setup_project",
                "tests.test_document_project",
                "tests.test_roadmap_document",
                "tests.test_project_context",
                "tests.test_skill_loading",
            },
        )

    def test_runtime_scenario_paths_select_direct_tests(self) -> None:
        paths = [
            "tests/test_runtime_scenario_verifiers.py",
            "tests/runtime-scenarios/packs/explore-shared-context-loop/fixture/verify.py",
            "tests/runtime-scenarios/packs/using-sacha-spec-intake/fixture/verify.py",
            "tests/runtime-scenarios/packs/roadmap-self-contained-document/fixture/verify.py",
            "tests/runtime-scenarios/packs/roadmap-spec-task-handoff/fixture/verify.py",
            "tests/runtime-scenarios/packs/reviewer-semantic-chain/fixture/baseline/cli.py",
        ]
        commands = release.validation_commands(
            "0.11.10",
            paths,
            deltas={path: (None, "candidate\n") for path in paths},
        )
        self.assertEqual(
            unittest_modules(commands),
            {"tests.test_runtime_scenario_verifiers"},
        )

    def test_real_staged_deletion_does_not_select_deleted_test_or_unknown_producer(self) -> None:
        removed = {
            "scripts/removed_producer.py",
            "tests/test_setup_agents.py",
            "tests/test_roadmap_document.py",
            "tests/test_project_context.py",
            "tests/test_skill_validation.py",
        }
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            self.git(root, "config", "user.name", "Release Test")
            self.git(root, "config", "user.email", "release-test@example.invalid")
            for path in sorted(removed):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("tracked\n", encoding="utf-8")
            self.git(root, "add", ".")
            self.git(root, "commit", "-m", "base")
            for path in sorted(removed):
                (root / path).unlink()
            self.git(root, "add", "-u")
            with mock.patch.object(release, "ROOT", root):
                staged = release.require_staged_candidate(sorted(removed))
                deleted = release.staged_deleted_paths()
                deltas = release.staged_deltas(staged)
                commands = release.validation_commands(
                    "0.1.0", staged, root=root, deltas=deltas, deleted_paths=deleted
                )
            self.assertEqual(removed, deleted)
            self.assertEqual(unittest_modules(commands), set())
            with_dependencies = [
                *staged,
                "scripts/release.py",
                "plugins/sacha-orchestra/internal/document-project/scripts/generate_project_document.py",
            ]
            self.assertEqual(
                ["tests.test_cli_contracts", "tests.test_document_project", "tests.test_release"],
                release.narrow_test_modules(with_dependencies, deleted),
            )

    def test_unrelated_tracked_working_change_does_not_block_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            (root / "candidate.txt").write_text("base\n", encoding="utf-8")
            (root / "unrelated.txt").write_text("base\n", encoding="utf-8")
            self.git(root, "add", ".")
            self.git(root, "commit", "-m", "base")
            (root / "candidate.txt").write_text("candidate\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            (root / "unrelated.txt").write_text("working\n", encoding="utf-8")
            with mock.patch.object(release, "ROOT", root):
                self.assertEqual(release.require_staged_candidate(["candidate.txt"]), ["candidate.txt"])

    def test_unrelated_staged_change_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            (root / "candidate.txt").write_text("candidate\n", encoding="utf-8")
            (root / "unrelated.txt").write_text("user staged\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt", "unrelated.txt")
            with mock.patch.object(release, "ROOT", root), self.assertRaises(
                release.ReleaseError
            ):
                release.require_staged_candidate(["candidate.txt"])

    def test_candidate_with_unstaged_delta_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            (root / "candidate.txt").write_text("base\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            self.git(root, "commit", "-m", "base")
            (root / "candidate.txt").write_text("staged\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            (root / "candidate.txt").write_text("working\n", encoding="utf-8")
            with mock.patch.object(release, "ROOT", root), self.assertRaises(
                release.ReleaseError
            ):
                release.require_staged_candidate(["candidate.txt"])

    def test_prepare_uses_index_snapshot_and_cleans_temporary_tree(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            (root / "candidate.txt").write_text("candidate\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            (root / "untracked.txt").write_text("pollution\n", encoding="utf-8")
            command = (
                release.current_python(),
                "-c",
                "from pathlib import Path; "
                "assert Path('candidate.txt').read_text() == 'candidate\\n'; "
                "assert not Path('untracked.txt').exists()",
            )
            with mock.patch.object(release, "ROOT", root), mock.patch.object(
                release, "validation_commands", return_value=[command]
            ):
                with redirect_stdout(io.StringIO()):
                    release.prepare("0.1.0", ["candidate.txt"])
            self.assertFalse((root / ".temp").exists())

    def test_prepare_failure_cleans_temporary_tree(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            (root / "candidate.txt").write_text("candidate\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            command = (release.current_python(), "-c", "raise SystemExit(1)")
            with mock.patch.object(release, "ROOT", root), mock.patch.object(
                release, "validation_commands", return_value=[command]
            ), self.assertRaises(release.ReleaseError):
                release.prepare("0.1.0", ["candidate.txt"])
            self.assertFalse((root / ".temp").exists())

    def test_publish_creates_commit_tag_and_atomic_remote_identity(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir, tempfile.TemporaryDirectory() as remote_dir:
            root = Path(root_dir)
            remote = Path(remote_dir)
            self.init_release_repo(root, remote)
            with mock.patch.object(release, "ROOT", root):
                output = io.StringIO()
                with redirect_stdout(output):
                    release.publish("0.1.0", "reused", "release", "origin", ["candidate.txt"])
            payload = json.loads(output.getvalue())
            self.assertRegex(payload["tree"], r"^[0-9a-f]{40}$")
            self.assertGreaterEqual(payload["duration_seconds"], 0)
            self.assertIn("push", payload["timings"])
            self.assertEqual(payload["branch"], "main")
            self.assertEqual(payload["tag"], "v0.1.0")
            self.assertEqual(payload["remote"], "origin")
            self.assertIs(payload["remote_verified"], True)
            head = self.git(root, "rev-parse", "HEAD").stdout.strip()
            tag = self.git(root, "rev-parse", "v0.1.0^{}").stdout.strip()
            remote_head = self.git(root, "ls-remote", "origin", "refs/heads/main").stdout.split()[0]
            remote_tag = self.git(root, "ls-remote", "origin", "refs/tags/v0.1.0^{}").stdout.split()[0]
            self.assertEqual((head, tag, remote_head, remote_tag), (head, head, head, head))

    def test_publish_cli_records_review_not_required(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir, tempfile.TemporaryDirectory() as remote_dir:
            root = Path(root_dir)
            remote = Path(remote_dir)
            self.init_release_repo(root, remote)
            entry = root / "scripts" / "release.py"
            entry.parent.mkdir()
            entry.write_bytes(SCRIPT.read_bytes())
            result = subprocess.run(
                [release.current_python(), "-B", str(entry), "publish",
                 "--version", "0.1.0", "--review", "not-required",
                 "--message", "release", "--candidate-path", "candidate.txt"],
                cwd=root, check=True, capture_output=True, text=True, encoding="utf-8",
            )
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "pass")
            self.assertEqual(payload["review"], "not-required")
            self.assertIs(payload["remote_verified"], True)
            head = self.git(root, "rev-parse", "HEAD").stdout.strip()
            tag = self.git(root, "rev-parse", "v0.1.0^{}").stdout.strip()
            remote_head = self.git(root, "ls-remote", "origin", "refs/heads/main").stdout.split()[0]
            remote_tag = self.git(root, "ls-remote", "origin", "refs/tags/v0.1.0^{}").stdout.split()[0]
            self.assertEqual((payload["commit"], tag, remote_head, remote_tag), (head, head, head, head))

    def test_publish_preserves_unrelated_working_change(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir, tempfile.TemporaryDirectory() as remote_dir:
            root = Path(root_dir)
            remote = Path(remote_dir)
            self.init_release_repo(root, remote)
            (root / "unrelated.txt").write_text("base\n", encoding="utf-8")
            self.git(root, "add", "unrelated.txt")
            self.git(root, "commit", "-m", "add unrelated")
            self.git(root, "push", "origin", "main")
            (root / "candidate.txt").write_text("release two\n", encoding="utf-8")
            self.git(root, "add", "candidate.txt")
            (root / "unrelated.txt").write_text("working\n", encoding="utf-8")
            with mock.patch.object(release, "ROOT", root), redirect_stdout(io.StringIO()):
                release.publish("0.1.0", "reused", "release", "origin", ["candidate.txt"])
            committed = self.git(root, "show", "HEAD:unrelated.txt").stdout
            self.assertEqual(committed, "base\n")
            self.assertEqual((root / "unrelated.txt").read_text(encoding="utf-8"), "working\n")
            self.assertIn("unrelated.txt", self.git(root, "diff", "--name-only").stdout.splitlines())

    def test_publish_stops_before_commit_when_candidate_validation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir, tempfile.TemporaryDirectory() as remote_dir:
            root = Path(root_dir)
            remote = Path(remote_dir)
            self.init_release_repo(root, remote, validator_exit=1)
            before = self.git(root, "rev-parse", "HEAD").stdout.strip()
            with mock.patch.object(release, "ROOT", root), self.assertRaises(release.ReleaseError):
                release.publish("0.1.0", "accepted", "release", "origin", ["candidate.txt"])
            self.assertEqual(self.git(root, "rev-parse", "HEAD").stdout.strip(), before)
            self.assertEqual(self.git(root, "tag", "--list", "v0.1.0").stdout.strip(), "")

    def test_install_checks_list_and_source_cache_parity(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir, tempfile.TemporaryDirectory() as cache_dir:
            root = Path(root_dir)
            plugin = root / "plugins" / "sacha-orchestra"
            marketplace = root / ".agents" / "plugins" / "marketplace.json"
            plugin.mkdir(parents=True)
            marketplace.parent.mkdir(parents=True)
            marketplace.write_text('{"name": "sacha"}', encoding="utf-8")
            (plugin / "plugin.txt").write_text("same", encoding="utf-8")
            cache = Path(cache_dir)
            (cache / "plugin.txt").write_text("same", encoding="utf-8")
            responses = [
                subprocess.CompletedProcess(
                    [],
                    0,
                    json.dumps({"version": "0.1.0", "installedPath": str(cache)}),
                    "",
                ),
                subprocess.CompletedProcess(
                    [], 0, "sacha-orchestra@sacha  installed, enabled  0.1.0  path\n", ""
                ),
            ]
            with mock.patch.object(release, "ROOT", root), mock.patch.object(
                release, "PLUGIN", plugin
            ), mock.patch.object(
                release, "codex_cli", return_value="codex.cmd"
            ), mock.patch.object(
                release, "run", side_effect=responses
            ):
                output = io.StringIO()
                with redirect_stdout(output):
                    release.install("0.1.0")
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["status"], "pass")
            self.assertEqual(payload["files"], 1)

    def test_install_access_denied_stops_without_cache_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            marketplace = root / ".agents" / "plugins" / "marketplace.json"
            marketplace.parent.mkdir(parents=True)
            marketplace.write_text('{"name": "sacha"}', encoding="utf-8")
            responses = [
                release.ReleaseError("命令失败：拒绝访问。 (os error 5)"),
            ]
            with mock.patch.object(release, "ROOT", root), mock.patch.object(
                release, "codex_cli", return_value="codex.cmd"
            ), mock.patch.object(release, "run", side_effect=responses):
                with self.assertRaises(release.ReleaseError):
                    release.install("0.1.0")

    def test_install_rejects_invalid_marketplace_before_installing(self) -> None:
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            marketplace = root / ".agents" / "plugins" / "marketplace.json"
            marketplace.parent.mkdir(parents=True)
            marketplace.write_text('{"name": "team;invalid"}', encoding="utf-8")
            with mock.patch.object(release, "ROOT", root), mock.patch.object(
                release, "codex_cli", return_value="codex.cmd"
            ), mock.patch.object(release, "run") as run:
                with self.assertRaisesRegex(release.ReleaseError, "市场清单 name"):
                    release.install("0.1.0")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
