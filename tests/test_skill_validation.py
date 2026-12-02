"""Skill metadata validation and release selection tests."""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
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


class SkillValidationTests(unittest.TestCase):
    def git(self, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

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
