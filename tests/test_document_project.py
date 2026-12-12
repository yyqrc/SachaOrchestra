"""Behavior tests for the document-project production entrypoint."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

if __package__:
    from .project_test_support import (
        DOCUMENT_SCRIPT,
        LEGACY_ROADMAP_TITLES,
        ProjectTestCase,
        digest,
        document_generator,
        fill_bundled_template,
        generator,
    )
else:
    from project_test_support import (
        DOCUMENT_SCRIPT,
        LEGACY_ROADMAP_TITLES,
        ProjectTestCase,
        digest,
        document_generator,
        fill_bundled_template,
        generator,
    )


class DocumentProjectTests(ProjectTestCase):
    def test_explicit_target_create_and_update_bypass_project_integration(self) -> None:
        project = self.root / "explicit-target"
        target_parent = project / "Rendering"
        catalog = project / "templates"
        target_parent.mkdir(parents=True)
        catalog.mkdir()
        template = catalog / "system-guide-v1.md"
        template.write_text(
            "# {系统名称}\n\n## 当前机制\n\n{机制}\n",
            encoding="utf-8",
        )
        self.write_json(
            catalog / 'profiles.json',
            self.template_catalog(
                [
                    {
                        "id": "system-guide-v1",
                        "document_type": "system-guide",
                        "primary_purpose": "explain",
                        "primary_question": "系统如何工作",
                        "choose_when": ["需要更新长期系统说明"],
                        "avoid_when": ["只记录一次变更"],
                        "required_topics": ["当前机制", "验证边界"],
                        "optional_sections": ["历史"],
                        "template": template.name,
                    }
                ],
            ),
            ensure_ascii=False,
        )
        target = target_parent / "pipeline.md"

        def explicit_input(*, mode: str, expected: str | None, body: str) -> dict[str, object]:
            return {
                "schema_version": "1",
                "document_type": "system-guide",
                "title": "渲染管线",
                "trigger": "human-request",
                "persistent_product_delta": False,
                "target_path": "Rendering/pipeline.md",
                "mode": mode,
                "expected_target_sha256": expected,
                "template_catalog_path": "templates",
                "template_profile": "system-guide-v1",
                "rendered_markdown": body,
            }

        first_body = (
            "# 渲染管线\n\n## 当前机制\n\n第一版机制。\n"
            "\n## 使用示例\n\n````python\n# 注释一\n# 注释二\n"
            "## 代码里的标题\n```\n<!-- 示例里的生成说明 -->\n````\n"
        )
        create_input = explicit_input(mode="create", expected=None, body=first_body)
        ready = document_generator.generate_project_document(
            project_root=project,
            document_input=create_input,
        )
        self.assertEqual(("ready", "dry_run"), (ready["status"], ready["transaction"]))
        self.assertEqual("create", ready["mode"])
        self.assertEqual(["当前机制", "使用示例"], ready["parsed"]["sections"])
        self.assertFalse((project / generator.PROJECT_CONFIG).exists())

        # 仅复制发布内入口与共享依赖，从独立目录运行两个真实 CLI。
        published = DOCUMENT_SCRIPT.parents[3]
        copied = self.root / "published-plugin"
        entry_paths = (
            "scripts/template_catalog.py",
            "skills/setup-project/scripts/generate_project_integration.py",
            "internal/document-project/scripts/generate_project_document.py",
            "scripts/project_integration.py",
            "skills/setup-project/scripts/integration_config.py",
            "skills/setup-project/scripts/integration_discovery.py",
            "skills/setup-project/scripts/skill_assessment.py",
            "skills/setup-project/scripts/agents_block.py",
            "internal/document-project/scripts/document_common.py",
            "internal/document-project/scripts/document_roadmap.py",
            "internal/document-project/scripts/document_context.py",
        )
        for relative in entry_paths:
            destination = copied / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(published / relative, destination)
        input_path = self.root / "publication-input.json"
        self.write_json(input_path, create_input, ensure_ascii=False)
        document_cli = [sys.executable, "-I", "-B", str(copied / entry_paths[2])]
        help_result = subprocess.run(
            [*document_cli, "--help"], cwd=self.root, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(0, help_result.returncode, help_result.stdout + help_result.stderr)
        self.assertIn("--input-json", help_result.stdout)
        self.assertIn("--project-root", help_result.stdout)
        commands = (
            [sys.executable, "-B", str(copied / entry_paths[1]), "--project-root", str(project),
             "--scm-provider", "none", "--documentation-policy", "on-request",
             "--documentation-root-kind", "project-relative", "--documentation-root", "Rendering",
             "--documentation-write-authorization", "per-write-confirmation",
             "--documentation-template-catalog-path-kind", "project-relative",
             "--documentation-template-catalog-path", "templates"],
            [*document_cli, "--project-root", str(project),
             "--input-json", str(input_path)],
        )
        for command in commands:
            completed = subprocess.run(command, cwd=self.root, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
            self.assertEqual("ready", json.loads(completed.stdout)["status"])
        manifest_path = catalog / "profiles.json"
        original_manifest = manifest_path.read_bytes()
        malformed = json.loads(original_manifest)
        del malformed["profiles"][0]["required_topics"]
        self.write_json(manifest_path, malformed)
        for command in commands:
            completed = subprocess.run(command, cwd=self.root, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(2, completed.returncode, completed.stderr)
            result = json.loads(completed.stdout)
            self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
            self.assertFalse(target.exists())
            self.assertFalse((project / "docs").exists())
        manifest_path.write_bytes(original_manifest)

        created = document_generator.generate_project_document(
            project_root=project,
            document_input=create_input,
            write=True,
        )
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        self.assertEqual(ready["parsed"], created["parsed"])
        self.assertEqual(first_body.encode("utf-8"), target.read_bytes())

        crlf_original = b"\xef\xbb\xbf" + first_body.replace("\n", "\r\n").encode("utf-8")
        target.write_bytes(crlf_original)
        preimage = digest(target)
        second_body = "# 渲染管线\n\n## 当前机制\n\n第二版机制。\n"
        update_input = explicit_input(mode="update", expected=preimage, body=second_body)
        # An editor can save by renaming a new inode after the final check.
        external = b"# externally saved version\n"
        common = document_generator.document_common
        swap = common._replace_and_keep_displaced

        def save_before_replace(target_path, incoming, backup):
            if backup.name == "previous":
                saved = target_path.with_suffix(".editor")
                saved.write_bytes(external)
                saved.replace(target_path)
            return swap(target_path, incoming, backup)

        with mock.patch.object(common, "_replace_and_keep_displaced", save_before_replace):
            conflict = document_generator.generate_project_document(
                project_root=project,
                document_input=update_input, write=True,
            )
        self.assertEqual(("failed", "rolled_back"), (conflict["status"], conflict["transaction"]))
        self.assertEqual(external, target.read_bytes())
        self.assertEqual([], list(target.parent.glob(".sacha-document-*")))
        target.write_bytes(crlf_original)

        def save_at_both_replacements(target_path, incoming, backup):
            target_path.write_bytes(external if backup.name == "previous" else b"second save")
            return swap(target_path, incoming, backup)

        with mock.patch.object(common, "_replace_and_keep_displaced", save_at_both_replacements):
            conflict = document_generator.generate_project_document(
                project_root=project,
                document_input=update_input, write=True,
            )
        self.assertEqual(("failed", "partial_write"), (conflict["status"], conflict["transaction"]))
        self.assertEqual(external, target.read_bytes())
        recovery, = target.parent.glob(".sacha-document-*")
        self.assertIn(str(recovery), " ".join(conflict["conflicts"]))
        self.assertIn(b"second save", [path.read_bytes() for path in recovery.iterdir()])
        target.write_bytes(crlf_original)

        updated = document_generator.generate_project_document(
            project_root=project,
            document_input=update_input,
            write=True,
        )
        self.assertEqual(("ok", "committed"), (updated["status"], updated["transaction"]))
        written = target.read_bytes()
        self.assertTrue(written.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", written)
        self.assertNotIn(b"\n", written[3:].replace(b"\r\n", b""))
        self.assertEqual(b"\xef\xbb\xbf" + second_body.replace("\n", "\r\n").encode("utf-8"), written)

        unchanged = document_generator.generate_project_document(
            project_root=project,
            document_input=explicit_input(
                mode="update",
                expected=digest(target),
                body=second_body,
            ),
            write=True,
        )
        self.assertEqual(("ok", "no_changes"), (unchanged["status"], unchanged["transaction"]))

        stale = document_generator.generate_project_document(
            project_root=project,
            document_input=explicit_input(
                mode="update",
                expected="0" * 64,
                body=first_body,
            ),
        )
        self.assertEqual("refused", stale["status"])

        missing_preimage = explicit_input(mode="update", expected=None, body=first_body)
        refused = document_generator.generate_project_document(
            project_root=project,
            document_input=missing_preimage,
        )
        self.assertEqual("refused", refused["status"])

        wrong_trigger = explicit_input(mode="create", expected=None, body=first_body)
        wrong_trigger["trigger"] = "goal-closeout"
        refused = document_generator.generate_project_document(
            project_root=project,
            document_input=wrong_trigger,
        )
        self.assertEqual("refused", refused["status"])

        escaped = explicit_input(mode="create", expected=None, body=first_body)
        escaped["target_path"] = "../outside.md"
        refused = document_generator.generate_project_document(
            project_root=project,
            document_input=escaped,
        )
        self.assertEqual("refused", refused["status"])

        cli_input = explicit_input(mode="create", expected=None, body=first_body)
        cli_input["target_path"] = "Rendering/cli.md"
        input_path = project / "explicit-input.json"
        self.write_json(input_path, cli_input, ensure_ascii=False)
        process = subprocess.run(
            (
                sys.executable,
                "-B",
                str(DOCUMENT_SCRIPT),
                "--project-root",
                str(project),
                "--input-json",
                str(input_path),
                "--write",
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(0, process.returncode, process.stderr)
        self.assertEqual("committed", json.loads(process.stdout)["transaction"])
        self.assertTrue((target_parent / "cli.md").is_file())

    def test_implementation_policy_preserves_document_write_authorization(self) -> None:
        for policy in ("strict", "adaptive"):
            with self.subTest(policy=policy):
                project, _ = self.configured_document_project(
                    f"document-auth-{policy}",
                    policy="on-request",
                    authorization="per-write-confirmation",
                )
                config = project / generator.PROJECT_CONFIG
                original = document_generator.parse_project_config(config.read_bytes())
                updated = self.apply_setup(self.config(
                    project,
                    manage_agents=False,
                    implementation_policy=policy,
                    documentation_policy="on-request",
                    documentation_root_kind="project-relative",
                    documentation_root="docs/archive",
                    documentation_write_authorization="per-write-confirmation",
                    expected_project_config_sha256=digest(config),
                ))
                self.assertEqual("committed", updated["transaction"])
                self.assertEqual(original, document_generator.parse_project_config(config.read_bytes()))
                request = dict(project_root=project, document_input=self.document_input())
                preview = document_generator.generate_project_document(**request)
                target = Path(preview["target"])
                denied = document_generator.generate_project_document(**request, write=True)
                self.assertEqual(("refused", "no_write"), (denied["status"], denied["transaction"]))
                self.assertFalse(target.exists())
                allowed = document_generator.generate_project_document(
                    **request, write=True, per_write_confirmed=True,
                )
                self.assertEqual(("ok", "committed"), (allowed["status"], allowed["transaction"]))
                self.assertTrue(target.is_file())

    def test_project_documentation_policy_trigger_and_authorization(self) -> None:
        disabled = self.root / "documents-disabled"
        disabled.mkdir()
        self.apply_setup(self.config(disabled, manage_agents=False))
        refused = document_generator.generate_project_document(
            project_root=disabled,
            document_input=self.document_input(),
        )
        self.assertEqual(("refused", "no_write"), (refused["status"], refused["transaction"]))

        requested, _ = self.configured_document_project(
            "documents-requested",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        wrong_trigger = document_generator.generate_project_document(
            project_root=requested,
            document_input=self.document_input(trigger="goal-closeout"),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", wrong_trigger["status"])
        needs_confirmation = document_generator.generate_project_document(
            project_root=requested,
            document_input=self.document_input(),
        )
        self.assertEqual(("ready", "dry_run"), (needs_confirmation["status"], needs_confirmation["transaction"]))
        self.assertFalse(Path(needs_confirmation["target"]).exists())
        unconfirmed_write = document_generator.generate_project_document(
            project_root=requested,
            document_input=self.document_input(),
            write=True,
        )
        self.assertEqual(("refused", "no_write"), (unconfirmed_write["status"], unconfirmed_write["transaction"]))
        self.assertFalse(Path(needs_confirmation["target"]).exists())
        ready = document_generator.generate_project_document(
            project_root=requested,
            document_input=self.document_input(),
            per_write_confirmed=True,
        )
        self.assertEqual(("ready", "dry_run"), (ready["status"], ready["transaction"]))

        required, _ = self.configured_document_project(
            "documents-required",
            policy="required-at-closeout",
            authorization="bounded-closeout",
        )
        guide_without_delta = document_generator.generate_project_document(
            project_root=required,
            document_input=self.document_input(
                document_type="system-guide",
                trigger="goal-closeout",
                persistent_product_delta=False,
            ),
            write=True,
        )
        self.assertEqual(("refused", "no_write"), (guide_without_delta["status"], guide_without_delta["transaction"]))
        self.assertIn("persistent product delta", guide_without_delta["conflicts"][0])
        bounded = document_generator.generate_project_document(
            project_root=required,
            document_input=self.document_input(trigger="goal-closeout"),
        )
        self.assertEqual(("ready", "dry_run"), (bounded["status"], bounded["transaction"]))

        handover_text = "后续核对时，从项目构建配置和验证入口开始。"
        handover = self.document_input(
            title="接手说明",
            trigger="goal-closeout",
            persistent_product_delta=False,
            output_path="changes/handover.md",
            rendered_markdown=f"# 接手说明\n\n## 验证入口\n\n{handover_text}\n",
        )
        saved = document_generator.generate_project_document(
            project_root=required,
            document_input=handover,
            write=True,
        )
        self.assertEqual(("ok", "committed"), (saved["status"], saved["transaction"]))
        self.assertIn(handover_text, Path(saved["target"]).read_text(encoding="utf-8"))

        confirmation_required, archive_root = self.configured_document_project(
            "documents-required-confirmation",
            policy="required-at-closeout",
            authorization="per-write-confirmation",
        )
        unconfirmed_handover = document_generator.generate_project_document(
            project_root=confirmation_required,
            document_input=handover,
            write=True,
        )
        self.assertEqual(
            ("refused", "no_write"),
            (unconfirmed_handover["status"], unconfirmed_handover["transaction"]),
        )
        self.assertFalse((archive_root / handover["output_path"]).exists())

        explicit_without_confirmation = document_generator.generate_project_document(
            project_root=required,
            document_input=self.document_input(trigger="human-request"),
        )
        self.assertEqual("ready", explicit_without_confirmation["status"])
        explicit = document_generator.generate_project_document(
            project_root=required,
            document_input=self.document_input(trigger="human-request"),
            per_write_confirmed=True,
        )
        self.assertEqual(("ready", "dry_run"), (explicit["status"], explicit["transaction"]))

    def test_document_template_catalog_binding_and_profile_selection_are_deterministic(self) -> None:
        project = self.create_project("documents-catalog-bound")
        (project / "docs" / "archive" / "changes").mkdir(parents=True)
        catalog = project / "docs" / "templates"
        catalog.mkdir(parents=True)
        implementation = catalog / "change-archive-implementation-record-v1.md"
        implementation.write_text(
            "# {变更标题} — 实施记录\n\n## 背景与目标\n\n{目标}\n\n"
            "## 实现与数据流\n\n{实现}\n\n## 验证结果\n\n{验证}\n",
            encoding="utf-8",
        )
        pipeline = catalog / "system-guide-pipeline-overview-v1.md"
        pipeline.write_text(
            "# {系统名称} 管线全景\n\n## 阅读导航\n\n{导航}\n\n"
            "## 输入到运行时\n\n{管线}\n\n## 验证与维护\n\n{验证}\n",
            encoding="utf-8",
        )
        roadmap_template = catalog / "roadmap-project-roadmap-v1.md"
        roadmap_template.write_text(
            "# {项目或目标} Roadmap\n\n## 目标与完成形态\n\n{目标}\n\n"
            "## 当前状态\n\n{状态}\n\n## 路线原则\n\n{原则}\n\n"
            "## 阶段路线\n\n{阶段}\n\n## Spec 映射\n\n{映射}\n\n"
            "## 决策前沿\n\n{决定}\n\n## Unknown\n\n{未知}\n\n"
            "## 排除范围\n\n{排除}\n\n## 主要项目位置与依据\n\n{依据}\n",
            encoding="utf-8",
        )
        legacy_roadmap_topics = [
            LEGACY_ROADMAP_TITLES.get(heading, heading)
            for heading in document_generator.ROADMAP_REQUIRED_HEADINGS
        ]
        profiles = [
            {
                "id": "rendering-implementation-record-v1",
                "document_type": "change-archive",
                "primary_purpose": "record",
                "primary_question": "这次改了什么，为什么这样改，如何验证",
                "choose_when": ["重点是实施和验证"],
                "avoid_when": ["重点是完整系统管线"],
                "required_topics": ["目标", "结果", "验证边界"],
                "optional_sections": ["目录", "文件表"],
                "template": implementation.name,
                "reference_samples": [],
            },
            {
                "id": "rendering-pipeline-overview-v1",
                "document_type": "system-guide",
                "primary_purpose": "explain",
                "primary_question": "这个系统或管线现在如何工作",
                "choose_when": ["存在端到端生命周期"],
                "avoid_when": ["只记录一次改动"],
                "required_topics": ["用途与边界", "数据流", "验证边界"],
                "optional_sections": ["导航", "历史"],
                "template": pipeline.name,
                "reference_samples": [],
            },
            {
                "id": "project-roadmap-v1",
                "document_type": "roadmap",
                "primary_purpose": "plan",
                "primary_question": "长期目标如何分阶段并映射到 Spec",
                "choose_when": ["需要跨阶段路线"],
                "avoid_when": ["只需要单个 Spec"],
                "required_topics": legacy_roadmap_topics,
                "optional_sections": ["阅读导航", "修订记录"],
                "template": roadmap_template.name,
                "reference_samples": [],
            },
        ]
        manifest = catalog / "profiles.json"
        self.write_json(
            manifest,
            {
                "schema_version": 1,
                "selection": {
                    "strategy": "manifest-ranked",
                    "read_templates_before_selection": False,
                    "tie_policy": "ask-human",
                    "allow_profile_merge": False,
                    "fallback_profile": "rendering-implementation-record-v1",
                },
                "generation_policy": self.documentation_generation_policy(),
                "profiles": profiles,
            },
            ensure_ascii=False,
        )

        config = self.config(
            project,
            manage_agents=False,
            documentation_policy="on-request",
            documentation_root_kind="project-relative",
            documentation_root="docs/archive",
            documentation_write_authorization="per-write-confirmation",
            documentation_template_catalog_path_kind="project-relative",
            documentation_template_catalog_path="docs/templates",
            roadmap_root_kind="project-relative",
            roadmap_root="docs/roadmap",
        )
        (project / "docs" / "roadmap").mkdir()
        dry_run = generator.run_setup(config)
        original_pipeline_before_setup = pipeline.read_text(encoding="utf-8")
        pipeline.write_text(
            original_pipeline_before_setup + "\n<!-- independent template update -->\n",
            encoding="utf-8",
        )
        configured = generator.run_setup(
            config,
            write=True,
        )
        self.assertEqual("ok", configured["status"], configured["conflicts"])
        pipeline.write_text(original_pipeline_before_setup, encoding="utf-8")
        binding = configured["documentation"]["template_catalog"]
        self.assertEqual(
            {"path_kind": "project-relative", "path": "docs/templates", "portability": "portable"},
            binding,
        )
        workflow = project / generator.PROJECT_CONFIG

        rendered = (
            "# 功能变更 — 实施记录\n\n## 背景与目标\n\n完成持久功能。\n\n"
            "## 实现与数据流\n\n入口到持久化。\n\n## 验证结果\n\n运行验证通过。\n"
        )
        publication = self.document_input(
            title="功能变更 — 实施记录",
            template_profile="rendering-implementation-record-v1",
            rendered_markdown=rendered,
        )
        ready = document_generator.generate_project_document(
            project_root=project,
            document_input=publication,
            per_write_confirmed=True,
        )
        self.assertEqual(("ready", "dry_run"), (ready["status"], ready["transaction"]))
        self.assertEqual("project-catalog", ready["template"]["source"])
        self.assertEqual("rendering-implementation-record-v1", ready["template"]["profile"])
        self.assertNotIn("sha256", ready["template"])

        system_ready = document_generator.generate_project_document(
            project_root=project,
            document_input=self.document_input(
                document_type="system-guide",
                title="烘焙管线 管线全景",
                output_path="changes/pipeline.md",
                template_profile="rendering-pipeline-overview-v1",
                rendered_markdown=(
                    "# 烘焙管线 管线全景\n\n"
                    "## 结论、边界与主链路\n\n"
                    "本系统覆盖资产输入、核心处理到运行消费；当前只验证主路径，"
                    "未覆盖异常恢复。\n"
                ),
            ),
            per_write_confirmed=True,
        )
        self.assertEqual("ready", system_ready["status"])
        self.assertEqual("rendering-pipeline-overview-v1", system_ready["template"]["profile"])
        self.assertEqual(
            ["用途与边界", "数据流", "验证边界"],
            system_ready["template"]["required_topics"],
        )

        roadmap_ready = document_generator.generate_project_document(
            project_root=project,
            document_input=self.roadmap_input(template_profile="project-roadmap-v1"),
            per_write_confirmed=True,
        )
        self.assertEqual("ready", roadmap_ready["status"])
        self.assertEqual("project-catalog", roadmap_ready["template"]["source"])
        self.assertEqual("project-roadmap-v1", roadmap_ready["template"]["profile"])
        self.assertEqual(
            legacy_roadmap_topics,
            roadmap_ready["template"]["required_topics"],
        )
        self.assertEqual(
            list(document_generator.ROADMAP_REQUIRED_HEADINGS),
            roadmap_ready["parsed"]["sections"],
        )

        template_instruction = document_generator.generate_project_document(
            project_root=project,
            document_input={
                **publication,
                "rendered_markdown": (
                    "# 功能变更 — 实施记录\n\n<!-- 生成说明：不要保留 -->\n\n"
                    "## 结果\n\n已经完成。\n"
                ),
            },
            per_write_confirmed=True,
        )
        self.assertEqual("refused", template_instruction["status"])

        original_template = implementation.read_text(encoding="utf-8")
        implementation.write_text(original_template + "\n<!-- drift -->\n", encoding="utf-8")
        drift = document_generator.generate_project_document(
            project_root=project,
            document_input=publication,
            per_write_confirmed=True,
        )
        self.assertEqual("ready", drift["status"])
        self.assertEqual(str(implementation.resolve()), drift["template"]["path"])
        implementation.write_text(original_template, encoding="utf-8")

        original_pipeline = pipeline.read_text(encoding="utf-8")
        pipeline.write_text(original_pipeline + "\n<!-- unrelated update -->\n", encoding="utf-8")
        unrelated_template_update = document_generator.generate_project_document(
            project_root=project,
            document_input=publication,
            per_write_confirmed=True,
        )
        self.assertEqual("ready", unrelated_template_update["status"])
        self.assertEqual(
            str(implementation.resolve()),
            unrelated_template_update["template"]["path"],
        )
        pipeline.write_text(original_pipeline, encoding="utf-8")

        preserve = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                scm_provider=None,
                spec_base_kind=None,
                spec_base=None,
                documentation_policy=None,
                documentation_root_kind=None,
                documentation_root=None,
                documentation_write_authorization=None,
            )
        )
        self.assertEqual(binding, preserve["documentation"]["template_catalog"])

        workflow_hash = digest(workflow)
        cleared = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                scm_provider=None,
                spec_base_kind=None,
                spec_base=None,
                documentation_policy=None,
                documentation_root_kind=None,
                documentation_root=None,
                documentation_write_authorization=None,
                clear_documentation_template_catalog=True,
                expected_project_config_sha256=workflow_hash,
            )
        )
        self.assertNotIn("template_catalog", cleared["documentation"])

    def test_change_archive_canonical_fallback_ignores_document_root_style_samples(self) -> None:
        project, document_root = self.configured_document_project(
            "documents-canonical-template",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        decoy = document_root / "random-implementation-style.md"
        decoy.write_text("# 随机抽样风格\n\n这不是已绑定模板。\n", encoding="utf-8")
        rendered = fill_bundled_template(
            document_generator.CANONICAL_CHANGE_ARCHIVE_TEMPLATE.read_text(
                encoding="utf-8"
            ),
            {"{变更标题}": "功能变更"},
        )
        fallback_input = self.document_input(title="功能变更 — 实施记录", rendered_markdown=rendered)
        first = document_generator.generate_project_document(
            project_root=project,
            document_input=fallback_input,
            per_write_confirmed=True,
        )
        decoy.write_text("# 另一个随机风格\n", encoding="utf-8")
        second = document_generator.generate_project_document(
            project_root=project,
            document_input=fallback_input,
            per_write_confirmed=True,
        )
        self.assertEqual("bundled-fallback", first["template"]["source"])
        self.assertEqual(
            document_generator.CANONICAL_CHANGE_ARCHIVE_PROFILE,
            first["template"]["profile"],
        )
        self.assertNotIn("sha256", first["template"])
        self.assertNotIn("sha256", second["template"])
        self.assertEqual(first["sha256"], second["sha256"])

        system_rendered = fill_bundled_template(
            document_generator.CANONICAL_SYSTEM_GUIDE_TEMPLATE.read_text(
                encoding="utf-8"
            ),
            {"{系统名称}": "文档系统", "{系统}": "文档系统"},
        )
        system = document_generator.generate_project_document(
            project_root=project,
            document_input=self.document_input(
                document_type="system-guide",
                title="文档系统 系统全景",
                output_path="changes/system.md",
                rendered_markdown=system_rendered,
            ),
            per_write_confirmed=True,
        )
        self.assertEqual("ready", system["status"], system["conflicts"])
        self.assertEqual("bundled-fallback", system["template"]["source"])

    def test_document_template_catalog_rejects_implicit_scan_without_binding(self) -> None:
        project, document_root = self.configured_document_project(
            "documents-no-catalog-scan",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        (document_root / "profiles.json").write_text("{}", encoding="utf-8")
        bundled = document_generator.generate_project_document(
            project_root=project,
            document_input=self.document_input(),
            per_write_confirmed=True,
        )
        self.assertEqual(("ready", "dry_run"), (bundled["status"], bundled["transaction"]))
        self.assertEqual("bundled-fallback", bundled["template"]["source"])
        selected = document_generator.generate_project_document(
            project_root=project,
            document_input=self.document_input(template_profile="rendering-implementation-record-v1"),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", selected["status"])
        self.assertIn("requires a bound project catalog", selected["conflicts"][0])

    def test_document_template_catalog_rejects_preselection_reads_and_missing_files(self) -> None:
        for name, preselect, create_template in (
            ("preselect", True, True),
            ("missing", False, False),
            ("quota", False, True),
        ):
            with self.subTest(name=name):
                project = self.create_project(f"documents-catalog-{name}")
                catalog = project / "templates"
                catalog.mkdir()
                if create_template:
                    (catalog / "record.md").write_text(
                        "# {标题}\n\n## 结果\n\n{内容}\n",
                        encoding="utf-8",
                    )
                self.write_json(
                    catalog / 'profiles.json',
                    {
                        "schema_version": 1,
                        "selection": {
                            "strategy": "manifest-ranked",
                            "read_templates_before_selection": preselect,
                            "tie_policy": "ask-human",
                            "allow_profile_merge": False,
                            "fallback_profile": "record-v1",
                        },
                        "generation_policy": self.documentation_generation_policy(
                            minimum_section_count=1 if name == "quota" else 0
                        ),
                        "profiles": [
                            {
                                "id": "record-v1",
                                "document_type": "change-archive",
                                "primary_purpose": "record",
                                "primary_question": "这次改了什么",
                                "choose_when": ["存在持久改动"],
                                "avoid_when": ["纯问答"],
                                "required_topics": ["目标", "结果"],
                                "optional_sections": ["目录"],
                                "template": "record.md",
                                "reference_samples": [],
                            }
                        ],
                    },
                    ensure_ascii=False,
                )
                result = generator.run_setup(
                    self.config(
                        project,
                        manage_agents=False,
                        documentation_policy="on-request",
                        documentation_root_kind="project-relative",
                        documentation_root="docs/archive",
                        documentation_write_authorization="per-write-confirmation",
                        documentation_template_catalog_path_kind="project-relative",
                        documentation_template_catalog_path="templates",
                    )
                )
                self.assertEqual("refused", result["status"])

    def test_project_documentation_cli_dry_run_create_parse_and_no_overwrite(self) -> None:
        project, document_root = self.configured_document_project(
            "documents-cli",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        document = self.document_input()
        input_path = project / "document-input.json"
        self.write_json(input_path, document, ensure_ascii=False)
        command = (
            sys.executable,
            "-B",
            str(DOCUMENT_SCRIPT),
            "--project-root",
            str(project),
            "--input-json",
            str(input_path),
            "--per-write-confirmed",
        )
        dry_run = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(0, dry_run.returncode, dry_run.stderr)
        self.assertEqual("ready", json.loads(dry_run.stdout)["status"])
        target = document_root / "changes" / "feature.md"
        self.assertFalse(target.exists())

        created = subprocess.run(
            (*command, "--write"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(0, created.returncode, created.stderr)
        result = json.loads(created.stdout)
        self.assertEqual(("ok", "committed"), (result["status"], result["transaction"]))
        self.assertEqual(
            {"title": "功能变更存档", "sections": ["变更与结果", "验证与限制"]},
            result["parsed"],
        )
        original = target.read_bytes()
        self.assertEqual(document["rendered_markdown"].encode("utf-8"), original)

        guide_input = self.document_input(
            document_type="system-guide",
            title="系统使用指南",
            output_path="changes/system-guide.md",
        )
        guide = document_generator.generate_project_document(
            project_root=project,
            document_input=guide_input,
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed"), (guide["status"], guide["transaction"]))
        self.assertEqual(
            {"title": "系统使用指南", "sections": ["用途与数据流", "使用限制"]},
            guide["parsed"],
        )
        self.assertEqual(
            guide_input["rendered_markdown"].encode("utf-8"),
            (document_root / "changes" / "system-guide.md").read_bytes(),
        )

        repeated = subprocess.run(
            (*command, "--write"),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(2, repeated.returncode)
        self.assertEqual("refused", json.loads(repeated.stdout)["status"])
        self.assertEqual(original, target.read_bytes())

    def test_publication_refuses_legacy_sections_without_writing(self) -> None:
        project, _ = self.configured_document_project(
            "documents-reject-structured-input",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        profile = self.document_input()
        structured = {**profile, "sections": {"conclusion": "已经完成。"}}
        old_input = {key: item for key, item in structured.items() if key not in {"template_profile", "rendered_markdown"}}
        original_paths = set(project.rglob("*"))
        for document in (old_input, structured):
            with self.subTest(has_profile="template_profile" in document):
                with self.assertRaisesRegex(document_generator.DocumentError, "no longer accepts sections"):
                    document_generator.parse_document_input(document)
                result = document_generator.generate_project_document(
                    project_root=project,
                    document_input=document,
                    write=True,
                    per_write_confirmed=True,
                )
                self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                self.assertIn("no longer accepts sections", result["conflicts"][0])
                self.assertIsNone(result["target"])
                self.assertEqual(original_paths, set(project.rglob("*")))

    def test_profile_fenced_comments_and_business_fields_are_allowed(self) -> None:
        template = {"text": "# {系统名称}"}
        for document_type in ("change-archive", "system-guide"):
            for fence in ("```", "~~~~"):
                with self.subTest(document_type=document_type, fence=fence):
                    text = (
                        "# 渲染管线\n\n## 机制\n\n"
                        f"{fence}python\n# 注释一\n# 注释二\n"
                        'thread_id = 42\npattern = r"\\\\"\n'
                        f"{fence}\n"
                    )
                    self.assertEqual(text.encode("utf-8"), document_generator.render_profile_document(
                        {"document_type": document_type, "title": "渲染管线", "rendered_markdown": text},
                        template,
                    ))

    def test_profile_placeholders_are_checked_outside_fences_only(self) -> None:
        document = {"document_type": "system-guide", "title": "渲染管线"}
        prefix = "# 渲染管线\n\n## 用法\n\n"
        for fence in ("```", "~~~"):
            template = {"text": f"# {{待替换}}\n\n{fence}text\n{{模板代码示例}}\n{fence}\n"}
            for text, error in (
                (prefix + f"{fence}text\n{{待替换}}\n{fence}\n", None),
                (prefix + "参数格式为 {模板代码示例}。\n", None),
                (prefix + f"{fence}\n代码示例\n{fence}\n\n{{待替换}}\n", "template placeholders"),
            ):
                with self.subTest(fence=fence, text=text):
                    submitted = {**document, "rendered_markdown": text}
                    if error is None:
                        self.assertEqual(text.encode("utf-8"), document_generator.render_profile_document(submitted, template))
                    else:
                        with self.assertRaisesRegex(document_generator.DocumentError, error):
                            document_generator.render_profile_document(submitted, template)

    def test_profile_fenced_comments_count_as_content_but_empty_subheadings_fail(self) -> None:
        template = {"text": "# {系统名称}"}
        prefix = "# 渲染管线\n\n## 机制\n\n"
        for document_type in ("change-archive", "system-guide"):
            with self.subTest(document_type=document_type):
                text = prefix + "```sh\n# 注释\n# 另一行注释\n```\n"
                document = {"document_type": document_type, "title": "渲染管线", "rendered_markdown": text}
                self.assertEqual(text.encode("utf-8"), document_generator.render_profile_document(document, template))
                for empty_child in (prefix + "### 子章节\n", text + "\n### 子章节\n\n---\n"):
                    with self.assertRaisesRegex(document_generator.DocumentError, "heading without substantive content"):
                        document_generator.render_profile_document({**document, "rendered_markdown": empty_child}, template)

    def test_profile_code_fence_does_not_hide_private_references_or_later_instructions(self) -> None:
        template = {"text": "# {系统名称}"}
        prefix = "# 渲染管线\n\n## 机制\n\n"
        fenced = "~~~html\n<!-- 示例里的生成说明 -->\n~~~\n"
        document = {"document_type": "system-guide", "title": "渲染管线"}
        self.assertEqual(
            (prefix + fenced).encode("utf-8"),
            document_generator.render_profile_document(
                {**document, "rendered_markdown": prefix + fenced}, template,
            ),
        )
        for body, error in (
            (prefix + fenced + "<!-- 生成说明 -->\n", "template-author instructions"),
            *((prefix + fenced.replace("示例里的生成说明", private), "internal or machine-local")
              for private in (
                  ".codex/sessions/trace", "execution-report.md", "review.md", "source_thread_id",
                  "<codex_delegation", "SO-ABC123", "C:\\private\\trace", "D:/private/trace",
                  "C:\\", "D:/", r"\\server\share\trace", r"\\server/share/trace",
              )),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(document_generator.DocumentError, error):
                document_generator.render_profile_document({**document, "rendered_markdown": body}, template)

    def test_project_documentation_atomic_failure_is_not_reported_as_ready(self) -> None:
        project, document_root = self.configured_document_project(
            "documents-atomic-failure",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        with mock.patch.object(
            document_generator.os,
            "link",
            side_effect=PermissionError("fault injection"),
        ):
            failed = document_generator.generate_project_document(
                project_root=project,
                document_input=self.document_input(),
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(("failed", "no_write"), (failed["status"], failed["transaction"]))
        self.assertFalse((document_root / "changes" / "feature.md").exists())

    def test_configured_publication_rolls_back_failed_post_write_profile_validation(self) -> None:
        project, document_root = self.configured_document_project(
            "documents-profile-write-validation",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        document = self.document_input()
        generated = document["rendered_markdown"].encode("utf-8")
        with mock.patch.object(
            document_generator,
            "render_profile_document",
            side_effect=[generated, generated + b"\n"],
        ) as render:
            failed = document_generator.generate_project_document(
                project_root=project,
                document_input=document,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(2, render.call_count)
        self.assertEqual(("failed", "rolled_back"), (failed["status"], failed["transaction"]))
        self.assertIn("post-write profile document validation failed", failed["conflicts"])
        self.assertEqual([], list((document_root / "changes").iterdir()))

    def _configured_update_fixture(
        self, name: str, *, root_kind: str = "external-absolute", document_type: str = "system-guide",
    ):
        archive = str(self.root / f"{name}-wiki") if root_kind == "external-absolute" else "docs/archive"
        project, document_root = self.configured_document_project(
            name,
            policy="required-at-closeout",
            authorization="bounded-closeout",
            root_kind=root_kind,
            documentation_root=archive,
        )
        document = self.document_input(document_type=document_type)
        target = document_root / document["output_path"]
        original = b"\xef\xbb\xbf" + document["rendered_markdown"].replace("\n", "\r\n").encode("utf-8")
        target.write_bytes(original)
        update = {
            **document,
            "mode": "update",
            "expected_target_sha256": digest(target).lower(),
            "rendered_markdown": document["rendered_markdown"] + "\n## 更新说明\n\n增加维护入口。\n",
        }
        return project, target, original, update

    def test_configured_publication_updates_preserve_format_and_require_confirmation(self) -> None:
        for root_kind in ("external-absolute", "project-relative"):
            for document_type in ("system-guide", "change-archive"):
                with self.subTest(root_kind=root_kind, document_type=document_type):
                    project, target, original, document = self._configured_update_fixture(
                        f"{root_kind}-{document_type}", root_kind=root_kind, document_type=document_type,
                    )
                    original_hash = digest(target)
                    ready = document_generator.generate_project_document(
                        project_root=project, document_input=document,
                    )
                    self.assertEqual(("ready", "dry_run", "update"), (
                        ready["status"], ready["transaction"], ready["mode"],
                    ))
                    self.assertEqual(target.resolve(), Path(ready["target"]))
                    self.assertEqual(original_hash, ready["preimage_sha256"])
                    self.assertEqual(original, target.read_bytes())

                    denied = document_generator.generate_project_document(
                        project_root=project, document_input=document, write=True,
                    )
                    self.assertEqual(("refused", "no_write"), (denied["status"], denied["transaction"]))
                    self.assertIn("requires explicit per-write confirmation", denied["conflicts"][0])
                    self.assertEqual(original, target.read_bytes())

                    updated = document_generator.generate_project_document(
                        project_root=project, document_input=document, write=True, per_write_confirmed=True,
                    )
                    self.assertEqual(("ok", "committed", "update"), (
                        updated["status"], updated["transaction"], updated["mode"],
                    ))
                    self.assertEqual(original_hash, updated["preimage_sha256"])
                    expected = b"\xef\xbb\xbf" + document["rendered_markdown"].replace("\n", "\r\n").encode("utf-8")
                    self.assertEqual(expected, target.read_bytes())
                    self.assertEqual(ready["sha256"], updated["sha256"])
                    self.assertEqual(digest(target), updated["sha256"])

                    unchanged = document_generator.generate_project_document(
                        project_root=project,
                        document_input={**document, "expected_target_sha256": digest(target)},
                        write=True,
                        per_write_confirmed=True,
                    )
                    self.assertEqual(("ok", "no_changes"), (unchanged["status"], unchanged["transaction"]))
                    self.assertEqual(expected, target.read_bytes())
                    self.assertEqual([target], list(target.parent.iterdir()))

    def test_configured_update_rejects_invalid_input_and_default_create_still_refuses_overwrite(self) -> None:
        project, target, original, update = self._configured_update_fixture("configured-update-denied")
        base = self.document_input(document_type="system-guide")
        original_hash = digest(target)
        cases = (
            (base, "output target already exists; overwrite is forbidden"),
            ({**base, "mode": "update"}, "must be provided together"),
            ({**base, "expected_target_sha256": original_hash}, "must be provided together"),
            ({**base, "mode": "create", "expected_target_sha256": original_hash}, "create must not provide"),
            ({**update, "mode": "append"}, "mode must be create or update"),
            ({**update, "expected_target_sha256": None}, "update requires expected_target_sha256"),
            ({**update, "expected_target_sha256": "not-a-hash"}, "64-character SHA-256"),
            ({**update, "expected_target_sha256": "0" * 64}, "output target preimage SHA-256 changed"),
            ({**update, "trigger": "goal-closeout"}, "output target update requires a Human request"),
            ({**update, "output_path": "changes/missing.md"}, "update target is absent or not a file"),
        )
        for document, error in cases:
            with self.subTest(error=error, mode=document.get("mode")):
                result = document_generator.generate_project_document(
                    project_root=project, document_input=document, write=True, per_write_confirmed=True,
                )
                self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                self.assertIn(error, result["conflicts"][0])
                self.assertEqual(original, target.read_bytes())
                self.assertEqual([target], list(target.parent.iterdir()))

        created = document_generator.generate_project_document(
            project_root=project,
            document_input={**base, "output_path": "changes/new.md", "mode": "create", "expected_target_sha256": None},
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed", "create", None), (
            created["status"], created["transaction"], created["mode"], created["preimage_sha256"],
        ))
        self.assertEqual(base["rendered_markdown"].encode("utf-8"), (target.parent / "new.md").read_bytes())
        self.assertEqual(original, target.read_bytes())

    def test_configured_update_refuses_symlink_targets_and_paths_outside_the_document_root(self) -> None:
        project, target, original, update = self._configured_update_fixture("configured-update-paths")
        outside = self.root / "outside.md"
        outside.write_bytes(original)

        def attempt(document):
            return document_generator.generate_project_document(
                project_root=project, document_input=document, write=True, per_write_confirmed=True,
            )

        escaped = attempt({**update, "output_path": "../outside.md"})
        self.assertEqual(("refused", "no_write"), (escaped["status"], escaped["transaction"]))
        self.assertIn("output_path", escaped["conflicts"][0])

        resolve = Path.resolve
        with mock.patch.object(Path, "resolve", autospec=True, side_effect=(
            lambda path, *args, **kwargs: outside if path == target else resolve(path, *args, **kwargs)
        )):
            redirected = attempt(update)
        self.assertEqual(("refused", "no_write"), (redirected["status"], redirected["transaction"]))
        self.assertIn("output target escapes Project Documentation root", redirected["conflicts"])
        self.assertEqual(original, target.read_bytes())

        target.unlink()
        try:
            target.symlink_to(outside)
        except (OSError, NotImplementedError):
            # Exercise the target guard even on Windows accounts without symlink privileges.
            is_symlink = Path.is_symlink
            with mock.patch.object(Path, "is_symlink", autospec=True, side_effect=(
                lambda path: path == target or is_symlink(path)
            )):
                linked = attempt(update)
        else:
            linked = attempt(update)
            self.assertTrue(target.is_symlink())
        self.assertEqual(("refused", "no_write"), (linked["status"], linked["transaction"]))
        self.assertIn("output target must not be a symbolic link", linked["conflicts"])
        self.assertEqual(original, outside.read_bytes())

    def test_external_publication_update_preserves_concurrent_saves_and_rolls_back_validation_failure(self) -> None:
        project, target, original, update = self._configured_update_fixture("external-update-conflicts")
        concurrent = b"# Concurrent editor save\n"

        def apply():
            return document_generator.generate_project_document(
                project_root=project, document_input=update, write=True, per_write_confirmed=True,
            )

        check_template = document_generator._check_template_unchanged

        def save_before_final_preimage(*args):
            check_template(*args)
            target.write_bytes(concurrent)

        with mock.patch.object(document_generator, "_check_template_unchanged", save_before_final_preimage):
            refused = apply()
        self.assertEqual(("failed", "no_write"), (refused["status"], refused["transaction"]))
        self.assertIn("output target preimage SHA-256 changed", refused["conflicts"])
        self.assertEqual(concurrent, target.read_bytes())
        target.write_bytes(original)

        common = document_generator.document_common
        swap = common._replace_and_keep_displaced

        def save_during_swap(target_path, incoming, backup):
            if backup.name == "previous":
                saved = target_path.with_suffix(".editor")
                saved.write_bytes(concurrent)
                saved.replace(target_path)
            return swap(target_path, incoming, backup)

        with mock.patch.object(common, "_replace_and_keep_displaced", save_during_swap):
            conflict = apply()
        self.assertEqual(("failed", "rolled_back"), (conflict["status"], conflict["transaction"]))
        self.assertIn("concurrent save restored", conflict["conflicts"][0])
        self.assertEqual(concurrent, target.read_bytes())
        self.assertEqual([target], list(target.parent.iterdir()))
        target.write_bytes(original)

        rendered = update["rendered_markdown"].encode("utf-8")
        with mock.patch.object(
            document_generator, "render_profile_document", side_effect=[rendered, rendered + b"\n"],
        ):
            failed = apply()
        self.assertEqual(("failed", "rolled_back"), (failed["status"], failed["transaction"]))
        self.assertIn("post-write profile document validation failed", failed["conflicts"])
        self.assertEqual(original, target.read_bytes())
        self.assertEqual([target], list(target.parent.iterdir()))

    def test_project_documentation_refuses_unreachable_escape_and_root_boundaries(self) -> None:
        project = self.create_project("documents-unreachable")
        missing = self.root / "missing-documentation-root"
        setup = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                documentation_policy="on-request",
                documentation_root_kind="external-absolute",
                documentation_root=str(missing),
                documentation_write_authorization="per-write-confirmation",
            ),
        )
        self.assertEqual("committed", setup["transaction"])
        unreachable = document_generator.generate_project_document(
            project_root=project,
            document_input=self.document_input(),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", unreachable["status"])

        bounded, _ = self.configured_document_project(
            "documents-bounds",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        escaped = document_generator.generate_project_document(
            project_root=bounded,
            document_input=self.document_input(output_path="../outside.md"),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", escaped["status"])
        self.assertFalse((bounded / "outside.md").exists())

        workflow = bounded / generator.PROJECT_CONFIG
        original = workflow.read_text(encoding="utf-8")
        for unsafe_root in ("G:\\", "\\\\server\\share\\"):
            with self.subTest(unsafe_root=unsafe_root):
                content = json.loads(original)
                content["documentation"].update(root=unsafe_root, root_kind="external-absolute", portability="non-portable")
                self.write_json(workflow, content)
                refused = document_generator.generate_project_document(
                    project_root=bounded,
                    document_input=self.document_input(),
                    per_write_confirmed=True,
                )
                self.assertEqual("refused", refused["status"])
        workflow.write_text(original, encoding="utf-8")

    def test_project_documentation_rejects_internal_references_and_invalid_integration(self) -> None:
        project, _ = self.configured_document_project(
            "documents-content",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        document = self.document_input()
        document["rendered_markdown"] += (
            "\n## 实现说明\n\n"
            "详情见 spec.md，缓存位于 cache/evidence.json，业务标识 019fa2ed-c03f-7b42-8962-cb9c4bed6416。\n"
        )
        allowed = document_generator.generate_project_document(
            project_root=project,
            document_input=document,
        )
        self.assertEqual(("ready", "dry_run"), (allowed["status"], allowed["transaction"]))
        self.assertFalse(Path(allowed["target"]).exists())

        workflow = project / generator.PROJECT_CONFIG
        content = json.loads(workflow.read_bytes())
        content["schema_version"] = 4
        self.write_json(workflow, content)
        unresolved = document_generator.generate_project_document(
            project_root=project,
            document_input=self.document_input(),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", unresolved["status"])
