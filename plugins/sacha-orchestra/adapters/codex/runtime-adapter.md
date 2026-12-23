# Codex 运行时适配器

> 说明 Codex 下的工具映射、原生子代理调度与选型、独立任务、跨模型外部调用（Gemini ACP）与取证方式。

## 1. 边界

日常工具映射见第 2 节；子代理调度与选型看第 2.2 和第 3 节；跨模型外部派发看第 3.2 节；证据与界面验收看第 4 节。授权与单写入者边界遵循[共同规则](../../core/invariants.md)，提问与交付遵循[交互规则](../../core/interaction.md)。

以当前会话实际暴露的插件、技能与工具声明为准；显式入口可写为 `$sacha-orchestra:using-sacha`。Codex 接入方案评审与分级结果评审，外部跨模型日常优先调用本机 Gemini。

## 2. Codex 工具调用

| 动作 | Codex 工具或通道 | 约束 |
| --- | --- | --- |
| 向用户提问 | 宿主提问工具或普通文本 | 只问会改变做法的取舍 |
| 进度与最终答复 | `commentary` / `final` | 仅在有新事实、风险或结果时播报 |
| 界面核验 | 桌面内置浏览器或项目工具 | 见[第 4.1 节](#41-桌面界面验收) |
| 独立任务管理 | `list_projects`、`create_thread`、`send_message_to_thread`、`read_thread`、`list_threads`、`wait_threads` | 见[第 2.3 节](#23-独立任务创建与消息发送) |
| 外部 Agent | 本地命令工具与 ACP 客户端 | 见[第 3.2 节](#32-antigravity-acp) |

### 2.2 子代理调度

主任务负责调用协作工具调度子代理（单层派发，委派代理只用 `send_message` 交回事实或协调请求，不再往下派发）：

| 动作 | 协作工具 | 边界 |
| --- | --- | --- |
| 创建子代理 | `collaboration.spawn_agent` | 仅主任务调用；默认 `fork_turns="none"`，参数按第 3 节 |
| 运行中补充 / 续跑 | `send_message` / `followup_task` | 连续目标且原上下文有用时复用原代理，独立单元新建 |
| 等待结果 | `wait_agent` | 仅在真实依赖处等待；先做完不冲突的独立工作，不频繁短等催报 |
| 中断与查询 | `interrupt_agent` / `list_agents` | 取消或重派前先中断并确认底层进程已停写 |

并发槽位满额时按依赖等待或由主任务直接做短小工作，不把无关任务硬塞进旧代理。收到完成结果后，一律以 `git status` / `git diff` 与实测退出码核实真实改动与有无越界。

### 2.3 独立任务创建与消息发送

满足迁移或路线图后续规划条件并取得用户同意后调用 `create_thread`：

1. 仓库任务先 `list_projects({})` 锁定 `projectId`，默认 `environment:{type:"local"}`（用户要求隔离再选 `worktree`）；无仓库任务用 `projectless`。
2. `prompt` 按[五项精简派发单](../../internal/manager/WORKFLOW.md#派发等待与停写)或四段 `/handoff` 写清任务、规则与交付要求，附简明 `title`。
3. 提交一次后保留返回的 `threadId` / `hostId`，向用户输出 `::created-thread{threadId="…"}`（未返回正式 ID 时输出 `clientThreadId`）。
4. 向用户既有个人线程调用 `send_message_to_thread` 前先确认目标；`Persistent` 持续模式由用户自行选择，不隐式传给子代理。

#### 2.3.1 路线图后续 Sacha Planner 任务

在对应项目下新建独立任务，`prompt` 明确写“使用 Sacha Planner”，附唯一路线图路径、候选 Spec 目标、已确认决定和未决项。拿到 `threadId` 后调一次 `wait_threads({targets, timeoutMs: 0})` 核对启动快照，交付引用后来源任务结束。

#### 2.3.2 查找已有独立任务

已知 `threadId` / `hostId` 先 `read_thread`，否则用 `list_threads(mode="history")` 查找匹配目标（已存在直接复用或返回 `no_op`，避免重复创建）。

## 3. 子代理类型、模型与推理强度

本节规定子代理的默认选型；主任务模型由用户控制。主任务按实际判断难度和风险直接选用，用户明确指定某模型/强度时直接沿用。

### A. 选型默认表（按顺序匹配第一条）

| 适用条件 | 请求字段 |
| --- | --- |
| 用户为当前单元指定了具体型号/强度 | 原样使用 |
| 常规正式独立复核（无高风险、复杂集成或大上下文） | `model="gpt-6.2-sol"`，`reasoning_effort="medium"` |
| 有界单元（输入完整、边界清晰）：固定步骤用 `high`；多条件综合用 `xhigh`；多步推导用 `max` | `model="gpt-6.1-terra"`，强度按左列选 |
| 范围较广的高风险单元（含相应独立复核） | `model="gpt-6.2-sol"`，`reasoning_effort="max"` |
| 范围较广且需复杂集成/动态诊断/大上下文的常规单元 | `model="gpt-6.2-sol"`，`reasoning_effort="xhigh"` |
| 其余范围较广的单元 | `model="gpt-6.2-sol"`，`reasoning_effort="high"` |

评估范围与风险看改动影响面（破坏性变更、持久数据语义、并发/跨系统耦合算高风险），不单凭文件数或耗时提档。复评和返修复用原代理时沿用原模型。派发 `sacha_reviewer` 时同样须在派发单附运行环境与信任边界（见[外派审阅必附信任边界与复评约束](../external-agents.md#外派审阅必附信任边界与复评约束)）；评审本地规则/文档/Lint 脚本优先按第 3.2.1 节走 Gemini，避免让 `gpt-6.2-sol` 在无边界约束下对内部辅助脚本做完备解析式追审。

### B. 首次创建参数与能力类型

| 单元 | `agent_type` | 用途 |
| --- | --- | --- |
| 只读研究 | `sacha_researcher` | 调研与证据收集（关闭 Shell 与写入） |
| 实施与验证 | `sacha_executor` | 执行与验证已明确的工作单元 |
| 正式独立复核 | `sacha_reviewer` | 未参与当前方案与实现的零继承独立评审 |

默认传 `fork_turns="none"`，通过 `message` 交付[五项精简派发单](../../internal/manager/WORKFLOW.md#派发等待与停写)（含 Spec / 规则 / 领域技能路径指针）。用户级代理模板由 [setup-agents](../../skills/setup-agents/SKILL.md) 维护。

### 3.1 错误与恢复

模型、参数或工具不受支持时报告具体错误并暂停受影响调用，继续其他独立工作；超时、失败或状态不明时先用 `list_agents` / `read_thread` 核对现场，能续则续，不盲目重放或另建冲突写入者。

### 3.2 外部 Agent 派发

<a name="32-antigravity-acp"></a>
<a name="codex-外部-agent-调用说明"></a>

本节负责 Codex 主任务的外部 Agent 选路与 Gemini ACP 调用；共用调用、续接与回执见[外部 Agent 共用约定](../external-agents.md)。

#### 3.2.1 选路

遵循[选路共用原则](../external-agents.md#选路共用原则)：执行与实证验收优先 GPT；重要 Grill、前端方向把关、方案评审与 L1 结果评审优先调用本机 **Gemini**（`sacha-explorer` / `sacha-reviewer`）。L2 双模型评审默认由独立 Gemini + GPT 互补（用户指定 OMP 时启用对应客户端）。Gemini 不可用且只需一路结果时，可回退到未参与实现的 Codex 原生 `sacha_reviewer`，不自动降级到 OMP。

#### 3.2.2 Gemini：Antigravity ACP

使用 [agy_acp.py](scripts/agy_acp.py)（配置由 [setup-agents](../../skills/setup-agents/SKILL.md) 保存在 `~/.sacha/agy.json`），以 `agy acp --agent <角色名> --sandbox` 启动，按需传 `--add-dir`。普通探索可用默认/中档配 `thought_level=medium`，重要 Grill、方案评审或高风险复核优先高思考档（如 `thought_level=high`）。续接传 `--resume-result`，显式参数优先，否则沿用上轮确认值。

## 4. 进度与证据边界

文件改动与只读核实一律以 `git status` / `git diff`、文件回读及实测命令退出码为准；交接或恢复只保留必要的原生 `threadId` / 代理 ID、选型结果与产物路径指针。

### 4.1 桌面界面验收

界面或交互可运行时，用[桌面浏览器](https://learn.chatgpt.com/docs/browser)或项目真实入口在相同数据与视口下操作关键控件并核对结果与持久化状态；布局看实际截图，动画/滚动看连续画面，静态代码或草稿不代替真实交互验证。
