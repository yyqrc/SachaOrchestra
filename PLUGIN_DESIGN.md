# Sacha Orchestra 插件顶层设计

> 文档身份：插件开发使用；不进入发布插件。

本文供插件开发者、评审者和代理查阅，与仓库根 `AGENTS.md` 并列，用来说明插件入口、工作流程、各角色和技能职责，以及每类规则的负责文件。具体宿主的调用方式见各自适配器。

开发术语和定义索引见[项目上下文](docs/CONTEXT.md)。跨角色共同规则由[共同规则](plugins/sacha-orchestra/core/invariants.md)维护，专属概念随各自角色或流程文件维护。

## 核心定位

Sacha Orchestra 聚焦三件核心事，不再维护项目 `AGENTS.md` 受管块注入、技能注册表或重型阶段门状态机：

1. **Spec 产出与对齐**：`explore` / `grill` / `planner` / `handoff`，把问题挖透、写出可执行 Spec、跨会话无损交接。
2. **执行派发与任务编排**：`executor` / `manager` / `sswarm` / 双宿主适配器，守住单层派发防递归、单写入者、`git status` / `git diff` 实证核对、噪音漏斗和 Swarm 同族锁定。
3. **独立 Review 流程**：`reviewer` / `external-agents.md`，保持零实现上下文的独立评审、外派信任边界、2 轮自动返修复评上限与 Pi 选模思考档经验。

## 1. 各项规则与负责文件

| 文件或组件 | 负责内容 | 不在这里规定 |
| --- | --- | --- |
| [共同规则](plugins/sacha-orchestra/core/invariants.md) | 三类不可逆红线、七大支柱、实施策略、单层派发/单写入者/评审独立性、事实与验证边界、极简 `.sacha/project.json` 约定 | 各角色专属动作、宿主参数、项目事实 |
| [交互规则](plugins/sacha-orchestra/core/interaction.md) | 可见/实测证据、多选拍板、界面草稿、执行中追问与等待用户收口 | 通用表达风格（由宿主全局规则覆盖）、工具参数 |
| [入口技能](plugins/sacha-orchestra/skills/using-sacha/SKILL.md) | 入口判断、最小加载、意图转折和恢复定位 | 各角色动作细节、技能注册表 |
| [Explore](plugins/sacha-orchestra/skills/explore/SKILL.md)、[Planner](plugins/sacha-orchestra/skills/planner/SKILL.md)、[Executor](plugins/sacha-orchestra/skills/executor/SKILL.md)、[Reviewer](plugins/sacha-orchestra/skills/reviewer/SKILL.md) | 探索与决定留存、Spec 产出、实施验证与返修、零继承独立评审 | 未授权的其他职责、宿主调用细节 |
| [Manager](plugins/sacha-orchestra/internal/manager/WORKFLOW.md)、[Document-Project](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md) | 多单元依赖调度、五项精简派发单、四段交接与迁移；按需标记 Spec 完成与套模板写技术文档 | 独立评审结论、阶段门状态机 |
| [Codex 适配器](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md) / [Antigravity 适配器](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md)与[Antigravity 触发规则](plugins/sacha-orchestra/rules/AGENTS.md) | 各宿主的交互、原生子代理/Swarm/`run_workflow`、选型、独立会话迁移与证据核对；Antigravity 外部探索/评审与点名外部委派默认优先本机 Codex（JOJOHub 桌面 AppServer / Paseo `codex`），Pi（`pi-ro` / Paseo `pi`）提供 Opus（审美/品位视角）及内部模型支持；Codex 宿主默认走 Gemini | 启动条件、角色职责、Pi 选模表副本 |
| [外部 Agent 共用约定](plugins/sacha-orchestra/adapters/external-agents.md) | 双宿主共用的调用、续接、外派信任边界、Pi 选模与思考档唯一维护表、失败恢复 | 各宿主的原生工具映射 |

发布目录内只保留开放标准 `plugin.json` 和 Codex `.codex-plugin/plugin.json` 两份部署清单。

## 2. 产品入口

全部 41 个公开技能中，`using-sacha` 和 `call-agent` 2 个常驻隐式入口；其余 5 个工程/配置技能与 34 个一句话技能均关闭隐式调用，按手动触发或主流程路径按需读取。

```mermaid
flowchart LR
    USER["用户输入"] --> IMPLICIT["自然语言请求"]
    USER --> EXPLICIT["手动显式调用 / 或 $"]

    subgraph L1["常驻隐式入口 (2 个)"]
        ROUTER["using-sacha 智能路由"]
        CALL["call-agent 快捷调用 Codex / Pi / Gemini"]
    end

    subgraph L2["工程工作流与配置 (5 个显式技能 + 2 个内部流程)"]
        DIRECT["Direct 当前会话直接完成"]
        EXP["explore: 脑暴 / 引用 grill / 调研"]
        PLAN["planner: 写 spec.md"]
        EXEC["executor: 实施与验证"]
        REV["reviewer: 独立评审（单路 / 双路异构）"]
        DOC["document-project: Spec 标完成 / 项目文档"]
        ADMIN["setup-agents"]
        MGR["internal/manager: 协调与迁移"]
    end

    subgraph L3["一句话快捷技能 (34 个纯手动，清单见发布 README)"]
        PICK["pick: 从 README 清单推荐 1-3 个 (排除自身与 ggo)"]
        THINK["思考、建模、交接与护栏类 (31 个)"]
        GGO["ggo: 委派 Codex 实施验证 + 主会话复审返修"]
        SSWARM["sswarm: 核对前提后拉起 Sacha Swarm"]
    end

    IMPLICIT --> ROUTER
    IMPLICIT -->|"随口单次外呼"| CALL
    ROUTER -->|"清晰且已授权"| DIRECT
    ROUTER -->|"需澄清 / 比较 / 质询"| EXP
    ROUTER -->|"需完整 Spec"| PLAN
    ROUTER -->|"已批准实施"| EXEC
    ROUTER -->|"需独立评审"| REV
    ROUTER -->|"标记 Spec 完成 / 存档 / 写文档"| DOC

    EXPLICIT --> EXP
    EXPLICIT --> PLAN
    EXPLICIT --> EXEC
    EXPLICIT --> REV
    EXPLICIT --> ADMIN
    EXPLICIT --> PICK
    EXPLICIT --> THINK
    EXPLICIT --> GGO
    EXPLICIT --> SSWARM

    PICK -.->|"选定后按 README 路径读取"| THINK
    EXEC -.->|"多单元并发 / 依赖或迁移"| MGR
    SSWARM -.->|"前置就绪后按适配器并行"| MGR
```

