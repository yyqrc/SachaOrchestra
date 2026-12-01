# Antigravity（反重力）运行时适配器

> Antigravity 的发现、交互、主任务执行、可选本机 Codex CLI、独立会话与取证映射。当前暂不启用 Antigravity 原生子代理能力。

## 1. 边界与发现

本适配器只把已确定的动作映射到 Antigravity。工作方式、角色、流转、就绪判定、授权与完成判断分别由[入口规则](../../core/intake-contract.md)、[工作流规则](../../core/workflow-contract.md)、[协调规则](../../core/coordination-contract.md)和[验收规则](../../core/assurance-contract.md)负责；用户交互按[交互规则](../../core/human-interaction-contract.md)，保存与恢复按[工作记录规则](../../core/artifact-protocol.md)。共享术语见[术语定义](../../core/terminology-contract.md)。

Antigravity 与 Codex 共用发布 root 内的 Core 和技能。Antigravity 原生加载 `plugins/sacha-orchestra/plugin.json`，支持以下发现入口：

- `~/.gemini/config/plugins.json` 的 `entries` 对指定目录进行一级扫描。
- 用户目录 `~/.gemini/config/plugins/<dir>/`。
- 工作区 `.agents/plugins/<dir>/`。

上述路径说明发现能力，不授予安装、配置写入或缓存刷新权限。当前已加载的插件身份与路径以宿主现场结果为准。

Antigravity **不读取** `agents/openai.yaml`，显式入口用 `SKILL.md` 的 `disable-model-invocation: true` 关闭隐式加载。未标记的技能按 `name` 与 `description` 供隐式选择，宿主不会自动加插件名前缀。反馈入口使用唯一名称 `sacha-feedback`；其他同名技能按路径与描述消歧。用户显式请求或工作流已选定入口时，按稳定路径完整读取对应技能或内部流程。隐式目录与显式可达性以当前会话的实际发现结果为准。

项目规则 `GEMINI.md` / `AGENTS.md` 沿目录向上发现。单文件上限为 24,000 字节，总规则预算为 20,000 tokens；不能把磁盘上存在规则文件当作其已完整进入上下文的证据。规则缺失或被截断影响当前动作时，只补读必要负责文件，不创建第二套规则。

首次使用某类能力，以及恢复、重连或接口变化后，按本次动作核对当前实际暴露的工具和参数。以下映射不证明当前会话已经加载这些能力；能力缺失只暂停依赖部分，不借其他传输绕过授权。

## 2. 用户交互

| 动作 | Antigravity 映射 | 使用边界 |
| --- | --- | --- |
| 非平凡的多选决定 | `ask_question` | 说明会改变做法的差异，沿用已有决定；预选项不算用户答复 |
| 简单是非或自由输入 | 自然文本 | 沿交互规则只问实际缺项 |
| 进度 | 简短可见文本；当前会话提供 `update_focus` / `update_steps` 时按需配合 | 并非所有会话都暴露这两个工具，缺失时仅用可见文本；工具状态不代替用户可读说明或任务记录 |
| 结果与证据入口 | 可点击的 `file://` 链接或 artifact | Windows 链接用正斜杠，例如 `[结果](file:///C:/work/project/result.md)`；按直接证据说明结果与限制 |
| 独立用户会话链接 | `[任务](conversation://<id>)` | 只使用宿主实际返回并已核对的会话 ID |

进度与结果的信息顺序由交互规则负责，不把 Codex 的通道名、技能调用语法或完成指令套用到这里。

## 3. 主任务单会话执行（暂不启用原生子代理）

Sacha 在 Antigravity 中采用主任务单会话执行，暂不启用原生子代理派发：

