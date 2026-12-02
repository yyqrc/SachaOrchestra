"""Shared fixtures for project setup and documentation behavior tests."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
SETUP_SCRIPT = (
    ROOT
    / "plugins"
    / "sacha-orchestra"
    / "skills"
    / "setup-project"
    / "scripts"
    / "generate_project_integration.py"
)
RESOLVER_SCRIPT = SETUP_SCRIPT.with_name("resolve_provider_queries.py")
DOCUMENT_SCRIPT = (
    ROOT
    / "plugins"
    / "sacha-orchestra"
    / "internal"
    / "document-project"
    / "scripts"
    / "generate_project_document.py"
)

LEGACY_ROADMAP_TITLES = {
    "目标与预期结果": "目标与完成形态",
    "各阶段对应的实施规格": "Spec 映射",
    "待决定事项": "决策前沿",
    "待查明的问题": "Unknown",
}


def fill_bundled_template(template: str, replacements: dict[str, str]) -> str:
    rendered = template
    for placeholder, value in replacements.items():
        rendered = rendered.replace(placeholder, value)

    while "<!--" in rendered:
        start = rendered.index("<!--")
        end = rendered.find("-->", start + 4)
        if end < 0:
            raise AssertionError("bundled template contains an unterminated comment")
        rendered = rendered[:start] + rendered[end + 3 :].lstrip()

    while "{" in rendered:
        start = rendered.index("{")
        end = rendered.find("}", start + 1)
        if end < 0 or "\n" in rendered[start:end]:
            raise AssertionError("bundled template contains an invalid placeholder")
        rendered = rendered[:start] + "已填写" + rendered[end + 1 :]
    return rendered


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


generator = load_module("sacha_project_setup", SETUP_SCRIPT)
resolver = load_module("sacha_provider_resolver", RESOLVER_SCRIPT)
document_generator = load_module("sacha_project_documentation", DOCUMENT_SCRIPT)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


class ProjectTestCase(unittest.TestCase):
    def setUp(self) -> None:
        # Standalone fixture projects must not inherit the plugin repository's Git marker.
        temporary = tempfile.TemporaryDirectory(prefix="sacha-project-tests-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    @staticmethod
    def config(project: Path, **overrides):
        values = {
            "project_root": project,
            "manage_agents": True,
            "scm_provider": "none",
            "spec_base_kind": "project-relative",
            "spec_base": "docs",
            "documentation_policy": "disabled",
        }
        values.update(overrides)
        return generator.SetupConfig(**values)


    def apply_setup(self, config, **kwargs):
        return generator.run_setup(config, write=True, **kwargs)

    @staticmethod
    def create_project_skill(
        project: Path,
        name: str,
        body: str,
        *,
        root: str = ".agents/skills",
    ) -> Path:
        skill = project / root / name / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(
            "\n".join(
                (
                    "---",
                    f"name: {name}",
                    "description: Project-local test Skill.",
                    "---",
                    "",
                    body.strip(),
                    "",
                )
            ),
            encoding="utf-8",
        )
        return skill


    @staticmethod
    def project_skill_evidence(
        project: Path, skill: Path, *, admission="schedulable", side_effect="read_only",
        required_paths=None, reason=None, skill_sha256=None, load_policy=None,
    ) -> str:
        value = {
            "skill": skill.parent.name, "skill_path": skill.relative_to(project).as_posix(),
            "skill_sha256": skill_sha256 or digest(skill),
            "admission": admission, "side_effect": side_effect,
        }
        if required_paths is not None:
            value["required_paths"] = required_paths
        if reason is not None:
            value["reason"] = reason
        if load_policy is not None:
            value["load_policy"] = load_policy
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def document_input(**overrides):
        value = {
            "schema_version": "1",
            "document_type": "change-archive",
            "title": "功能变更存档",
            "trigger": "human-request",
            "persistent_product_delta": True,
            "output_path": "changes/feature.md",
            **overrides,
        }
        if value["document_type"] == "system-guide":
            profile = "canonical-system-guide-v1"
            body = (
                "## 用途与数据流\n\n归档服务读取接入配置，把已审核的 Markdown 写入文档目录。\n\n"
                "## 使用限制\n\n接入配置是目录依据。使用前确认写入权限，更新既有文档需核对原文件。\n"
            )
        else:
            profile = "canonical-change-archive-v1"
            body = (
                "## 变更与结果\n\n为避免覆盖归档，生成器只在配置目录的新路径写入文档。\n\n"
                "## 验证与限制\n\n已核对新建与重复写入，既有文档更新需走显式发布目标。\n"
            )
        value.setdefault("template_profile", profile)
        value.setdefault("rendered_markdown", f"# {value['title']}\n\n{body}")
        return value

    @staticmethod
    def documentation_generation_policy(**overrides):
        value = {
            "minimum_section_count": 0,
            "minimum_word_count": 0,
            "structure_rule": "模板章节是候选结构。",
            "required_topics_rule": "required_topics 必须得到回答。",
            "optional_sections_rule": "没有实质内容时删除可选章节。",
            "section_admission_test": ["是否回答独立问题", "是否包含独立事实", "删除是否损失信息"],
            "section_admission_rule": "未通过时合并或删除。",
            "compression_rule": "短小或重复章节必须合并。",
            "navigation_rule": "只有长文才保留导航。",
            "revision_history_rule": "新文档不生成空修订记录。",
            "output_gate": ["不得残留占位符", "不得残留生成说明", "不得存在空章节"],
        }
        value.update(overrides)
        return value

    @staticmethod
    def context_input(**overrides):
        value = {
            "schema_version": "1",
            "document_type": "project-context",
            "trigger": "goal-closeout",
            "persistent_product_delta": True,
            "expected_target_sha256": None,
            "entries": [
                {
                    "term": "账号",
                    "definition": "表示登录身份，由认证模块拥有。",
                    "excluded_meanings": "不表示角色存档或游戏内角色数据。",
                    "scope": "登录、会话恢复和身份迁移。",
                    "evidence": "src/auth/account.py 的 Account owner。",
                    "consumers": "登录流程、会话恢复工具和身份迁移任务。",
                }
            ],
        }
        value.update(overrides)
        return value

    @staticmethod
    def roadmap_input(**overrides):
        title = "Depth Fetch 项目路线图"
        bodies = {
            "目标与预期结果": "建立具备能力检测、回退和运行验证路径的 Depth Fetch 支持。",
            "当前状态": "当前仅完成项目事实调查，尚未形成实施 Spec。",
            "路线原则": "先确认平台能力和参考实现，再冻结当前工程方案。",
            "阶段路线": "### 阶段 1：能力边界\n\n明确 API、硬件与驱动限制。",
            "各阶段对应的实施规格": "阶段 1 与阶段 2 可在边界稳定后归入同一候选 Spec。",
            "待决定事项": "确认不支持设备的回退产品边界。",
            "待查明的问题": "部分目标 GPU 的驱动行为仍待实测。",
            "排除范围": "本 Roadmap 不执行引擎实现或设备发布。",
            "主要项目位置与依据": "参考 `docs/plan/depth-fetch/spec.md` 与当前渲染源码。",
        }
        rendered = f"# {title}\n\n" + "\n\n".join(
            f"## {heading}\n\n{body}" for heading, body in bodies.items()
        ) + "\n"
        value = {
            "schema_version": "1",
            "document_type": "roadmap",
            "title": title,
            "trigger": "human-request",
            "output_path": "2026-08-19-depth-fetch-roadmap.md",
            "mode": "create",
            "expected_target_sha256": None,
            "template_profile": "canonical-roadmap-v1",
            "rendered_markdown": rendered,
        }
        value.update(overrides)
        return value

    def configured_roadmap_project(
        self,
        name: str,
    ) -> tuple[Path, Path]:
        project = self.root / name
        project.mkdir()
        roadmap_root = project / "docs" / "roadmap"
        roadmap_root.mkdir(parents=True)
        self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                roadmap_root_kind="project-relative",
                roadmap_root="docs/roadmap",
            )
        )
        return project, roadmap_root

    def configured_document_project(
        self,
        name: str,
        *,
        policy: str,
        authorization: str,
        root_kind: str = "project-relative",
        documentation_root: str = "docs/archive",
    ) -> tuple[Path, Path]:
        project = self.root / name
        project.mkdir()
        if root_kind == "project-relative":
            document_root = project / documentation_root
        else:
            document_root = Path(documentation_root)
        document_root.mkdir(parents=True, exist_ok=True)
        (document_root / "changes").mkdir(exist_ok=True)
        result = self.apply_setup(
            self.config(
                project,
                manage_agents=False,
                documentation_policy=policy,
                documentation_root_kind=root_kind,
                documentation_root=documentation_root,
                documentation_write_authorization=authorization,
            ),
        )
        self.assertEqual("committed", result["transaction"])
        return project, document_root

    def create_project(self, name: str) -> Path:
        project = self.root / name
        project.mkdir()
        return project

    @staticmethod
    def write_json(path: Path, value, **kwargs):
        return path.write_text(json.dumps(value, **kwargs), encoding="utf-8")

    def template_catalog(self, profiles):
        return {
            "schema_version": 1,
            "selection": {
                "strategy": "manifest-ranked",
                "read_templates_before_selection": False,
                "tie_policy": "ask-human",
                "allow_profile_merge": False,
                "allow_ad_hoc_profile": False,
            },
            "generation_policy": self.documentation_generation_policy(),
            "profiles": profiles,
        }

    @staticmethod
    def setup_cli_command(project: Path):
        return [sys.executable, "-B", str(SETUP_SCRIPT), "--project-root", str(project),
                "--scm-provider", "none", "--spec-base-kind", "project-relative",
                "--spec-base", "docs", "--documentation-policy", "disabled"]
