# Sacha Orchestra 插件顶层设计

> 文档身份：插件开发使用；不进入发布插件。

本文供插件开发者、评审者和代理查阅，与仓库根 `AGENTS.md` 并列。本文说明插件入口、工作流程、角色和技能的职责，以及各项规则由哪个文件负责。工具调用细节见各运行环境的适配器。

开发术语及定义索引见[项目上下文](docs/CONTEXT.md)。[共同规则](plugins/sacha-orchestra/core/invariants.md#术语)维护跨角色术语，专属术语随对应角色或流程维护。

## 根本准则

以下准则约束本设计及其细化规则，用于开发和评审时判断规则是否必要、职责是否一致。运行时判断仍由第 1 节的负责文件定义；发现不一致时修正对应规则，不由执行者据此另造流程或跳过既有条件。

工作流决定谁负责、工作有何依赖、何时派发及谁接收结果。只有需要时才进入规划、协调或独立评审。各项检查随派发、写入或交付完成，已确认的选择、范围、授权和方案直接沿用。相关事实变化或恢复资料不足时，只补查受影响的部分。

1. **授权与责任明确。** 任务沿已确认的目标、范围和授权推进；每项工作及其交接必须有明确负责方。角色调用、工具可用或上下文转移不扩大授权。
2. **方案写到能实施。** [规划卡](plugins/sacha-orchestra/skills/planner/SKILL.md#spec-标准)负责把代表性输入、主要使用过程、必要设计和可观察验收写入 Spec。[执行卡](plugins/sacha-orchestra/skills/executor/SKILL.md#核对改动)负责核对局部适配及何时交回设计问题。
3. **每项判断由一个文件负责。** 核心规则规定各运行环境共用的判断。技能说明各自职责内的做法。适配器说明怎样调用运行环境的工具。其他地方保留引用与本处必要的说明。
4. **复杂度必须有当前依据。** 优先通过现有实现的局部修改满足目标；新增抽象、防御、兼容、回退或流程机制，必须说明当前需求或真实失败为何无法由现有做法满足。必要设计足以落实目标后停止扩展，不为假想边界补机制。按已有条件判断是否启动各步骤，委派按独立性和实际收益选择；不能用成本判断代替启动条件，也不为派发人为拆分工作。
5. **只读当前工作所需的规则，只保存后续用得上的信息。** 根据下一步要判断、实施、验收或恢复的内容决定读什么、记什么。使用方依赖的格式和入口继续保留。
6. **结论有证据，阻塞有边界。** 结论只覆盖直接证据能够证明的范围，复用仍有效的验证。缺少条件时停止受影响部分，并继续独立且已授权的工作。保持独立评审和单一写入者，按协调规则执行中断、核实停写和接管。

## 1. 各项规则与负责文件

| 文件或组件 | 负责内容 | 由其他文件规定的内容 |
| --- | --- | --- |
| [共同规则](plugins/sacha-orchestra/core/invariants.md) | 跨角色授权、职责、单写入者、独立性、证据、主任务结果和术语 | 各角色专属动作、宿主参数、项目事实 |
| [交互规则](plugins/sacha-orchestra/core/interaction.md) | 提问、多轮对齐、进度、实测证据和等待回复 | 实施授权、验收裁决、工具参数 |
| [入口卡](plugins/sacha-orchestra/skills/using-sacha/SKILL.md) | 入口判断、按需加载、实质转折和恢复 | 各角色的动作细节 |
| [探索](plugins/sacha-orchestra/skills/explore/SKILL.md)、[规划](plugins/sacha-orchestra/skills/planner/SKILL.md)、[执行](plugins/sacha-orchestra/skills/executor/SKILL.md)、[评审](plugins/sacha-orchestra/skills/reviewer/SKILL.md) | 各自进入、工作和返回，分别维护探索材料、Spec、实施验收和独立裁决 | 未授权的其他职责、宿主调用细节 |
| [协调](plugins/sacha-orchestra/internal/manager/WORKFLOW.md)、[收尾](plugins/sacha-orchestra/internal/closeout/WORKFLOW.md)、[项目文档](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md) | 依赖调度与交接、Spec 原位完成及组合顺序、文档和自动存档 | 参与方的实际权限、独立评审裁决 |
| [Codex 适配器](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md)及其[外部 Agent 调用说明](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md#32-antigravity-acp) / [Antigravity 适配器](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md) | 各宿主的发现、交互、独立任务、恢复和取证。Codex 支持原生子代理派发和逐次选模，Antigravity 由主会话直接执行。跨模型探索与独立评审自动优先选用获准的 Gemini（Codex 主任务）或本机 Codex（Antigravity 主任务），两者均以 CBC 为次选。独立顶层会话及分级评审的用法见 Antigravity 适配器 | 启动条件、工作能否开始、角色职责、通用流程和评审裁决 |
| [外部 Agent 共用约定](plugins/sacha-orchestra/adapters/external-agents.md) | 双宿主共用的调用、续接、回执、失败恢复和 CBC 配置 | 各宿主的选路与降级顺序 |

技能内的 `scripts`、`assets`、`references` 只实现该技能已声明的能力。Codex 与 Antigravity 共用 Core 和技能，各自的调用与能力缺口由适配器负责。发布 root 内只保留开放标准 `plugin.json` 与 Codex `.codex-plugin/plugin.json` 两份部署清单；部署与市场清单只保存版本、部署身份和插件入口。

## 2. 产品入口

- [`using-sacha`](plugins/sacha-orchestra/skills/using-sacha/SKILL.md) 是默认入口，判断直接处理、专门步骤和恢复。
- 可明确调用规划 `planner`、实施 `executor`、评审 `reviewer` 和只读探索 `explore`。各入口按本次请求的范围工作。
- [`roadmap`](plugins/sacha-orchestra/skills/roadmap/SKILL.md) 是独立路线图入口。按需探索后由 `document-project` 写入配置位置，路线图卡负责决定何时推荐另开规划任务。
- `using-sacha` 把显式文档请求直接交给[项目文档流程](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md)。该流程也处理[自动存档](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md#自动存档)。
- `using-sacha` 把标记 Spec 完成、存档或组合请求直接交给内部 `closeout` 流程。组合请求先标记完成，再存档。
- 内部 `manager` 流程只由主任务按协调启动条件读取。
- `sacha-feedback` 由用户在另一个真实任务手动调用，按[反馈移交](plugins/sacha-orchestra/internal/manager/WORKFLOW.md#反馈移交)把实际反馈交给唯一目标。
- `setup-project` 和 `setup-agents` 只在用户明确要求时配置项目接入和代理。

## 3. 日常工作流程

日常按两种方式处理。**只读探索**查清事实、比较方案和解释结果。**按已确认范围实施**在已有授权内修改、验证、修复局部偏差并按本次验收要求交付。

```mermaid
flowchart TD
    REQUEST["接到请求"] --> CHECK{"目标、范围和验收清楚吗？<br/>已有授权覆盖哪些动作？"}
    CHECK -->|"只要求调查，或做法还需查清"| EXPLORE["只读探索"]
    CHECK -->|"需要完整 Spec"| PLAN["Planner 准备 Spec"]
    CHECK -->|"做法已明确且已授权实施"| IMPLEMENT["按已确认范围实施"]
    CHECK -->|"明确要求独立评审"| REVIEW["独立评审"]
    CHECK -->|"确需用户决定，或本次要求实施但授权未覆盖"| ASK["说明方案、范围和验收<br/>只问仍缺的决定或授权"]
    EXPLORE -->|"调查或方案已达到本次目标"| RESULT["交付结果，说明未完成事项"]
    EXPLORE -->|"需要完整 Spec"| PLAN
    EXPLORE -->|"确需用户决定或补授权"| ASK
    EXPLORE -->|"本次要求实施且现有授权覆盖"| IMPLEMENT
    ASK -->|"补充信息或要求调整"| EXPLORE
    ASK -->|"要求修订正式 Spec"| PLAN
    ASK -->|"方案已明确并获实施授权"| IMPLEMENT
    ASK -->|"取消或本轮只交付已有结果"| RESULT
    PLAN -->|"正式 Spec 就绪，当前宿主接入方案评审"| PLAN_REVIEW["独立方案评审"]
    PLAN -->|"当前宿主沿用既有规划路径"| ASK
    PLAN_REVIEW -->|"方案就绪"| ASK
    PLAN_REVIEW -->|"设计有缺口"| PLAN
    PLAN_REVIEW -->|"需补证或恢复"| PLAN_PROOF["由负责方补证或恢复"]
    PLAN_PROOF -->|"条件已补齐"| PLAN_REVIEW
    PLAN_PROOF -->|"当前无法继续"| RESULT
    IMPLEMENT --> VERIFY["完成本次必要的验证"]
    VERIFY -->|"按已确认安排需要单模型或双模型独立评审"| REVIEW
    VERIFY -->|"自检足够，或受阻需交付当前结果"| RESULT
    REVIEW -->|"通过，附上需要跟进的事项"| RESULT
    REVIEW -->|"需要修复且已有实施授权"| IMPLEMENT
    REVIEW -->|"需要调整方案且本次允许继续规划"| PLAN
    REVIEW -->|"证据不足或受阻，按授权继续处理"| PROOF["由负责方补证或恢复"]
    REVIEW -->|"只要求评审，或后续动作仍未获授权"| RESULT
    PROOF -->|"证据或条件已补齐"| REVIEW
    PROOF -->|"当前无法继续"| RESULT
```

- 采用哪种工作方法由主任务按需要判断。已有决定和授权直接沿用。实际需要另开任务、向指定任务发消息、安装、发布或其他单独受控动作时，核对对应授权。
- 接入方案评审和分级结果评审的宿主，在新正式 Spec 提交审阅前安排独立方案评审。主任务在原有实施批准时说明结果评审安排，交付前核对适用的验证与评审均已完成。已批准的安排直接沿用。工作流规定进入条件，验收规则规定证据和裁决。
- 路线图、文档、标记 Spec 完成、反馈和配置按第 2 节的入口办理。协调按下文处理。执行迁移只在用户明确批准后走迁移图。
- 交付前按工作流处理本次验收要求的文档。达到完成条件后，才按已有授权标记 Spec 已完成。自动存档仍按项目配置、内容价值和写入授权判断，可选存档存在歧义时直接跳过。

### 图的判读规则

- 总图展示日常主线。各项动作的完整条件以负责规则、协调图和迁移图为准。只有满足下一步所需的事实和授权才继续。
- 主任务协调后回到发起协调的步骤，任务负责人不变。迁移、变更负责人或确需恢复时才交付接手者需要的信息。交接信息本身不改变任务状态。
- 在支持派发的宿主中，只有主任务能派发工作，且只派给直接子代理。子代理可交换与各自任务有关的事实。需要改变依赖、拆分或调度时，交回主任务。任务迁移完成后，由接手任务按其宿主能力调度。
- 主任务负责方案、跨项协调、核对授权、处理冲突、集成和最后验收。可以委派独立的实施、集成和验证，也可以直接做委派成本更高的短小改动。怎样拆分和复用见协调规则，模型选择见适配器。
- 只有实际需要统一安排依赖、并发写入或工作归属时才启动协调。单个独立任务由主任务直接管理。普通顺序步骤、多个想法和理论上可以拆分的工作，都无须先试着拆分。
- 用户显式调用反馈时，来源任务可在限定范围内调查。查找目标、复用授权和移交按协调规则及适配器处理，无须套用执行迁移前提。目标接管后按普通任务从入口重新判断。
- 路线图完成后，如果建议另开任务编写 Spec，先说清新任务的规划目标和创建影响。已有明确创建授权时直接沿用，否则只确认创建。新任务收到明确的规划请求后按该范围开始。
- 所有任务沿用通用流程。省略不满足启动条件的步骤，以及当前工作用不到的资料。
- 新增特殊节点、旁路、专属目标任务限制或例外流转前，必须向用户说明真实失败、通用流程为何不足和影响，并取得明确批准。

### 怎样协调多项工作

下图也适用于主任务直接管理一个委派单元。Antigravity 在主会话按依赖推进，跨模型探索和独立评审按[适配器](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md#4-跨模型探索与独立评审)另行安排。依赖、复用及结果返回见[协调卡](plugins/sacha-orchestra/internal/manager/WORKFLOW.md)，查询进度和核实停写见当前适配器。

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

全程保持单一写入者，复用有效证据并避免重复处理结果。需要取消时先中断，再核实实际写入已停止。接管前须确认原写入者已停写。状态问答沿 [交互规则](plugins/sacha-orchestra/core/interaction.md) 回答并继续原目标，不退出本闭环。

### 任务转移细化

下图说明执行迁移和反馈移交如何查找、交付及恢复。匹配条件分别见[执行任务迁移](plugins/sacha-orchestra/internal/manager/WORKFLOW.md#执行任务迁移)和[反馈移交](plugins/sacha-orchestra/internal/manager/WORKFLOW.md#反馈移交)。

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

| 角色 | 职责 | 工作步骤 | 职责边界 |
| --- | --- | --- | --- |
| 规划 `planner` | 把已核实的事实和用户决定写成可执行的 Spec | 自行调查和澄清，复用已收敛的探索结果。写清方案和验收，按工作流交独立评审或用户审阅。修订有依据的设计缺口 | 产品实施、协调安排、独立评审和实施授权 |
| 实施 `executor` | 在已有授权内实施、验证并交付改动和证据 | 沿用范围与授权，按需协调，实施或集成后做与风险相称的验证，再交评审或交付 | 改定方案、跨项协调、独立评审和项目文档写入 |
| 评审 `reviewer` | 独立评审 Spec 的可实施性与验收，或裁决实际交付是否达到既定目标 | 核对独立性和当前评审对象，复用有效原始证据，只补会改变结论的验证。需要时复评 | 参与方案或实施、批准实施、默认修复、另立评审结论种类 |

角色卡各自负责进入、动作、交付和材料。共同规则只维护跨角色底线；宿主适配器只维护具体调用。职责调整按[项目开发规则](AGENTS.md#开发改动与决定)处理。

## 5. 其他技能与内部流程

第 4 节列出三个主要角色，下表列出其余技能与内部流程。新增技能前，先在对应表中明确用途和职责。

| 用途 | 技能或流程入口 | 职责 | 工作步骤 | 使用条件和影响 |
| --- | --- | --- | --- | --- |
| 默认入口 | `using-sacha` | 判断直接处理、按需探索或规划、恢复现有工作 | 先核对当前请求和已有授权。只问确实缺少的决定或授权，再按工作流继续 | 不拆分、派发、实施、验收或扩大授权 |
| 只读探索 | `explore` | 通过脑暴、方案质询或调查比较，明确会改变方案的事实与取舍 | 按当前问题组合做法。有独立视角且能影响方案时，主任务组织双向质询，核对简化依据和必须保留的约束。按需记录决定或提供界面草稿 | 用户可直接调用，规划和路线图也可按需调用。项目产品和外部状态保持只读 |
| 项目路线图 | `roadmap` | 编写可独立使用的路线图，说明目标、现状、阶段、依赖、完成信号、对应 Spec、范围和未决事项 | 沿用项目事实，必要时探索。正文由 `document-project` 写入并回读 | 只写配置的路线图目录。路线图本身不授权实施、创建 Spec 或另开任务 |
| 内部协调 | [manager](plugins/sacha-orchestra/internal/manager/WORKFLOW.md) | 为主任务安排依赖、执行方式和结果接收 | 按协调规则及当前适配器直接推进或派发，收到必需结果后交回原步骤 | 仅由主任务按工作流读取 |
| 插件反馈 | `sacha-feedback` | 在另一个任务查明反馈，并交给唯一的处理任务 | 按适配器查找和移交，先用已有授权和任务引用 | 目标任务按自身请求核对写入和外部动作授权 |
| 标记完成和存档 | [closeout](plugins/sacha-orchestra/internal/closeout/WORKFLOW.md) | 处理把 Spec 标为完成或存档的明确请求 | 组合请求先标记完成，再交 `document-project` 写入存档，分别报告结果 | 改动限于当前 Spec 的状态或本次存档，不移动 Spec 或创建 `docs/done` |
| 项目文档 | [document-project](plugins/sacha-orchestra/internal/document-project/WORKFLOW.md) | 处理明确的文档请求和符合条件的自动存档 | 按已有授权选择目标及模板，写入后回读 | 写入范围随文档类型确定。不代写路线内容或 Spec，也不启动主要角色 |
| 项目接入 | `setup-project` | 在 `.sacha/project.json` 配置项目规则、技能加载和文档位置 | 沿用已有设置。试运行确认后原子写入 JSON 与获准更新的 AGENTS 受管块。1.x 旧配置通过[显式迁移](plugins/sacha-orchestra/skills/setup-project/SKILL.md#迁移-1x-项目)切换 | 只写获准的项目配置 |
| 代理配置 | `setup-agents` | 为用户选定的受支持工具创建、更新或核对 Sacha 管理的代理配置 | 配置 Codex 能力代理，或核实 Codex 通过 ACP 调用 Antigravity 所需的角色与连接。已有授权且目标明确时直接写入，按需试运行 | 只管理 Sacha 的用户配置。实际能力以宿主调用结果为准 |
| 大胆建议 | [crazy](plugins/sacha-orchestra/skills/crazy/SKILL.md) | 提出大胆的方向和方案 | 围绕当前目标发散建议 | 独立的一句话技能，只提供建议，不执行方案 |
| 复述理解 | [mirror](plugins/sacha-orchestra/skills/mirror/SKILL.md) | 复述对用户目标和问题的理解 | 用自己的话说明当前理解 | 独立的一句话技能，交付复述 |
| 理清表达 | [talking](plugins/sacha-orchestra/skills/talking/SKILL.md) | 帮助用户准确表达想法 | 补齐描述想法所需的词汇和表达 | 独立的一句话技能，交付清晰表达 |
| 防止重犯 | [cure](plugins/sacha-orchestra/skills/cure/SKILL.md) | 针对反复出现的真实错误提出防错方案 | 分析历史错误，提出方案及验证方法 | 独立的一句话技能，只提供建议，不修改或执行验证 |

技能只实现本表声明的职责。新增功能、入口、外部副作用或跨步骤接管按[项目开发规则](AGENTS.md#开发改动与决定)处理。

## 6. 开发维护入口

改动与批准按[开发改动与决定](AGENTS.md#开发改动与决定)处理，验证按[工具与验证](AGENTS.md#工具与验证)选择。核对职责时先查第 1 节，再对照第 2 至 5 节的入口、流程和角色。冲突和重复在负责文件处理。

真实场景的执行者不读取本文；独立评估者可用本文核对产品范围和流程偏差。场景输入与证据隔离以[场景说明](tests/runtime-scenarios/README.md)为准。
