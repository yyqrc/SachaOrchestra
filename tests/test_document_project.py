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
        ProjectTestCase,
        digest,
        document_generator,
        fill_bundled_template,
        generator,
    )
else:
    from project_test_support import (
        DOCUMENT_SCRIPT,
        ProjectTestCase,
        digest,
        document_generator,
        fill_bundled_template,
        generator,
    )


LEGACY_ROADMAP_TITLES = {
    "目标与预期结果": "目标与完成形态",
    "各阶段对应的实施规格": "Spec 映射",
    "待决定事项": "决策前沿",
    "待查明的问题": "Unknown",
}


class DocumentProjectTests(ProjectTestCase):
    def test_workflow_refresh_and_publication_keep_distinct_decision_checks(self) -> None:
        rule = (
            f"{generator.GENERATOR_MARKER}\r\n"
            "<!-- Schema Version: 3 -->\r\n"
            "- Spec：`docs/plan`\r\n"
            "### Project documentation\r\n"
            "- document types = `change-archive`、`system-guide`\r\n"
            "- policy = `on-request`\r\n"
            "- root kind = `project-relative`\r\n"
            "- root = `docs/archive`\r\n"
            "- portability = `portable`\r\n"
            "- write authorization = `per-write-confirmation`\r\n"
        )
        data = rule.encode("utf-8-sig")
        for candidate in (data, data + "### Unresolved\r\n- 待确认\r\n".encode("utf-8")):
            refreshed = generator._parse_existing_project_values(candidate)
            self.assertEqual("docs/archive", refreshed["documentation"]["root"])
            self.assertEqual("docs/plan", refreshed["spec_storage"]["root"])
        publication = document_generator.parse_project_integration(data)
        self.assertEqual("docs/archive", publication["root"])
        self.assertEqual("docs/CONTEXT.md", publication["context_path"])
        with self.assertRaisesRegex(document_generator.DocumentError, "unresolved decisions"):
            document_generator.parse_project_integration(
                data + "### Unresolved\r\n- 待确认\r\n".encode("utf-8")
            )
        multiline_root = data.replace(b"`docs/archive`", b"`docs/archive\r\n`")
        refreshed = generator._parse_existing_project_values(multiline_root)
        self.assertEqual("docs/archive\r\n", refreshed["documentation"]["root"])
        with self.assertRaisesRegex(document_generator.DocumentError, "field is missing: root"):
            document_generator.parse_project_integration(multiline_root)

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
        (catalog / "profiles.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "selection": {
                        "strategy": "manifest-ranked",
                        "read_templates_before_selection": False,
                        "tie_policy": "ask-human",
                        "allow_profile_merge": False,
                        "allow_ad_hoc_profile": False,
                    },
                    "generation_policy": self.documentation_generation_policy(),
                    "profiles": [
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
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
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
            "\n````html\n```\n<!-- 示例里的生成说明 -->\n````\n"
        )
        create_input = explicit_input(mode="create", expected=None, body=first_body)
        ready = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=create_input,
        )
        self.assertEqual(("ready", "dry_run"), (ready["status"], ready["transaction"]))
        self.assertEqual("create", ready["mode"])
        self.assertFalse((project / "docs" / "workflow-rule.md").exists())

        # 仅复制发布内入口与共享依赖，从独立目录运行两个真实 CLI。
        published = DOCUMENT_SCRIPT.parents[3]
        copied = self.root / "published-plugin"
        entry_paths = (
            "scripts/template_catalog.py",
            "skills/setup-project/scripts/generate_project_integration.py",
            "internal/document-project/scripts/generate_project_document.py",
            "scripts/project_integration.py",
        )
        for relative in entry_paths:
            destination = copied / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(published / relative, destination)
        input_path = self.root / "publication-input.json"
        input_path.write_text(json.dumps(create_input, ensure_ascii=False), encoding="utf-8")
        commands = (
            [sys.executable, "-B", str(copied / entry_paths[1]), "--project-root", str(project),
             "--scm-provider", "none", "--documentation-policy", "on-request",
             "--documentation-root-kind", "project-relative", "--documentation-root", "Rendering",
             "--documentation-write-authorization", "per-write-confirmation",
             "--documentation-template-catalog-path-kind", "project-relative",
             "--documentation-template-catalog-path", "templates"],
            [sys.executable, "-B", str(copied / entry_paths[2]), "--project-root", str(project),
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
        manifest_path.write_text(json.dumps(malformed), encoding="utf-8")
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input=create_input,
            write=True,
        )
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        self.assertEqual(first_body.encode("utf-8"), target.read_bytes())

        crlf_original = b"\xef\xbb\xbf" + first_body.replace("\n", "\r\n").encode("utf-8")
        target.write_bytes(crlf_original)
        preimage = digest(target)
        second_body = "# 渲染管线\n\n## 当前机制\n\n第二版机制。\n"
        update_input = explicit_input(mode="update", expected=preimage, body=second_body)
        # An editor can save by renaming a new inode after the final check.
        external = b"# externally saved version\n"
        swap = document_generator._replace_and_keep_displaced

        def save_before_replace(target_path, incoming, backup):
            if backup.name == "previous":
                saved = target_path.with_suffix(".editor")
                saved.write_bytes(external)
                saved.replace(target_path)
            return swap(target_path, incoming, backup)

        with mock.patch.object(document_generator, "_replace_and_keep_displaced", save_before_replace):
            conflict = document_generator.generate_project_document(
                project_root=project, workflow_rule_path="docs/workflow-rule.md",
                document_input=update_input, write=True,
            )
        self.assertEqual(("failed", "rolled_back"), (conflict["status"], conflict["transaction"]))
        self.assertEqual(external, target.read_bytes())
        self.assertEqual([], list(target.parent.glob(".sacha-document-*")))
        target.write_bytes(crlf_original)

        def save_at_both_replacements(target_path, incoming, backup):
            target_path.write_bytes(external if backup.name == "previous" else b"second save")
            return swap(target_path, incoming, backup)

        with mock.patch.object(document_generator, "_replace_and_keep_displaced", save_at_both_replacements):
            conflict = document_generator.generate_project_document(
                project_root=project, workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input=missing_preimage,
        )
        self.assertEqual("refused", refused["status"])

        wrong_trigger = explicit_input(mode="create", expected=None, body=first_body)
        wrong_trigger["trigger"] = "goal-closeout"
        refused = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=wrong_trigger,
        )
        self.assertEqual("refused", refused["status"])

        escaped = explicit_input(mode="create", expected=None, body=first_body)
        escaped["target_path"] = "../outside.md"
        refused = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=escaped,
        )
        self.assertEqual("refused", refused["status"])

        cli_input = explicit_input(mode="create", expected=None, body=first_body)
        cli_input["target_path"] = "Rendering/cli.md"
        input_path = project / "explicit-input.json"
        input_path.write_text(json.dumps(cli_input, ensure_ascii=False), encoding="utf-8")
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

    def test_project_documentation_policy_trigger_and_authorization(self) -> None:
        disabled = self.root / "documents-disabled"
        disabled.mkdir()
        self.confirmed_setup(self.config(disabled, manage_agents=False))
        refused = document_generator.generate_project_document(
            project_root=disabled,
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(trigger="goal-closeout"),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", wrong_trigger["status"])
        needs_confirmation = document_generator.generate_project_document(
            project_root=requested,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(),
        )
        self.assertEqual(("ready", "dry_run"), (needs_confirmation["status"], needs_confirmation["transaction"]))
        self.assertFalse(Path(needs_confirmation["target"]).exists())
        unconfirmed_write = document_generator.generate_project_document(
            project_root=requested,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(),
            write=True,
        )
        self.assertEqual(("refused", "no_write"), (unconfirmed_write["status"], unconfirmed_write["transaction"]))
        self.assertFalse(Path(needs_confirmation["target"]).exists())
        ready = document_generator.generate_project_document(
            project_root=requested,
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(
                document_type="system-guide",
                trigger="goal-closeout",
                persistent_product_delta=False,
            ),
            write=True,
        )
        self.assertEqual(("refused", "no_write"), (guide_without_delta["status"], guide_without_delta["transaction"]))
        bounded = document_generator.generate_project_document(
            project_root=required,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(trigger="goal-closeout"),
        )
        self.assertEqual(("ready", "dry_run"), (bounded["status"], bounded["transaction"]))

        handover = self.document_input(
            title="接手说明",
            trigger="goal-closeout",
            persistent_product_delta=False,
            output_path="changes/handover.md",
        )
        handover["sections"]["ai_handoff"] = "后续核对时，从项目构建配置和验证入口开始。"
        saved = document_generator.generate_project_document(
            project_root=required,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=handover,
            write=True,
        )
        self.assertEqual(("ok", "committed"), (saved["status"], saved["transaction"]))
        self.assertIn(handover["sections"]["ai_handoff"], Path(saved["target"]).read_text(encoding="utf-8"))

        confirmation_required, archive_root = self.configured_document_project(
            "documents-required-confirmation",
            policy="required-at-closeout",
            authorization="per-write-confirmation",
        )
        unconfirmed_handover = document_generator.generate_project_document(
            project_root=confirmation_required,
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(trigger="human-request"),
        )
        self.assertEqual("ready", explicit_without_confirmation["status"])
        explicit = document_generator.generate_project_document(
            project_root=required,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(trigger="human-request"),
            per_write_confirmed=True,
        )
        self.assertEqual(("ready", "dry_run"), (explicit["status"], explicit["transaction"]))

    def test_document_template_catalog_binding_and_profile_selection_are_deterministic(self) -> None:
        project = self.root / "documents-catalog-bound"
        project.mkdir()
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
        manifest.write_text(
            json.dumps(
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
            ),
            encoding="utf-8",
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
        approved_delta = dry_run["write_confirmation"]["planned_delta_sha256"]
        original_pipeline_before_setup = pipeline.read_text(encoding="utf-8")
        pipeline.write_text(
            original_pipeline_before_setup + "\n<!-- independent template update -->\n",
            encoding="utf-8",
        )
        configured = generator.run_setup(
            config,
            write=True,
            confirmed_planned_delta_sha256=approved_delta,
        )
        self.assertEqual("ok", configured["status"], configured["conflicts"])
        pipeline.write_text(original_pipeline_before_setup, encoding="utf-8")
        binding = configured["documentation"]["template_catalog"]
        self.assertEqual(
            {"path_kind": "project-relative", "path": "docs/templates"},
            binding,
        )
        workflow = project / "docs" / "workflow-rule.md"

        rendered = (
            "# 功能变更 — 实施记录\n\n## 背景与目标\n\n完成持久功能。\n\n"
            "## 实现与数据流\n\n入口到持久化。\n\n## 验证结果\n\n运行验证通过。\n"
        )
        ready = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(),
                    "title": "功能变更 — 实施记录",
                    "template_profile": "rendering-implementation-record-v1",
                    "rendered_markdown": rendered,
                }.items()
                if key != "sections"
            },
            per_write_confirmed=True,
        )
        self.assertEqual(("ready", "dry_run"), (ready["status"], ready["transaction"]))
        self.assertEqual("project-catalog", ready["template"]["source"])
        self.assertEqual("rendering-implementation-record-v1", ready["template"]["profile"])
        self.assertNotIn("sha256", ready["template"])

        system_ready = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(
                        document_type="system-guide",
                        title="烘焙管线 管线全景",
                        output_path="changes/pipeline.md",
                    ),
                    "template_profile": "rendering-pipeline-overview-v1",
                    "rendered_markdown": (
                        "# 烘焙管线 管线全景\n\n"
                        "## 结论、边界与主链路\n\n"
                        "本系统覆盖资产输入、核心处理到运行消费；当前只验证主路径，"
                        "未覆盖异常恢复。\n"
                    ),
                }.items()
                if key != "sections"
            },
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
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(title="功能变更 — 实施记录"),
                    "template_profile": "rendering-implementation-record-v1",
                    "rendered_markdown": (
                        "# 功能变更 — 实施记录\n\n<!-- 生成说明：不要保留 -->\n\n"
                        "## 结果\n\n已经完成。\n"
                    ),
                }.items()
                if key != "sections"
            },
            per_write_confirmed=True,
        )
        self.assertEqual("refused", template_instruction["status"])

        original_template = implementation.read_text(encoding="utf-8")
        implementation.write_text(original_template + "\n<!-- drift -->\n", encoding="utf-8")
        drift = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(),
                    "title": "功能变更 — 实施记录",
                    "template_profile": "rendering-implementation-record-v1",
                    "rendered_markdown": rendered,
                }.items()
                if key != "sections"
            },
            per_write_confirmed=True,
        )
        self.assertEqual("ready", drift["status"])
        self.assertEqual(str(implementation.resolve()), drift["template"]["path"])
        implementation.write_text(original_template, encoding="utf-8")

        original_pipeline = pipeline.read_text(encoding="utf-8")
        pipeline.write_text(original_pipeline + "\n<!-- unrelated update -->\n", encoding="utf-8")
        unrelated_template_update = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(),
                    "title": "功能变更 — 实施记录",
                    "template_profile": "rendering-implementation-record-v1",
                    "rendered_markdown": rendered,
                }.items()
                if key != "sections"
            },
            per_write_confirmed=True,
        )
        self.assertEqual("ready", unrelated_template_update["status"])
        self.assertEqual(
            str(implementation.resolve()),
            unrelated_template_update["template"]["path"],
        )
        pipeline.write_text(original_pipeline, encoding="utf-8")

        preserve = self.confirmed_setup(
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
        cleared = self.confirmed_setup(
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
                expected_workflow_sha256=workflow_hash,
            )
        )
        self.assertNotIn("template_catalog", cleared["documentation"])

    def test_project_catalog_recheck_between_resolution_and_write(self) -> None:
        mutation_cases = (
            ("unrelated_profile", True),
            ("json_format", True),
            ("selected_profile", False),
            ("generation_policy", False),
            ("template", False),
        )

        def prepare_project(kind: str, mutation: str):
            project = self.root / f"documents-catalog-recheck-{kind}-{mutation}"
            project.mkdir()
            (project / "docs" / "archive" / "changes").mkdir(parents=True)
            (project / "docs" / "roadmap").mkdir(parents=True)
            catalog = project / "templates"
            catalog.mkdir()

            if kind == "publication":
                selected_profile = {
                    "id": "record-v1",
                    "document_type": "change-archive",
                    "primary_purpose": "record",
                    "primary_question": "这次改了什么",
                    "choose_when": ["存在持久改动"],
                    "avoid_when": ["纯问答"],
                    "required_topics": ["结果"],
                    "optional_sections": ["背景"],
                    "template": "record-v1.md",
                    "reference_samples": [],
                }
                unrelated_profile = {
                    "id": "guide-v1",
                    "document_type": "system-guide",
                    "primary_purpose": "explain",
                    "primary_question": "系统如何工作",
                    "choose_when": ["需要说明系统"],
                    "avoid_when": ["只记录一次变更"],
                    "required_topics": ["用途"],
                    "optional_sections": ["历史"],
                    "template": "guide-v1.md",
                    "reference_samples": [],
                }
                selected_template = catalog / selected_profile["template"]
                selected_template.write_text(
                    "# {变更标题}\n\n## 结果\n\n{结果}\n",
                    encoding="utf-8",
                )
                (catalog / unrelated_profile["template"]).write_text(
                    "# {系统名称}\n\n## 用途\n\n{用途}\n",
                    encoding="utf-8",
                )
                selected_id = selected_profile["id"]
                document = self.document_input(output_path="changes/feature.md")
                document.pop("sections")
                document.update(
                    template_profile=selected_id,
                    rendered_markdown="# 功能变更存档\n\n## 结果\n\n已经完成。\n",
                )
                target = project / "docs" / "archive" / "changes" / "feature.md"
            else:
                selected_profile = {
                    "id": "roadmap-v1",
                    "document_type": "roadmap",
                    "primary_purpose": "plan",
                    "primary_question": "长期目标如何分阶段",
                    "choose_when": ["需要跨阶段路线"],
                    "avoid_when": ["只需要单个 Spec"],
                    "required_topics": list(document_generator.ROADMAP_REQUIRED_HEADINGS),
                    "optional_sections": ["阅读导航"],
                    "template": "roadmap-v1.md",
                    "reference_samples": [],
                }
                unrelated_profile = {
                    "id": "other-roadmap-v1",
                    "document_type": "roadmap",
                    "primary_purpose": "plan",
                    "primary_question": "另一条路线",
                    "choose_when": ["需要另一条路线"],
                    "avoid_when": ["不需要路线"],
                    "required_topics": list(document_generator.ROADMAP_REQUIRED_HEADINGS),
                    "optional_sections": ["阅读导航"],
                    "template": "other-roadmap-v1.md",
                    "reference_samples": [],
                }
                selected_template = catalog / selected_profile["template"]
                selected_template.write_text(
                    document_generator.CANONICAL_ROADMAP_TEMPLATE.read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                (catalog / unrelated_profile["template"]).write_text(
                    document_generator.CANONICAL_ROADMAP_TEMPLATE.read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                selected_id = selected_profile["id"]
                document = self.roadmap_input(template_profile=selected_id)
                target = project / "docs" / "roadmap" / document["output_path"]

            manifest = catalog / "profiles.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "selection": {
                            "strategy": "manifest-ranked",
                            "read_templates_before_selection": False,
                            "tie_policy": "ask-human",
                            "allow_profile_merge": False,
                            "fallback_profile": selected_id,
                        },
                        "generation_policy": self.documentation_generation_policy(),
                        "profiles": [selected_profile, unrelated_profile],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            setup_values = {
                "manage_agents": False,
                "documentation_policy": "on-request",
                "documentation_root_kind": "project-relative",
                "documentation_root": "docs/archive",
                "documentation_write_authorization": "per-write-confirmation",
                "documentation_template_catalog_path_kind": "project-relative",
                "documentation_template_catalog_path": "templates",
            }
            if kind == "roadmap":
                setup_values.update(
                    roadmap_root_kind="project-relative",
                    roadmap_root="docs/roadmap",
                )
            self.confirmed_setup(self.config(project, **setup_values))
            return project, catalog, manifest, selected_template, document, target

        for kind in ("publication", "roadmap"):
            for mutation, should_commit in mutation_cases:
                with self.subTest(kind=kind, mutation=mutation):
                    (
                        project,
                        catalog,
                        manifest,
                        selected_template,
                        document,
                        target,
                    ) = prepare_project(kind, mutation)
                    manifest_before = manifest.read_bytes()
                    template_before = selected_template.read_bytes()
                    target_before = None if not target.exists() else target.read_bytes()

                    def mutate_catalog_or_template() -> None:
                        if mutation == "template":
                            selected_template.write_bytes(
                                template_before + b"\n<!-- template drift -->\n"
                            )
                            return
                        value = json.loads(manifest_before.decode("utf-8"))
                        if mutation == "unrelated_profile":
                            value["profiles"][1]["primary_question"] += "（更新）"
                        elif mutation == "selected_profile":
                            value["profiles"][0]["primary_question"] += "（更新）"
                        elif mutation == "generation_policy":
                            value["generation_policy"]["structure_rule"] += "（更新）"
                        elif mutation == "json_format":
                            manifest.write_text(
                                json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8",
                            )
                            return
                        else:
                            raise AssertionError(f"unknown catalog mutation: {mutation}")
                        manifest.write_text(
                            json.dumps(value, ensure_ascii=False),
                            encoding="utf-8",
                        )

                    real_resolve = document_generator._resolve_profile_template
                    resolve_calls = 0

                    def resolve_with_mid_write_mutation(*args, **kwargs):
                        nonlocal resolve_calls
                        resolve_calls += 1
                        if resolve_calls == 2:
                            mutate_catalog_or_template()
                        return real_resolve(*args, **kwargs)

                    with mock.patch.object(
                        document_generator,
                        "_resolve_profile_template",
                        side_effect=resolve_with_mid_write_mutation,
                    ):
                        result = document_generator.generate_project_document(
                            project_root=project,
                            workflow_rule_path="docs/workflow-rule.md",
                            document_input=document,
                            write=True,
                            per_write_confirmed=True,
                        )

                    self.assertEqual(2, resolve_calls)
                    if mutation == "template":
                        self.assertNotEqual(template_before, selected_template.read_bytes())
                    else:
                        self.assertNotEqual(manifest_before, manifest.read_bytes())
                    if should_commit:
                        self.assertEqual(("ok", "committed"), (result["status"], result["transaction"]))
                        self.assertTrue(target.is_file())
                        self.assertEqual(document["rendered_markdown"].encode("utf-8"), target.read_bytes())
                        self.assertEqual(result["sha256"], digest(target))
                    else:
                        self.assertEqual(("failed", "no_write"), (result["status"], result["transaction"]))
                        self.assertTrue(result["conflicts"])
                        self.assertEqual(target_before, None if not target.exists() else target.read_bytes())
                        self.assertFalse(target.exists())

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
        fallback_input = {
            key: value
            for key, value in {
                **self.document_input(title="功能变更 — 实施记录"),
                "template_profile": document_generator.CANONICAL_CHANGE_ARCHIVE_PROFILE,
                "rendered_markdown": rendered,
            }.items()
            if key != "sections"
        }
        first = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=fallback_input,
            per_write_confirmed=True,
        )
        decoy.write_text("# 另一个随机风格\n", encoding="utf-8")
        second = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(
                        document_type="system-guide",
                        title="文档系统 系统全景",
                        output_path="changes/system.md",
                    ),
                    "template_profile": document_generator.CANONICAL_SYSTEM_GUIDE_PROFILE,
                    "rendered_markdown": system_rendered,
                }.items()
                if key != "sections"
            },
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
        legacy = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(),
            per_write_confirmed=True,
        )
        self.assertEqual("legacy-structured-default", legacy["template"]["source"])
        selected = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input={
                key: value
                for key, value in {
                    **self.document_input(),
                    "template_profile": "rendering-implementation-record-v1",
                    "rendered_markdown": "# 功能变更存档\n",
                }.items()
                if key != "sections"
            },
            per_write_confirmed=True,
        )
        self.assertEqual("refused", selected["status"])

    def test_document_template_catalog_rejects_preselection_reads_and_missing_files(self) -> None:
        for name, preselect, create_template in (
            ("preselect", True, True),
            ("missing", False, False),
            ("quota", False, True),
        ):
            with self.subTest(name=name):
                project = self.root / f"documents-catalog-{name}"
                project.mkdir()
                catalog = project / "templates"
                catalog.mkdir()
                if create_template:
                    (catalog / "record.md").write_text(
                        "# {标题}\n\n## 结果\n\n{内容}\n",
                        encoding="utf-8",
                    )
                (catalog / "profiles.json").write_text(
                    json.dumps(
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
                    ),
                    encoding="utf-8",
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
        input_path = project / "document-input.json"
        input_path.write_text(
            json.dumps(self.document_input(), ensure_ascii=False),
            encoding="utf-8",
        )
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
        parsed = document_generator.parse_generated_document(target.read_bytes())
        self.assertEqual("功能变更存档", parsed["title"])
        original = target.read_bytes()

        guide = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(
                document_type="system-guide",
                title="系统使用指南",
                output_path="changes/system-guide.md",
            ),
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed"), (guide["status"], guide["transaction"]))
        self.assertEqual(
            "系统使用指南",
            document_generator.parse_generated_document(
                (document_root / "changes" / "system-guide.md").read_bytes()
            )["title"],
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

    def test_roadmap_create_update_and_preimage_are_independent_of_documentation_root(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("roadmap-document")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]

        dry_run = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=document,
        )
        self.assertEqual(("ready", "dry_run"), (dry_run["status"], dry_run["transaction"]))
        self.assertEqual(str(target), dry_run["target"])
        self.assertFalse(target.exists())

        unconfirmed = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=document,
            write=True,
        )
        self.assertEqual("refused", unconfirmed["status"])

        created = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=document,
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        parsed = document_generator.parse_roadmap_document(target.read_bytes())
        self.assertEqual("Depth Fetch 项目路线图", parsed["title"])
        self.assertIn("目标与预期结果", parsed["sections"])
        self.assertIn("各阶段对应的实施规格", parsed["sections"])
        self.assertIn("待决定事项", parsed["sections"])
        self.assertIn("待查明的问题", parsed["sections"])
        original_hash = digest(target)

        updated_markdown = document["rendered_markdown"].replace(
            "尚未形成实施 Spec",
            "已经形成首个候选 Spec",
        )
        update = self.roadmap_input(
            mode="update",
            expected_target_sha256=original_hash,
            rendered_markdown=updated_markdown,
        )
        updated = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=update,
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed"), (updated["status"], updated["transaction"]))
        self.assertEqual(update["rendered_markdown"].strip(), target.read_text(encoding="utf-8").strip())

        stale = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=update,
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual("refused", stale["status"])

    def test_roadmap_update_preserves_final_crlf(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("roadmap-final-crlf")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]
        body = document["rendered_markdown"].removesuffix("\n").replace("\n", "\r\n")
        edited = body.replace("尚未形成实施 Spec", "已经形成首个候选 Spec")

        for spaces, ending in (("", "\r\n"), ("", "\r\n\r\n"), ("  ", "\r\n\r\n")):
            original = body + spaces + ending
            updated_body = edited + spaces
            for submitted, expected, transaction in (
                (original, original, "no_changes"),
                (body + spaces, original, "no_changes"),
                (updated_body + "\n", updated_body + ending, "committed"),
            ):
                with self.subTest(spaces=spaces, ending=ending, transaction=transaction):
                    target.write_bytes(original.encode("utf-8"))
                    result = document_generator.generate_project_document(
                        project_root=project,
                        workflow_rule_path="docs/workflow-rule.md",
                        document_input=self.roadmap_input(
                            mode="update",
                            expected_target_sha256=digest(target),
                            rendered_markdown=submitted,
                        ),
                        write=True,
                        per_write_confirmed=True,
                    )
                    self.assertEqual(("ok", transaction), (result["status"], result["transaction"]))
                    self.assertEqual(expected.encode("utf-8"), target.read_bytes())
                    self.assertEqual(digest(target), result["sha256"])

    def test_roadmap_create_rejects_legacy_headings(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("create-with-legacy-heading")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]
        for canonical, old_title in LEGACY_ROADMAP_TITLES.items():
            with self.subTest(heading=canonical):
                legacy = document["rendered_markdown"].replace(
                    f"## {canonical}\n", f"## {old_title}\n", 1
                )
                result = document_generator.generate_project_document(
                    project_root=project,
                    workflow_rule_path="docs/workflow-rule.md",
                    document_input=self.roadmap_input(rendered_markdown=legacy),
                    write=True,
                    per_write_confirmed=True,
                )
                self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                self.assertIn(f"roadmap create requires the current heading: {canonical}", result["conflicts"])
                self.assertFalse(target.exists())

    def test_roadmap_update_preserves_existing_legacy_headings(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("legacy-roadmap")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]
        legacy = document["rendered_markdown"]
        for canonical, old_title in LEGACY_ROADMAP_TITLES.items():
            legacy = legacy.replace(f"## {canonical}\n", f"## {old_title}\n", 1)
        target.write_bytes(legacy.encode("utf-8"))
        updated = legacy.replace("尚未形成实施 Spec", "已经形成首个候选 Spec")

        result = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.roadmap_input(
                mode="update",
                expected_target_sha256=digest(target),
                rendered_markdown=updated,
            ),
            write=True,
            per_write_confirmed=True,
        )

        self.assertEqual(("ok", "committed"), (result["status"], result["transaction"]))
        self.assertEqual(updated.encode("utf-8"), target.read_bytes())
        for old_title in LEGACY_ROADMAP_TITLES.values():
            self.assertIn(old_title, result["parsed"]["sections"])

    def test_roadmap_rejects_both_spellings_of_one_required_heading(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("duplicate-roadmap-heading")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]
        original = document["rendered_markdown"].encode("utf-8")
        for canonical, old_title in LEGACY_ROADMAP_TITLES.items():
            old_headings = (
                f"## {old_title}", f"## {old_title} ", f"## {old_title} ##", f"  ##\t{old_title} ##",
            )
            for old_heading in old_headings:
                with self.subTest(heading=old_heading):
                    target.write_bytes(original)
                    duplicate = document["rendered_markdown"].replace(
                        f"## {canonical}\n",
                        f"{old_heading}\n\n已有旧标题。\n\n## {canonical}\n",
                        1,
                    )
                    result = document_generator.generate_project_document(
                        project_root=project,
                        workflow_rule_path="docs/workflow-rule.md",
                        document_input=self.roadmap_input(
                            mode="update",
                            expected_target_sha256=digest(target),
                            rendered_markdown=duplicate,
                        ),
                        write=True,
                        per_write_confirmed=True,
                    )
                    self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                    self.assertIn(f"roadmap required heading is missing or duplicated: {canonical}", result["conflicts"])
                    self.assertEqual(original, target.read_bytes())

    def test_roadmap_required_heading_cannot_be_supplied_by_a_code_block(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("roadmap-missing-body-heading")
        heading = "各阶段对应的实施规格"
        for name, fence in (("backticks", "````"), ("tildes", "~~~")):
            with self.subTest(fence=fence):
                document = self.roadmap_input(output_path=f"2026-08-19-{name}-roadmap.md")
                target = roadmap_root / document["output_path"]
                code_block = f"{fence}markdown\n## {heading}\n示例文字。\n{fence}\n"
                incomplete = document["rendered_markdown"].replace(f"## {heading}\n", code_block, 1)
                result = document_generator.generate_project_document(
                    project_root=project,
                    workflow_rule_path="docs/workflow-rule.md",
                    document_input={**document, "rendered_markdown": incomplete},
                    write=True,
                    per_write_confirmed=True,
                )
                self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                self.assertIn(f"roadmap required heading is missing or duplicated: {heading}", result["conflicts"])
                self.assertFalse(target.exists())
                with self.assertRaises(document_generator.DocumentError):
                    document_generator.parse_roadmap_document(incomplete.encode("utf-8"))

    def test_roadmap_keeps_code_examples_and_heading_format_on_update(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("roadmap-with-code-example")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]
        legacy = document["rendered_markdown"].replace(
            "## 各阶段对应的实施规格\n", "  ##\tSpec 映射  ##\n", 1
        )
        target.write_bytes(legacy.encode("utf-8"))
        updated = legacy.replace(
            "## 当前状态\n",
            "## 当前状态\n\n````markdown\n# 示例标题\n```\n## 各阶段对应的实施规格\n"
            "<!-- 示例里的生成说明 -->\n````\n",
            1,
        )
        result = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.roadmap_input(
                mode="update", expected_target_sha256=digest(target), rendered_markdown=updated
            ),
            write=True,
            per_write_confirmed=True,
        )

        self.assertEqual(("ok", "committed"), (result["status"], result["transaction"]))
        self.assertEqual(updated.encode("utf-8"), target.read_bytes())
        self.assertIn("Spec 映射", result["parsed"]["sections"])
        self.assertNotIn("各阶段对应的实施规格", result["parsed"]["sections"])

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
            (prefix + fenced.replace("示例里的生成说明", ".codex/sessions/trace"), "internal or machine-local"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(document_generator.DocumentError, error):
                document_generator.render_profile_document({**document, "rendered_markdown": body}, template)

    def test_roadmap_rejects_missing_root_and_invalid_path(self) -> None:
        project = self.root / "roadmap-missing-root"
        project.mkdir()
        self.confirmed_setup(self.config(project, manage_agents=False))
        missing = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.roadmap_input(),
        )
        self.assertEqual("refused", missing["status"])

        configured, _ = self.configured_roadmap_project("roadmap-invalid")
        nested = document_generator.generate_project_document(
            project_root=configured,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.roadmap_input(output_path="nested/depth-fetch-roadmap.md"),
        )
        self.assertEqual("refused", nested["status"])

        workflow = configured / "docs" / "workflow-rule.md"
        content = workflow.read_text(encoding="utf-8")
        workflow.write_text(
            content.replace(
                "- Roadmap 文件：`<YYYY-MM-DD>-<short-slug>-roadmap.md`\n",
                "",
            ),
            encoding="utf-8",
        )
        missing_pattern = document_generator.generate_project_document(
            project_root=configured,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.roadmap_input(),
        )
        self.assertEqual("refused", missing_pattern["status"])

    def test_roadmap_atomic_create_and_update_failures_preserve_preimage(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("roadmap-atomic")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]
        with mock.patch.object(
            document_generator.os,
            "link",
            side_effect=PermissionError("fault injection"),
        ):
            failed_create = document_generator.generate_project_document(
                project_root=project,
                workflow_rule_path="docs/workflow-rule.md",
                document_input=document,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(("failed", "no_write"), (failed_create["status"], failed_create["transaction"]))
        self.assertFalse(target.exists())

        created = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=document,
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual("committed", created["transaction"])
        original = target.read_bytes()
        updated_markdown = document["rendered_markdown"].replace(
            "尚未形成实施 Spec",
            "已经形成首个候选 Spec",
        )
        update = self.roadmap_input(
            mode="update",
            expected_target_sha256=digest(target),
            rendered_markdown=updated_markdown,
        )
        with mock.patch.object(
            document_generator,
            "_replace_and_keep_displaced",
            side_effect=PermissionError("fault injection"),
        ):
            failed_update = document_generator.generate_project_document(
                project_root=project,
                workflow_rule_path="docs/workflow-rule.md",
                document_input=update,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(("failed", "no_write"), (failed_update["status"], failed_update["transaction"]))
        self.assertEqual(original, target.read_bytes())

        concurrent = b"# concurrent writer\n"
        real_commit = document_generator._change_document

        def commit_then_concurrent_write(target_path, before, after):
            real_commit(target_path, before, after)
            target_path.write_bytes(concurrent)

        with mock.patch.object(
            document_generator,
            "_change_document",
            side_effect=commit_then_concurrent_write,
        ):
            concurrent_update = document_generator.generate_project_document(
                project_root=project,
                workflow_rule_path="docs/workflow-rule.md",
                document_input=update,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(
            ("failed", "partial_write"),
            (concurrent_update["status"], concurrent_update["transaction"]),
        )
        self.assertEqual(concurrent, target.read_bytes())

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
                workflow_rule_path="docs/workflow-rule.md",
                document_input=self.document_input(),
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(("failed", "no_write"), (failed["status"], failed["transaction"]))
        self.assertFalse((document_root / "changes" / "feature.md").exists())

    def test_project_context_create_merge_and_definition_change_requirements(self) -> None:
        project, document_root = self.configured_document_project(
            "project-context",
            policy="required-at-closeout",
            authorization="bounded-closeout",
        )
        target = project / "docs" / "CONTEXT.md"

        dry_run = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(),
        )
        self.assertEqual(("ready", "dry_run"), (dry_run["status"], dry_run["transaction"]))
        self.assertIsNone(dry_run["preimage_sha256"])
        self.assertFalse(target.exists())

        created = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(),
            write=True,
        )
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        created_text = target.read_text(encoding="utf-8")
        _, entries, _ = document_generator._parse_context_document(target.read_bytes())
        self.assertEqual(self.context_input()["entries"][0], entries["账号"])

        target.write_text(
            created_text + "\n## 人工维护内容\n\n此段必须保留。\n",
            encoding="utf-8",
        )
        preimage = digest(target)
        second_entry = {
            "term": "完成",
            "definition": "表示全部 blocking 验收已有直接证据。",
            "excluded_meanings": "不表示代码已经写完但仍缺必需 Runtime 证据。",
            "scope": "任务 closeout 与完成声明。",
            "evidence": "项目验证规则与验收输出。",
            "consumers": "Executor、Reviewer 和发布收尾任务。",
        }
        manual_suffix = target.read_bytes().split(document_generator.CONTEXT_END.encode("utf-8"), 1)[1]
        merged = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(
                expected_target_sha256=preimage,
                entries=[second_entry],
            ),
            write=True,
        )
        self.assertEqual(
            ("ok", "committed"),
            (merged["status"], merged["transaction"]),
            merged["conflicts"],
        )
        _, entries, _ = document_generator._parse_context_document(target.read_bytes())
        self.assertEqual({"账号", "完成"}, set(entries))
        self.assertEqual(manual_suffix, target.read_bytes().split(document_generator.CONTEXT_END.encode("utf-8"), 1)[1])

        current_hash = digest(target)
        changed_account = self.context_input()["entries"][0]
        changed_account["definition"] = "表示新的业务定义。"
        requires_human = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(
                expected_target_sha256=current_hash,
                entries=[changed_account],
            ),
        )
        self.assertEqual("ready", requires_human["status"])
        self.assertEqual(current_hash, digest(target))
        unconfirmed_write = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(expected_target_sha256=current_hash, entries=[changed_account]),
            write=True,
        )
        self.assertEqual("refused", unconfirmed_write["status"])
        self.assertEqual(current_hash, digest(target))

        confirmed = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(
                expected_target_sha256=current_hash,
                entries=[changed_account],
            ),
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed"), (confirmed["status"], confirmed["transaction"]))

        stale = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(
                expected_target_sha256=current_hash,
                entries=[second_entry],
            ),
        )
        self.assertEqual("refused", stale["status"])

    def test_project_context_uses_spec_base_not_documentation_root(self) -> None:
        project, document_root = self.configured_document_project(
            "project-context-spec-base",
            policy="required-at-closeout",
            authorization="bounded-closeout",
            documentation_root="iwiki",
        )
        context_root = project / "context-store"
        context_root.mkdir()
        workflow = project / "docs" / "workflow-rule.md"
        refreshed = self.confirmed_setup(
            self.config(
                project,
                manage_agents=False,
                spec_base_kind="project-relative",
                spec_base="context-store",
                documentation_policy="required-at-closeout",
                documentation_root_kind="project-relative",
                documentation_root="iwiki",
                documentation_write_authorization="bounded-closeout",
                expected_workflow_sha256=digest(workflow),
            ),
        )
        self.assertEqual("context-store/plan", refreshed["spec_storage"]["root"])
        self.assertEqual("iwiki", refreshed["documentation"]["root"])
        workflow = project / "docs" / "workflow-rule.md"

        created = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(),
            write=True,
        )

        target = context_root / "CONTEXT.md"
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        self.assertEqual(target, Path(created["target"]))
        self.assertTrue(target.is_file())

    def test_external_storage_bases_are_derived_independently(self) -> None:
        project = self.root / "independent-storage-bases"
        project.mkdir()
        documentation_root = self.root / "documentation-root"
        documentation_root.mkdir(parents=True)
        spec_base = self.root / "separate-spec-storage"
        (spec_base / "plan").mkdir(parents=True)

        configured = self.confirmed_setup(
            self.config(
                project,
                manage_agents=False,
                spec_base_kind="external-absolute",
                spec_base=str(spec_base),
                documentation_policy="on-request",
                documentation_root_kind="external-absolute",
                documentation_root=str(documentation_root),
                documentation_write_authorization="per-write-confirmation",
            ),
        )

        self.assertEqual(str(spec_base / "plan"), configured["spec_storage"]["root"])
        self.assertEqual(str(documentation_root), configured["documentation"]["root"])

    def test_project_context_rejects_unqualified_or_implicit_existing_updates(self) -> None:
        project, document_root = self.configured_document_project(
            "project-context-rejections",
            policy="required-at-closeout",
            authorization="bounded-closeout",
        )
        empty_consumer = self.context_input()["entries"][0]
        empty_consumer["consumers"] = ""
        refused = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(entries=[empty_consumer]),
        )
        self.assertEqual("refused", refused["status"])

        created = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(),
            write=True,
        )
        self.assertEqual("ok", created["status"])
        target = project / "docs" / "CONTEXT.md"
        missing_preimage = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.context_input(),
        )
        self.assertEqual("refused", missing_preimage["status"])

    def test_project_context_cli_uses_integration_fixed_target(self) -> None:
        project, document_root = self.configured_document_project(
            "project-context-cli",
            policy="on-request",
            authorization="per-write-confirmation",
        )
        input_path = project / "context-input.json"
        input_path.write_text(
            json.dumps(
                self.context_input(trigger="human-request"),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        process = subprocess.run(
            (
                sys.executable,
                "-B",
                str(DOCUMENT_SCRIPT),
                "--project-root",
                str(project),
                "--input-json",
                str(input_path),
                "--per-write-confirmed",
                "--write",
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(0, process.returncode, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(("ok", "committed"), (result["status"], result["transaction"]))
        self.assertEqual(project / "docs" / "CONTEXT.md", Path(result["target"]))
        self.assertTrue((project / "docs" / "CONTEXT.md").is_file())

    def test_project_documentation_refuses_unreachable_escape_and_root_boundaries(self) -> None:
        project = self.root / "documents-unreachable"
        project.mkdir()
        missing = self.root / "missing-documentation-root"
        setup = self.confirmed_setup(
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
            workflow_rule_path="docs/workflow-rule.md",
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
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(output_path="../outside.md"),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", escaped["status"])
        self.assertFalse((bounded / "outside.md").exists())

        workflow = bounded / "docs" / "workflow-rule.md"
        original = workflow.read_text(encoding="utf-8")
        for unsafe_root in ("G:\\", "\\\\server\\share\\"):
            with self.subTest(unsafe_root=unsafe_root):
                workflow.write_text(
                    original.replace(
                        "-> `docs/archive`",
                        f"-> `{unsafe_root}`",
                    ),
                    encoding="utf-8",
                )
                refused = document_generator.generate_project_document(
                    project_root=bounded,
                    workflow_rule_path="docs/workflow-rule.md",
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
        sections = self.document_input()["sections"]
        sections["implementation"] = "详情见 spec.md，缓存位于 cache/evidence.json，业务标识 019fa2ed-c03f-7b42-8962-cb9c4bed6416。"
        allowed = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(sections=sections),
        )
        self.assertEqual(("ready", "dry_run"), (allowed["status"], allowed["transaction"]))
        self.assertFalse(Path(allowed["target"]).exists())

        workflow = project / "docs" / "workflow-rule.md"
        content = workflow.read_text(encoding="utf-8")
        workflow.write_text(
            content.replace(
                "### Storage",
                "### Unresolved\n\n- documentation policy\n\n### Storage",
            ),
            encoding="utf-8",
        )
        unresolved = document_generator.generate_project_document(
            project_root=project,
            workflow_rule_path="docs/workflow-rule.md",
            document_input=self.document_input(),
            per_write_confirmed=True,
        )
        self.assertEqual("refused", unresolved["status"])
