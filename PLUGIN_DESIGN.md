# Sacha Orchestra 插件顶层设计

> 文档身份：插件开发使用；不进入发布插件。

本文供插件开发者、评审者和代理查阅，与仓库根 `AGENTS.md` 并列，用来说明插件入口、工作流程、各角色和技能的职责，以及每类规则由哪个文件负责。具体宿主的调用方式见各自适配器。

开发术语和定义索引见[项目上下文](docs/CONTEXT.md)。跨角色共享术语由[共同规则](plugins/sacha-orchestra/core/invariants.md#术语)维护，专属概念随各自角色或流程文件维护。

## 根本准则

以下准则用于开发和评审时判断一项规则是否必要、职责是否清晰。实际运行时仍以第 1 节的负责文件为准；发现顶层设计与具体规则不一致时直接修对应文件，不据此另造流程或跳过既有条件。

工作流只负责决定谁承担任务、依赖怎么排、何时派发以及结果交回给谁——只有确实需要时才进入规划、协调或独立评审。各项核对随派发、写入或交付完成，已确认的选择、范围、授权和方案直接沿用；事实变化或恢复资料不足时，只补查受影响的部分。

1. **授权与责任明确**：任务沿已确认的目标、范围和授权推进，每项工作和交接都有唯一负责方。调用角色、工具可用或转移上下文都不会自动扩大授权。
2. **方案写到能直接实施**：[Planner 技能](plugins/sacha-orchestra/skills/planner/SKILL.md#spec-标准)负责把代表性输入、主要使用过程、必要设计和可观察验收写进 Spec；[Executor 技能](plugins/sacha-orchestra/skills/executor/SKILL.md#核对改动)负责核对局部机械适配以及何时把设计问题交回。
3. **每项判断只由一个文件负责**：核心规则管跨宿主共用底线，技能管各自职责内的做法，适配器管具体宿主工具怎么调；其他地方只保留引用和本处必要的说明。
4. **复杂度必须有当前依据**：优先在现有实现上做局部修改满足目标；新增抽象、防御、兼容、回退或流程机制，必须说明当前需求或真实失败为何无法由现有做法解决。设计足以落实目标就收手，不为假想边界补机制。是否启动某步骤看真实条件，是否委派看独立性和实际收益，不为了派发人为拆分工作。
5. **只读当前需要的规则，只存后续用得上的记录**：按当前要判断、实施、验收或恢复的内容决定读什么、记什么，同时保留使用方依赖的格式和入口。
6. **结论靠证据，阻塞有边界**：结论只覆盖直接证据能证明的范围，仍有效的验证直接复用。缺少条件时只暂停受影响部分，独立且已授权的工作照常推进；全程保持评审独立性和单写入者边界，取消时先中断、再核实停写后接管。

## 1. 各项规则与负责文件

| 文件或组件 | 负责内容 | 不在这里规定 |
| --- | --- | --- |
| [共同规则](plugins/sacha-orchestra/core/invariants.md) | 跨角色授权、职责、单写入者、评审独立性、证据、主任务结果和共享术语 | 各角色专属动作、宿主参数、项目事实 |
| [交互规则](plugins/sacha-orchestra/core/interaction.md) | 进度、多轮决策对齐、可见/实测证据和等待用户时的回复 | 实施授权、验收裁决、工具参数 |
| [入口技能](plugins/sacha-orchestra/skills/using-sacha/SKILL.md) | 入口判断、按需加载、意图转折和恢复定位 | 各角色的动作细节 |
| [Explore](plugins/sacha-orchestra/skills/explore/SKILL.md)、[Planner](plugins/sacha-orchestra/skills/planner/SKILL.md)、[Executor](plugins/sacha-orchestra/skills/executor/SKILL.md)、[Reviewer](plugins/sacha-orchestra/skills/reviewer/SKILL.md) | 各自进入、工作和交付，分别管探索材料、Spec、实施验收和独立裁决 | 未授权的其他职责、宿主调用细节 |
| [Manager](plugins/sacha-orchestra/internal/manager/WORKFLOW.md)、[Closeout](plugins/sacha-orchestra/internal/closeout/WORKFLOW.md)、[Document-Project](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md) | 依赖调度与交接、Spec 原位完成及组合顺序、项目文档与自动存档 | 参与方的实际权限、独立评审裁决 |
| [Codex 适配器](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md)及其[外部 Agent 调用说明](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md#32-antigravity-acp) / [Antigravity 适配器](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md) | 各宿主的发现、交互、独立任务、恢复和取证。Codex 支持原生子代理派发和逐次选模，Antigravity 由主会话直接执行。跨模型探索与独立评审在获准的 Gemini（Codex 主任务）与本机 Codex（Antigravity 主任务，已获桌面协同授权且底座在线时优先桌面共享协同）之间优先互配；OMP / CBC 启用限制见[外部 Agent 共用约定](plugins/sacha-orchestra/adapters/external-agents.md#选路共用原则) | 启动条件、工作能否开始、角色职责、通用流程和评审裁决 |
| [外部 Agent 共用约定](plugins/sacha-orchestra/adapters/external-agents.md) | 双宿主共用的调用、续接、回执、失败恢复和 OMP / CBC 配置 | 各宿主的选路与降级顺序 |

技能内的 `scripts`、`assets`、`references` 只实现该技能已声明的能力。Codex 和 Antigravity 共用核心规则和技能，具体调用和能力缺口由各自适配器处理。发布目录内只保留开放标准 `plugin.json` 和 Codex `.codex-plugin/plugin.json` 两份部署清单，部署和市场清单只记录版本、身份和入口。

## 2. 产品入口

全部 31 个公开技能中，只有 `using-sacha` 1 个常驻隐式入口；其余 8 个工程/配置技能与 22 个一句话技能均关闭隐式调用，按手动触发或主流程路径按需读取。

```mermaid
flowchart LR
    USER["用户输入"] --> IMPLICIT["自然语言请求"]
    USER --> EXPLICIT["手动显式调用 / 或 $"]

    subgraph L1["常驻隐式入口 (仅 1 个)"]
        ROUTER["using-sacha 智能路由"]
    end

    subgraph L2["工程工作流与配置 (8 个显式技能 + 3 个内部流程)"]
        DIRECT["Direct 当前会话直接完成"]
        EXP["explore: 脑暴 / Grill / 调研"]
        PLAN["planner: 写 spec.md"]
        EXEC["executor: 实施与验证"]
        REV["reviewer: 独立裁决 L1 / L2"]
        SPEC_OPS["closeout / document-project / roadmap"]
        ADMIN["setup-project / setup-agents / sacha-feedback"]
        MGR["internal/manager: 协调与迁移"]
    end

    subgraph L3["一句话快捷技能 (22 个纯手动)"]
        PICK["pick: 从清单推荐 1-3 个 (排除自身与 ggo)"]
        THINK["思考、建模与护栏 20 个: echo / decode / root / roast / ripple / crazy / steal / trim / day1 / why / map / sketch / halt / pure / no-comments / repro / cure / prove / sharpen / unslop"]
        GGO["ggo: 委派 Codex 实施验证 + 主会话复审返修闭环"]
    end

    IMPLICIT --> ROUTER
    ROUTER -->|"清晰且已授权"| DIRECT
    ROUTER -->|"需澄清 / 比较 / 质询"| EXP
    ROUTER -->|"需完整 Spec"| PLAN
    ROUTER -->|"已批准实施"| EXEC
    ROUTER -->|"要求独立评审"| REV
    ROUTER -->|"标记完成 / 存档 / 写文档"| SPEC_OPS

    EXPLICIT -->|"手敲工程技能"| EXP
    EXPLICIT -->|"手敲工程技能"| PLAN
    EXPLICIT -->|"手敲工程技能"| EXEC
    EXPLICIT -->|"手敲工程技能"| REV
    EXPLICIT -->|"手敲配置 / 路线图 / 反馈"| ADMIN
    EXPLICIT -->|"手敲 /pick"| PICK
    EXPLICIT -->|"手敲思考技能"| THINK
    EXPLICIT -->|"手敲 /ggo"| GGO

    PICK -.->|"选定后按 README 路径读取"| THINK
    THINK -.->|"按需自然承接 (非强制绑定)"| EXP
    EXEC -.->|"多单元并发 / 依赖或迁移"| MGR
```

- [`using-sacha`](plugins/sacha-orchestra/skills/using-sacha/SKILL.md)：默认智能入口，决定直接处理、进入专门步骤还是恢复既有工作。
- `planner`、`executor`、`reviewer`、`explore`：显式角色入口，按本次请求的范围工作。
- [`roadmap`](plugins/sacha-orchestra/skills/roadmap/SKILL.md)：独立路线图入口；按需调用 `explore` 补齐事实，由 `document-project` 落盘，路线图规则负责判断何时建议另开规划任务。
- [项目文档流程](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md)：由 `using-sacha` 接收显式文档请求直接进入，同时负责[自动存档](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md#自动存档)。
- [收尾流程](plugins/sacha-orchestra/internal/closeout/WORKFLOW.md)：由 `using-sacha` 接收标记 Spec 完成、存档或组合请求直接进入（组合请求先标完成，再存档）。
- [内部协调流程](plugins/sacha-orchestra/internal/manager/WORKFLOW.md)：仅由主任务在满足协调条件时读取。
- [`sacha-feedback`](plugins/sacha-orchestra/skills/sacha-feedback/SKILL.md)：由用户在另一个真实任务中手动调用，按[反馈移交](plugins/sacha-orchestra/internal/manager/WORKFLOW.md#反馈移交)交给唯一处理目标。
- [`setup-project`](plugins/sacha-orchestra/skills/setup-project/SKILL.md) 和 [`setup-agents`](plugins/sacha-orchestra/skills/setup-agents/SKILL.md)：只在用户明确要求时配置项目接入和用户级代理。
- **二十二个一句话技能**（见第 5 节与[发布 README](plugins/sacha-orchestra/README.md#一句话技能)）：纯手动快捷入口，不依赖角色切换；`pick` 负责按上下文推荐，`ggo` 负责委派本机 Codex 实施并由主会话闭环复审。

## 3. 日常工作流程

日常任务按轻重自然分流：目标清晰且已获授权的小改与问答走 **Direct 快车道**；需要查清事实、脑暴或方案质询走 **只读探索**；只有确需正式规格留档或跨阶段/多负责方交接时才进 **Planner 写 `spec.md`**，其余拍板清楚的中小改动拿到实施授权后直接实施。

```mermaid
flowchart TD
    REQUEST["接到请求"] --> CHECK{"判断目标、授权与轻重"}

    CHECK -->|"目标清晰且无需专门流程"| DIRECT["Direct 直接处理并自检"]
    DIRECT --> RESULT["交付结果，说明未完成事项"]

    CHECK -->|"手动 /ggo 委派实施"| GGO_LOOP["Codex 实施验证 -> 主会话复审"]
    GGO_LOOP -->|"小问题自决 / 发现缺陷打回返修"| GGO_LOOP
    GGO_LOOP -->|"方向变更 / 超授权 / 僵持"| ASK["说明方案、范围和验收，只问仍缺的决定或授权"]
    GGO_LOOP -->|"复审达标"| RESULT

    CHECK -->|"只要求调查，或做法还需脑暴 / 质询"| EXPLORE["Explore 只读探索 (重要质询跨模型核对)"]
    CHECK -->|"需正式 Spec 留档或跨阶段 / 多负责方交接"| PLAN["Planner 编写 spec.md"]
    CHECK -->|"做法已明确且已授权实施"| IMPLEMENT["Executor 实施与最小直接验证"]
    CHECK -->|"明确要求独立评审"| REVIEW["Reviewer 独立评审"]
    CHECK -->|"缺关键决定或实施授权"| ASK

    EXPLORE -->|"探索已达到本次目标"| RESULT
    EXPLORE -->|"确需正式 Spec"| PLAN
    EXPLORE -->|"需拍板或补实施授权"| ASK
    EXPLORE -->|"拍板清楚、无需 Spec 且已获实施授权"| IMPLEMENT

    ASK -->|"补充信息或要求调整"| EXPLORE
    ASK -->|"要求写或修订正式 Spec"| PLAN
    ASK -->|"批准方案 + 授权实施 + 确认评审等级"| IMPLEMENT
    ASK -->|"明确批准另开新任务接手"| MIGRATE["执行任务迁移 (见任务转移图) -> 来源结束"]
    ASK -->|"取消或本轮只交付已有结果"| RESULT

    PLAN -->|"新正式 Spec 就绪且外部评审通道可用"| PLAN_REVIEW["独立方案评审 (Reviewer)"]
    PLAN -->|"评审通道未授权 / 不可用"| ASK
    PLAN_REVIEW -->|"方案就绪"| ASK
    PLAN_REVIEW -->|"Needs Replan"| PLAN
    PLAN_REVIEW -->|"Needs Evidence"| PLAN_PROOF["由负责方补证或恢复"]
    PLAN_PROOF -->|"条件已补齐"| PLAN_REVIEW
    PLAN_PROOF -->|"当前无法继续"| RESULT

    IMPLEMENT --> VERIFY{"按评审覆盖等级核对"}
    VERIFY -->|"L1 单模型 / L2 双模型独立评审"| REVIEW
    VERIFY -->|"L0 自检足够"| CLOSEOUT["Closeout 收尾 (验收文档 -> Spec 标完成 -> 可选自动存档)"]
    VERIFY -->|"受阻需交付当前结果"| RESULT

    REVIEW -->|"Accepted / Accepted with follow-up"| CLOSEOUT
    REVIEW -->|"Needs Fix 且已有实施授权"| IMPLEMENT
    REVIEW -->|"Needs Replan 且允许继续规划"| PLAN
    REVIEW -->|"Needs Evidence 或受阻，按授权补证"| PROOF["由负责方补证或恢复"]
    REVIEW -->|"Blocked / 只要求评审 / 无后续授权"| RESULT
    PROOF -->|"证据或条件已补齐"| REVIEW
    PROOF -->|"当前无法继续"| RESULT

    CLOSEOUT --> RESULT
```

- 采用哪种方式由主任务按需要判断，已有决定和授权直接沿用；另开任务、向指定任务发消息、安装、发布或其他单独受控动作，仍分别核对授权。
- 双主力宿主均已接入方案评审与分级结果评审：提交新正式 Spec 审阅前安排独立方案评审（外部通道未授权或不可用时直接呈交用户并说明缺口）；请求实施批准时一并确认结果评审安排，交付前核对适用的验证和评审全部到位。
- 探索阶段已经拍板清楚、在当前会话可直接落地的中小改动，拿到实施授权后直接实施，不无谓升级写完整 `spec.md`。
- 路线图、文档、标记 Spec 完成、反馈和配置按第 2 节入口办理；协调见下图；另开新任务接手实施只在用户明确批准后走任务转移图。
- 交付前先完成作为验收条件的文档，达到完成条件后再按授权把 Spec 原位标为完成；自动存档按项目配置、内容价值和写入授权判断，有歧义时直接跳过。

### 图的判读规则

- 主图展示日常主线，每步的详细前提以对应负责文件、协调图和转移图为准，满足事实和授权条件才推进。
- 主任务做完协调后回到发起步骤，负责方不变；只有在迁移、换负责人或确需恢复时才补交接信息。
- 在支持派发的宿主中，只有主任务能派发直接子代理；子代理可以交换相关事实，需要改依赖、拆分或调度时交回主任务。任务迁移完成后，由接手任务按所在宿主能力继续调度。
- 只有确需统一安排依赖、并发写入或归属时才进入协调；单个范围明确的委派由主任务直接管理，普通顺序步骤或理论上可拆分的工作不必强拆。
- 插件反馈走自己的限定只读调查和查找移交逻辑，不套用执行迁移前提；目标接管后按普通请求重新判断入口。
- 路线图完成后建议另开任务写 Spec 时，先说明规划目标和创建影响，沿用已有创建授权或请用户确认创建。
- 所有任务共用这套通用流程，不满足启动条件的步骤和用不到的资料直接跳过；新增特殊节点、旁路或例外流转必须先向用户说明真实失败、现有缺口和影响并获批。

### 怎样协调多项工作

下图同样适用于主任务直接管理单个委派单元。Antigravity 在主会话按依赖串行推进，跨模型探索和独立评审按 [Antigravity 适配器](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md#4-跨模型探索与独立评审)安排；详细规则见 [Manager 流程](plugins/sacha-orchestra/internal/manager/WORKFLOW.md)。

```mermaid
flowchart TD
    C_START["当前目标、授权与完成条件"] --> C_ARRANGE["安排当前工作：按依赖、归属与实际收益选择执行方式"]
    C_ARRANGE -->|适合本地完成| C_LOCAL["主任务执行"]
    C_ARRANGE -->|宿主支持派发且委派有实际收益| C_DISPATCH["派发：核对输入、授权、负责人和完成条件<br/>按协调规则复用或新建直接子代理"]
    C_ARRANGE -->|缺少必要前提| C_CONVERGE["补齐事实、明确接口或合并相互依赖的工作"]
    C_DISPATCH -->|输入或依赖不足，暂不启动| C_CONVERGE
    C_CONVERGE -->|可补齐| C_ARRANGE
    C_CONVERGE -->|当前无法推进| C_BLOCKED["返回具体阻塞与恢复条件"]
    C_DISPATCH -->|条件满足并启动| C_WORK["子代理执行，主任务继续其他不冲突的工作"]
    C_WORK --> C_EVENT{"已有新结果或变化？"}
    C_EVENT -->|结果已返回| C_CONSUME["核对结果和原始证据，确认改动、失败和待验证项"]
    C_EVENT -->|依赖、冲突或失败改变下一步| C_COORD["调整接口、负责人或工作安排"]
    C_COORD --> C_ARRANGE
    C_EVENT -->|依赖结果且无其他就绪工作| C_WAIT["等待结果，到约定时点仍无结果时核实进度"]
    C_WAIT -->|收到新事实| C_EVENT
    C_WAIT -->|仍有有效进展| C_WAIT
    C_WAIT -->|状态不明或无进展| C_RECOVER["核对活动，按证据与停止条件补问、恢复或取消"]
    C_RECOVER -->|可继续| C_WORK
    C_RECOVER -->|无法继续| C_BLOCKED
    C_LOCAL --> C_CONSUME
    C_CONSUME --> C_VERIFY["按需安排共享验证：固定并确认相关输入稳定"]
    C_VERIFY --> C_REMAIN{"剩余依赖或返修？"}
    C_REMAIN -->|有| C_ARRANGE
    C_REMAIN -->|无| C_RETURN["回到发起协调的步骤，主任务按完成条件继续"]
```

全程保持单一写入者，复用有效证据，避免重复处理同一结果。需要取消时先中断，再核实实际写入已停止；接管前须确认原写入者已停写。中途收到状态追问时按[交互规则](plugins/sacha-orchestra/core/interaction.md)简短答复并继续原目标。

### 任务转移细化

下图说明“另开新任务接手实施”和“插件反馈移交”如何查找、交付和恢复，具体匹配条件见[执行任务迁移](plugins/sacha-orchestra/internal/manager/WORKFLOW.md#执行任务迁移)和[反馈移交](plugins/sacha-orchestra/internal/manager/WORKFLOW.md#反馈移交)。

```mermaid
flowchart TD
    T_EXEC["明确执行迁移批准"] --> T_PRE{"执行任务迁移前提满足？"}
    T_PRE -->|否| T_HOLD["来源任务仍负责，暂停实施和写入派发<br/>报告恢复条件"]
    T_PRE -->|是| T_STOP["来源停止实施及写入派发"]
    T_STOP --> T_RESOLVE["优先核对已有任务标识，按需查找候选"]
    T_FEEDBACK["用户在另一真实任务显式调用反馈"] --> T_RESEARCH["在限定范围内只读调查并确定反馈标识"]
    T_RESEARCH --> T_RESOLVE
    T_RESOLVE -->|标识或唯一性不明| T_HOLD
    T_RESOLVE -->|匹配可继续目标| T_DELIVER["使用已有任务，交付必要规则、输入和证据"]
    T_RESOLVE -->|确定没有匹配且已有创建授权| T_CREATE["创建唯一目标，初始输入携带交接内容"]
    T_CREATE -->|创建后核对初始交付| T_OK
    T_CREATE -->|失败或状态不明| T_HOLD
    T_RESOLVE -->|已转移的重复输入或已终止反馈精确重复| T_NOOP["返回已有任务引用"]
    T_DELIVER --> T_OK{"交接成功，目标已接管？"}
    T_OK -->|否| T_HOLD
    T_OK -->|是| T_TARGET["目标接管，来源交付任务链接或标识后结束"]
    T_TARGET -->|执行迁移| T_CONTINUE["目标按原要求继续实施、评审、返修和交付"]
    T_TARGET -->|反馈| T_INTAKE["目标按普通请求判断入口，另行核对写入和外部动作授权"]
    T_HOLD -->|恢复对应前提或完成消歧| T_RESOLVE
    T_HOLD -->|"执行迁移改为普通批准<br/>且确认本次未成功创建目标任务、目标未接管<br/>同一范围也没有其他写入者"| T_ORDINARY["来源恢复普通执行"]
    T_HOLD -->|取消或无法继续| T_END["交付未完成范围与恢复条件后结束"]
```

## 4. 规划、实施和评审

| 角色 | 职责 | 主要工作 | 职责边界 |
| --- | --- | --- | --- |
| 规划 `planner` | 把已核实事实和用户决定写成可执行的 Spec | 自行核对局部事实，复用已收敛的探索结果；写清方案和验收，按流程交独立评审或用户审阅，按证据修订设计缺口 | 不做产品实施、跨项协调、独立评审或授予实施权限 |
| 实施 `executor` | 在已有授权内实施、验证并交付改动和证据 | 沿用范围与授权，按需协调，实施集成后做与风险相称的验证，再交评审或交付 | 不擅自改方案、跨项协调、独立评审或写项目文档 |
| 评审 `reviewer` | 独立评审 Spec 的可实施性与验收，或裁决实际交付是否达标 | 核对独立性和评审基线，复用有效原始证据，只补会改变结论的验证，必要时复评 | 不参与设计或实现、不批准实施、不顺手修代码、不另造裁决结论 |

角色职责细节归各自技能，跨角色底线归共同规则，宿主调用归适配器；调整职责按[项目开发规则](AGENTS.md#开发改动与决定)办理。

## 5. 其他技能与内部流程

| 用途 | 技能或流程入口 | 职责 | 主要工作 | 使用条件与边界 |
| --- | --- | --- | --- | --- |
| 默认入口 | `using-sacha` | 判断直接处理、探索规划或恢复现有工作 | 核对请求与授权，只问真正缺项，再按流程分流 | 不拆分、派发、实施、验收或扩大授权 |
| 只读探索 | `explore` | 通过脑暴、方案质询或调查比较补齐关键事实与取舍 | 按问题组合做法；重要质询时主任务组织跨模型核对，按需记决定或做界面草稿 | 用户、Planner、Roadmap 均可调用；生产代码与外部状态保持只读 |
| 项目路线图 | `roadmap` | 编写可独立阅读的跨阶段路线图 | 沿用项目事实、按需探索，正文由 `document-project` 落盘回读 | 只写配置的路线图目录，不授权实施、写 Spec 或另开任务 |
| 内部协调 | [manager](plugins/sacha-orchestra/internal/manager/WORKFLOW.md) | 为主任务统筹依赖、委派和结果集成 | 按协调规则与适配器直接推进或派发，收齐结果后回到原步骤 | 仅由主任务按条件读取 |
| 插件反馈 | `sacha-feedback` | 核实另一真实任务中提交的插件反馈并交给唯一目标 | 按适配器查找、去重并移交 | 目标任务接手后按自身请求核对授权 |
| 标记完成与存档 | [closeout](plugins/sacha-orchestra/internal/closeout/WORKFLOW.md) | 处理把 Spec 标为完成、存档或两者组合的明确请求 | 组合请求先标完成再交 `document-project` 存档，分别汇报 | 只改原 Spec 状态行或本次存档，不移动 Spec 或新建 `docs/done` |
| 项目文档 | [document-project](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md) | 原子写入明确请求的项目文档、Roadmap 或自动存档 | 按授权选模板与目标路径，落盘后回读 | 写入范围随类型限定，不代写路线内容或 Spec |
| 项目接入 | `setup-project` | 生成或刷新项目根 `.sacha/project.json` 与 AGENTS 受管块 | 沿用已有设置，试运行核对后原子落盘 | 只写获准的项目配置 |
| 代理配置 | `setup-agents` | 创建、更新或核对用户级 Sacha 代理配置 | 配置 Codex 能力代理或 Antigravity ACP 角色与连接 | 只管用户级 Sacha 配置，实际能力以宿主调用为准 |
| 大胆建议 | [crazy](plugins/sacha-orchestra/skills/crazy/SKILL.md) | 提出大胆、突破常规的方向和方案 | 围绕当前目标发散建议 | 独立一句话技能，只提建议不执行 |
| 复述理解 | [echo](plugins/sacha-orchestra/skills/echo/SKILL.md) | 复述对用户目标和问题的理解 | 用自己的话确认理解 | 独立一句话技能 |
| 理清表达 | [decode](plugins/sacha-orchestra/skills/decode/SKILL.md) | 帮用户补齐准确表达想法的词汇 | 梳理并清晰表述想法 | 独立一句话技能 |
| 防止重犯 | [cure](plugins/sacha-orchestra/skills/cure/SKILL.md) | 针对反复出现的真实错误给防错方案和验证方法 | 分析历史错误并给出防错建议 | 独立一句话技能，只提建议不修改 |
| 提前挑刺 | [roast](plugins/sacha-orchestra/skills/roast/SKILL.md) | 站在反对者角度挑出最致命漏洞与隐藏前提 | 假设方案翻车，指出死穴与风险假设 | 独立一句话技能，只提建议不执行 |
| 精简减法 | [trim](plugins/sacha-orchestra/skills/trim/SKILL.md) | 找出当前方案或实现中可直接删掉的多余部分 | 排查不影响核心目标的步骤、抽象或功能 | 独立一句话技能，只提建议不修改 |
| 打磨指令 | [sharpen](plugins/sacha-orchestra/skills/sharpen/SKILL.md) | 把粗糙想法或提示词改写得更深入精准 | 输出更专业的打磨版指令 | 独立一句话技能，只改写不执行 |
| 委派复审 | [ggo](plugins/sacha-orchestra/skills/ggo/SKILL.md) | 把实施与验证交给本机 Codex（GPT）并由当前会话复审闭环把关 | 委派 GPT 实现验证，主会话复审砍掉多余设计与漏项，小问题自决并打回返修至达标 | 独立一句话技能，不进入 `pick` 常规推荐，遵守既有授权与单写入者边界，仅遇方向变更、超授权或僵持时询问 |
| 去 AI 腔 | [unslop](plugins/sacha-orchestra/skills/unslop/SKILL.md) | 去掉文档、文案或说明里的 AI 套话与废话 | 改写为直接克制的真人表达 | 独立一句话技能 |
| 实证核验 | [prove](plugins/sacha-orchestra/skills/prove/SKILL.md) | 要求拿出真实运行输出或前后对比证据 | 验证改动按预期生效，不凭口头或构建通过替代 | 独立一句话技能 |
| 设计溯源 | [why](plugins/sacha-orchestra/skills/why/SKILL.md) | 查清现有代码或设计当初的来由与取舍 | 结合上下文与提交历史还原背景和包袱 | 独立一句话技能，只查不改代码 |
| 流程建模 | [map](plugins/sacha-orchestra/skills/map/SKILL.md) | 顺着真实源码把复杂执行链路与状态流转画成可视化图 | 提炼主干、分支、数据流向、跨层/线程边界与隐蔽副作用 | 独立一句话技能，只读建模不改代码 |
| 最小复现 | [repro](plugins/sacha-orchestra/skills/repro/SKILL.md) | 先稳定复现问题并展示现象 | 给出最小复现步骤与直接现象 | 独立一句话技能，暂不修复 |
| 选单推荐 | [pick](plugins/sacha-orchestra/skills/pick/SKILL.md) | 结合当前上下文从一句话技能清单中挑出最适用的 1–3 个供选 | 对照发布 README 清单（排除自身和 `ggo`）推荐并说明适用原因，无合适项则建议直接处理 | 独立一句话技能，选定前不执行 |
| 挖真根因 | [root](plugins/sacha-orchestra/skills/root/SKILL.md) | 质疑当前问题定义本身并识别真问题 | 判断是否把症状当原因或把手段当目标 | 独立一句话技能，只提建议不执行 |
| 连锁推演 | [ripple](plugins/sacha-orchestra/skills/ripple/SKILL.md) | 推演改动的二阶与三阶连锁影响 | 分析对其他模块、使用习惯与长期维护成本的隐患 | 独立一句话技能，只提建议不执行 |
| 新人视角 | [day1](plugins/sacha-orchestra/skills/day1/SKILL.md) | 用陌生工程师接手视角评估认知成本 | 挑出难懂、命名混乱、职责不清或隐性上下文处并提简化建议 | 独立一句话技能，只提建议不修改 |
| 跨界偷师 | [steal](plugins/sacha-orchestra/skills/steal/SKILL.md) | 跨领域借鉴成熟机制寻找更优解 | 调研其他行业或技术栈对同类问题的成熟方案 | 独立一句话技能，只提建议不执行 |
| 叫停掀前提 | [halt](plugins/sacha-orchestra/skills/halt/SKILL.md) | 连续尝试失败时叫停叠补丁并证伪隐含前提 | 写出共同前提并用最小实验先验证其真伪 | 独立一句话技能，先别改代码 |
| 零变重构 | [pure](plugins/sacha-orchestra/skills/pure/SKILL.md) | 纯结构重构时锁死对外行为零变化 | 先锁行为基线，重构不改逻辑，改完前后对比核验 | 独立一句话技能，重构行为护栏 |
| 骨架先行 | [sketch](plugins/sacha-orchestra/skills/sketch/SKILL.md) | 写实现前先定数据结构与接口骨架 | 勾勒核心类型、函数签名、模块边界与调用关系 | 独立一句话技能，确认骨架前不写实现 |
| 注释清理 | [no-comments](plugins/sacha-orchestra/skills/no-comments/SKILL.md) | 清查废话注释与替 hack 辩护的注释 | 区分直接删与改结构，只保留外部硬约束说明 | 独立一句话技能，先别改代码 |

上述二十二个独立一句话技能均关闭隐式调用、仅手动触发；技能只实现本表声明的能力，新增功能、入口、副作用或跨步骤接管须按[开发改动与决定](AGENTS.md#开发改动与决定)取得批准。

## 6. 开发维护入口

改动和批准按[开发改动与决定](AGENTS.md#开发改动与决定)办理，验证按[工具与验证](AGENTS.md#工具与验证)选择。核对职责先看第 1 节，再对照第 2–5 节，发现冲突或重复直接在负责文件修正。真实场景的执行者不读本文；独立评估者可用本文核对产品范围和流程偏差，隔离规则见[场景说明](tests/runtime-scenarios/README.md)。
