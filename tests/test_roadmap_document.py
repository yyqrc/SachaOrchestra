"""Behavior tests for Roadmap documents and their templates."""

import json
from unittest import mock

if __package__:
    from .project_test_support import LEGACY_ROADMAP_TITLES, ProjectTestCase, digest, document_generator, generator
else:
    from project_test_support import LEGACY_ROADMAP_TITLES, ProjectTestCase, digest, document_generator, generator


class RoadmapDocumentTests(ProjectTestCase):
    def test_project_catalog_recheck_between_resolution_and_write(self) -> None:
        mutation_cases = (
            ("unrelated_profile", True),
            ("json_format", True),
            ("selected_profile", False),
            ("generation_policy", False),
            ("template", False),
        )

        def prepare_project(kind: str, mutation: str):
            project = self.create_project(f"documents-catalog-recheck-{kind}-{mutation}")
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
                document = self.document_input(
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
            self.write_json(
                manifest,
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
            self.apply_setup(self.config(project, **setup_values))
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
                        self.write_json(manifest, value, ensure_ascii=False)

                    common = document_generator.document_common
                    real_resolve = common._resolve_profile_template
                    resolve_calls = 0

                    def resolve_with_mid_write_mutation(*args, **kwargs):
                        nonlocal resolve_calls
                        resolve_calls += 1
                        if resolve_calls == 2:
                            mutate_catalog_or_template()
                        return real_resolve(*args, **kwargs)

                    with mock.patch.object(
                        common,
                        "_resolve_profile_template",
                        side_effect=resolve_with_mid_write_mutation,
                    ):
                        result = document_generator.generate_project_document(
                            project_root=project,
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

    def test_roadmap_create_update_and_preimage_are_independent_of_documentation_root(self) -> None:
        project, roadmap_root = self.configured_roadmap_project("roadmap-document")
        document = self.roadmap_input()
        target = roadmap_root / document["output_path"]

        dry_run = document_generator.generate_project_document(
            project_root=project,
            document_input=document,
        )
        self.assertEqual(("ready", "dry_run"), (dry_run["status"], dry_run["transaction"]))
        self.assertEqual(str(target), dry_run["target"])
        self.assertFalse(target.exists())

        unconfirmed = document_generator.generate_project_document(
            project_root=project,
            document_input=document,
            write=True,
        )
        self.assertEqual("refused", unconfirmed["status"])

        created = document_generator.generate_project_document(
            project_root=project,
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
            document_input=update,
            write=True,
            per_write_confirmed=True,
        )
        self.assertEqual(("ok", "committed"), (updated["status"], updated["transaction"]))
        self.assertEqual(update["rendered_markdown"].strip(), target.read_text(encoding="utf-8").strip())

        stale = document_generator.generate_project_document(
            project_root=project,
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

    def test_roadmap_rejects_missing_root_and_invalid_path(self) -> None:
        project = self.create_project("roadmap-missing-root")
        self.apply_setup(self.config(project, manage_agents=False))
        missing = document_generator.generate_project_document(
            project_root=project,
            document_input=self.roadmap_input(),
        )
        self.assertEqual("refused", missing["status"])

        configured, _ = self.configured_roadmap_project("roadmap-invalid")
        nested = document_generator.generate_project_document(
            project_root=configured,
            document_input=self.roadmap_input(output_path="nested/depth-fetch-roadmap.md"),
        )
        self.assertEqual("refused", nested["status"])

        workflow = configured / generator.PROJECT_CONFIG
        content = json.loads(workflow.read_bytes())
        del content["roadmap_storage"]["file_pattern"]
        self.write_json(workflow, content)
        missing_pattern = document_generator.generate_project_document(
            project_root=configured,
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
                document_input=document,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(("failed", "no_write"), (failed_create["status"], failed_create["transaction"]))
        self.assertFalse(target.exists())

        created = document_generator.generate_project_document(
            project_root=project,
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
        common = document_generator.document_common
        with mock.patch.object(
            common,
            "_replace_and_keep_displaced",
            side_effect=PermissionError("fault injection"),
        ):
            failed_update = document_generator.generate_project_document(
                project_root=project,
                document_input=update,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(("failed", "no_write"), (failed_update["status"], failed_update["transaction"]))
        self.assertEqual(original, target.read_bytes())

        concurrent = b"# concurrent writer\n"
        real_commit = common._change_document

        def commit_then_concurrent_write(target_path, before, after):
            real_commit(target_path, before, after)
            target_path.write_bytes(concurrent)

        with mock.patch.object(
            common,
            "_change_document",
            side_effect=commit_then_concurrent_write,
        ):
            concurrent_update = document_generator.generate_project_document(
                project_root=project,
                document_input=update,
                write=True,
                per_write_confirmed=True,
            )
        self.assertEqual(
            ("failed", "partial_write"),
            (concurrent_update["status"], concurrent_update["transaction"]),
        )
        self.assertEqual(concurrent, target.read_bytes())
