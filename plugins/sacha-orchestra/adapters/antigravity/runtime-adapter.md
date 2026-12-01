# Antigravity（反重力）运行时适配器

> Antigravity 的发现、交互、派发、独立会话、恢复与取证映射。

## 1. 边界与发现

本适配器只把已确定的动作映射到 Antigravity。工作方式、角色、流转、就绪判定、授权与完成判断分别由[入口规则](../../core/intake-contract.md)、[工作流规则](../../core/workflow-contract.md)、[协调规则](../../core/coordination-contract.md)和[验收规则](../../core/assurance-contract.md)负责；用户交互按[交互规则](../../core/human-interaction-contract.md)，保存与恢复按[工作记录规则](../../core/artifact-protocol.md)。共享术语见[术语定义](../../core/terminology-contract.md)。

Antigravity 与 Codex 共用发布 root 内的 Core 和技能。Antigravity 原生加载 `plugins/sacha-orchestra/plugin.json`，支持以下发现入口：

- `~/.gemini/config/plugins.json` 的 `entries` 对指定目录进行一级扫描。
- 用户目录 `~/.gemini/config/plugins/<dir>/`。
- 工作区 `.agents/plugins/<dir>/`。

上述路径说明发现能力，不授予安装、配置写入或缓存刷新权限。当前已加载的插件身份与路径以宿主现场结果为准。

Antigravity **不读取** `agents/openai.yaml`。其中 `policy.allow_implicit_invocation: false` 只控制 Codex，不能在这里禁止隐式触发。Antigravity 根据 `SKILL.md` 的 `name` 与 `description` 选择技能，选择后完整读取正文；普通请求按入口规则直接处理，显式或工作流已安排的技能按各自边界使用。

项目规则 `GEMINI.md` / `AGENTS.md` 沿目录向上发现。单文件上限为 24,000 字节，总规则预算为 20,000 tokens；不能把磁盘上存在规则文件当作其已完整进入上下文的证据。规则缺失或被截断影响当前动作时，只补读必要负责文件，不创建第二套规则。

首次使用某类能力，以及恢复、重连或接口变化后，按本次动作核对当前实际暴露的工具和参数。以下映射不证明当前会话已经加载这些能力；能力缺失只暂停依赖部分，不借其他传输绕过授权或单层派发。

## 2. 用户交互

| 动作 | Antigravity 映射 | 使用边界 |
| --- | --- | --- |
| 非平凡的多选决定 | `ask_question` | 说明会改变做法的差异，沿用已有决定；预选项不算用户答复 |
| 简单是非或自由输入 | 自然文本 | 沿交互规则只问实际缺项 |
| 进度 | 简短可见文本，配合 `update_focus` / `update_steps` | 更新实际已发生的进展与剩余步骤，工具状态不代替用户可读说明或任务记录 |
| 结果与证据入口 | 可点击的 `file://` 链接或 artifact | Windows 链接用正斜杠，例如 `[结果](file:///C:/work/project/result.md)`；按直接证据说明结果与限制 |
| 独立用户会话链接 | `[任务](conversation://<id>)` | 只使用宿主实际返回并已核对的会话 ID |

进度与结果的信息顺序由交互规则负责，不把 Codex 的通道名、技能调用语法或完成指令套用到这里。

## 3. 原生子代理派发

### 3.1 类型、模型与工作区

主任务用 `define_subagent` 定义本次所需类型，用 `invoke_subagent` 派发直接子代理。角色和工作范围先由 Core / 技能确定，再映射宿主能力：

