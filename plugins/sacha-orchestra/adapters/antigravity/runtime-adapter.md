# Antigravity（反重力）运行时适配器

> Antigravity 的发现、交互、主任务执行、跨模型探索与独立评审、独立会话及取证。当前暂不启用 Antigravity 原生子代理。

## 1. 边界与发现

常规交互与主任务单会话执行见第 1–3 节。跨模型探索或独立评审补读第 4 节。
独立用户会话迁移、后续规划或反馈才读第 5 节。需要取证时查第 6 节。

本适配器把角色卡已确定的动作映射到 Antigravity。
[共同规则](../../core/invariants.md)规定授权与证据，[交互规则](../../core/interaction.md)规定提问与交付。
按 [Explore](../../skills/explore/SKILL.md#工作与交付) 安排跨模型探索，按[进入评审](../../skills/reviewer/SKILL.md#进入评审)和[结果评审覆盖](../../skills/reviewer/SKILL.md#结果评审覆盖)安排方案与结果评审。
仅在对应动作到达且已有本次调用授权时使用第 4 节。
需要[交接或恢复](../../internal/manager/WORKFLOW.md#恢复与交接)时补读对应卡。

Antigravity 与 Codex 共用发布 root 内的 Core 和技能。Antigravity 原生加载 `plugins/sacha-orchestra/plugin.json`，支持以下发现入口：

- `~/.gemini/config/plugins.json` 的 `entries` 对指定目录进行一级扫描。
- 用户目录 `~/.gemini/config/plugins/<dir>/`。
- 工作区 `.agents/plugins/<dir>/`。

上述路径说明发现能力，不授予安装、配置写入或缓存刷新权限。当前已加载的插件身份与路径以宿主现场结果为准。

Antigravity **不读取** `agents/openai.yaml`，显式入口用 `SKILL.md` 的 `disable-model-invocation: true` 关闭隐式加载。
未标记的技能按 `name` 与 `description` 供隐式选择，宿主不会自动加插件名前缀。
反馈入口使用唯一名称 `sacha-feedback`；
其他同名技能按路径与描述消歧。
用户显式请求或工作流已选定入口时，按稳定路径完整读取对应技能或内部流程。
隐式目录与显式可达性以当前会话的实际发现结果为准。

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
- **主任务直接推进**：Antigravity 主会话以 Gemini 视角完成普通调查、规划、已授权实施与自检。多个工作单元按依赖在当前会话串行推进。跨模型探索按第 4 节取得只读外部意见。
- **独立评审**：参与当前方案或实现的会话只能自检。
  方案评审和分级结果评审按第 4 节选路并核对实际覆盖。
  没有可用路线时报告缺口、已有自检结果和恢复条件，保留原独立评审要求。

- **后台命令与恢复**：有可能继续写入的后台命令时，用 `manage_task(list)` 核对当前会话的任务，必要时对本任务所属任务调用 `manage_task(kill)` 并核实实际停写。
  工具缺失或命令另起进程时，核对相关进程或实际输出状态。
  旧写入者状态未知时，暂停可能冲突的重试或接管。
  恢复时沿用现有工作记录、当前会话上下文与实际工作区状态。

## 4. 跨模型探索与独立评审

### 4.1 选路

按[选路共用原则](../external-agents.md#选路共用原则)核对授权、分工和所需覆盖。
使用本机已登录的 Codex CLI、已配置模型的 Oh My Pi（OMP）CLI 或显式指定的 CodeBuddy Code CLI，复用各自账号登录或本机配置，无需另配 API Key。
自动选择时，本机 Codex（GPT）优先，其次本机 OMP ACP。
向既有活跃会话发送消息会改变该线程状态，须有向该会话发送消息的单独授权。
禁止使用 `agy-powertools_external` MCP 或其 Direct-API 路线。
安装、全局配置或认证方式变化须有独立授权。

- 方案评审与 L1 的本机候选均未获授权或不可达时，已有创建授权才按第 5 节用 `CreateConversation` 创建未参与当前方案或实现的独立顶层会话。
- L2 优先用本机 Codex（GPT）加本机 OMP `sacha-reviewer`（用户明确指定 CBC 时可用本机 CBC）。OMP 一路不可用或无法满足模型、独立性要求时，另有创建授权才可改用未参与当前方案或实现的独立顶层 Antigravity 会话。

准备外部调用与处理不可用、超时或结果未知时，按[共用调用约定](../external-agents.md#1-调用和续接)和[失败与恢复规则](../external-agents.md#2-失败和恢复)核对。

### 4.2 本机 Codex CLI

先用 `--version` 和对应命令的 `--help` 核对能力。以下参数已对照 `codex-cli 0.172.0`。

- **无头只读调用。** 用 [codex_exec.py](scripts/codex_exec.py) 新开会话。
  在 UTF-8 提示文件中指定 Explore 或 Reviewer 角色、获准材料和需返回的证据。
  脚本使用 `codex exec --sandbox read-only`、`--json` 和标准输入，按实际工具和权限核实只读边界。
  通过 `SACHA_CODEX_EXECUTABLE` 可提供 CLI 的绝对路径，缺省从 PATH 查找。
  Windows 支持原生 `.exe` 和标准 npm `.cmd` shim。

  ```text
  python -B <codex_exec.py 的路径> --cwd <已核对的目录> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
  ```

  按需传 `--model`、`--reasoning-effort`、`--skip-git-repo-check` 或 `--timeout <秒>`。
反向质询或同对象连续复评满足[续接条件](../../internal/manager/WORKFLOW.md#工作单元与就绪)时，用 `--resume-result <上一次成功回执>` 续接原会话，只传新增材料。
脚本以回执的 `session_id` 调用 `codex exec --sandbox read-only resume`，沿用回执的工作目录和已记录的模型与强度，显式传参可覆盖。
回执缺少模型或强度时由 CLI 使用本机设置。
- **已有活跃会话通信与桌面共享协同。** 仅在用户明确授权与本机 Codex 桌面协同时使用：
  - **优先通道（共享 `app-server` 底座在线时）。** 使用 [codex_app_server.py](scripts/codex_app_server.py) 连接本机回环共享 `app-server`（自动从 `CODEX_DESKTOP_HOST_STATE_FILE` / `~/.codex-desktop-host/state.json` 发现端点，也可用 `--endpoint` 或 `--state-file` 显式指定）。支持 `probe` 探测连通、`list` / `status` 查会话、`send` 续接已有线程或新建共享桌面会话（沿用共享底座及桌面侧已下发的工具与 Computer Use 配置，实际可用工具以目标会话暴露结果为准）、`interrupt` 显式中断指定轮次。脚本严格按自身 `thread_id` 与 `turn_id` 过滤事件，拒绝向已查明忙碌的线程叠发，绝不替桌面或其他客户端回答审批或动态工具请求；对续接的已有桌面线程超时绝不自动中断，未观察到本轮 `turn/started` 或命中既有轮次时标为 `merged_concurrent` 避免误报完成，若 `turn/start` 响应丢失则标记 `turn_state="unknown"` 避免盲目重发。

    ```text
    python -B <codex_app_server.py 的路径> probe
    python -B <codex_app_server.py 的路径> send --thread <threadId> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
    ```

    新开桌面会话时改传 `--cwd <已核对的目录>`（可按需加 `--model`、`--reasoning-effort`、`--timeout <秒>`）。该客户端只作纯消费者，不启停或替换桌面底座。
  - **回退通道（未启用共享底座、仅普通打开桌面时）。** 仅对用户明确指定且已授权协作的唯一活跃 Codex 桌面会话使用 [codex_queue.py](scripts/codex_queue.py)。
    沿用该线程的模型、权限和负责范围，避免同时以 `exec resume` 驱动。
    脚本先核对目标的唯一 rollout 并记下完整行基线，再发一次 `codex queue`。
    默认传 `--resume`，唤醒失败以警告记录，是否收到回复以 rollout 为准。
    需要仅入队并等待现有会话处理时加 `--no-resume`。

    ```text
    python -B <codex_queue.py 的路径> --thread <threadId> --cwd <已核对的目录> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
    ```

    Python 进程只增量读取目标 rollout 已换行的记录，先确认该消息已被消费，再核对回合完成或中断。
    等待只用本地文件 IO，模型只在目标会话实际处理消息时参与。
    默认等待 600 秒，每 1 秒读一次，可用 `--timeout`、`--poll-interval` 调整。
    用 `--codex-home` 指定已有会话的目录，缺省取 `CODEX_HOME` 或 `~/.codex`。

    超时或结果未知时保留原回执，使用相同 `--thread` 和 `--codex-home` 加 `--wait-only --after-line <N>` 继续只读等待。
    按 rollout 确认 `N` 在目标回合内，已有 `message_line` 时优先用它。
    仅在已确认 `baseline_line` 后的首个终止事件属于目标回合时才直接从基线续等。
    等待模式会返回书签后的首个完成或中断，可结合 `turn_id` 核对归属。
    结果未知时沿用原标识及已排队事实，避免盲目重发。

### 4.3 本机 OMP ACP（及显式指定 CBC ACP）

默认次选使用 [omp_acp.py](../../scripts/omp_acp.py)，按 [OMP 本机配置](../external-agents.md#3-ompoh-my-pi-acp)准备仓库外的隔离工作目录与获准源目录，默认沿用本机 OMP 已配置的模型和思考强度。
仅当用户明确指定 CBC 时使用 [cbc_acp.py](../../scripts/cbc_acp.py)，按 [CBC 本机配置](../external-agents.md#4-cbccodebuddy-code-acp显式指定保留)准备隔离目录、CLI 登录和模型。
脑暴或 Grill 用 `--agent sacha-explorer`，评审用 `--agent sacha-reviewer`。
获准材料、续接和回执按[共用调用约定](../external-agents.md#1-调用和续接)处理。

## 5. 独立用户会话：迁移、后续规划与反馈

### 5.1 本机接口与身份

独立用户会话通过本机 Connect HTTP+JSON `ConversationService` 操作：

```text
POST http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<Method>
Content-Type: application/json
Connect-Protocol-Version: 1
x-antigravity-csrf-token: $ANTIGRAVITY_CSRF_TOKEN
```

当前会话 ID 来自 `ANTIGRAVITY_CONVERSATION_ID`，项目 ID 来自 `ANTIGRAVITY_PROJECT_ID`，应用数据目录来自 `ANTIGRAVITY_APP_DATA_DIR`。
无活跃工作区时 `ANTIGRAVITY_PROJECT_ID` 非空且值为哨兵 `outside-of-project`；
只有原授权明确涵盖无项目会话时，才在 `CreateConversation` 中省略 `projectId`（不得传入该哨兵，也不把项目内迁移静默降级为无项目会话）。
从当前进程环境读取所需值，不把 CSRF token 写入日志、工作记录或交接正文。
请求与响应须核对 HTTP 状态、Connect 错误及返回身份；
仅有 HTTP 请求已发出不能当作创建成功。

| RPC | 用途与边界 |
| --- | --- |
| `ListConversations` | 按当前接口查询候选独立会话，核对项目和目标，不能仅凭同名判断匹配 |
| `GetConversation` | 读取唯一候选及 `state.runState`，核对身份、当前运行状态和实际结果 |
| `CreateConversation` | 可传 `projectId`、`title`、`tags`、`model`、`prompt`，成功后取 `conversation.id`；创建须已有针对该目标的授权 |
| `UpdateConversation` | 按当前声明更新获准的会话信息；不具备向已有顶层独立会话追加消息的能力 |
| `DeleteConversation` | 只在明确删除授权下使用，不作为恢复或去重的默认动作 |

`model` 只在用户明确选择且当前 RPC 支持该值时填写。列表筛选、分页及其他请求字段以当前接口为准，不猜测未声明参数。

### 5.2 唯一目标与交接

按[执行迁移](../../internal/manager/WORKFLOW.md#执行任务迁移)或[反馈移交](../../internal/manager/WORKFLOW.md#反馈移交)查找、核对唯一目标。
已知准确引用时先 `GetConversation`，否则 `ListConversations` 并核对候选，排除当前来源会话及不匹配项目。
查询失败或列表不完整不能当作“没有匹配”。

先用 `GetConversation` 与已有交付记录核对协调规则的去重结果。
对同一已完成的迁移，只返回既有 `conversation://` 引用；
同一反馈标识的目标已终止且本次内容与其收到的原反馈完全相同时，返回 `no_op` 和既有引用。
这些情况不需要追加消息，不报告发送能力缺口。
其他候选的匹配与过期判断仍按协调规则处理。

**当前没有向已有顶层独立会话追加新消息的 RPC。** 只有匹配目标仍需接收本次新交接内容时，才报告“复用已有顶层会话移交”的能力缺口，交付其 `conversation://` 引用及可复制的交接内容；
不把 `UpdateConversation` 或新建副本当作已送达。
尚未移交时来源任务保持责任，直到核心规则要求的接收与接管已有证据；
已移交后的责任不因发送缺口退回来源。

确认没有匹配目标且已有创建授权时，用 `CreateConversation` 新建唯一目标。
执行迁移的初始 `prompt` 携带批准规格与记录位置、目标、范围、已有决定、写入与外部动作授权、当前结果、必要验证及接手要求。
Roadmap 后续规划的 `prompt` 明确“使用 Sacha Planner”，携带唯一路线图路径、候选 Spec 目标、已确认决定、未决项和只读边界；
路线图写入授权不继承为新任务的实施授权。
独立评审明确“使用 Sacha Reviewer”，交付评审对象、原始目标与决定、适用规则、基线和原始证据，写明可执行的核验及返回要求；
创建成功后仍须取得实际评审结论。
反馈携带已核实问题、原始证据、来源与处理目标，不重复投递。

取得 `conversation.id` 后交付 `[任务](conversation://<id>)`，再按本次交付需要用 `GetConversation` 的 `state.runState` 和实际内容核对启动、接收与结果。
接口创建回执不证明目标已经完成、接受责任或取得实施权限。
创建失败或结果不明时，先查询是否已存在本次目标；
不盲目重建，也不为了绕过已有目标的发送缺口而创建第二个处理任务。

缺少本机地址、访问凭据、查询能力或创建授权时，保留已完成工作、目标引用和交接内容，只暂停对应迁移，不修改全局配置。

## 6. 证据

按本次声明选择直接证据，不展开未触发的运行矩阵：

- 插件加载与技能发现：使用当前宿主的加载结果（`LanguageServerService/GetAllPlugins` 使用 `x-codeium-csrf-token` 头，与第 5 节 `ConversationService` 的 `x-antigravity-csrf-token` 区分）、实际插件路径与技能目录。
  磁盘清单或本地结构检查不能证明新会话已发现插件。
- 会话轨迹与后台任务：会话轨迹位于 `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`（`<appDataDir>` 优先取 `ANTIGRAVITY_APP_DATA_DIR`）。
  `transcript.jsonl` 会截断大字段（带 `truncated_fields`）且参数带额外转义引号，核对完整参数或输出时读取同目录 `transcript_full.jsonl`。
  后台命令停写保存当前会话的 `manage_task(list/kill)` 终态与实际工作区状态。
- 跨模型本机 Codex CLI：保存 [codex_exec.py](scripts/codex_exec.py) 本轮完整 JSON 回执，核对 `session_id`、`turn_state`、`process_exit_code`、`last_message`、`usage`、错误和警告。
  模型和强度来自 CLI 事件中的值或显式配置，字段为空表示未记录。
  若需核对原始轨迹，按会话 ID 只读查询 `rollout-*.jsonl`。
- Codex 桌面会话通信：走共享底座时保存 [codex_app_server.py](scripts/codex_app_server.py) 回执，核对 `endpoint`、`endpoint_source`、`thread_id`、`turn_id`、`turn_state`、`last_message`、警告和错误；走队列回退时保存 [codex_queue.py](scripts/codex_queue.py) 回执，以 `thread_id`、`rollout_path`、`baseline_line`、`last_line` 复核记录范围，以 `message_seen` 和 `message_line` 核对消息消费，已排队时按可用记录核对 `queued_message_id` 与唤醒警告，实际结果由 `turn_state`、`turn_id`、`last_message` 或中断原因支持（仅等待模式只证明观察到终止事件）。
- 跨模型本机 OMP / CBC ACP：核对每轮回执的 `sessionId`、`confirmed_model`（OMP 含 `confirmed_thinking`）、`turn_state`、`stop_reason`、`process_exit_code`、`usage` / `usage_updates` 和实际回复。
- 实际改动：以 `cprobe` / VCS 差异、产物回读和原始验证结果为准。会话存在或 `CreateConversation` 返回本身不证明目标完成。
- 迁移、后续规划与反馈：分别记录目标身份、创建或查询结果、`state.runState`、可读的接收内容和实际结果；无法向已有顶层会话追加消息时明确交付缺口。

外部调用按[回执保存约定](../external-agents.md#保存回执)处理保存失败，按[结果与证据](../external-agents.md#5-结果与证据)展示主会话进度。

源码与本地测试只证明映射、入口、结构或产物在各自覆盖范围内成立；只有目标 Antigravity 的真实运行轨迹才能证明宿主行为。
