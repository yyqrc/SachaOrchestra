"""Behavior tests for setup-project Skill loading resolution."""

import json
import os
import posixpath
import sys
from unittest import mock

if __package__:
    from .project_test_support import ProjectTestCase, digest, generator, resolver
else:
    from project_test_support import ProjectTestCase, digest, generator, resolver


class SkillLoadingTests(ProjectTestCase):
    def test_root_comparison_uses_host_rules_and_preserves_candidates(self) -> None:
        with mock.patch.object(resolver.os.path, "normcase", posixpath.normcase), mock.patch.object(resolver.os.path, "normpath", posixpath.normpath):
            result = resolver.resolve_project_root(active_workspace_roots=("/work/Project", "/work/project"))
        self.assertEqual("needs_decision", result["status"])
        self.assertEqual(["/work/Project", "/work/project"], result["candidates"])
        foreign = "/work/project" if os.name == "nt" else "C:/work/project"
        self.assertEqual("needs_decision", resolver.resolve_project_root(explicit_override=foreign)["status"])

    def test_skill_yaml_block_scalar_duplicate_keys_and_missing_dependency(self) -> None:
        project = self.root / "yaml-skill"
        skill = self.create_project_skill(project, "inspect-data", "# Inspect\n\nRead project data.")
        original = skill.read_text(encoding="utf-8").replace(
            "description: Project-local test Skill.",
            'description: >-\n  Inspect # project data\n  without writing.',
        )
        skill.write_text(original, encoding="utf-8")
        def current_config():
            evidence = self.project_skill_evidence(project, skill, admission='schedulable', side_effect='read_only', required_paths=[], reason='The body defines a read-only result.', load_policy="on-demand")
            return self.config(
                project, manage_agents=False, skill_root_bindings=(".agents/skills::authority",),
                assess_project_skills=True, visible_project_skills=("inspect-data",),
                project_skill_evidence=(evidence,), reconcile_skill_loading=True,
            )
        config = current_config()
        ready = generator.run_setup(config)
        self.assertEqual("ready", ready["status"], ready["conflicts"])
        self.assertEqual(("inspect-data", "Inspect # project data without writing."), generator._parse_skill_identity(original, str(skill)))
        self.assertEqual("Inspect # project data without writing.", ready["project_skill_candidates"][0]["description"])
        with mock.patch.dict(sys.modules, {"yaml": None}):
            missing = generator.run_setup(config, write=True)
        self.assertEqual(("refused", "no_write"), (missing["status"], missing["transaction"]))
        self.assertFalse((project / "docs").exists())
        duplicate = original.replace("name: inspect-data", "name: inspect-data\nname: another")
        skill.write_text(duplicate, encoding="utf-8")
        refused = generator.run_setup(current_config(), write=True)
        self.assertEqual(("refused", "no_write"), (refused["status"], refused["transaction"]))
        self.assertEqual(duplicate, skill.read_text(encoding="utf-8"))
        self.assertFalse((project / "docs").exists())
    def test_skill_loading_resolution_does_not_guess(self) -> None:
        catalog = {
            "providers": [
                {
                    "canonical": "cgame-unity",
                    "name": "cgame-unity",
                    "capabilities": [
                        {"skill": "cgame-unity:compile-verify"}
                    ],
                }
            ],
            "skills": [
                {
                    "canonical": "cgame-unity:compile-verify",
                    "name": "compile-verify",
                    "description": "Compile the current Unity project.",
                },
                {"canonical": "one:review", "name": "custom-review"},
                {"canonical": "two:review", "name": "custom-review"},
            ],
        }

        exact = resolver.resolve_queries(catalog, ("cgame_unity",))
        ambiguous = resolver.resolve_queries(catalog, ("custom-review",))
        missing = resolver.resolve_queries(catalog, ("does-not-exist",))
        roots = resolver.resolve_project_root(
            active_workspace_roots=("C:/work/one", "C:/work/two")
        )

        self.assertEqual("needs_decision", exact["status"])
        self.assertEqual([], exact["proposed_skill_loadings"])
        self.assertEqual(
            [{
                "skill": "cgame-unity:compile-verify",
                "description": "Compile the current Unity project.",
            }],
            exact["skill_policy_decisions_required"],
        )
        self.assertEqual([], exact["warnings"])
        self.assertEqual("needs_decision", ambiguous["status"])
        self.assertEqual("ambiguous", ambiguous["queries"][0]["resolution"])
        self.assertEqual("zero_match", missing["queries"][0]["resolution"])
        self.assertEqual("needs_decision", roots["status"])
        self.assertIsNone(roots["project_root"])

    def test_skill_loading_resolution_requires_human_policy(self) -> None:
        catalog = {
            "providers": [
                {
                    "canonical": "review-provider",
                    "name": "review-provider",
                    "capabilities": [
                        {"skill": "review-provider:change-review"}
                    ],
                }
            ]
        }

        undecided = resolver.resolve_queries(catalog, ("review-provider",))
        result = resolver.resolve_queries(
            catalog,
            ("review-provider",),
            load_policies={"review-provider:change-review": "review-only"},
        )

        self.assertEqual("needs_decision", undecided["status"])
        self.assertEqual([], undecided["proposed_skill_loadings"])
        self.assertEqual("resolved", result["status"])
        self.assertEqual(
            [{
                "skill": "review-provider:change-review",
                "load_policy": "review-only",
            }],
            result["proposed_skill_loadings"],
        )
        self.assertEqual([], result["warnings"])
        with self.assertRaises(resolver.CatalogError):
            resolver.resolve_queries(
                catalog,
                ("review-provider",),
                load_policies={"review-provider:change-review": "always"},
            )
        with self.assertRaises(resolver.CatalogError):
            resolver.resolve_queries(
                catalog,
                ("review-provider",),
                load_policies={"unknown-provider:unknown-skill": "on-demand"},
            )

    def test_provider_catalog_schema_v3_and_legacy_v2_validation(self) -> None:
        valid = {
            "schema_version": "3",
            "provider": "cgame-unity",
            "capabilities": [
                {
                    "skill": "cgame-unity:compile-verify",
                    "side_effect": "project_generated_state",
                },
                {
                    "skill": "cgame-unity:project-inspect",
                    "side_effect": "read_only",
                },
            ],
        }
        visible = (
            "cgame-unity:compile-verify",
            "cgame-unity:project-inspect",
        )

        parsed = resolver.validate_provider_catalog(
            valid,
            expected_provider="cgame-unity",
            visible_skills=visible,
        )
        self.assertEqual(2, len(parsed))
        legacy = {
            "schema_version": "2",
            "provider": "cgame-unity",
            "capabilities": [
                {"id": "compile.verify", **valid["capabilities"][0]},
                {"id": "project.inspect", **valid["capabilities"][1]},
            ],
        }
        self.assertEqual(
            parsed,
            resolver.validate_provider_catalog(
                legacy,
                expected_provider="cgame-unity",
                visible_skills=visible,
            ),
        )

        invalid_cases = {
            "schema": {**valid, "schema_version": "1"},
            "provider": {**valid, "provider": "other-provider"},
            "extra_root": {**valid, "summary": "duplicated owner"},
            "duplicate_skill": {
                **valid,
                "capabilities": [
                    valid["capabilities"][0],
                    {**valid["capabilities"][1], "skill": "cgame-unity:compile-verify"},
                ],
            },
            "foreign_skill": {
                **valid,
                "capabilities": [{
                    **valid["capabilities"][0],
                    "skill": "other-provider:compile-verify",
                }],
            },
            "invisible_skill": {
                **valid,
                "capabilities": [{
                    **valid["capabilities"][0],
                    "skill": "cgame-unity:runtime-verify",
                }],
            },
            "side_effect": {
                **valid,
                "capabilities": [{**valid["capabilities"][0], "side_effect": "network"}],
            },
            "extra_item": {
                **valid,
                "capabilities": [{**valid["capabilities"][0], "outputs": []}],
            },
        }
        for label, candidate in invalid_cases.items():
            with self.subTest(case=label), self.assertRaises(resolver.CatalogError):
                resolver.validate_provider_catalog(
                    candidate,
                    expected_provider="cgame-unity",
                    visible_skills=visible,
                )

    def test_schema_v2_catalog_migrates_to_skill_loading(self) -> None:
        provider_catalog = {
            "schema_version": "2",
            "provider": "cgame-unity",
            "capabilities": [{
                "id": "compile.verify",
                "skill": "cgame-unity:compile-verify",
                "side_effect": "project_generated_state",
            }],
        }
        catalog = {
            "providers": [{
                "canonical": "cgame-unity",
                "name": "cgame-unity",
                "visible_skills": ["cgame-unity:compile-verify"],
                "catalog": provider_catalog,
            }],
            "skills": [{
                "canonical": "cgame-unity:compile-verify",
                "name": "compile-verify",
                "description": "Compile the affected Unity assembly.",
            }],
        }

        undecided = resolver.resolve_queries(catalog, ("cgame-unity",))
        confirmed = resolver.resolve_queries(
            catalog,
            ("cgame-unity",),
            load_policies={"cgame-unity:compile-verify": "risk-matched"},
        )

        self.assertEqual("needs_decision", undecided["status"])
        self.assertEqual([], undecided["warnings"])
        self.assertEqual([], undecided["proposed_skill_loadings"])
        self.assertEqual(
            [{
                "skill": "cgame-unity:compile-verify",
                "description": "Compile the affected Unity assembly.",
                "side_effect": "project_generated_state",
            }],
            undecided["skill_policy_decisions_required"],
        )
        self.assertEqual("resolved", confirmed["status"])
        self.assertEqual([], confirmed["skill_policy_decisions_required"])
        self.assertEqual(
            [{
                "skill": "cgame-unity:compile-verify",
                "load_policy": "risk-matched",
            }],
            confirmed["proposed_skill_loadings"],
        )

    def test_skill_loading_reconciliation_is_explicit_and_idempotent(self) -> None:
        project = self.root / "capabilities"
        (project / ".git").mkdir(parents=True)
        (project / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (project / ".git" / "objects").mkdir()

        initial = (
            "old-plugin:legacy-review::review-only",
            "old-plugin:extra::on-demand",
        )
        first = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                scm_provider=None,
                skill_loadings=initial,
                reconcile_skill_loading=True,
            ),
        )
        self.assertEqual("committed", first["transaction"])

        workflow = project / generator.PROJECT_CONFIG
        desired = (
            "my-plugin:custom-review::review-only",
            "cgame-unity:compile-verify::risk-matched",
        )
        updated_config = self.config(
            project,
            manage_agents=False,
            scm_provider=None,
            spec_base_kind=None,
            spec_base=None,
            documentation_policy=None,
            skill_loadings=desired,
            reconcile_skill_loading=True,
            expected_project_config_sha256=digest(workflow),
        )
        before_update = workflow.read_bytes()
        update_preview = generator.run_setup(updated_config)
        self.assertEqual("ready", update_preview["status"], update_preview["conflicts"])
        self.assertEqual(before_update, workflow.read_bytes())

        updated = generator.run_setup(
            updated_config,
            write=True,
        )
        content = workflow.read_text(encoding="utf-8")
        self.assertEqual("committed", updated["transaction"])
        parsed = json.loads(content)["skill_loadings"]
        self.assertEqual({item.split("::")[0] for item in desired}, {item["skill"] for item in parsed})

        repeated = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                scm_provider=None,
                skill_loadings=desired,
                reconcile_skill_loading=True,
            ),
            write=True,
        )
        self.assertEqual("no_changes", repeated["transaction"])

        preserved = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                scm_provider=None,
                spec_base_kind=None,
                spec_base=None,
                documentation_policy=None,
            )
        )
        self.assertEqual("unchanged", preserved["project_config"]["action"])
        self.assertEqual([], preserved["skill_loading_reconciliation"]["add"])
        self.assertEqual(
            ["cgame-unity:compile-verify", "my-plugin:custom-review"],
            [item["skill"] for item in preserved["skill_loading_reconciliation"]["keep"]],
        )

    def test_schema_v3_multi_policy_skill_requires_explicit_migration(self) -> None:
        project = self.root / "legacy-schema"
        workflow = project / "docs" / "workflow-rule.md"
        workflow.parent.mkdir(parents=True)
        workflow.write_text(
            """<!-- Generator: sacha-orchestra:setup-project -->
<!-- Schema Version: 3 -->
# Sacha Orchestra 项目接入

`setup-project` 生成；只记录项目差异。

## 项目绑定

- Project AGENTS：`AGENTS.md`
- SCM：未配置

### Capability bindings

- `on-demand`：`project.discover` -> `provider:operator`
- `risk-matched`：`project.operate` -> `provider:operator`
- `after-write-authorization`：`project.guard` -> `provider:guard`

### Storage

- Spec：`docs/plan`
- 任务目录：`<YYYY-MM-DD>-<short-slug>/`
- 文件：`spec.md`；探索决定：`decisions.md`（按需，与 Spec 同目录）
- 项目文档：`disabled`
- 项目 Context：`docs/CONTEXT.md`（术语与跨任务约束；setup 只记录 path，不创建正文）
""",
            encoding="utf-8",
        )

        blocked = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                migrate_legacy=True,
                scm_provider=None,
                spec_base_kind=None,
                spec_base=None,
                documentation_policy=None,
            )
        )
        self.assertEqual("refused", blocked["status"])
        legacy_guard = next(
            item
            for item in blocked["skill_loading_reconciliation"]["keep"]
            if item["skill"] == "provider:guard"
        )
        self.assertEqual("change-authorized", legacy_guard["value"]["load_policy"])

        migrated = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                migrate_legacy=True,
                scm_provider=None,
                spec_base_kind=None,
                spec_base=None,
                documentation_policy=None,
                skill_loadings=(
                    "provider:guard::change-authorized",
                    "provider:operator::on-demand",
                ),
                reconcile_skill_loading=True,
            )
        )
        self.assertEqual("ready", migrated["status"], migrated["conflicts"])
        content = migrated["project_config"]["planned_content"]
        self.assertEqual(
            {( "provider:operator", "on-demand"), ("provider:guard", "change-authorized")},
            {(item["skill"], item["load_policy"]) for item in json.loads(content)["skill_loadings"]},
        )


    def test_skill_loading_requires_explicit_policy(self) -> None:
        project = self.create_project("policy-required")

        result = generator.run_setup(
            self.config(
                project,
                skill_loadings=(
                    "cgame-unity:compile-verify",
                ),
                reconcile_skill_loading=True,
            ),
            write=True,
        )

        self.assertEqual("refused", result["status"])
        self.assertEqual("no_write", result["transaction"])
        self.assertEqual([], list(project.iterdir()))

    def test_project_skill_mapping_requires_body_assessment(self) -> None:
        project = self.root / "project-skill-unassessed"
        skill = self.create_project_skill(
            project,
            "architecture-health",
            """
# Architecture health

Read dependency boundaries and report structural risks without writing files.
""",
        )
        config = self.config(
            project,
            manage_agents=False,
            skill_root_bindings=(".agents/skills::authority",),
            assess_project_skills=True,
            visible_project_skills=("architecture-health",),
        )

        result = generator.run_setup(config)

        self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
        self.assertEqual(
            [skill.relative_to(project).as_posix()],
            result["unassessed_project_skills"],
        )
        self.assertEqual([], result["project_skill_candidates"])

        guessed = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                skill_root_bindings=(".agents/skills::authority",),
                skill_loadings=(
                    "architecture-health::on-demand",
                ),
                reconcile_skill_loading=True,
            )
        )
        self.assertEqual("refused", guessed["status"])


    def test_skill_level_evidence_uses_one_side_effect_and_one_policy(self) -> None:
        project = self.create_project("project-skill-flat")
        tools = project / "tools"
        tools.mkdir()
        for name in ("static.py", "remote.py"):
            (tools / name).write_text("# fixture\n", encoding="utf-8")
        skill = self.create_project_skill(project, "capture-analysis",
                                          "# Analysis\n\nUse tools/static.py and tools/remote.py.\n")
        evidence = self.project_skill_evidence(
            project, skill, side_effect="runtime_state",
            required_paths=["tools/static.py", "tools/remote.py"], load_policy="on-demand",
        )
        config = self.config(project, manage_agents=False,
                             skill_root_bindings=(".agents/skills::authority",),
                             assess_project_skills=True, visible_project_skills=("capture-analysis",),
                             project_skill_evidence=(evidence,), reconcile_skill_loading=True)
        preview = generator.run_setup(config)
        self.assertEqual("ready", preview["status"], preview["conflicts"])
        self.assertEqual([], preview["unassessed_project_skills"])
        self.assertEqual([], preview["skill_policy_decisions_required"])
        candidate, = preview["project_skill_candidates"]
        self.assertEqual(("capture-analysis", "runtime_state"), (candidate["skill"], candidate["side_effect"]))
        self.assertEqual(["tools/static.py", "tools/remote.py"], candidate["required_paths"])
        written = self.apply_setup(config)
        self.assertEqual("committed", written["transaction"])
        stored = json.loads((project / generator.PROJECT_CONFIG).read_bytes())
        self.assertEqual([{"skill": "capture-analysis", "load_policy": "on-demand"}], stored["skill_loadings"])

    def test_project_skill_policy_and_runtime_visibility_are_gates(self) -> None:
        project = self.root / "project-skill-gates"
        skill = self.create_project_skill(
            project,
            "local-build",
            """
# Local build

Run the project wrapper and report compile and link results.
""",
        )
        fields = {'admission': 'schedulable', 'side_effect': 'project_generated_state', 'required_paths': [], 'reason': 'The body defines an executable build goal.'}
        evidence = self.project_skill_evidence(project, skill, **fields)
        common = {
            "manage_agents": False,
            "skill_root_bindings": (".agents/skills::authority",),
            "assess_project_skills": True,
            "project_skill_evidence": (evidence,),
            "reconcile_skill_loading": True,
        }

        invisible = generator.run_setup(self.config(project, **common))
        self.assertEqual("refused", invisible["status"])

        undecided = generator.run_setup(
            self.config(
                project,
                **common,
                visible_project_skills=("local-build",),
            )
        )
        self.assertEqual("refused", undecided["status"])
        self.assertEqual(
            [{
                "skill": "local-build",
                "description": "Project-local test Skill.",
                "side_effect": "project_generated_state",
            }],
            undecided["skill_policy_decisions_required"],
        )
        self.assertEqual([], undecided["skill_loading_reconciliation"]["add"])

        unavailable_evidence = self.project_skill_evidence(
            project,
            skill,
            admission='unavailable', side_effect='project_generated_state', required_paths=['tools/missing-build-wrapper.py'], reason='The body goal exists, but its required static entrypoint is absent.',
        )
        unavailable = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                skill_root_bindings=(".agents/skills::authority",),
                assess_project_skills=True,
                project_skill_evidence=(unavailable_evidence,),
                reconcile_skill_loading=True,
            )
        )
        self.assertEqual("ready", unavailable["status"], unavailable["conflicts"])
        self.assertEqual([], unavailable["project_skill_candidates"])
        self.assertEqual(
            ["tools/missing-build-wrapper.py"],
            unavailable["project_skill_assessments"][0]["required_paths"],
        )


    def test_flat_evidence_hash_identity_fields_and_paths_are_guarded(self) -> None:
        project = self.create_project("project-skill-evidence")
        skill = self.create_project_skill(project, "local-verify", "# Verify")
        valid = json.loads(self.project_skill_evidence(project, skill, load_policy="on-demand"))
        common = dict(manage_agents=False, skill_root_bindings=(".agents/skills::authority",),
                      assess_project_skills=True, visible_project_skills=("local-verify",),
                      reconcile_skill_loading=True)
        invalid = [
            {**valid, "skill_sha256": "0" * 64}, {**valid, "skill": "wrong-name"},
            {**valid, "skill": "plugin:local-verify"}, {**valid, "admission": "unknown"},
            {**valid, "side_effect": "unknown"}, {**valid, "reason": ""},
            {**valid, "reason": None}, {**valid, "load_policy": None}, {**valid, "extra": True},
            *({**valid, "required_paths": value} for value in (
                ["tools/missing.py"], ["../escape.py"], ["C:/outside.py"], "not-an-array", [12])),
            *({key: value for key, value in valid.items() if key != missing}
              for missing in ("skill", "skill_path", "skill_sha256", "admission", "side_effect")),
        ]
        for evidence in invalid:
            with self.subTest(evidence=evidence):
                result = generator.run_setup(self.config(
                    project, **common, project_skill_evidence=(json.dumps(evidence),)), write=True)
                self.assertEqual(("refused", "no_write"), (result["status"], result["transaction"]))
                self.assertEqual([], result["project_skill_candidates"])
                self.assertEqual([skill.relative_to(project).as_posix()], result["unassessed_project_skills"])
                self.assertFalse((project / generator.PROJECT_CONFIG).exists())
        for admission in ("support_only", "unavailable"):
            evidence = {**valid, "admission": admission}
            result = generator.run_setup(self.config(project, **common, project_skill_evidence=(json.dumps(evidence),)))
            self.assertEqual("refused", result["status"])
            del evidence["load_policy"]
            result = generator.run_setup(self.config(project, **common, project_skill_evidence=(json.dumps(evidence),)))
            self.assertEqual("ready", result["status"], result["conflicts"])
            self.assertEqual([], result["project_skill_candidates"])
        ready = generator.run_setup(self.config(project, **common, project_skill_evidence=(json.dumps(valid),)))
        self.assertEqual("ready", ready["status"], ready["conflicts"])
        self.assertEqual([], ready["project_skill_candidates"][0]["required_paths"])

    def test_evidence_files_preserve_body_hash_and_duplicate_checks(self) -> None:
        project = self.root / "file-evidence-checks"
        skill = self.create_project_skill(project, "local-check", "# Check\n\nInspect and report.\n")
        evidence = json.loads(self.project_skill_evidence(project, skill, admission='schedulable', side_effect='read_only', required_paths=[], reason='The body defines inspection and a report.', load_policy="on-demand"))
        path = self.root / "evidence.json"
        for payload, expected in (
            (evidence, "ready"), ([evidence], "ready"),
            ({**evidence, "skill_sha256": "0" * 64}, "refused"),
            ([evidence, evidence], "refused"),
        ):
            with self.subTest(payload=payload):
                path.write_text(json.dumps(payload), encoding="utf-8")
                loaded = generator._read_project_skill_evidence_files([path])
                result = generator.run_setup(self.config(
                    project, manage_agents=False, skill_root_bindings=(".agents/skills::authority",),
                    assess_project_skills=True, visible_project_skills=("local-check",),
                    reconcile_skill_loading=True, project_skill_evidence=loaded,
                ))
                self.assertEqual(expected, result["status"], result["conflicts"])
                self.assertFalse((project / generator.PROJECT_CONFIG).exists())

    def test_support_only_project_skill_is_assessed_without_mapping(self) -> None:
        project = self.root / "project-skill-support"
        skill = self.create_project_skill(
            project,
            "handoff",
            """
# Handoff helper

Format evidence for another workflow; this is not a standalone execution goal.
""",
        )
        evidence = self.project_skill_evidence(
            project,
            skill,
            admission='support_only', side_effect='read_only', required_paths=[], reason='The body explicitly describes a helper, not a schedulable goal.',
        )

        result = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                skill_root_bindings=(".agents/skills::authority",),
                assess_project_skills=True,
                project_skill_evidence=(evidence,),
                reconcile_skill_loading=True,
            )
        )

        self.assertEqual("ready", result["status"], result["conflicts"])
        self.assertEqual([], result["unassessed_project_skills"])
        self.assertEqual([], result["project_skill_candidates"])
        self.assertEqual([], result["skill_loading_reconciliation"]["add"])

    def test_ignored_skill_root_skips_invalid_third_party_skills(self) -> None:
        project = self.root / "ignored-third-party-root"
        (project / ".codebuddy/skills/bad-yaml").mkdir(parents=True)
        (project / ".codebuddy/skills/bad-yaml/SKILL.md").write_text(
            "---\nname: bad-yaml\ndescription: [unterminated\n---\nbody\n",
            encoding="utf-8",
        )
        (project / ".codebuddy/skills/non-utf8").mkdir(parents=True)
        (project / ".codebuddy/skills/non-utf8/SKILL.md").write_bytes(b"\xff\xfeinvalid")

        blocked = generator.run_setup(
            self.config(project, manage_agents=False, skill_roots=(".codebuddy/skills",))
        )
        self.assertEqual("refused", blocked["status"])
        self.assertEqual("incomplete", blocked["discovery"]["status"])

        ready = generator.run_setup(
            self.config(
                project,
                manage_agents=False,
                skill_roots=(".codebuddy/skills",),
                skill_root_bindings=(".codebuddy/skills::ignore",),
            )
        )
        self.assertEqual("ready", ready["status"], ready["conflicts"])
        self.assertEqual("complete", ready["discovery"]["status"])
        self.assertEqual([], ready["discovery"]["skills"])
        self.assertEqual([], ready["discovery"]["unresolved"])
        self.assertEqual(
            [{"path": ".codebuddy/skills", "decision": "ignore", "authority": None}],
            ready["discovery"]["skill_root_bindings"],
        )
