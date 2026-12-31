# Antigravity（反重力）运行时适配器

> 说明 Antigravity 下的用户交互、原生子代理、Swarm 团队并行、局部工作流、跨模型探索与独立评审、独立会话及结果核对方式。

## 1. 边界与发现

常规交互、原生子代理、Swarm 与 `run_workflow` 看第 1–3 节；跨模型外部调用看第 4 节；独立顶层会话迁移看第 5 节；证据核对看第 6 节。

授权与边界遵循[共同规则](../../core/invariants.md)，提问与交付遵循[交互规则](../../core/interaction.md)，交接与恢复见[协调流程](../../internal/manager/WORKFLOW.md#恢复与交接)。实际可用的工具与技能以当前会话现场为准。

## 2. 用户交互

| 动作 | Antigravity 映射 | 使用边界 |
| --- | --- | --- |
| 非平凡多选决定 | `ask_question` | 只问会改变做法的取舍，沿用已有决定；预选项不算答复 |
| 简单是非或自由输入 | 自然文本 | 只问真正缺项 |
| 进度更新 | 简短可见文本；会话有 `update_focus` / `update_steps` 时可配合 | 工具状态不代替正文说明 |
| 结果与证据入口 | 可点击的 `file://` 链接或 artifact | Windows 路径用正斜杠；按直接证据说明结果和限制 |
| 独立用户会话链接 | `[任务](conversation://<id>)` | 使用宿主返回的真实会话 ID |

## 3. 原生子代理、Swarm 团队并行、局部工作流与长程执行

复杂或长程任务由**人类可见的主会话担任顶层主控（主任务）**，采用**自上而下分流**保持主任务上下文干净：

- **Swarm 团队并行（第 3.2 节，多单元优先载体）**：存在 2+ 个可独立交付切片、多波次并行施工，或需 `fork`/多模对照探索时，优先拉起 `swarm`。
- **原生子代理（第 3.1 节，单兵与噪音隔离载体）**：重型构建、大体积原始日志/截图整理、单设备与 Editor 验证、验收脚本变异反例构造，以及纯 Antigravity 零继承单路复核。
- **局部动态工作流（第 3.3 节）**：单个有界子阶段的确定性 Python 扇出批处理与 JSON Schema 汇总。

### 3.1 原生子代理与自上而下选模

主任务通过 `define_subagent`、`invoke_subagent`、`send_message` 和 `manage_subagents` 调度原生子代理，只守两条简单开关：**单层禁递归**（`EnableSubagentTools: false`）与**只读 vs 可写**（纯只读调研优先直接用内置 `research`，需自定义只读或独立 Reviewer 时关 `EnableWriteTools: false`；最终有无越界修改一律以收口 `git status` / `git diff` 为准）。

- `invoke_subagent` 默认零继承父会话历史，派发单按[五项精简派发单](../../internal/manager/WORKFLOW.md#派发等待与停写)填写；
- 同一职责连续追问、返修或反复重构建时用 `send_message` 复用原 `conversationId`；
- `manage_subagents(kill)` 会永久销毁子代理及其 `share`/`branch` 隔离工作区，收尾先集成再 `kill`；一次性只读 `research` / Reviewer 子代理在交回最终结果且不再追问后，及时 `kill` 清理（勿 `kill` 处于空闲可复用的 `browser` 子代理），避免长会话堆积或因滞留 `waiting_for_dependents` 导致界面一直挂着「正在等待子智能体」。

#### 自上而下档位选型表（一次选准，按需按缺口重派）

原生子代理与 `run_workflow` 的 `Model` 暴露 `flash_lite` / `flash` / `pro` / `inherit` 四个档位（具体型号以宿主实测为准，不冒充异构覆盖）。主任务按判断难度和噪音形态直接选定：

| 层级 | 默认载体与档位 | 适用任务 | 交回主任务的内容 |
| --- | --- | --- | --- |
| 快速确定性检查 | 主会话直调本地脚本 / MCP（`< 15s` 且输出紧凑） | 单文件 Lint、快速 `git status` / `git diff`、小体量定量解析 | 退出码与紧凑结果 |
| 重型构建与高噪执行 | 持久子代理 + `send_message` → `flash`（主会话零直跑） | 预计 `> 30s` 或输出 `> 20KB` 的重型编译、打包、推包与高噪脚本 | 退出码、产物路径与精炼失败摘要 |
| 日志整理 / 广搜 / 离线反例 / 运行验证 | 只读子代理（或内置 `research`） / `run_workflow` → `flash_lite`（纯文本日志）或 `flash`（多模态截图、跨仓广搜、离线反例、步骤明确的 Editor/真机验证） | 万行日志提纯、批量截图初筛、全库同类扫描、验收脚本反例构造、步骤明确的运行态录屏/截图采集（主任务亲自 `read_file` 复核关键图） | 精炼事实、行号/路径、反例清单或实拍路径 |
| 有界实施与隔离实验 | 持久 Executor 子代理 + `send_message` → `pro` 或 `inherit` | 独立模块有界编码、多轮对照实验与局部编译（反复试错留在子代理内） | 最终差异、退出码与关键结论 |
| 纯 Antigravity 独立复核 | 全新零继承只读 Reviewer 子代理 → `inherit` | 方案评审与单路独立复核（沿用父会话深度且零历史偏见） | 逐条结论、反例与未核实缺口 |

#### 噪音漏斗、性价比与并发纪律

- **重型命令零直跑 & 性价比红线**：`< 15s` 且紧凑的小检查、1–3 步直接看清的小活留在主会话；重型构建（`> 30s` 或 `> 20KB`）、万行日志、批量截图和广搜果断下沉并尽量 `send_message` 复用持久子代理。
- **单设备串行 & 空档重叠**：同一真机、独占运行环境（如 Editor/模拟器）或共享构建目录必须串行；等待异步构建或设备采样空档时，顺手并行做完无争用的只读准备。派发后依赖宿主自动唤醒，不空转轮询。

### 3.2 Swarm 团队并行编排（多单元优先载体）

触发前提：用户显式调用 `/swarm` 或 `/sswarm`、当前已有活跃 Swarm，或满足下方条件时**先读取 [sswarm](../../skills/sswarm/SKILL.md)** 再拉起 `swarm`。

#### 启用前提（不达标不硬拆）

1. **事实与契约齐备**：目标、关键接口契约或 Spec 已明确；缺关键决定先补查或请拍板。
2. **真有并行收益**：存在 **2+ 个可独立交付切片**、多波次施工 + 异步评审，或需 `fork="coordinator"` / 多模对照的多路探索；单兵数步/几分钟能完的小活留在主会话或单兵子代理。
3. **无共享物理争用**：不争抢同一真机、独占运行环境或共享构建目录。

#### 编排约定

- **主会话同族优先、同族内分档与配额热切**：Swarm 成员默认锁在**主会话同族模型**内——核心开发不传 `model`（沿用主会话）或显式选同族高档；建组前调 `swarm(action="models")` 核对同族实时 `quota_remaining`，为轻量协调、进度检查或机械收集选**同族低/中档**。**禁止因异族列表排前或配额略高而跨族选 Claude 等异族模型**；仅在用户明确指定、做异构模型评审/多模对照探索，或主模型族实际限流/配额告警时才允许跨族（必要时用 `swarm(action="model")` 对 `waiting` 成员原地热切；若跨池切入与外部评审同族模型，如实说明异构退化）。
- **零 merge 优先隔离 + 五项派发单**：跨多仓或单仓文件天然零重叠切片，默认 `workspace: "inherit"`，在 `brief` 按[五项精简派发单与执行边框](../../internal/manager/WORKFLOW.md#派发等待与停写)顶部写死独占路径（`You own ONLY <精确路径>`）；高冲突单 Git 仓或需同仓边写边审再选 `share` / `branch`，`kill` 前经 Coordinator 串行合入主分支。
- **中文公告板 & 单层防递归**：Roster 名小写英文（`<= 24` 字符），`title` 和公告板交流一律自然中文；所有 `brief` 禁调 `swarm(add)` 衍生二级帮手，并让成员完工或受阻时简洁告知状态（例如完工/待审/受阻）。长跑波次按需留一个轻量定时检查防停滞即可，交付 `[Open the Swarm UI](sidecar://swarm/swarm_board/?auto_open=false)`。
- **外部独立评审**：严禁 Swarm 成员直任正式独立 Reviewer 或对 Reviewer `fork`。需要中途切片快审或最终整仓复核时，由 Coordinator（或按需委派一个轻量中转成员）外呼独立进程只读 Reviewer；Pi 选模与快慢档位统一看[外部 Agent 共用约定](../external-agents.md#pi-模型默认与备选分档)。同仓 `inherit` 多写手并发时，等该仓写入切片全部停写再启动整仓评审（或改用 `share`/`branch`/独立只读快照目录防撞车）。
- **收口全量 diff 核对与清理**：全波次结束前，Coordinator 对涉及仓库跑 `git status` / `git diff` 核对零越界修改与必需验证，合入 `share`/`branch` 后调 `swarm(action="kill")` 清理成员。

### 3.3 Python 动态工作流（`run_workflow` 局部有界批处理）

仅用于单个有界子阶段的局部扇出/批处理（如批量初筛截图、多文件并行扫描并按 JSON Schema 汇总），不作全局黑盒总控。确定性循环和日志解析写 Python；推理节点调 `agent(prompt, schema, role=..., type_name=..., model=...)`（只读节点显式传 `"research"` 或只读类型，`model` 按第 3.1 节具名传参），少轮往复复用状态化 `a = agent(...)`。

### 3.4 长程任务、验收反例与后台进程

- **分阶段与换脑**：多阶段任务先核对上一阶段的真实输出与测试结果再展开下一步；跨阶段或上下文变重时用 [handoff](../../skills/handoff/SKILL.md) 输出四段交接摘要交给下一阶段子代理或新会话。
- **先证复现与变异反例**：诊断或验收脚本先能检出原版失败再验修复；新增/修改验收器或判定器按 [Executor 校验要求](../../skills/executor/SKILL.md#验证与验收分工)离线构造 2–3 个变异反例确认全部拒收。
- **经验沉淀**：能静态/离线识别的错法优先沉淀为 Lint 或测试断言，当次死胡同留在 `handoff` 或简洁记录中。
- **后台命令**：耗时脚本加 `NotificationTimeoutSeconds` 后台跑，用 `manage_task(list/kill)` 管理并确认子进程已停写再接管。

## 4. 跨模型探索与独立评审

### 4.1 选路

遵循[选路共用原则](../external-agents.md#选路共用原则)（禁用 `agy-powertools_external` MCP）：**外部探索、评审与点名外部委派默认优先本机 Codex（GPT，统一复用共享桌面 AppServer 底座：即时外呼走 JOJOHub，需开 worktree、交接或持续长聊走 Paseo `codex` profile，离线或需强制只读沙箱才退无头 `codex_exec.py`）**；**本机 Pi（JOJOHub 原生 Pi RPC `pi-ro` / Paseo `pi`）** 负责提供 **Opus（审美/品位视角）及内部模型支持**。

| 场景 | 默认模型与主通道 | 备用（Fallback） |
| --- | --- | --- |
| 日常外部探索 / 方案评审 / 单路独立评审（只读） | **Codex（GPT）** → JOJOHub 桌面 AppServer | 无头 [codex_exec.py](scripts/codex_exec.py) → Pi（`pi-ro`）→ 第 3.1 节本地零继承只读子代理 |
| 可写委派 / 交接（handoff）/ 持续长聊 | **Codex（GPT）**（JOJOHub 桌面 AppServer 或 Paseo `codex` profile）/ 按需 Paseo Pi profile（`create_agent`，先 `list_profiles`，按需开 worktree） | JOJOHub 或 Paseo 离线时直接提示用户，不拿只读 `pi-ro` 顶替 |
| 双路异构评审 / 审美与品位把关 | **Codex（GPT）** + **Pi（提供 Opus 审美/品位视角及内部模型支持，选模见[外部 Agent 共用约定](../external-agents.md#pi-模型默认与备选分档)）** | 缺一路先恢复该路，不用另一路复评顶替 |
| 显式指定外部 CLI（只读） | **Pi（`pi-ro`）** / 其他只读已注册 Agent → JOJOHub 通道 | JOJOHub 离线时直接报错提示启动或登录 |

### 4.2 本机 Codex（主通道）

日常与本机 Codex（GPT）协同（只读评审或委派实施）优先走 **JOJOHub AppServer**（仅向用户既有活跃个人桌面线程发消息前先确认）；JOJOHub 离线或需强制只读沙箱时，回退无头 [codex_exec.py](scripts/codex_exec.py)：

```text
python -B <codex_exec.py> --cwd <目录> --prompt-file <UTF-8> --result-file <JSON>
```

连续复评传 `--resume-result <上次成功回执>` 续接。

### 4.3 本机 Pi RPC（提供 Opus 审美/品位视角及内部模型支持）

负责提供 **Opus（审美/品位视角）及内部模型支持**；只读统一走 **JOJOHub 原生 Pi RPC**（底层 `pi --mode rpc` 硬锁只读 4 工具 `read,grep,find,ls`，无 ACP 包装层；经 `agent_ask` 等 MCP/CLI 入口传 `agent: "pi-ro"` 或角色 `pi`，长连接复用并按 `session_id` 续接复评）。具体模型 ID、必配思考档、Swarm 快慢分流、信任边界提示词与派发技巧统一以[外部 Agent 共用约定](../external-agents.md)为唯一维护位置，本文不重复抄表。

## 5. 独立用户会话：迁移与后续规划

通过本机 `POST http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<Method>`（头含 `Content-Type: application/json`、`Connect-Protocol-Version: 1`、`x-antigravity-csrf-token: $ANTIGRAVITY_CSRF_TOKEN`）调用 `ListConversations` / `GetConversation` / `CreateConversation` / `UpdateConversation` / `DeleteConversation`（勿泄露 CSRF token；`ANTIGRAVITY_PROJECT_ID` 为 `outside-of-project` 时不在 `CreateConversation` 里传 `projectId`）。

- **定位与限制**：当前无向已有顶层独立会话追加消息的 RPC。需主任务留守多轮沟通的走原生子代理或 Swarm；`CreateConversation` 仅用于彻底移交任务、单向换脑（附四段 `/handoff` 作 `prompt`）或拆出独立顶层任务。
- **去重与交付**：迁移前先查重，已有匹配直接复用引用（无法追加消息时给出 `conversation://` 与可复制交接文本，不重复新建）；新建成功后交付 `[任务](conversation://<id>)` 并按需用 `GetConversation` 核对启动状态。

## 6. 证据

按本次需要核对直接证据，不展开未触发的检查项：

- **代码改动与只读核实**：一律以 `git status` / `git diff`、文件回读和真实命令退出码为准。
- **外部 CLI 回执**：走无头备用脚本时保存 `--result-file` 完整 JSON，重点核对 `answer_messages`（`last_message` 仅末段）、实际生效模型（`confirmed_model` / `session_model`）、`readonly_check`、`errors`/`warnings` 与退出码。
