"""Behavior tests for the setup-project production entrypoint."""

import json
import shutil
import subprocess
import sys
from unittest import mock

if __package__:
    from .project_test_support import ProjectTestCase, SETUP_SCRIPT, digest, generator
else:
    from project_test_support import ProjectTestCase, SETUP_SCRIPT, digest, generator


class SetupProjectTests(ProjectTestCase):
    def test_isolated_cli_imports_only_copied_plugin_modules(self) -> None:
        plugin = SETUP_SCRIPT.parents[3]
        copied = self.root / "copied-plugin"
        sources = [plugin / "scripts/project_integration.py", *SETUP_SCRIPT.parent.glob("*.py")]
        for source in sources:
            target = copied / source.relative_to(plugin)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "integration_config.py").write_text("raise RuntimeError('cwd import')\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(copied / SETUP_SCRIPT.relative_to(plugin)), "--help"],
            cwd=outside, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("--project-skill-evidence-file", result.stdout)

    def test_render_agents_block_injects_project_rules(self) -> None:
        base = generator.render_agents_block()
        self.assertIn(b"`using-sacha`", base)
        self.assertNotIn(b"sacha-orchestra:using-sacha", base)
        self.assertNotIn(b"../../core/interaction.md", base)
        rules = "## 测试规则\n- 规则A\n- 规则B".encode("utf-8")
        with_rules = generator.render_agents_block(
            {"test-provider:project-rules": rules},
        )
        self.assertIn(b"BEGIN SACHA PROJECT RULES: test-provider:project-rules", with_rules)
        self.assertNotIn(generator.PROJECT_RULES_HASH.encode("utf-8"), with_rules)
        self.assertTrue(with_rules.endswith(generator.AGENTS_END.encode("utf-8")))
        self.assertEqual(generator.render_agents_block(None), base)
        self.assertNotEqual(with_rules, base)
        with self.assertRaises(generator.SetupError):
            generator.render_agents_block(
                    {"test-provider:project-rules": generator.AGENTS_END.encode("utf-8")},
            )
        tampered = with_rules.replace(b"- \xe8\xa7\x84\xe5\x88\x99A", b"- \xe8\xa7\x84\xe5\x88\x99X")
        self.assertEqual(
            rules.replace(b"- \xe8\xa7\x84\xe5\x88\x99A", b"- \xe8\xa7\x84\xe5\x88\x99X"),
            generator._extract_project_rules(tampered)["test-provider:project-rules"],
        )

    def test_project_rules_cli_requires_canonical_asset_path(self) -> None:
        canonical = self.root / "plugin" / "skills" / "project-rules" / "assets" / "project-rules.md"
        canonical.parent.mkdir(parents=True)
        canonical.write_text("# Rules\n", encoding="utf-8")
        sources = generator._read_project_rules_sources([
            f"test-provider:project-rules::{canonical}"
        ])
        self.assertEqual("test-provider:project-rules", sources[0][0])
        with self.assertRaises(generator.SetupError):
            generator._read_project_rules_sources([
                f"test-provider:other-rules::{canonical}"
            ])
        loose = self.root / "project-rules.md"
        loose.write_text("# Loose\n", encoding="utf-8")
        with self.assertRaises(generator.SetupError):
            generator._read_project_rules_sources([
                f"test-provider:project-rules::{loose}"
            ])

    def test_project_rules_are_reconciled_by_canonical_provider(self) -> None:
        project = self.create_project("project-rules-reconcile")
        unity_rules = "# Unity discipline\n- Unity rule".encode("utf-8")
        engine_rules = "# Engine discipline\n- Engine rule".encode("utf-8")

        first = self.apply_setup(self.config(
            project,
            project_rules_sources=(("cgame-unity:project-rules", unity_rules),),
        ))
        self.assertEqual(["cgame-unity:project-rules"], first["project_rules_reconciliation"]["add"])

        agents = project / "AGENTS.md"
        preserved = generator.run_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
        ))
        self.assertEqual("unchanged", preserved["agents_block"]["action"])
        self.assertEqual(["cgame-unity:project-rules"], preserved["project_rules_reconciliation"]["keep"])

        merged = self.apply_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
            project_rules_sources=(("cgame-engine:project-rules", engine_rules),),
        ))
        self.assertEqual(["cgame-engine:project-rules"], merged["project_rules_reconciliation"]["add"])
        self.assertEqual(
            {"cgame-unity:project-rules": unity_rules, "cgame-engine:project-rules": engine_rules},
            generator._extract_project_rules(agents.read_bytes()),
        )
        text = agents.read_text(encoding="utf-8")
        self.assertEqual(1, text.count(generator.AGENTS_BEGIN))
        self.assertEqual(1, text.count(generator.AGENTS_END))

        removed = self.apply_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
            remove_project_rules_skills=("cgame-engine:project-rules",),
        ))
        self.assertEqual(["cgame-engine:project-rules"], removed["project_rules_reconciliation"]["remove"])
        self.assertEqual({"cgame-unity:project-rules": unity_rules}, generator._extract_project_rules(agents.read_bytes()))

    def test_legacy_project_rules_require_explicit_attribution(self) -> None:
        project = self.create_project("legacy-project-rules")
        agents = project / "AGENTS.md"
        agents.write_text(
            f"{generator.AGENTS_BEGIN}\n"
            "## Sacha Orchestra 接入\n\n"
            f"{generator.LEGACY_PROJECT_RULES_HEADING}\n\n"
            "# Legacy rules\n- keep only after attribution\n"
            f"{generator.AGENTS_END}\n",
            encoding="utf-8",
        )
        refused = generator.run_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
        ))
        self.assertEqual("refused", refused["status"])

        no_asset = generator.run_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
            replace_legacy_project_rules=True,
        ))
        self.assertEqual("refused", no_asset["status"])

        migrated = self.apply_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
            project_rules_sources=((
                "cgame-unity:project-rules",
                b"# Current rules\n- attributed",
            ),),
            replace_legacy_project_rules=True,
        ))
        self.assertEqual("committed", migrated["transaction"])
        text = agents.read_text(encoding="utf-8")

    def test_project_rules_legacy_source_hash_is_removed_on_refresh(self) -> None:
        project = self.create_project("legacy-hashed-project-rules")
        rules = b"# Current rules\n- attributed"
        self.apply_setup(self.config(
            project, project_rules_sources=(("cgame-unity:project-rules", rules),),
        ))
        rendered = generator.render_agents_block(
            {"cgame-unity:project-rules": rules},
        )
        hash_line = (
            f"{generator.PROJECT_RULES_HASH}{generator.sha256_bytes(rules)} -->\n"
        ).encode("utf-8")
        begin_line = (
            f"{generator.PROJECT_RULES_BEGIN}cgame-unity:project-rules -->\n"
        ).encode("utf-8")
        agents = project / "AGENTS.md"
        agents.write_bytes(rendered.replace(begin_line, begin_line + hash_line, 1))

        refreshed = self.apply_setup(self.config(
            project,
            expected_agents_sha256=digest(agents),
        ))
        self.assertEqual("committed", refreshed["transaction"])
        self.assertNotIn(generator.PROJECT_RULES_HASH.encode("utf-8"), agents.read_bytes())
        self.assertIn(rules, agents.read_bytes())

    def test_dry_run_commit_and_idempotent_rerun(self) -> None:
        project = self.create_project("basic")

        dry_run = generator.run_setup(self.config(project))
        self.assertEqual("dry_run", dry_run["transaction"])
        for section in ("project_config", "agents_block"):
            self.assertNotIn("preimage_sha256", dry_run[section])
            self.assertNotIn("generated_sha256", dry_run[section])
        for target in dry_run["targets"].values():
            self.assertNotIn("generated_sha256", target)
            self.assertNotIn("current_sha256", target)
        self.assertEqual([], list(project.iterdir()))

        committed = generator.run_setup(
            self.config(project),
            write=True,
        )
        self.assertEqual("committed", committed["transaction"])
        self.assertTrue((project / generator.PROJECT_CONFIG).is_file())
        self.assertTrue((project / "AGENTS.md").is_file())
        self.assertFalse((project / "docs" / "plans").exists())

        repeated = generator.run_setup(
            self.config(
                project,
                expected_agents_sha256=digest(project / "AGENTS.md"),
                expected_project_config_sha256=digest(
                    project / generator.PROJECT_CONFIG
                ),
            ),
            write=True,
        )
        self.assertEqual("no_changes", repeated["transaction"])

    def test_existing_agents_without_expected_allows_no_changes(self) -> None:
        project = self.create_project("unchanged-agents")

        committed = self.apply_setup(self.config(project))
        self.assertEqual("committed", committed["transaction"])
        before = {
            path.relative_to(project).as_posix(): path.read_bytes()
            for path in project.rglob("*")
            if path.is_file()
        }

        rerun = generator.run_setup(self.config(project), write=True)

        self.assertEqual(("ok", "no_changes"), (rerun["status"], rerun["transaction"]))
        self.assertEqual("unchanged", rerun["agents_block"]["action"])
        self.assertEqual(
            before,
            {
                path.relative_to(project).as_posix(): path.read_bytes()
                for path in project.rglob("*")
                if path.is_file()
            },
        )

    def test_existing_agents_without_expected_allows_config_change(self) -> None:
        project = self.create_project("workflow-state-only")
        (project / "TEAM.md").write_text("# Team rules\n", encoding="utf-8")

        initial_config = self.config(project, ignored_rule_candidates=("TEAM.md",))
        initial = self.apply_setup(initial_config)
        self.assertEqual("committed", initial["transaction"])
        agents = project / "AGENTS.md"
        workflow = project / generator.PROJECT_CONFIG
        agents_before = agents.read_bytes()
        workflow_before = workflow.read_bytes()
        (project / "PROJECT.md").write_text("# Project rules\n", encoding="utf-8")

        changed_config = self.config(
            project,
            spec_base="plans",
            ignored_rule_candidates=("TEAM.md", "PROJECT.md"),
            expected_project_config_sha256=digest(workflow),
        )
        dry_run = generator.run_setup(changed_config)
        self.assertEqual(("ready", "dry_run"), (dry_run["status"], dry_run["transaction"]))
        self.assertEqual("update", dry_run["project_config"]["action"])
        self.assertEqual("unchanged", dry_run["agents_block"]["action"])
        self.assertEqual(
            [generator.PROJECT_CONFIG],
            dry_run["changed_files"],
        )

        committed = generator.run_setup(
            changed_config,
            write=True,
        )

        self.assertEqual(("ok", "committed"), (committed["status"], committed["transaction"]))
        self.assertEqual(agents_before, agents.read_bytes())
        self.assertNotEqual(workflow_before, workflow.read_bytes())

    def test_agents_update_without_expected_refuses_without_writing(self) -> None:
        project = self.create_project("agents-update-missing-expected")

        initial = self.apply_setup(self.config(project))
        self.assertEqual("committed", initial["transaction"])
        before = {
            path.relative_to(project).as_posix(): path.read_bytes()
            for path in project.rglob("*")
            if path.is_file()
        }
        changed_config = self.config(
            project,
            project_rules_sources=(
                ("cgame-unity:project-rules", b"# Updated rules\n- keep this"),
            ),
        )
        dry_run = generator.run_setup(changed_config)
        self.assertEqual("update", dry_run["agents_block"]["action"])

        refused = generator.run_setup(
            changed_config,
            write=True,
        )

        self.assertEqual(("refused", "no_write"), (refused["status"], refused["transaction"]))
        self.assertIn(
            "existing Project AGENTS requires expected SHA-256 for write",
            refused["conflicts"],
        )
        self.assertEqual(
            before,
            {
                path.relative_to(project).as_posix(): path.read_bytes()
                for path in project.rglob("*")
                if path.is_file()
            },
        )

    def test_stale_agents_expected_refuses_even_when_unchanged(self) -> None:
        project = self.create_project("stale-unchanged-agents")

        initial = self.apply_setup(self.config(project))
        self.assertEqual("committed", initial["transaction"])
        baseline = generator.run_setup(self.config(project))
        self.assertEqual("unchanged", baseline["agents_block"]["action"])
        before = {
            path.relative_to(project).as_posix(): path.read_bytes()
            for path in project.rglob("*")
            if path.is_file()
        }

        refused = generator.run_setup(
            self.config(project, expected_agents_sha256="0" * 64),
            write=True,
        )

        self.assertEqual(("refused", "no_write"), (refused["status"], refused["transaction"]))
        self.assertIn("Project AGENTS expected SHA-256 is stale", refused["conflicts"])
        self.assertEqual(
            before,
            {
                path.relative_to(project).as_posix(): path.read_bytes()
                for path in project.rglob("*")
                if path.is_file()
            },
        )

    def test_prepare_temp_writes_and_returns_exact_bytes(self) -> None:
        target = self.root / "prepared" / "target.bin"
        target.parent.mkdir()
        data = b"\x00\xff\x80raw bytes\r\n"

        temp_path = generator._prepare_temp(target, data)
        try:
            self.assertTrue(temp_path.is_file())
            self.assertEqual(data, temp_path.read_bytes())
        finally:
            temp_path.unlink(missing_ok=True)

    def test_prepare_temp_cleans_file_when_readback_differs(self) -> None:
        target = self.root / "mismatch" / "target.bin"
        target.parent.mkdir()

        with mock.patch.object(generator.Path, "read_bytes", return_value=b"different"):
            with self.assertRaisesRegex(OSError, "temporary file validation failed"):
                generator._prepare_temp(target, b"expected")

        self.assertEqual([], list(target.parent.glob(".sacha-setup-*.tmp")))

    def test_prepare_temp_cleans_file_when_readback_raises(self) -> None:
        target = self.root / "readback-error" / "target.bin"
        target.parent.mkdir()

        with mock.patch.object(
            generator.Path,
            "read_bytes",
            side_effect=OSError("injected readback failure"),
        ):
            with self.assertRaisesRegex(OSError, "injected readback failure"):
                generator._prepare_temp(target, b"expected")

        self.assertEqual([], list(target.parent.glob(".sacha-setup-*.tmp")))


    def test_setup_cli_dry_run_single_step_write_commit_and_sha_guards(self) -> None:
        for flag in ("--write", "--commit"):
            with self.subTest(flag=flag):
                project = self.create_project(flag[2:])
                command = [*self.setup_cli_command(project), "--manage-agents"]
                def invoke(*extra):
                    process = subprocess.run([*command, *extra], capture_output=True, text=True, encoding="utf-8")
                    return process, json.loads(process.stdout)
                process, preview = invoke()
                self.assertEqual(0, process.returncode, process.stderr)
                self.assertEqual(("ready", "dry_run"), (preview["status"], preview["transaction"]))
                self.assertEqual("docs/plan", preview["spec_storage"]["root"])
                self.assertEqual("spec.md", preview["spec_storage"]["file_name"])
                self.assertEqual([], list(project.iterdir()))
                process, result = invoke(flag)
                self.assertEqual(0, process.returncode, process.stdout + process.stderr)
                self.assertEqual(("ok", "committed"), (result["status"], result["transaction"]))
                config = project / generator.PROJECT_CONFIG
                agents = project / "AGENTS.md"
                before = config.read_bytes(), agents.read_bytes()
                for guard in ("--expected-agents-sha256", "--expected-project-config-sha256"):
                    process, result = invoke(flag, guard, "0" * 64)
                    self.assertEqual(2, process.returncode, process.stderr)
                    self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                    self.assertEqual(before, (config.read_bytes(), agents.read_bytes()))
                process, repeated = invoke(flag, "--expected-agents-sha256", digest(agents),
                                           "--expected-project-config-sha256", digest(config))
                self.assertEqual(0, process.returncode, process.stderr)
                self.assertEqual("no_changes", repeated["transaction"])
        legacy = self.create_project("legacy-cli-option")
        process = subprocess.run([*self.setup_cli_command(legacy), "--plan-root", "docs/plan"],
                                 capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(2, process.returncode)
        self.assertEqual([], list(legacy.iterdir()))

    def test_policy_only_setup_and_managed_instruction_refresh(self):
        project = self.create_project("policy-refresh")
        agents = project / "AGENTS.md"
        header, footer = b"Local rules\n", b"\nLocal notes\n"
        (project / "core").mkdir()
        (project / "core/invariants.md").write_text("Local file", encoding="utf-8")
        original = header + f"{generator.AGENTS_BEGIN}\n`core/invariants.md`\n{generator.AGENTS_END}".encode() + footer
        agents.write_bytes(original)
        config = project / generator.PROJECT_CONFIG
        command = self.setup_cli_command(project)

        def invoke(*args):
            result = subprocess.run([*command, *args], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            return json.loads(result.stdout)

        saved = invoke("--implementation-policy", "adaptive", "--write")
        self.assertFalse(saved["agents_block"]["enabled"])
        warning, = saved["warnings"]
        self.assertEqual(("agents_block_not_refreshed", "AGENTS.md"), (warning["kind"], warning["path"]))
        self.assertTrue(warning["reason"])
        self.assertEqual(original, agents.read_bytes())
        self.assertEqual("adaptive", json.loads(config.read_bytes())["implementation_policy"])
        before = config.read_bytes()
        preview = invoke("--manage-agents")
        self.assertEqual(["AGENTS.md"], preview["changed_files"])
        self.assertEqual(original, agents.read_bytes())
        invoke("--manage-agents", "--write", "--expected-agents-sha256", digest(agents))
        self.assertEqual(header + generator.render_agents_block() + footer, agents.read_bytes())
        self.assertEqual(before, config.read_bytes())
        self.assertEqual("no_changes", invoke("--manage-agents", "--write")["transaction"])

    def test_discover_paths_from_project_and_provider_rules_around_managed_instructions(self):
        project = self.create_project("provider-paths")
        for name in ("local.md", "provider.md", "tail.md"):
            (project / name).write_text("Rule", encoding="utf-8")
        self.apply_setup(self.config(project, project_rules_sources=(("domain:project-rules", b"Read `provider.md`"),)))
        agents = project / "AGENTS.md"
        agents.write_bytes(b"`local.md`\n" + agents.read_bytes() + b"\n`tail.md`")
        result = generator.run_setup(self.config(project))
        self.assertEqual("needs_decision", result["discovery"]["status"])
        self.assertEqual({"local.md", "provider.md", "tail.md"},
                         {item["path"] for item in result["discovery"]["unresolved"]})

    def test_implementation_policy_is_optional_preserved_and_validated(self):
        project = self.create_project("implementation-policy")
        path = project / generator.PROJECT_CONFIG
        command = self.setup_cli_command(project)

        def invoke(*args, expected=0):
            result = subprocess.run([*command, *args], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(expected, result.returncode, result.stdout + result.stderr)
            return json.loads(result.stdout) if result.stdout else None

        invoke("--write")
        legacy = path.read_bytes()
        self.assertNotIn("implementation_policy", json.loads(legacy))
        self.assertEqual("no_changes", invoke("--write")["transaction"])
        self.assertEqual(legacy, path.read_bytes())
        for policy in ("adaptive", "strict"):
            before = path.read_bytes()
            options = ("--implementation-policy", policy)
            preview = invoke(*options)
            self.assertEqual(before, path.read_bytes())
            planned = json.loads(preview["project_config"]["planned_content"])
            self.assertEqual({**json.loads(legacy), "implementation_policy": policy}, planned)
            invoke("--write", *options, "--expected-project-config-sha256", digest(path))
            saved = path.read_bytes()
            self.assertEqual(planned, json.loads(saved))
            self.assertEqual("no_changes", invoke("--write")["transaction"])
            self.assertEqual(saved, path.read_bytes())
        invoke("--write", "--implementation-policy", "loose", expected=2)
        self.assertEqual(saved, path.read_bytes())
        for invalid in (None, True, [], "loose"):
            malformed = json.dumps({**planned, "implementation_policy": invalid}).encode()
            path.write_bytes(malformed)
            result = invoke("--write", "--expected-project-config-sha256", digest(path), expected=2)
            self.assertIn("implementation_policy", str(result["conflicts"]))
            self.assertEqual(malformed, path.read_bytes())

    def test_setup_cli_accepts_body_assessed_project_skill(self) -> None:
        project = self.root / "project-skill-cli"
        skill = self.create_project_skill(
            project,
            "local-check",
            """
# Local check

Inspect project state and return a bounded report.
""",
        )
        evidence = self.project_skill_evidence(
            project,
            skill,
            admission='schedulable', side_effect='read_only', required_paths=[], reason='The body defines a bounded inspection and report.',
            load_policy="on-demand",
        )
        process = subprocess.run(
            (
                sys.executable,
                "-B",
                str(SETUP_SCRIPT),
                "--project-root",
                str(project),
                "--scm-provider",
                "none",
                "--spec-base-kind",
                "project-relative",
                "--spec-base",
                "docs",
                "--documentation-policy",
                "disabled",
                "--skill-root-binding",
                ".agents/skills::authority",
                "--assess-project-skills",
                "--visible-project-skill",
                "local-check",
                "--project-skill-evidence",
                evidence,
                "--reconcile-skill-loading",
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

        self.assertEqual(0, process.returncode, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(("ready", "dry_run"), (result["status"], result["transaction"]))
        self.assertEqual(
            ["local-check"],
            [item["skill"] for item in result["project_skill_candidates"]],
        )
        self.assertFalse((project / generator.PROJECT_CONFIG).exists())

    def test_setup_cli_merges_inline_and_repeated_evidence_files(self) -> None:
        project = self.root / "evidence-file-cli"
        evidence = []
        for name in ("inline-check", "object-check", "array-check"):
            skill = self.create_project_skill(project, name, "# Check\n\n检查项目并返回报告。\n")
            evidence.append(self.project_skill_evidence(project, skill, admission='schedulable', side_effect='read_only', required_paths=[], reason='正文规定检查和报告。', load_policy="on-demand"))
        object_file, array_file = self.root / "单项 证据.json", self.root / "多项 证据.json"
        object_file.write_text(evidence[1], encoding="utf-8")
        self.write_json(array_file, [json.loads(evidence[2])], ensure_ascii=False)
        command = [
            sys.executable, "-B", str(SETUP_SCRIPT), "--project-root", str(project),
            "--scm-provider", "none", "--spec-base-kind", "project-relative", "--spec-base", "docs",
            "--documentation-policy", "disabled", "--skill-root-binding", ".agents/skills::authority",
            "--assess-project-skills", "--reconcile-skill-loading",
            "--project-skill-evidence", evidence[0],
            "--project-skill-evidence-file", str(object_file),
            "--project-skill-evidence-file", str(array_file),
        ]
        for name in ("inline-check", "object-check", "array-check"):
            command.extend(("--visible-project-skill", name))
        process = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
        self.assertEqual(0, process.returncode, process.stdout + process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual("ready", result["status"], result)
        self.assertEqual(
            {json.loads(item)["skill"] for item in evidence},
            {item["skill"] for item in result["project_skill_candidates"]},
        )
        self.assertFalse((project / generator.PROJECT_CONFIG).exists())

    def test_setup_cli_refuses_invalid_evidence_files_before_writing(self) -> None:
        project = self.create_project("invalid-evidence-file-cli")
        evidence_file = self.root / "bad-evidence.json"
        cases = (b"[", b"null", b"[{}, 1]", b"\xff", None)
        for content in cases:
            with self.subTest(content=content):
                if content is None:
                    evidence_file.unlink(missing_ok=True)
                else:
                    evidence_file.write_bytes(content)
                process = subprocess.run(
                    [sys.executable, "-B", str(SETUP_SCRIPT), "--project-root", str(project),
                     "--project-skill-evidence-file", str(evidence_file), "--write"],
                    capture_output=True, encoding="utf-8", check=False,
                )
                self.assertEqual(2, process.returncode, process.stderr)
                result = json.loads(process.stdout)
                self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                self.assertEqual([], list(project.iterdir()))

    def test_documentation_policy_is_explicit_and_external_root_is_preserved(self) -> None:
        project = self.create_project("documentation")
        external = self.root / "missing-iwiki"

        missing_policy = generator.run_setup(
            generator.SetupConfig(
                project_root=project,
                manage_agents=False,
                scm_provider="none",
            )
        )
        self.assertEqual("refused", missing_policy["status"])

        configured = self.apply_setup(
            self.config(
                project,
                documentation_policy="required-at-closeout",
                documentation_root_kind="external-absolute",
                documentation_root=str(external),
                documentation_write_authorization="bounded-closeout",
            ),
        )
        self.assertEqual("committed", configured["transaction"])
        self.assertFalse(external.exists())
        self.assertEqual("non-portable", configured["documentation"]["portability"])
        self.assertEqual(
            "documentation_root_unreachable",
            configured["warnings"][0]["kind"],
        )

        workflow = project / generator.PROJECT_CONFIG
        agents = project / "AGENTS.md"
        preserved = generator.run_setup(
            generator.SetupConfig(
                project_root=project,
                manage_agents=True,
                scm_provider="none",
                expected_agents_sha256=digest(agents),
                expected_project_config_sha256=digest(workflow),
            ),
            write=True,
        )
        self.assertEqual("no_changes", preserved["transaction"])
        self.assertEqual(str(external), preserved["documentation"]["root"])

    def test_spec_storage_defaults_is_separate_and_preserved(self) -> None:
        missing_project = self.root / "spec-missing"
        missing_project.mkdir()
        missing = generator.run_setup(
            generator.SetupConfig(
                project_root=missing_project,
                manage_agents=False,
                scm_provider="none",
                documentation_policy="disabled",
            )
        )
        self.assertEqual(("ready", "dry_run"), (missing["status"], missing["transaction"]))
        self.assertEqual("docs/plan", missing["spec_storage"]["root"])

        project = self.create_project("spec-storage")
        external_spec = self.root / "iwiki" / "docs"
        (external_spec / "plan").mkdir(parents=True)
        configured = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                spec_base_kind="external-absolute",
                spec_base=str(external_spec),
                documentation_policy="on-request",
                documentation_root_kind="project-relative",
                documentation_root="docs/archive",
                documentation_write_authorization="per-write-confirmation",
            ),
        )
        self.assertEqual("committed", configured["transaction"])
        self.assertEqual(str(external_spec / "plan"), configured["spec_storage"]["root"])
        self.assertNotIn("context_path", configured["spec_storage"])
        self.assertEqual("non-portable", configured["spec_storage"]["portability"])
        self.assertEqual("spec.md", configured["spec_storage"]["file_name"])
        self.assertEqual("docs/archive", configured["documentation"]["root"])
        self.assertNotEqual(
            configured["spec_storage"]["root"],
            configured["documentation"]["root"],
        )
        workflow = project / generator.PROJECT_CONFIG
        content = workflow.read_text(encoding="utf-8")

        preserved = generator.run_setup(
            generator.SetupConfig(
                project_root=project,
                manage_agents=False,
                scm_provider="none",
                expected_project_config_sha256=digest(workflow),
            ),
            write=True,
        )
        self.assertEqual("no_changes", preserved["transaction"])
        self.assertEqual(str(external_spec / "plan"), preserved["spec_storage"]["root"])
        self.assertEqual("docs/archive", preserved["documentation"]["root"])

        legacy_payload = json.loads(content)
        legacy_payload["spec_storage"]["context_path"] = str(external_spec / "CONTEXT.md")
        workflow.write_text(json.dumps(legacy_payload, indent=2) + "\n", encoding="utf-8")
        migrated = generator.run_setup(
            generator.SetupConfig(
                project_root=project,
                manage_agents=False,
                scm_provider="none",
                expected_project_config_sha256=digest(workflow),
            ),
            write=True,
        )
        self.assertEqual("committed", migrated["transaction"])
        self.assertNotIn("context_path", migrated["spec_storage"])
        self.assertNotIn("context_path", json.loads(workflow.read_text(encoding="utf-8"))["spec_storage"])

        nested_plan_project = self.root / "nested-plan-base"
        nested_plan_project.mkdir()
        nested_plan = generator.run_setup(
            self.config(
                nested_plan_project,
                manage_agents=False,
                spec_base_kind="project-relative",
                spec_base="plan",
            )
        )
        self.assertEqual("plan/plan", nested_plan["spec_storage"]["root"])

        missing_external = self.root / "missing-spec-base"
        warned = generator.run_setup(
            self.config(
                self.root / "spec-storage",
                manage_agents=False,
                spec_base_kind="external-absolute",
                spec_base=str(missing_external),
            )
        )
        self.assertEqual("ready", warned["status"])
        self.assertFalse(missing_external.exists())
        self.assertEqual("spec_base_unreachable", warned["warnings"][0]["kind"])

        unsafe = generator.run_setup(
            self.config(
                self.root / "spec-storage",
                manage_agents=False,
                spec_base_kind="external-absolute",
                spec_base="G:\\",
            )
        )
        self.assertEqual("refused", unsafe["status"])

        legacy_project = self.root / "legacy-storage"
        legacy_rule = legacy_project / generator.PROJECT_CONFIG
        legacy_rule.parent.mkdir(parents=True)
        legacy_label = "Pla" + "n"
        legacy_rule.write_text(
            "\n".join(
                (
                    "<!-- Generator: sacha-orchestra:setup-project -->",
                    "<!-- Schema Version: 4 -->",
                    "# Sacha Orchestra 项目接入",
                    "",
                    "### Storage",
                    "",
                    f"- {legacy_label}：`docs/plan`",
                    "- 项目文档：`disabled`",
                    "",
                )
            ),
            encoding="utf-8",
        )
        ignored_legacy_storage = generator.run_setup(
            generator.SetupConfig(
                project_root=legacy_project,
                manage_agents=False,
                scm_provider="none",
                documentation_policy="disabled",
            )
        )
        self.assertEqual("refused", ignored_legacy_storage["status"])

    def test_roadmap_root_is_explicit_preserved_and_independent(self) -> None:
        project = self.create_project("roadmap-storage")
        external_roadmap = self.root / "iwiki" / "docs" / "roadmap"
        external_roadmap.mkdir(parents=True)

        configured = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                roadmap_root_kind="external-absolute",
                roadmap_root=str(external_roadmap),
            )
        )
        self.assertEqual(str(external_roadmap), configured["roadmap_storage"]["root"])
        self.assertEqual("non-portable", configured["roadmap_storage"]["portability"])
        self.assertEqual(
            "<YYYY-MM-DD>-<short-slug>-roadmap.md",
            configured["roadmap_storage"]["file_pattern"],
        )
        self.assertNotEqual(
            configured["spec_storage"]["root"],
            configured["roadmap_storage"]["root"],
        )
        workflow = project / generator.PROJECT_CONFIG

        preserved = generator.run_setup(
            generator.SetupConfig(
                project_root=project,
                manage_agents=False,
                scm_provider="none",
                expected_project_config_sha256=digest(workflow),
            ),
            write=True,
        )
        self.assertEqual("no_changes", preserved["transaction"])
        self.assertEqual(str(external_roadmap), preserved["roadmap_storage"]["root"])

        incomplete_project = self.root / "roadmap-incomplete"
        incomplete_project.mkdir()
        incomplete = generator.run_setup(
            self.config(
                incomplete_project,
                manage_agents=False,
                roadmap_root_kind="project-relative",
            )
        )
        self.assertEqual("refused", incomplete["status"])



    def test_documentation_root_kind_and_bounds_are_enforced(self) -> None:
        project = self.create_project("documentation-bounds")

        relative = generator.run_setup(
            self.config(
                project,
                documentation_policy="on-request",
                documentation_root_kind="project-relative",
                documentation_root="docs/iwiki",
                documentation_write_authorization="per-write-confirmation",
            )
        )
        self.assertEqual("ready", relative["status"])
        self.assertEqual("portable", relative["documentation"]["portability"])
        self.assertEqual([], relative["warnings"])
        self.assertFalse((project / "docs").exists())

        for unsafe_root in (
            "G:\\",
            "G:\\folder\\..",
            "\\\\server\\share\\folder\\..",
        ):
            with self.subTest(unsafe_root=unsafe_root):
                drive_root = generator.run_setup(
                    self.config(
                        project,
                        documentation_policy="on-request",
                        documentation_root_kind="external-absolute",
                        documentation_root=unsafe_root,
                        documentation_write_authorization="bounded-closeout",
                    )
                )
                self.assertEqual("refused", drive_root["status"])

        missing_authorization = generator.run_setup(
            self.config(
                project,
                documentation_policy="on-request",
                documentation_root_kind="project-relative",
                documentation_root="docs/iwiki",
            )
        )
        self.assertEqual("refused", missing_authorization["status"])

    def test_generated_configuration_keeps_rule_discovery_exclusions(self) -> None:
        project = self.create_project("config-exclusions")
        (project / "TEAM.md").write_text("# Compatibility pointer\n", encoding="utf-8")
        config = self.config(project, ignored_rule_candidates=("TEAM.md",))
        self.assertEqual("committed", self.apply_setup(config)["transaction"])
        stored = json.loads((project / generator.PROJECT_CONFIG).read_bytes())
        self.assertEqual(["TEAM.md"], stored["ignored_rule_candidates"])
        self.assertEqual([], generator.run_setup(self.config(project))["changed_files"])

    def test_rule_discovery_reads_backticks_and_links_but_ignores_bold_paths(self) -> None:
        project = self.create_project("rule-reference-syntax")
        docs = project / "docs"
        docs.mkdir()
        (project / "AGENTS.md").write_text(
            "# Project instructions\n\n"
            "**docs/ignored-bold.md**\n"
            "Read `docs/first-rule.md` and [another rule](docs/linked.md).\n",
            encoding="utf-8",
        )
        (docs / "first-rule.md").write_text(
            "# First-hop instructions\n\n"
            "**child-bold.md**\n"
            "Read `child-code.md` and [another rule](child-link.md).\n",
            encoding="utf-8",
        )
        for name in ("ignored-bold.md", "linked.md", "child-bold.md", "child-code.md", "child-link.md"):
            (docs / name).write_text("# Project rule\n", encoding="utf-8")
        expected_sources = {
            "AGENTS.md": ["configured_project_agents"],
            "docs/first-rule.md": ["project_agents_path", "rule_binding"],
            "docs/linked.md": ["project_agents_path", "rule_binding"],
            "docs/child-code.md": ["rule_binding", "second_hop:docs/first-rule.md"],
            "docs/child-link.md": ["rule_binding", "second_hop:docs/first-rule.md"],
        }
        result = generator.run_setup(self.config(
            project,
            manage_agents=False,
            rule_bindings=tuple(f"{path}::project rule::on-demand" for path in expected_sources if path != "AGENTS.md"),
        ))
        self.assertEqual(expected_sources, {
            item["path"]: item["sources"] for item in result["discovery"]["rule_candidates"]
        })
        self.assertEqual(("ready", "dry_run"), (result["status"], result["transaction"]))

    def test_archived_setup_document_is_not_used_as_a_rule_on_create_or_refresh(self) -> None:
        project = self.create_project("archived-setup")
        agents = project / "AGENTS.md"
        agents.write_text("# Project instructions\n\n[Archived configuration](docs/archived-setup.md)\n",
                          encoding="utf-8")
        archive = project / "docs" / "archived-setup.md"
        archive.parent.mkdir()
        original = b"<!-- Generator: sacha-orchestra:setup-project -->\n\n[Old rules](old-rules.md)\n"
        archive.write_bytes(original)
        archive.with_name("old-rules.md").write_text("# Old rules\n", encoding="utf-8")
        config = self.config(project, manage_agents=False)

        created = self.apply_setup(config)
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        self.assertEqual(["AGENTS.md"], [item["path"] for item in created["discovery"]["rule_candidates"]])
        stored = json.loads((project / generator.PROJECT_CONFIG).read_bytes())
        self.assertEqual(2, stored["schema_version"])
        self.assertEqual(["AGENTS.md"], [item["path"] for item in stored["rule_bindings"]])
        refreshed = self.apply_setup(config)
        self.assertEqual(("ok", "no_changes"), (refreshed["status"], refreshed["transaction"]))
        self.assertEqual(original, archive.read_bytes())

    def test_missing_json_with_current_managed_entry_is_not_reinitialized(self) -> None:
        for index, agents_path in enumerate(("AGENTS.md", "rules/AGENTS.md")):
            project = self.create_project(f"missing-configuration-{index}")
            config = self.config(project, agents_path=agents_path)
            self.assertEqual("committed", self.apply_setup(config)["transaction"])
            target = project / generator.PROJECT_CONFIG
            target.unlink()
            agents = project / agents_path
            original = agents.read_bytes()
            for write, manage_agents in ((False, True), (True, True), (True, False)):
                with self.subTest(agents_path=agents_path, write=write, manage_agents=manage_agents):
                    result = generator.run_setup(
                        self.config(project, agents_path=agents_path, manage_agents=manage_agents),
                        write=write,
                    )
                    self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                    self.assertEqual(
                        ["Managed AGENTS references a missing .sacha/project.json; restore the configuration"],
                        result["conflicts"],
                    )
                    self.assertFalse(target.exists())
                    self.assertEqual(original, agents.read_bytes())

    def test_agents_target_cannot_be_the_project_config(self) -> None:
        project = self.create_project("config-target-collision")
        result = self.apply_setup(self.config(project, agents_path=generator.PROJECT_CONFIG))
        self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
        self.assertIn("Project AGENTS must be separate from project configuration", result["conflicts"])
        self.assertEqual([], list(project.iterdir()))

    def test_refuses_stale_hash_and_unsafe_target_without_writing(self) -> None:
        stale_project = self.root / "stale"
        stale_project.mkdir()
        agents = stale_project / "AGENTS.md"
        agents.write_bytes(b"human-owned\n")

        stale = generator.run_setup(
            self.config(stale_project, expected_agents_sha256="0" * 64),
            write=True,
        )
        self.assertEqual("no_write", stale["transaction"])
        self.assertEqual(b"human-owned\n", agents.read_bytes())
        self.assertFalse((stale_project / "docs").exists())

        for index, unsafe_path in enumerate(
            ("../escape.md", str((self.root / "absolute.md").resolve()))
        ):
            with self.subTest(path=unsafe_path):
                project = self.create_project(f"unsafe-{index}")
                result = generator.run_setup(
                    self.config(project, agents_path=unsafe_path),
                    write=True,
                )
                self.assertEqual("no_write", result["transaction"])
                self.assertEqual([], list(project.iterdir()))

    def test_rolls_back_when_second_target_write_fails(self) -> None:
        project = self.create_project("rollback")

        def fail_second(index, _relative, _prepared):
            if index == 1:
                raise OSError("injected second replacement failure")

        result = self.apply_setup(
            self.config(project),
            _test_hooks={"before_replace": fail_second},
        )
        self.assertEqual("rolled_back", result["transaction"])
        self.assertFalse((project / "docs").exists())
        self.assertFalse((project / "AGENTS.md").exists())

    def test_nested_project_uses_valid_ancestor_git_marker(self) -> None:
        repository = self.root / "repository"
        project = repository / "nested-project"
        (repository / ".git" / "objects").mkdir(parents=True)
        (repository / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        project.mkdir()
        for invalid_marker in (False, True):
            with self.subTest(invalid_marker=invalid_marker):
                if invalid_marker:
                    (project / ".git").mkdir()
                result = generator.run_setup(
                    self.config(project, manage_agents=False, scm_provider=None),
                    write=False,
                )
                self.assertEqual("git", result["discovery"]["scm"]["provider"])
                self.assertEqual(
                    [{"provider": "git", "source": "../.git"}],
                    result["discovery"]["scm"]["evidence"],
                )

    def test_plain_template_directory_binding_without_profiles_json(self) -> None:
        project = self.create_project("plain-templates")
        templates = project / "docs" / "templates"
        templates.mkdir(parents=True)
        (templates / "guide.md").write_text("# 指南模板\n", encoding="utf-8")

        created = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                documentation_policy="on-request",
                documentation_root_kind="project-relative",
                documentation_root="docs/wiki",
                documentation_write_authorization="per-write-confirmation",
                documentation_template_catalog_path_kind="project-relative",
                documentation_template_catalog_path="docs/templates",
            )
        )
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        stored = json.loads((project / generator.PROJECT_CONFIG).read_bytes())
        self.assertEqual(
            {
                "path_kind": "project-relative",
                "path": "docs/templates",
                "portability": "portable",
            },
            stored["documentation"]["template_catalog"],
        )

        missing = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                documentation_policy="on-request",
                documentation_root_kind="project-relative",
                documentation_root="docs/wiki",
                documentation_write_authorization="per-write-confirmation",
                documentation_template_catalog_path_kind="project-relative",
                documentation_template_catalog_path="docs/no-such-dir",
            ),
            write=False,
        )
        self.assertEqual(("refused", "no_write"), (missing["status"], missing["transaction"]))
        self.assertTrue(any("missing or not a directory" in c for c in missing["conflicts"]))