| 能力或参数 | 映射与限制 |
| --- | --- |
| `define_subagent` | 显式设置 `EnableSubagentTools: false`，强制单层；`EnableWriteTools` / `EnableMCPTools` 按本次授权和所需能力开启或关闭。关闭写工具不自动证明已开放 MCP 没有写入副作用 |
| 内建 `research` | 只读且无网；调查依赖在线一手资料或 MCP 时不能假定其可用 |
| 内建 `self` | 全能力；不能仅靠只读提示词把它声称为受强制限制的研究者或评审者 |
| 自定义类型 | 用显式禁用子代理工具的定义承载所需角色；只开放本次必需工具，按现场声明核对实际限制 |
| `Model` | `inherit`、`flash_lite`、`flash`、`pro`；这是宿主档位，不是固定底层型号的承诺 |
| `Workspace` | `inherit`、`branch`、`share`；核对实际路径和写入范围，`branch` 不替代项目对分支及工作树创建的授权要求 |

内建类型只有在当前声明和直接结果能确认禁止再次派发时，才用于需要单层派发的工作；否则使用 `define_subagent` 的显式限制，不把默认能力当作隔离证明。委派前确定是否会写入及如何核实停写。

默认沿用用户已指定的档位；自动选择时，短小且边界清楚的只读提取可用 `flash_lite`，常规有界调查可用 `flash`，关键方案、复杂实施或正式评审可用 `pro`。需保持当前上下文的模型选择且无须另选时用 `inherit`。这些档位只映射调用，不改变派发条件、评审独立性或验收要求。档位不可用时报告具体缺口，不静默换档。

选择 `Workspace` 时优先沿用已确认的检出与工作位置。共享目录里的写入按协调规则保持单一写入者；隔离分支中的结果由主任务核对实际差异后再按授权集成。工作区选项不自动授予 Git 或目录迁移权限。

### 3.2 调用、续接与等待

1. 主任务按协调规则准备目标、必要输入、负责范围、写入授权、禁止动作、交付与验证要求。只给角色需要的上下文，正式 Reviewer 使用独立来源的原始输入。
2. 以当前工具声明组装 `define_subagent` / `invoke_subagent` 的类型、`Model`、`Workspace` 及任务输入；不要猜测声明之外的字段。派发回执返回 `conversationId`，保存为该工作单元的续接标识。
3. 子代理后台异步运行，系统事件会唤醒父会话。父任务可推进独立工作；到依赖屏障时等待事件，不主动轮询完成。`manage_subagents(list)` 只用于恢复、身份消歧或处理异常。
4. 同一目标的补充、返修或续接使用 `send_message` 发给原 `conversationId`，并在输入独立性仍成立时复用；不能用新名称掩盖参加过方案或实施的来源。新的独立评审需要未参与该对象的会话。
5. 收到完成事件后，读取实际结果、差异和原始验证输出，再由主任务集成与判断。派发回执、系统事件及子代理自报各自只证明对应事实。

`swarm` 仅在用户显式调用 `/swarm` 或已有活跃 swarm 时可用，常规委派禁止主动调用。单个委派单元不使用 `run_workflow`。严禁用下节的 `ConversationService` 代替 `invoke_subagent` 派发子代理。

### 3.3 中断、停写与恢复

`manage_subagents` 支持 `list | kill | kill_all`。终止会连带清理子代及分支工作区；需要保留的改动与证据须先按当前授权核对和保存，不能用终止代替结果集成。优先针对唯一目标使用 `kill`，`kill_all` 的范围必须确属本次获准取消的工作。

接管或重新派发写入前，核对目标终止结果，并用 `manage_task(list)` 检查仍可能写入同一范围的后台命令任务，必要时对本任务所属任务使用 `manage_task(kill)` 并确认已停。`manage_subagents(kill)` 成功本身不证明后台命令已停止。旧写入者状态不明时，不启动第二个写入者。

恢复时沿用现有工作记录、原 `conversationId`、实际工作区和直接差异。先核对 `manage_subagents(list)` 及必要的后台任务状态；创建或发送结果不确定时先查现状，不盲目重派。分支工作区已被清理或结果不可读时，明确受影响的工作与恢复条件。

## 4. 可选跨模型外部代理：本机 Codex CLI

