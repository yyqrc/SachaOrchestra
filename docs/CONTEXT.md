# Sacha Orchestra 项目上下文

> 文档身份：插件开发使用；不进入发布插件。

本文索引开发和发布侧共用术语的定义位置、使用方与核验方法，供 `PLUGIN_DESIGN.md` 和日常开发维护查阅。发布插件的共享术语定义在[共同规则](../plugins/sacha-orchestra/core/invariants.md#术语)，角色专属概念定义在各自技能或流程文件中。

本文只做索引，不复制流程动作；开发侧全景流程看 [`PLUGIN_DESIGN.md`](../PLUGIN_DESIGN.md)，安装后的实际运行规则看插件内各负责文件。

## 插件内共享术语

| 术语 | 插件内定义位置 | 主要使用方 | 核验重点 |
| --- | --- | --- | --- |
| Direct（直接处理） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `PLUGIN_DESIGN.md`、`using-sacha`、插件 README、适配器 | 确认任务能在当前授权内直接完成，同时仍遵守项目规则、领域技能和必要验证 |
| 工作范围 | [共同规则](../plugins/sacha-orchestra/core/invariants.md#授权与范围) | 根 `AGENTS.md`、`using-sacha`、四个角色技能、`manager` | 核对是否涵括保留行为、排除项和适用条件，以及文件列表是否被明确指定为硬边界 |
| Owner（负责方） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | 核心规则、角色技能、适配器、`PLUGIN_DESIGN.md` | 分清负责文件还是负责任务，确认局部负责人没有越权继承主任务权责 |
| 工作单元 | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `manager` 流程、适配器 | 核对是否按独立交付成果划分，而不是按代理、文件或 Spec 数量硬拆 |
| 主任务与委派代理 | [共同规则](../plugins/sacha-orchestra/core/invariants.md#职责与写入边界) | `PLUGIN_DESIGN.md`、`using-sacha`、`manager`、角色技能、适配器 | 核对最终判定和派发权是否归主任务，以及委派代理是否遵守单层派发、只返回结果或协调请求 |
| 执行任务迁移 | [Manager 流程](../plugins/sacha-orchestra/internal/manager/WORKFLOW.md#执行任务迁移) | `PLUGIN_DESIGN.md`、`planner`、`executor`、`manager`、适配器 | 核对普通批准是否留在当前任务，另开新任务是否取得用户明确批准并满足迁移前提 |
| 反馈移交 | [Manager 流程](../plugins/sacha-orchestra/internal/manager/WORKFLOW.md#反馈移交) | `PLUGIN_DESIGN.md`、`sacha-feedback`、`manager`、适配器 | 核对是否只在另一真实任务显式调用时触发，以及查找、去重和交接责任边界 |
| `base`、`root`、`path`、`reference` | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `setup-project`、`document-project`、`planner`、`explore`、`reviewer`、适配器 | 核对输入目录、生效根目录、直接文件路径和非文件引用是否各用其位、不混用 |
| 实施策略（`implementation_policy`） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#实施策略) | `setup-project`、`using-sacha`、规划、协调、实施与评审 | 核对项目默认值、单次覆盖、局部风险收紧及交接，避免误当授权或降低验收 |
| Project Integration（项目接入配置） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `using-sacha`、`setup-project`、角色技能、`document-project`、`roadmap` | 核对 `.sacha/project.json` 是否只放项目级配置与策略，不存任务进度或临时授权 |
| 规范技能（canonical Skill） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `using-sacha`、`setup-project`、角色技能、适配器 | 核对技能身份能否按当前宿主目录唯一定位，以及别名或内部工作单元是否被误作技能身份 |
| 技能加载策略 | [using-sacha](../plugins/sacha-orchestra/skills/using-sacha/SKILL.md#领域技能加载) | `using-sacha`、`setup-project`、四个角色技能 | 核对四种策略（`on-demand`、`change-authorized`、`review-only`、`risk-matched`）的读取条件和独立动作授权 |
| Project Context（项目上下文） | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `setup-project`、`document-project`、`planner` | 核对是否只保存跨任务稳定的项目术语和约束，不替代接入配置、任务状态或 Spec |
| Spec（实施规格） | [Planner 技能](../plugins/sacha-orchestra/skills/planner/SKILL.md#spec-标准) | `using-sacha`、`manager`、`closeout`、四个角色技能、适配器 | 核对同一份已批准的 `spec.md` 是否仍是实施和评审基线，且不泄露 Sacha 内部术语 |
| Spec 原位完成 | [Closeout 流程](../plugins/sacha-orchestra/internal/closeout/WORKFLOW.md#spec-原位完成) | `PLUGIN_DESIGN.md`、`using-sacha`、`planner`、`executor`、`closeout` | 核对是否到达已完成状态、是否只在原 Spec 内改状态行而不移动文件 |
| 界面草稿与决定记录 | [界面草稿](../plugins/sacha-orchestra/skills/explore/SKILL.md#界面草稿) / [决定记录](../plugins/sacha-orchestra/skills/explore/SKILL.md#决定记录) | `interaction.md`、`explore`、`planner`、`roadmap`、`reviewer` | 核对决定是否进入 Spec，草稿和记录是否未被当作实施授权或运行证据 |
| Roadmap（项目路线图） | [Roadmap 技能](../plugins/sacha-orchestra/skills/roadmap/SKILL.md) | `PLUGIN_DESIGN.md`、`setup-project`、`roadmap`、`document-project`、插件 README | 核对正文能否独立读懂，且未被当作实施授权、Spec 或任务状态 |
| Artifact 与 Handoff | [共同规则](../plugins/sacha-orchestra/core/invariants.md#术语) | `PLUGIN_DESIGN.md`、`using-sacha`、角色技能、`manager`、`closeout`、适配器 | 核对 `Execution Report` 只索引证据、`Review Artifact` 保存独立裁决与下一步、`Handoff` 只补接手材料，三者均不替代原始事实、授权或状态 |
| 阶段骨架、退出门与硬产物（Exit Artifact） | [Planner 技能](../plugins/sacha-orchestra/skills/planner/SKILL.md#多阶段与滚动波规划) / [Manager 流程](../plugins/sacha-orchestra/internal/manager/WORKFLOW.md#阶段推进与过闸) | `stage`、`planner`、`manager`、插件 README、适配器 | 区分施工型与探案型（滚动波），核对边界能否产出脱离原对话独立核验的硬产物（不同于上行作为工作记录的 `Artifact`），以及 Go/Rollback/Stop 门控未替代正式结果评审 |

## 开发文档专用术语

只有被多个现行开发文档共用、但发布插件本身用不到的术语，才记在这里，不为了对称并入发布插件。当前无单独新增条目。

## 维护约定

- 修改共享术语的定义或边界时，同次更新其负责文件和实际使用方；名称、位置或使用方变化时同步更新本表。
- 开发专用术语一旦开始被多个发布组件实际使用，就把定义迁进插件内负责文件，开发侧改为引用。
- 发现不同文件对同一术语理解冲突时，以负责文件为准修正，所有使用方和引用对齐后再声明完成。