## 3. 日常工作流程

```mermaid
flowchart TD
    REQUEST["接到请求"] --> CHECK{"判断目标、授权与轻重"}

    CHECK -->|"目标清晰且无需专门流程"| DIRECT["Direct 直接处理并自检"]
    DIRECT --> RESULT["交付结果，说明未完成事项"]

    CHECK -->|"只要求调查，或做法还需脑暴 / 质询"| EXPLORE["Explore 只读探索 (可引用 grill)"]
    CHECK -->|"需正式 Spec 留档或跨阶段 / 多负责方交接"| PLAN["Planner 编写 spec.md"]
    CHECK -->|"做法已明确且已授权实施"| IMPLEMENT["Executor 实施与最小直接验证"]
    CHECK -->|"明确要求独立评审"| REVIEW["Reviewer 独立评审"]
    CHECK -->|"缺关键决定或授权"| ASK["只问仍缺的决定或三类红线授权"]

    EXPLORE -->|"已达到探索目标"| RESULT
    EXPLORE -->|"确需正式 Spec"| PLAN
    EXPLORE -->|"需拍板或补授权"| ASK
    EXPLORE -->|"拍板清楚、无需 Spec 且已获授权"| IMPLEMENT

    ASK -->|"补充信息或调整"| EXPLORE
    ASK -->|"写或修订 Spec"| PLAN
    ASK -->|"批准方案与实施"| IMPLEMENT
    ASK -->|"明确批准另开新任务接手"| MIGRATE["执行任务迁移 -> 来源结束"]
    ASK -->|"取消或仅交付已有结果"| RESULT

    PLAN -->|"普通单人 Spec"| ASK
    PLAN -->|"高风险 / 用户要求时"| PLAN_REVIEW["独立方案评审 (Reviewer)"]
    PLAN_REVIEW -->|"通过"| ASK
    PLAN_REVIEW -->|"需改方案 (最多 2 轮自动复评)"| PLAN
    PLAN_REVIEW -->|"缺证据"| PLAN_PROOF["补齐证据"]
    PLAN_PROOF --> PLAN_REVIEW

    IMPLEMENT --> VERIFY{"按风险决定是否评审"}
    VERIFY -->|"自检足够"| RESULT
    VERIFY -->|"需单路 / 双路异构评审"| REVIEW

    REVIEW -->|"通过 / 通过（附跟进项）"| RESULT
    REVIEW -->|"需修改 (最多 2 轮自动复评)"| IMPLEMENT
    REVIEW -->|"需改方案"| PLAN
    REVIEW -->|"缺证据 / 卡住 / 只要求评审"| RESULT
```

- 普通单人任务写完 Spec 直接交用户审阅，不强制跑初评；只有高风险/难回退/跨系统/多方协定变更或用户明确要求时才跑独立方案评审。
- 收到外部评审意见先按 `/real` 甄别信任边界，可按理由驳回假想设防；自动返修复评最多 2 轮。
- 标记 Spec 完成与沉淀技术文档仅响应用户明确请求，统一走 `internal/document-project/WORKFLOW.md`。

## 4. 核心角色与协作边界

| 角色 | 职责 | 边界 |
| --- | --- | --- |
| 规划 `planner` | 把事实与决定写成可执行的 Spec（`adaptive` 轻合约 / `strict` 细施工图） | 不写生产代码、不批准实施、普通单人 Spec 不强制初评 |
| 实施 `executor` | 在授权内实施、沿真实入口验证并按 `git status` / `git diff` 交付 | 不擅自改目标或范围、不自审充当独立评审 |
| 评审 `reviewer` | 零继承上下文独立评审方案或实施结果 | 只读、不顺手修代码、只为本次新增/加重问题要求修改 |

其他显式入口：`explore`、`setup-agents`、`pick`、`ggo`、`sswarm` 及 31 个一句话技能（唯一清单见[发布 README](plugins/sacha-orchestra/README.md#一句话技能)）。内部流程：`internal/manager/WORKFLOW.md`、`internal/document-project/WORKFLOW.md`。

## 5. 开发维护入口

改动和批准按[项目开发规则](AGENTS.md#开发改动与决定)办理，验证按[工具与验证](AGENTS.md#工具与验证)选择。真实场景执行者不读本文；隔离规则见[场景说明](tests/runtime-scenarios/README.md)。