需要跨模型探索或评审时，可选用本机已安装、已通过账号登录的 `codex` CLI，复用本机 Codex 登录，无需另配 API Key。调用会消耗该账号的 Codex 额度；向已有会话发送消息还会改变该线程状态。仅在已有可核实的用户明确授权覆盖本次目标、范围和具体动作时使用，不因 CLI 可用或已有登录而推导授权。不得使用 `agy-powertools_external` MCP 或其 Direct-API 路线，也不自动安装、修改全局配置或切换认证方式。

先用当前 CLI 的 `--version` 及对应命令的 `--help` 核对能力。本映射的命令参数按 `codex-cli 0.172.0` 核对，其他版本以当前声明为准。选择以下两种用法：

- **无头评估。** 用 `codex exec` 新开只读或已授权的受控评估，用 `codex exec resume <sessionId> <prompt>` 续接原无头评估。指定已核对的工作目录与准确会话 ID，不用 `--last` 猜测目标。只读评估显式选择 `--sandbox read-only`（续接时作为 `exec` 的父级参数，例如 `codex exec --sandbox read-only resume <sessionId> <prompt>`）；结合当前实际工具和权限核对只读边界，提示词本身不证明强制只读。通过 `--json` 保存原始事件，按需用 `--output-last-message <path>` 保存结果；需要续接时保留会话 ID，不使用不保存会话的 `--ephemeral`。检查退出状态、错误、实际回复和必要产物，不把进程启动当作评估完成。
- **已有活跃会话通信。** 仅对用户明确指定且已授权协作的唯一活跃 Codex 会话，使用 `codex queue --thread <threadId> --message <message> --resume`。沿用该线程的模型、权限和负责范围，不以新的 `exec resume` 同时驱动它。`--resume` 唤醒失败会产生警告，但排队命令仍可能成功；核对警告与实际处理情况，命令成功只证明排队，不证明已唤醒、回复或完成。只读定位该线程在 `CODEX_HOME/sessions/`（未设置时为 `~/.codex/sessions/`）对应的 `rollout-*.jsonl`，核对会话身份及本次消息之后的实际回复、完成事件和错误；不读取无关线程，不把旧回复当成本次结果。结果未知时保留原标识和已排队事实，查清状态后再决定如何恢复，不盲目重发。

两种用法均不替代 Antigravity 原生 `invoke_subagent` 主路径，也不用于绕过创建、发送、写入或外部动作授权。CLI 参数与提示词不自动赋予目标额外权限；目标能力不可达时报告具体缺口。正式评审仍按验收规则保持来源独立性，不能把参加过当前方案或实施的已有线程续接为独立 Reviewer，也不因跨模型就认定评审独立。

## 5. 独立用户会话：迁移、后续规划与反馈

### 5.1 本机接口与身份

独立用户会话通过本机 Connect HTTP+JSON `ConversationService` 操作，与子代理传输分开：

```text
POST http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<Method>
Content-Type: application/json
Connect-Protocol-Version: 1
x-antigravity-csrf-token: $ANTIGRAVITY_CSRF_TOKEN
```

当前会话 ID 来自 `ANTIGRAVITY_CONVERSATION_ID`，项目 ID 来自 `ANTIGRAVITY_PROJECT_ID`。从当前进程环境读取所需值，不把 CSRF token 写入日志、工作记录或交接正文。请求与响应须核对 HTTP 状态、Connect 错误及返回身份；仅有 HTTP 请求已发出不能当作创建成功。

| RPC | 用途与边界 |
| --- | --- |
| `ListConversations` | 按当前接口查询候选独立会话，核对项目和目标，不能仅凭同名判断匹配 |
| `GetConversation` | 读取唯一候选及 `state.runState`，核对身份、当前运行状态和实际结果 |
| `CreateConversation` | 可传 `projectId`、`title`、`tags`、`model`、`prompt`，成功后取 `conversation.id`；创建须已有针对该目标的授权 |
| `UpdateConversation` | 按当前声明更新获准的会话信息；不具备向已有顶层独立会话追加消息的能力 |
| `DeleteConversation` | 只在明确删除授权下使用，不作为恢复或去重的默认动作 |

