# Sacha Orchestra 项目上下文

> 文档身份：插件开发使用；不进入发布插件。

本文索引开发和发布侧共用术语的定义位置与使用方，供 `PLUGIN_DESIGN.md` 和日常开发维护查阅。发布插件的共同规则见[共同规则](../plugins/sacha-orchestra/core/invariants.md)，角色专属概念随各自技能或流程文件维护。

## 插件内共享术语

| 术语 | 插件内定义位置 | 主要使用方 | 核验重点 |
| --- | --- | --- | --- |
| Direct（直接处理） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#最小项目配置约定) | `PLUGIN_DESIGN.md`、`using-sacha`、插件 README | 清晰且已授权的改动直接完成，不强制建 Spec、派发或独立评审 |
| Owner（负责方） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#最小项目配置约定) | 核心规则、角色技能、适配器 | 分清规则唯一定义源与工作结果负责方 |
| 实施策略（`implementation_policy`） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#实施策略) | `using-sacha`、规划、实施、评审 | 缺失或未配置时普通可回退工作按 `adaptive`，高风险按 `strict` |
| 最小 `.sacha/project.json` | [共同规则](../plugins/sacha-orchestra/core/invariants.md#最小项目配置约定) | `planner`、`document-project` | 仅放 `implementation_policy`、`scm_provider`、`spec_storage.root`（及按需 `documentation.root`），不再保存技能注册表 |
| Spec（实施规格） | [Planner 技能](../plugins/sacha-orchestra/skills/planner/SKILL.md#spec-标准) | `using-sacha`、`manager`、`document-project`、角色技能 | 批准后作实施与评审基线，仅响应明确请求时原位把头部状态改为 `已完成` |
| 执行任务迁移 | [Manager 流程](../plugins/sacha-orchestra/internal/manager/WORKFLOW.md#执行任务迁移) | `PLUGIN_DESIGN.md`、`planner`、`executor`、`manager`、适配器 | 普通批准留在当前任务；另开新任务须用户明确批准 |
| Handoff（四段交接摘要） | [handoff](../plugins/sacha-orchestra/skills/handoff/SKILL.md) / [Manager 流程](../plugins/sacha-orchestra/internal/manager/WORKFLOW.md#恢复与交接) | `manager`、`executor`、适配器 | 仅保留目标/约束、已核实成果、剩余缺口与已证伪死胡同 |
| 界面草稿与决定留存 | [Explore 技能](../plugins/sacha-orchestra/skills/explore/SKILL.md) | `interaction.md`、`explore`、`planner` | 草稿不代替实测；探索决定直接入对话/Spec 或单份简短 Markdown |

## 维护约定

- 修改共享术语的定义或边界时，同次更新其负责文件和实际使用方；名称或位置变化时同步更新本表。
- 发现不同文件对同一术语理解冲突时，以负责文件为准修正。
