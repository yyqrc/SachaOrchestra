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

    def test_missing_json_with_current_managed_entry_is_not_reinitialized(self) -> None:
        project = self.create_project("missing-configuration")
        self.apply_setup(self.config(project))
        target = project / generator.PROJECT_CONFIG
        target.unlink()
        dry = generator.run_setup(self.config(project))
        self.assertEqual(("refused", "no_write"), (dry["status"], dry["transaction"]))
        self.assertIn("restore the configuration", dry["conflicts"][0])
        self.assertFalse(target.exists())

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
                    self.config(project, legacy_workflow_rule_path=unsafe_path),
                    write=True,
                )
                self.assertEqual("no_write", result["transaction"])
                self.assertEqual([], list(project.iterdir()))

    def test_refuses_non_current_managed_schema(self) -> None:
        project = self.root / "obsolete-schema"
        workflow = project / "docs" / "workflow-rule.md"
        workflow.parent.mkdir(parents=True)
        workflow.write_text(
            "<!-- Generator: sacha-orchestra:setup-project -->\n"
            "<!-- Schema Version: 2 -->\n",
            encoding="utf-8",
        )

        result = generator.run_setup(
            self.config(project, migrate_legacy=True),
            write=True,
        )
        self.assertEqual("refused", result["status"])
        self.assertEqual("no_write", result["transaction"])
        self.assertEqual(
            "<!-- Generator: sacha-orchestra:setup-project -->\n"
            "<!-- Schema Version: 2 -->\n",
            workflow.read_text(encoding="utf-8"),
        )
        self.assertFalse((project / "AGENTS.md").exists())

    def test_migrate_v3_and_v4_preserves_bindings_rules_and_legacy_bytes(self) -> None:
        for version in (3, 4):
            with self.subTest(version=version):
                project = self.root / f"migration-{version}"
                legacy = project / "handbook" / "old-integration.md"
                legacy.parent.mkdir(parents=True)
                state = legacy.with_suffix(".state.json")
                agents = project / "AGENTS.md"
                rule = "## Custom engineering rules\n"
                (project / "TEAM.md").write_text("# Old candidate\n", encoding="utf-8")
                (project / "engineering.md").write_text(rule, encoding="utf-8")
                (project / "guide.md").write_text("# Human guide\n", encoding="utf-8")
                (project / ".agents" / "skills").mkdir(parents=True)
                storage = self.root / f"external-{version}"
                storage.mkdir()
                skill = (
                    "### Capability bindings\n- `after-write-authorization`：`old.guard` -> `provider:guard`"
                    if version == 3 else "### Skill loading\n- `change-authorized`\n  - `provider:guard`"
                )
                legacy.write_text(
                    f"<!-- Generator: sacha-orchestra:setup-project -->\n<!-- Schema Version: {version} -->\n"
                    "- Project AGENTS：`AGENTS.md`\n- SCM：未配置\n- Human Guide：`guide.md`\n"
                    "### Rule bindings\n- `role-entry`：`engineering.md` = engine edits；verify after writes\n"
                    "### Skill roots\n- `.agents/skills`：`authority`\n"
                    f"{skill}\n### Storage\n- Spec：`{storage / 'plan'}`\n"
                    "- Roadmap：`handbook/roadmap`\n"
                    "- Roadmap 文件：`<YYYY-MM-DD>-<short-slug>-roadmap.md`\n"
                    "- 项目文档：`on-request` -> `handbook/archive`；write = `per-write-confirmation`\n"
                    "## Human-authored note\nKeep this exact text.\n",
                    encoding="utf-8",
                )
                self.write_json(
                    state,
                    {
                        "generator": "sacha-orchestra:setup-project", "schemaVersion": 1,
                        "ignoredRuleCandidates": ["TEAM.md"],
                    },
                )
                start, end = generator.LEGACY_AGENTS_MARKERS
                before = b"# Local rules\r\n[Legacy notes](handbook/old-integration.md)\r\n"
                after = b"\r\nKeep this suffix.\r\n"
                block = (
                    f"{start}\r\n- 工作需要项目接入配置时，读取 `handbook/old-integration.md`。沿用已有授权。\r\n"
                    f"{generator.PROJECT_RULES_BEGIN}provider:project-rules -->\r\n"
                    "## Retained Provider rules\r\n"
                    f"{generator.PROJECT_RULES_END}provider:project-rules -->\r\n"
                    f"{end}"
                )
                agents.write_bytes(before + block.encode("utf-8") + after)
                snapshot = legacy.read_bytes(), state.read_bytes()

                config = generator.SetupConfig(
                    project_root=project, manage_agents=True, expected_agents_sha256=digest(agents),
                    migrate_legacy=True,
                )
                denied = generator.run_setup(generator.SetupConfig(project_root=project))
                self.assertIn("--migrate-legacy", denied["conflicts"][0])
                self.assertFalse((project / generator.PROJECT_CONFIG).exists())
                result = self.apply_setup(config)
                self.assertEqual("committed", result["transaction"], result["conflicts"])
                stored = json.loads((project / generator.PROJECT_CONFIG).read_bytes())
                self.assertEqual(2, stored["schema_version"])
                self.assertEqual("guide.md", stored["human_guide"])
                self.assertEqual(str(storage), stored["spec_storage"]["base"])
                self.assertEqual(str(storage / "CONTEXT.md"), stored["spec_storage"]["context_path"])
                self.assertEqual("non-portable", stored["spec_storage"]["portability"])
                self.assertEqual("handbook/roadmap", stored["roadmap_storage"]["root"])
                self.assertEqual("handbook/archive", stored["documentation"]["root"])
                self.assertEqual("per-write-confirmation", stored["documentation"]["write_authorization"])
                self.assertEqual(["TEAM.md"], stored["ignored_rule_candidates"])
                self.assertEqual([{"decision": "authority", "authority": None, "path": ".agents/skills"}], stored["skill_root_bindings"])
                self.assertEqual([
                    {"path": "AGENTS.md", "purpose": "project instructions", "load_policy": "always"},
                    {"path": "engineering.md", "purpose": "engine edits；verify after writes", "load_policy": "role-entry"},
                ], stored["rule_bindings"])
                self.assertEqual([{"skill": "provider:guard", "load_policy": "change-authorized"}], stored["skill_loadings"])
                self.assertEqual(["provider:project-rules"], stored["project_rules"])
                self.assertEqual(snapshot, (legacy.read_bytes(), state.read_bytes()))
                self.assertTrue(agents.read_bytes().startswith(before))
                self.assertTrue(agents.read_bytes().endswith(after))
                self.assertIn(b"`.sacha/project.json`", agents.read_bytes())
                self.assertIn(b"## Retained Provider rules", agents.read_bytes())
                self.assertEqual("refused", generator.run_setup(config)["status"])
                refreshed = generator.run_setup(generator.SetupConfig(project_root=project, manage_agents=True))
                self.assertEqual("ready", refreshed["status"], refreshed["conflicts"])
                self.assertEqual([], refreshed["changed_files"])

    def test_migration_source_change_between_targets_rolls_back_new_config(self) -> None:
        project = self.root / "migration-race"
        legacy = project / "docs" / "workflow-rule.md"
        legacy.parent.mkdir(parents=True)
        original = (
            "<!-- Generator: sacha-orchestra:setup-project -->\n<!-- Schema Version: 4 -->\n"
            "- SCM：未配置\n- Spec：`docs/plan`\n- 项目文档：`disabled`\n"
        ).encode("utf-8")
        legacy.write_bytes(original)

        def modify_source(index, _relative, _prepared):
            if index == 1:
                legacy.write_bytes(original + b"Concurrent human note\n")

        result = self.apply_setup(
            generator.SetupConfig(project_root=project, migrate_legacy=True, manage_agents=True),
            _test_hooks={"before_replace": modify_source},
        )
        self.assertEqual("rolled_back", result["transaction"], result["conflicts"])
        self.assertFalse((project / generator.PROJECT_CONFIG).exists())
        self.assertFalse((project / "AGENTS.md").exists())
        self.assertEqual(original + b"Concurrent human note\n", legacy.read_bytes())

    def test_refuses_invalid_or_orphaned_workflow_state(self) -> None:
        project = self.create_project("invalid-workflow-state")
        source = project / "docs" / "workflow-rule.md"
        source.parent.mkdir()
        source.write_text("<!-- Generator: sacha-orchestra:setup-project -->\n<!-- Schema Version: 4 -->\n- Spec：`docs/plan`\n- 项目文档：`disabled`\n", encoding="utf-8")
        state = project / "docs" / "workflow-rule.state.json"
        state.write_text("{}\n", encoding="utf-8")

        invalid = generator.run_setup(self.config(project, migrate_legacy=True))
        self.assertEqual("refused", invalid["status"])
        self.assertEqual("no_write", invalid["transaction"])

        orphan = self.root / "orphaned-workflow-state"
        orphan_state = orphan / "docs" / "workflow-rule.state.json"
        orphan_state.parent.mkdir(parents=True)
        self.write_json(
            orphan_state,
            {
                "generator": "sacha-orchestra:setup-project",
                "schemaVersion": 1,
                "ignoredRuleCandidates": [],
            },
        )
        orphaned = generator.run_setup(self.config(orphan, migrate_legacy=True))
        self.assertEqual("refused", orphaned["status"])
        self.assertEqual("no_write", orphaned["transaction"])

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