- **禁止调用的编排工具**：不调用 `define_subagent`、`invoke_subagent`、`manage_subagents`、`swarm` 或 `run_workflow`，也不得用第 5 节的 `ConversationService` 代替子代理派发。
- **主任务直接推进**：Antigravity 作为主任务入口，直接在当前主会话内按工作流顺序开展只读研究（`explore`）、规划（`planner`）、已授权实施（`executor`）与自检；多个工作单元按依赖顺序在当前会话串行完成，不启动子代理并行写入。
- **独立评审红线不降级**：在当前主会话参与过方案或实现的代理只能做**自检**，不得声称为来源独立的 Reviewer。工作流条件要求正式独立评审（或用户明确要求独立评审）时，按以下顺序处理：
  1. 若用户已明确授权跨模型调用且本机 `codex` CLI 可用，按第 4 节通过零 API Key 的本机 `codex` CLI 承担独立评审；
  2. 否则，若用户已授权另开任务，可按第 5 节用 `CreateConversation` 创建未参与当前方案或实现的独立顶层会话承载评审；
  3. 两者均未获授权或不可达时，如实报告“当前 Antigravity 适配器未启用原生子代理、无法在同会话内完成独立评审”的能力缺口，交付自检结果与恢复条件，不把同会话自检冒充独立裁决。

  已确认需要双模型结果评审时，两位来源独立的 Reviewer 仍须覆盖同一最终基线。可用路线不足以达到已确认的覆盖时，按[验收规则](../../core/assurance-contract.md#2-实现基线与证据)报告缺口，沿用原评审要求。

- **后台命令与恢复**：有可能继续写入的后台命令时，用 `manage_task(list)` 核对当前会话的任务，必要时对本任务所属任务调用 `manage_task(kill)` 并核实实际停写。工具缺失或命令另起进程时，核对相关进程或实际输出状态。旧写入者状态未知时，暂停可能冲突的重试或接管。恢复时沿用现有工作记录、当前会话上下文与实际工作区状态。

## 4. 可选跨模型外部代理：本机 Codex CLI

正式独立评审可用本机已安装、已通过账号登录的 `codex` CLI，复用本机 Codex 登录，无需另配 API Key。调用会消耗该账号的 Codex 额度；向已有会话发送消息还会改变该线程状态。仅在已有可核实的用户明确授权覆盖本次目标、范围和具体动作时使用，不因 CLI 可用或已有登录而推导授权。不得使用 `agy-powertools_external` MCP 或其 Direct-API 路线，也不自动安装、修改全局配置或切换认证方式。

先用当前 CLI 的 `--version` 及对应命令的 `--help` 核对能力。本映射的命令参数按 `codex-cli 0.172.0` 核对，其他版本以当前声明为准。选择以下两种用法：

- **无头评估。** 用 `codex exec` 新开只读或已授权的受控评估，用 `codex exec resume <sessionId> <prompt>` 续接原无头评估。指定已核对的工作目录与准确会话 ID，不用 `--last` 猜测目标。只读评估显式选择 `--sandbox read-only`（续接时作为 `exec` 的父级参数，例如 `codex exec --sandbox read-only resume <sessionId> <prompt>`）；结合当前实际工具和权限核对只读边界，提示词本身不证明强制只读。通过 `--json` 保存原始事件，按需用 `--output-last-message <path>` 保存结果；需要续接时保留会话 ID，不使用不保存会话的 `--ephemeral`。检查退出状态、错误、实际回复和必要产物，不把进程启动当作评估完成。
- **已有活跃会话通信。** 仅对用户明确指定且已授权协作的唯一活跃 Codex 会话，使用 `codex queue --thread <threadId> --message <message> --resume`。沿用该线程的模型、权限和负责范围，不以新的 `exec resume` 同时驱动它。`--resume` 唤醒失败会产生警告，但排队命令仍可能成功；核对警告与实际处理情况，命令成功只证明排队，不证明已唤醒、回复或完成。只读定位该线程在 `CODEX_HOME/sessions/`（未设置时为 `~/.codex/sessions/`）对应的 `rollout-*.jsonl`，核对会话身份及本次消息之后的实际回复、完成事件和错误；不读取无关线程，不把旧回复当成本次结果。结果未知时保留原标识和已排队事实，查清状态后再决定如何恢复，不盲目重发。

两种用法均不用于绕过创建、发送、写入或外部动作授权。CLI 参数与提示词不自动赋予目标额外权限；目标能力不可达时报告具体缺口。正式评审仍按验收规则保持来源独立性，不能把参加过当前方案或实施的已有线程续接为独立 Reviewer，也不因跨模型就认定评审独立。

## 5. 独立用户会话：迁移、后续规划与反馈

### 5.1 本机接口与身份

独立用户会话通过本机 Connect HTTP+JSON `ConversationService` 操作：

```text
POST http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<Method>
Content-Type: application/json
Connect-Protocol-Version: 1
x-antigravity-csrf-token: $ANTIGRAVITY_CSRF_TOKEN
```

当前会话 ID 来自 `ANTIGRAVITY_CONVERSATION_ID`，项目 ID 来自 `ANTIGRAVITY_PROJECT_ID`，应用数据目录来自 `ANTIGRAVITY_APP_DATA_DIR`。无活跃工作区时 `ANTIGRAVITY_PROJECT_ID` 非空且值为哨兵 `outside-of-project`；只有原授权明确涵盖无项目会话时，才在 `CreateConversation` 中省略 `projectId`（不得传入该哨兵，也不把项目内迁移静默降级为无项目会话）。从当前进程环境读取所需值，不把 CSRF token 写入日志、工作记录或交接正文。请求与响应须核对 HTTP 状态、Connect 错误及返回身份；仅有 HTTP 请求已发出不能当作创建成功。

| RPC | 用途与边界 |
| --- | --- |
| `ListConversations` | 按当前接口查询候选独立会话，核对项目和目标，不能仅凭同名判断匹配 |
| `GetConversation` | 读取唯一候选及 `state.runState`，核对身份、当前运行状态和实际结果 |
| `CreateConversation` | 可传 `projectId`、`title`、`tags`、`model`、`prompt`，成功后取 `conversation.id`；创建须已有针对该目标的授权 |
| `UpdateConversation` | 按当前声明更新获准的会话信息；不具备向已有顶层独立会话追加消息的能力 |
| `DeleteConversation` | 只在明确删除授权下使用，不作为恢复或去重的默认动作 |

`model` 只在用户明确选择且当前 RPC 支持该值时填写。列表筛选、分页及其他请求字段以当前接口为准，不猜测未声明参数。

### 5.2 唯一目标与交接

按[协调规则](../../core/coordination-contract.md#5-executor-任务迁移)和[反馈返回规则](../../core/coordination-contract.md#6-完成返回与偏差)查找、核对唯一目标。已知准确引用时先 `GetConversation`，否则 `ListConversations` 并核对候选，排除当前来源会话及不匹配项目。查询失败或列表不完整不能当作“没有匹配”。

先用 `GetConversation` 与已有交付记录核对协调规则的去重结果。对同一已完成的迁移，只返回既有 `conversation://` 引用；同一反馈标识的目标已终止且本次内容与其收到的原反馈完全相同时，返回 `no_op` 和既有引用。这些情况不需要追加消息，不报告发送能力缺口。其他候选的匹配与过期判断仍按协调规则处理。

**当前没有向已有顶层独立会话追加新消息的 RPC。** 只有匹配目标仍需接收本次新交接内容时，才报告“复用已有顶层会话移交”的能力缺口，交付其 `conversation://` 引用及可复制的交接内容；不把 `UpdateConversation` 或新建副本当作已送达。尚未移交时来源任务保持责任，直到核心规则要求的接收与接管已有证据；已移交后的责任不因发送缺口退回来源。

确认没有匹配目标且已有创建授权时，用 `CreateConversation` 新建唯一目标。执行迁移的初始 `prompt` 携带批准规格与记录位置、目标、范围、已有决定、写入与外部动作授权、当前结果、必要验证及接手要求。Roadmap 后续规划的 `prompt` 明确“使用 Sacha Planner”，携带唯一路线图路径、候选 Spec 目标、已确认决定、未决项和只读边界；路线图写入授权不继承为新任务的实施授权。独立评审明确“使用 Sacha Reviewer”，交付评审对象、原始目标与决定、适用规则、基线和原始证据，写明可执行的核验及返回要求；创建成功后仍须取得实际评审结论。反馈携带已核实问题、原始证据、来源与处理目标，不重复投递。

取得 `conversation.id` 后交付 `[任务](conversation://<id>)`，再按本次交付需要用 `GetConversation` 的 `state.runState` 和实际内容核对启动、接收与结果。接口创建回执不证明目标已经完成、接受责任或取得实施权限。创建失败或结果不明时，先查询是否已存在本次目标；不盲目重建，也不为了绕过已有目标的发送缺口而创建第二个处理任务。

缺少本机地址、访问凭据、查询能力或创建授权时，保留已完成工作、目标引用和交接内容，只暂停对应迁移，不修改全局配置。

## 6. 证据

按本次声明选择直接证据，不展开未触发的运行矩阵：

- 插件加载与技能发现：使用当前宿主的加载结果（`LanguageServerService/GetAllPlugins` 使用 `x-codeium-csrf-token` 头，与第 5 节 `ConversationService` 的 `x-antigravity-csrf-token` 区分）、实际插件路径与技能目录。磁盘清单或本地结构检查不能证明新会话已发现插件。
- 会话轨迹与后台任务：会话轨迹位于 `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`（`<appDataDir>` 优先取 `ANTIGRAVITY_APP_DATA_DIR`）。`transcript.jsonl` 会截断大字段（带 `truncated_fields`）且参数带额外转义引号，核对完整参数或输出时读取同目录 `transcript_full.jsonl`。后台命令停写保存当前会话的 `manage_task(list/kill)` 终态与实际工作区状态。
- 跨模型本机 Codex CLI：保存退出状态、警告与错误、原始 `--json` 事件或只读核对的 `rollout-*.jsonl` 回复与完成事件。
- 实际改动：以 `cprobe` / VCS 差异、产物回读和原始验证结果为准。会话存在或 `CreateConversation` 返回本身不证明目标完成。
- 迁移、后续规划与反馈：分别记录目标身份、创建或查询结果、`state.runState`、可读的接收内容和实际结果；无法向已有顶层会话追加消息时明确交付缺口。

源码与本地测试只证明映射、入口、结构或产物在各自覆盖范围内成立；只有目标 Antigravity 的真实运行轨迹才能证明宿主行为。
