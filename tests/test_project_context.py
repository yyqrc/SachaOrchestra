"""Behavior tests for Project Context terminology and storage."""

import json
import subprocess
import sys
from pathlib import Path

if __package__:
    from .project_test_support import DOCUMENT_SCRIPT, ProjectTestCase, digest, document_generator, generator
else:
    from project_test_support import DOCUMENT_SCRIPT, ProjectTestCase, digest, document_generator, generator


class ProjectContextTests(ProjectTestCase):
    def test_document_config_is_strict_json_and_checks_derived_paths(self) -> None:
        project = self.create_project("config-parser")
        dry = generator.run_setup(self.config(project))
        raw = dry["project_config"]["planned_content"].encode("utf-8")
        self.assertEqual("docs/CONTEXT.md", document_generator.parse_project_config(raw)["context_path"])
        with self.assertRaisesRegex(document_generator.DocumentError, "duplicate JSON keys"):
            document_generator.parse_project_config(b'{"schema_version": 2, "schema_version": 2}')
        bad = json.loads(raw)
        bad["spec_storage"]["context_path"] = "other/CONTEXT.md"
        with self.assertRaisesRegex(document_generator.DocumentError, "inconsistent with Spec base"):
            document_generator.parse_project_config(json.dumps(bad).encode("utf-8"))

    def test_project_context_create_merge_and_definition_change_requirements(self) -> None:
        project, document_root = self.configured_document_project(
            "project-context",
            policy="required-at-closeout",
            authorization="bounded-closeout",
        )
        target = project / "docs" / "CONTEXT.md"

        dry_run = document_generator.generate_project_document(
            project_root=project,
            document_input=self.context_input(),
        )
        self.assertEqual(("ready", "dry_run"), (dry_run["status"], dry_run["transaction"]))
        self.assertIsNone(dry_run["preimage_sha256"])
        self.assertFalse(target.exists())

        created = document_generator.generate_project_document(
            project_root=project,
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
            document_input=self.context_input(
                expected_target_sha256=current_hash,
                entries=[changed_account],
            ),
        )
        self.assertEqual("ready", requires_human["status"])
        self.assertEqual(current_hash, digest(target))
        unconfirmed_write = document_generator.generate_project_document(
            project_root=project,
            document_input=self.context_input(expected_target_sha256=current_hash, entries=[changed_account]),
            write=True,
        )
        self.assertEqual("refused", unconfirmed_write["status"])
        self.assertEqual(current_hash, digest(target))

        confirmed = document_generator.generate_project_document(
            project_root=project,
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
        workflow = project / generator.PROJECT_CONFIG
        refreshed = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                spec_base_kind="project-relative",
                spec_base="context-store",
                documentation_policy="required-at-closeout",
                documentation_root_kind="project-relative",
                documentation_root="iwiki",
                documentation_write_authorization="bounded-closeout",
                expected_project_config_sha256=digest(workflow),
            ),
        )
        self.assertEqual("context-store/plan", refreshed["spec_storage"]["root"])
        self.assertEqual("iwiki", refreshed["documentation"]["root"])
        workflow = project / generator.PROJECT_CONFIG

        created = document_generator.generate_project_document(
            project_root=project,
            document_input=self.context_input(),
            write=True,
        )

        target = context_root / "CONTEXT.md"
        self.assertEqual(("ok", "committed"), (created["status"], created["transaction"]))
        self.assertEqual(target, Path(created["target"]))
        self.assertTrue(target.is_file())

    def test_external_storage_bases_are_derived_independently(self) -> None:
        project = self.create_project("independent-storage-bases")
        documentation_root = self.root / "documentation-root"
        documentation_root.mkdir(parents=True)
        spec_base = self.root / "separate-spec-storage"
        (spec_base / "plan").mkdir(parents=True)

        configured = self.apply_setup(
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
            document_input=self.context_input(entries=[empty_consumer]),
        )
        self.assertEqual("refused", refused["status"])

        created = document_generator.generate_project_document(
            project_root=project,
            document_input=self.context_input(),
            write=True,
        )
        self.assertEqual("ok", created["status"])
        target = project / "docs" / "CONTEXT.md"
        missing_preimage = document_generator.generate_project_document(
            project_root=project,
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
        self.write_json(input_path, self.context_input(trigger="human-request"), ensure_ascii=False)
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