`model` 只在用户明确选择且当前 RPC 支持该值时填写；第 3 节子代理档位不自动成为独立用户会话的模型参数。列表筛选、分页及其他请求字段以当前接口为准，不猜测未声明参数。

### 5.2 唯一目标与交接

按[协调规则](../../core/coordination-contract.md#5-executor-任务迁移)和[反馈返回规则](../../core/coordination-contract.md#6-完成返回与偏差)查找、核对唯一目标。已知准确引用时先 `GetConversation`，否则 `ListConversations` 并核对候选，排除当前来源会话及不匹配项目。查询失败或列表不完整不能当作“没有匹配”。

先用 `GetConversation` 与已有交付记录核对协调规则的去重结果。对同一已完成的迁移，只返回既有 `conversation://` 引用；同一反馈标识的目标已终止且本次内容与其收到的原反馈完全相同时，返回 `no_op` 和既有引用。这些情况不需要追加消息，不报告发送能力缺口。其他候选的匹配与过期判断仍按协调规则处理。

**当前没有向已有顶层独立会话追加新消息的 RPC。** 只有匹配目标仍需接收本次新交接内容时，才报告“复用已有顶层会话移交”的能力缺口，交付其 `conversation://` 引用及可复制的交接内容；不把 `UpdateConversation`、子代理 `send_message` 或新建副本当作已送达。尚未移交时来源任务保持责任，直到核心规则要求的接收与接管已有证据；已移交后的责任不因发送缺口退回来源。

确认没有匹配目标且已有创建授权时，用 `CreateConversation` 新建唯一目标。执行迁移的初始 `prompt` 携带批准规格与记录位置、目标、范围、已有决定、写入与外部动作授权、当前结果、必要验证及接手要求。Roadmap 后续规划的 `prompt` 明确“使用 Sacha Planner”，携带唯一路线图路径、候选 Spec 目标、已确认决定、未决项和只读边界；路线图写入授权不继承为新任务的实施授权。Feedback 携带已核实问题、原始证据、来源与处理目标，不重复投递。

取得 `conversation.id` 后交付 `[任务](conversation://<id>)`，再按本次交付需要用 `GetConversation` 的 `state.runState` 和实际内容核对启动、接收与结果。接口创建回执不证明目标已经完成、接受责任或取得实施权限。创建失败或结果不明时，先查询是否已存在本次目标；不盲目重建，也不为了绕过已有目标的发送缺口而创建第二个处理任务。

缺少本机地址、访问凭据、查询能力或创建授权时，保留已完成工作、目标引用和交接内容，只暂停对应迁移，不修改全局配置或改用子代理冒充独立任务。

## 6. 证据

按本次声明选择直接证据，不展开未触发的运行矩阵：

- 插件加载与技能发现：使用当前宿主的加载结果、实际插件路径与技能目录。磁盘清单或本地结构检查不能证明新会话已发现插件。
- 子代理身份与单层派发：保存 `invoke_subagent` 回执、`conversationId`、实际类型和参数、父会话工具轨迹及必要的状态结果。轨迹位于 `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`，另可读取 `transcript_full.jsonl`；`appDataDir` 使用当前宿主实际目录，不猜测固定用户路径。在父轨迹检索 `invoke_subagent`，结合子轨迹核对直接父子关系及没有再次派发。
- 停写与恢复：保存 `manage_subagents` 结果、相关 `manage_task(list/kill)` 终态及工作区实际状态。提示词或单个终止回执不替代停写证据。
- 实际改动：以 `cprobe` / VCS 差异、产物回读和原始验证结果为准。会话存在、派发成功或 `CreateConversation` 返回本身不证明目标完成。
- 迁移、后续规划与反馈：分别记录目标身份、创建或查询结果、`state.runState`、可读的接收内容和实际结果；无法向已有顶层会话追加消息时明确交付缺口。

源码与本地测试只证明映射、入口、结构或产物在各自覆盖范围内成立；只有目标 Antigravity 的真实运行轨迹才能证明宿主行为。
