from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock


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

    def test_skill_body_only_skips_structure_validators(self) -> None:
        path = "plugins/sacha-orchestra/skills/executor/SKILL.md"
        before = "---\nname: executor\ndescription: use\n---\nold body\n"
        after = "---\nname: executor\ndescription: use\n---\nnew body\n"
        commands = release.validation_commands("0.1.0", [path], deltas={path: (before, after)})
        self.assertEqual(unittest_modules(commands), set())
        self.assertEqual(
            validation_scripts(commands), ["tests/validate_release_coherence.py"]
        )

    def test_skill_frontmatter_change_runs_only_skill_validator(self) -> None:
        path = "plugins/sacha-orchestra/skills/executor/SKILL.md"
        before = "---\nname: executor\ndescription: old\n---\nbody\n"
        after = "---\nname: executor\ndescription: old\ndisable-model-invocation: true\n---\nbody\n"
        commands = release.validation_commands("0.1.0", [path], deltas={path: (before, after)})
        self.assertEqual(validation_scripts(commands)[-1], "scripts/validate_skill.py")
        self.assertEqual(len(validation_scripts(commands)), 2)

    def test_new_malformed_skill_is_selected_for_validation(self) -> None:
        path = "plugins/sacha-orchestra/skills/stub/SKILL.md"
        commands = release.validation_commands(
            "0.1.0", [path], deltas={path: (None, "# No frontmatter\n")}
        )
        self.assertEqual(validation_scripts(commands)[-1], "scripts/validate_skill.py")

    def test_project_skill_metadata_runs_only_skill_validator(self) -> None:
        paths = (
            ".agents/skills/sacha-doc-governance/SKILL.md",
            ".agents/skills/sacha-doc-governance/agents/openai.yaml",
        )
        deltas = {
            paths[0]: (None, "---\nname: sacha-doc-governance\ndescription: use\n---\nbody\n"),
            paths[1]: (None, "interface: {}\n"),
        }
        commands = release.validation_commands("0.1.0", list(paths), deltas=deltas)
        self.assertEqual(validation_scripts(commands)[-1], "scripts/validate_skill.py")
        self.assertEqual(Path(commands[-1][-1]).parts[-3:], (".agents", "skills", "sacha-doc-governance"))
        self.assertEqual(len(validation_scripts(commands)), 2)

    def test_deleted_skill_metadata_does_not_validate_absent_root(self) -> None:
        path = "plugins/sacha-orchestra/skills/clarify/SKILL.md"
        icon = "plugins/sacha-orchestra/skills/clarify/assets/icon.svg"
        before = "---\nname: clarify\ndescription: old\n---\nbody\n"
        commands = release.validation_commands(
            "0.1.0",
            [path, icon],
            deltas={path: (before, None), icon: ("<svg/>", None)},
            deleted_paths={path, icon},
        )
        self.assertEqual(validation_scripts(commands), ["tests/validate_release_coherence.py"])

    def test_deleted_skill_asset_skips_roots_without_a_remaining_skill(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = ".agents/skills/example"
            entrypoint = f"{skill}/SKILL.md"
            icon = f"{skill}/assets/icon.svg"
            (root / skill).mkdir(parents=True)
            for staged, deltas in (
                ([icon], {icon: ("<svg/>", None)}),
                ([icon, entrypoint], {icon: ("<svg/>", None), entrypoint: (None, None)}),
            ):
                with self.subTest(staged=staged):
                    if entrypoint in deltas:
                        (root / entrypoint).write_bytes(b"\xff")
                    commands = release.validation_commands(
                        "0.1.0", staged, root=root, deltas=deltas, deleted_paths={icon}
                    )
                    self.assertEqual(validation_scripts(commands), ["tests/validate_release_coherence.py"])

    def test_prepare_checks_deleted_and_moved_skill_icons_in_the_index(self) -> None:
        cases = (
            ("delete", "plugins/sacha-orchestra/skills/example", "图标.svg"),
            ("delete", ".agents/skills/example", "icon.png"),
            ("rename_inside", "plugins/sacha-orchestra/skills/example", "icon.svg"),
            ("rename_outside", ".agents/skills/example", "icon.png"),
            ("modify", "plugins/sacha-orchestra/skills/example", "icon.png"),
            ("add", "plugins/sacha-orchestra/skills/example", "icon.png"),
        )
        for action, skill, filename in cases:
            with self.subTest(action=action, skill=skill, filename=filename), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self.git(root, "init", "-b", "main")
                self.git(root, "config", "user.name", "Release Test")
                self.git(root, "config", "user.email", "release-test@example.invalid")
                self.git(root, "config", "diff.renames", "true")
                (root / "scripts").mkdir()
                shutil.copyfile(SCRIPT.with_name("validate_skill.py"), root / "scripts" / "validate_skill.py")
                (root / "tests").mkdir()
                (root / "tests/validate_release_coherence.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
                (root / skill / "agents").mkdir(parents=True)
                (root / skill / "assets").mkdir()
                (root / skill / "SKILL.md").write_text(
                    "---\nname: example\ndescription: Example\n---\n# Instructions\n", encoding="utf-8"
                )
                (root / skill / "agents/openai.yaml").write_text(
                    "interface:\n  display_name: Example\n  short_description: A useful skill\n"
                    f"  icon_small: assets/{filename}\n", encoding="utf-8"
                )
                old_path = f"{skill}/assets/{filename}"
                icon_data = b"\x89PNG\r\n\x1a\n\xff" if filename.endswith(".png") else b"<svg/>"
                (root / old_path).write_bytes(icon_data)
                self.git(root, "add", ".")
                self.git(root, "commit", "-m", "base")

                candidate = old_path
                if action == "delete":
                    (root / old_path).unlink()
                elif action == "rename_inside":
                    candidate = f"{skill}/assets/renamed-{filename}"
                    self.git(root, "mv", "--", old_path, candidate)
                elif action == "rename_outside":
                    candidate = f"exported-{filename}"
                    (root / old_path).rename(root / candidate)
                elif action == "modify":
                    (root / old_path).write_bytes(icon_data + b"\xff")
                else:
                    candidate = f"{skill}/assets/new-{filename}"
                    (root / candidate).write_bytes(icon_data)
                self.git(root, "add", "-A")
                names = self.git(root, "diff", "--cached", "--name-only", "-z").stdout.split("\0")
                self.assertEqual(names, [candidate, ""])

                removed = action not in {"modify", "add"}
                with mock.patch.object(release, "ROOT", root):
                    self.assertEqual(release.staged_deleted_paths(), {old_path} if removed else set())
                    if filename.endswith(".png"):
                        self.assertIsNone(release.staged_text(candidate, ""))
                    if removed:
                        with self.assertRaises(release.ReleaseError) as error:
                            release.prepare("0.1.0", [candidate])
                        self.assertIn("scripts/validate_skill.py", str(error.exception))
                        self.assertIn("interface.icon_small must point to an existing file", str(error.exception))
                    else:
                        output = io.StringIO()
                        with redirect_stdout(output):
                            release.prepare("0.1.0", [candidate])
                        validations = json.loads(output.getvalue())["validation"]
                        self.assertEqual([item["command"][2] for item in validations], ["tests/validate_release_coherence.py"])
                self.assertFalse((root / ".temp").exists())

    def test_release_skill_validation_accepts_antigravity_switch_and_rejects_bad_metadata(self) -> None:
        relative = Path("plugins/sacha-orchestra/skills/sacha-test/SKILL.md")
        before = "---\nname: sacha-test\ndescription: Example\n---\n# Instructions\n"
        path = relative.as_posix()
        cases = (
            ("disable-model-invocation: true\n", None),
            ("disable-model-invocation: 'true'\n", "must be the YAML boolean true"),
            ("disable-model-invocation: yes\n", "must be the YAML boolean true"),
            ("disable-model-invocation: false\n", "must be the YAML boolean true"),
            ("disable-model-invocations: true\n", "unknown frontmatter keys"),
            ("name: sacha-test\n", "duplicate frontmatter keys"),
            ("metadata: [\n", "expected"),
        )
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            skill = root / relative
            skill.parent.mkdir(parents=True)
            (root / "scripts").mkdir()
            shutil.copyfile(SCRIPT.with_name("validate_skill.py"), root / "scripts" / "validate_skill.py")

            for field, expected_error in cases:
                with self.subTest(field=field):
                    after = before.replace("description: Example\n", f"description: Example\n{field}")
                    skill.write_text(after, encoding="utf-8")
                    command = release.validation_commands(
                        "0.1.0", [path], root=root, deltas={path: (before, after)}
                    )[-1]
                    result = subprocess.run(command, cwd=root, capture_output=True, encoding="utf-8")
                    if expected_error is None:
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    else:
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn(expected_error, result.stdout)

    def test_skill_validator_checks_openai_yaml_and_bidirectional_policy(self) -> None:
        interface = "interface:\n  display_name: Example\n  short_description: A useful skill\n"
        opt_out = "policy:\n  allow_implicit_invocation: false\n"
        cases = (
            (False, interface, None),
            (False, interface + "policy: {}\n", None),
            (False, interface + "policy:\n  allow_implicit_invocation: true\n", None),
            (True, interface + opt_out, None),
            (False, "[]\n", "root must be a mapping"),
            (False, "{}\n", "interface must be a mapping"),
            (False, "interface: []\n", "interface must be a mapping"),
            (False, "interface:\n  short_description: Example\n", "interface.display_name"),
            (False, interface.replace("Example", "'  '"), "interface.display_name"),
            (False, interface.replace("Example", "42"), "interface.display_name"),
            (False, "interface:\n  display_name: Example\n", "interface.short_description"),
            (False, interface.replace("A useful skill", "''"), "interface.short_description"),
            (False, interface.replace("A useful skill", "false"), "interface.short_description"),
            (False, interface + "policy: null\n", "policy must be a mapping"),
            (False, interface + "policy: []\n", "policy must be a mapping"),
            (False, interface + opt_out.replace("false", "'false'"), "must be a boolean"),
            (False, interface + opt_out.replace("false", "0"), "must be a boolean"),
            (True, interface, "must agree"),
            (True, interface + "policy: {}\n", "must agree"),
            (True, interface + opt_out.replace("false", "true"), "must agree"),
            (False, interface + opt_out, "must agree"),
            (False, interface + interface, "duplicate YAML keys"),
            (False, interface.replace("  display_name:", "  display_name: Earlier\n  display_name:"), "duplicate YAML keys"),
            (True, interface + opt_out + "  allow_implicit_invocation: false\n", "duplicate YAML keys"),
            (False, interface + "extra: !!python/object:builtins.object {}\n", "could not determine a constructor"),
            (False, "interface: [\n", "expected"),
        )
        with tempfile.TemporaryDirectory() as temp:
            skill = Path(temp) / "example"
            (skill / "agents").mkdir(parents=True)
            for disabled, metadata, error in cases:
                with self.subTest(disabled=disabled, metadata=metadata):
                    (skill / "SKILL.md").write_text(
                        "---\nname: example\ndescription: Example\n"
                        + ("disable-model-invocation: true\n" if disabled else "")
                        + "---\n# Instructions\n", encoding="utf-8",
                    )
                    (skill / "agents/openai.yaml").write_text(metadata, encoding="utf-8")
                    result = subprocess.run(
                        [release.sys.executable, "-B", str(SCRIPT.with_name("validate_skill.py")), str(skill)],
                        capture_output=True, encoding="utf-8", check=False,
                    )
                    self.assertEqual(0 if error is None else 1, result.returncode, result.stdout + result.stderr)
                    if error is not None:
                        self.assertIn(error, result.stdout)

    def test_skill_validator_checks_optional_icon_paths(self) -> None:
        interface = "interface:\n  display_name: Example\n  short_description: A useful skill\n"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = root / "example"
            (skill / "agents").mkdir(parents=True)
            (skill / "assets").mkdir()
            (skill / "SKILL.md").write_text("---\nname: example\ndescription: Example\n---\n# Instructions\n",
                                            encoding="utf-8")
            metadata = skill / "agents/openai.yaml"
            icon = skill / "assets/icon.svg"
            icon.write_text("<svg/>", encoding="utf-8")
            (root / "outside.svg").write_text("<svg/>", encoding="utf-8")

            def validate(icons: str) -> subprocess.CompletedProcess[str]:
                metadata.write_text(interface + icons, encoding="utf-8")
                return subprocess.run(
                    [release.current_python(), "-B", str(SCRIPT.with_name("validate_skill.py")), str(skill)],
                    capture_output=True, encoding="utf-8", check=False,
                )

            result = validate('  icon_small: "./assets/icon.svg"\n  icon_large: "assets/icon.svg"\n')
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            cases = (
                ("assets/missing.svg", "existing file"),
                ("assets", "existing file"),
                (str(icon), "relative path"),
                (r"C:\assets\icon.svg", "relative path"),
                ("../outside.svg", "inside the skill directory"),
                (".", "inside the skill directory"),
                ("  ", "non-empty string"),
                (42, "non-empty string"),
            )
            for key in ("icon_small", "icon_large"):
                for value, error in cases:
                    with self.subTest(key=key, value=value):
                        result = validate(f"  {key}: {json.dumps(value)}\n")
                        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                        self.assertIn(f"interface.{key}", result.stdout)
                        self.assertIn(error, result.stdout)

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
                "scripts/cbc_acp.py",
                "adapters/antigravity/scripts/codex_exec.py",
                "adapters/antigravity/scripts/codex_queue.py",
                "internal/document-project/scripts/generate_project_document.py",
                "skills/setup-project/scripts/resolve_provider_queries.py",
                "scripts/template_catalog.py",
                "scripts/project_integration.py",
                "scripts/project_integration_legacy.py",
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
            self.assertEqual(13, len(skill_roots))
            assets = (
                "README.md",
                "adapters/antigravity/runtime-adapter.md",
                "adapters/external-agents.md",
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

    def test_unmapped_production_script_is_rejected(self) -> None:
        for path in ("scripts/new_producer.py", "scripts/new_producer.cjs"):
            with self.subTest(path=path), self.assertRaises(release.ReleaseError):
                release.validation_commands("0.1.0", [path], deltas={path: (None, "new script\n")})

    def test_production_schema_selects_its_direct_test(self) -> None:
        paths = [
            "plugins/sacha-orchestra/internal/document-project/assets/project-context.json",
            "plugins/sacha-orchestra/internal/document-project/assets/roadmap.json",
            "plugins/sacha-orchestra/internal/document-project/assets/roadmap.md",
        ]
        for path in paths:
            with self.subTest(path=path):
                commands = release.validation_commands(
                    "0.1.0",
                    [path],
                    deltas={path: ("before\n", "after\n")},
                )
                self.assertIn("tests.test_document_project", unittest_modules(commands))

    def test_additional_production_assets_select_direct_tests(self) -> None:
        cases = {
            "plugins/sacha-orchestra/skills/setup-agents/assets/sacha-executor.toml": {
                "tests.test_setup_agents"
            },
            "plugins/sacha-orchestra/skills/setup-agents/assets/agy/sacha-explorer/agent.md": {
                "tests.test_setup_agents", "tests.test_cbc_acp"
            },
            "plugins/sacha-orchestra/skills/setup-agents/assets/agy/sacha-reviewer/agent.md": {
                "tests.test_setup_agents", "tests.test_cbc_acp"
            },
            "plugins/sacha-orchestra/internal/document-project/assets/change-archive.md": {
                "tests.test_document_project"
            },
            "plugins/sacha-orchestra/internal/document-project/assets/system-guide.md": {
                "tests.test_document_project"
            },
            "plugins/sacha-orchestra/scripts/template_catalog.py": {
                "tests.test_setup_project",
                "tests.test_document_project",
            },
            "plugins/sacha-orchestra/scripts/project_integration.py": {
                "tests.test_setup_project",
                "tests.test_document_project",
                "tests.test_skill_loading",
            },
            "plugins/sacha-orchestra/scripts/project_integration_legacy.py": {
                "tests.test_setup_project",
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
            ["tests.test_agy_acp", "tests.test_cbc_acp", "tests.test_cli_contracts", "tests.test_codex_exec", "tests.test_codex_queue"],
        )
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

    def test_shared_project_test_support_selects_both_consumers(self) -> None:
        path = "tests/project_test_support.py"
        commands = release.validation_commands(
            "0.1.0",
            [path],
            deltas={path: ("before\n", "after\n")},
        )
        self.assertEqual(
            unittest_modules(commands),
            {"tests.test_setup_project", "tests.test_document_project", "tests.test_skill_loading"},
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
        deleted_producer = "scripts/removed_producer.py"
        direct_test = "tests/test_setup_agents.py"
        with tempfile.TemporaryDirectory() as root_dir:
            root = Path(root_dir)
            self.git(root, "init", "-b", "main")
            self.git(root, "config", "user.name", "Release Test")
            self.git(root, "config", "user.email", "release-test@example.invalid")
            for path in (deleted_producer, direct_test):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("tracked\n", encoding="utf-8")
            self.git(root, "add", ".")
            self.git(root, "commit", "-m", "base")
            (root / deleted_producer).unlink()
            (root / direct_test).unlink()
            self.git(root, "add", "-u")
            with mock.patch.object(release, "ROOT", root):
                staged = release.require_staged_candidate([deleted_producer, direct_test])
                deleted = release.staged_deleted_paths()
                deltas = release.staged_deltas(staged)
                commands = release.validation_commands(
                    "0.1.0", staged, root=root, deltas=deltas, deleted_paths=deleted
                )
            self.assertEqual(deleted, {deleted_producer, direct_test})
            self.assertEqual(unittest_modules(commands), set())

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
