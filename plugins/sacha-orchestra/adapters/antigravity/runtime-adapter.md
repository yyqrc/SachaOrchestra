# Antigravity（反重力）运行时适配器

> 说明 Antigravity 下的插件发现、用户交互、主任务单会话执行、跨模型探索与独立评审、独立会话以及取证方式。当前暂不启用 Antigravity 原生子代理。

## 1. 边界与发现

常规交互和单会话执行看第 1–3 节；跨模型探索或独立评审补读第 4 节；独立用户会话迁移、后续规划或反馈看第 5 节；需要取证看第 6 节。

本适配器把各角色和流程已经确定的动作映射到 Antigravity 工具。授权与证据遵循[共同规则](../../core/invariants.md)，提问与交付遵循[交互规则](../../core/interaction.md)，跨模型探索见 [Explore](../../skills/explore/SKILL.md#工作与交付)，评审进入条件与覆盖见 [Reviewer](../../skills/reviewer/SKILL.md#进入评审)，交接与恢复见[协调流程](../../internal/manager/WORKFLOW.md#恢复与交接)。

Antigravity 与 Codex 共用发布 root 内的核心规则与技能。Antigravity 原生加载 `plugins/sacha-orchestra/plugin.json`，从以下入口发现插件（以下仅说明发现机制，不授予安装、配置写入或刷新缓存权限；当前实际加载了什么以宿主现场结果为准）：

- `~/.gemini/config/plugins.json` 的 `entries`（一级扫描）。
- 用户目录 `~/.gemini/config/plugins/<dir>/`。
- 工作区 `.agents/plugins/<dir>/`。

Antigravity **不读取** `agents/openai.yaml`，需要关闭隐式加载的显式技能在 `SKILL.md` frontmatter 中设置 `disable-model-invocation: true`。未关闭隐式加载的技能按 `name` 和 `description` 匹配，宿主不会自动加插件名前缀。反馈技能使用唯一名称 `sacha-feedback`，其他同名技能按路径和描述区分。用户显式调用或工作流已选定入口时，按稳定路径完整读取对应文件。

项目规则 `GEMINI.md` / `AGENTS.md` 沿目录向上发现，单文件上限 24,000 字节，总规则预算 20,000 tokens。不要默认磁盘上的规则文件一定已完整进入上下文——如果发现规则缺失或被截断影响当前动作，直接补读对应文件，不要另建第二套规则。

首次使用某类工具，以及恢复、重连或接口变化后，以当前会话实际暴露的工具和参数为准。缺少某项能力时，只暂停依赖它的动作，不要借其他通道绕过授权。

## 2. 用户交互

| 动作 | Antigravity 映射 | 使用边界 |
| --- | --- | --- |
| 非平凡的多选决定 | `ask_question` | 说明会改变做法的差异，沿用已有决定；预选项不算用户答复 |
| 简单是非或自由输入 | 自然文本 | 按交互规则只问真正缺项 |
| 进度更新 | 简短可见文本；若会话暴露 `update_focus` / `update_steps` 可配合使用 | 并非所有会话都有这两个工具，缺失时只用可见文本；工具状态不能代替面向用户的正文说明或工作记录 |
| 结果与证据入口 | 可点击的 `file://` 链接或 artifact | Windows 路径用正斜杠（如 `[结果](file:///C:/work/project/result.md)`），按直接证据说明结果和限制 |
| 独立用户会话链接 | `[任务](conversation://<id>)` | 只使用宿主实际返回并核对过的会话 ID |

信息顺序遵循交互规则，不把 Codex 的通道名、技能语法或完成指令套用到 Antigravity。

## 3. 主任务单会话执行（暂不启用原生子代理）

Sacha 在 Antigravity 中由主任务单会话直接推进，暂不启用原生子代理派发：

- **禁止调用的编排工具**：不调用 `define_subagent`、`invoke_subagent`、`manage_subagents`、`swarm` 或 `run_workflow`，也不用第 5 节的 `ConversationService` 充当子代理派发。
- **主任务直接推进**：Antigravity 主会话发挥 Gemini 在规划收敛、前端设计与审美品味上的优势，负责普通调查、规划、已授权实施和自检；多个工作单元按依赖在当前会话串行推进。跨模型探索与评审走第 4 节。如果用户已授权通过本机 Codex 桌面协同把实施、测试或验收交给 GPT 执行，收回交付后由主会话（Gemini）重点复审过度防御、前端品味和需求完整落地。
- **独立评审**：参与当前方案或实现的会话只能自检，方案评审和分级结果评审按第 4 节选路并核对覆盖；没有可用路线时，如实报告缺口、已有自检结果和恢复条件，保留原评审要求。
- **后台命令与恢复**：如果启动了可能继续写入的后台命令，用 `manage_task(list)` 核对本会话任务，必要时用 `manage_task(kill)` 终止本任务所属后台进程并核实真正停写（工具缺失或命令另起子进程时核对实际进程和文件状态）。旧写入者状态未确认前，暂停可能冲突的重试或接管。恢复时沿用现有记录、当前会话上下文和工作区实际状态。

## 4. 跨模型探索与独立评审

### 4.1 选路

按[选路共用原则](../external-agents.md#选路共用原则)核对授权、模型特性互补、OMP/CBC 启用限制与所需覆盖。复用本机已登录的 Codex（优先桌面共享协同，其次无头 CLI），以及按共用原则获准启用的 OMP CLI 或 CBC CLI，无需另配 API Key。

- **日常外部探索、方案评审与 L1 结果评审**：优先调用本机 Codex（GPT），重点排查 Gemini 执行时可能漏掉的边界、失败路径、契约或测试疏漏（同时约束 GPT 只凭真实可达风险提意见，不借评审要求新增无依据防御）。
- **桌面线程与禁用渠道**：向既有活跃桌面会话发消息会改变该线程状态，须有针对该线程的单独授权。禁止使用 `agy-powertools_external` MCP 或其 Direct-API 路线。安装、全局配置或认证变更须单独授权。
- **回退与 L2 组合**：
  - 方案评审和 L1 中，若本机 Codex 不可用或未获授权：只有在已有新建会话授权时，才按第 5 节用 `CreateConversation` 创建未参与当前工作的独立顶层会话；无此授权则暂停并报告缺口（遵循[选路共用原则](../external-agents.md#选路共用原则)不自动改派 OMP）。
  - L2 双模型评审采用「本机 Codex（GPT）+ 本机 OMP `sacha-reviewer`（Opus；用户明确指定 CBC 时可用 CBC）」，形成“GPT 查边界漏洞与测试实证 + Opus 查设计精简、反过度防御、前端品味与需求完整”的互补覆盖。若 OMP 一路不可用或无法满足模型、独立性要求时，另有创建授权才可改用未参与当前方案或实现的独立顶层 Antigravity 会话。

调用准备、失败处理和超时恢复遵循[共用调用约定](../external-agents.md#1-调用和续接)和[失败和恢复](../external-agents.md#2-失败和恢复)。

### 4.2 本机 Codex（优先桌面协同，回退无头只读）

只要已获得 Codex 桌面协同授权且共享底座在线，**优先走 Codex 桌面共享协同**，方便用户在任务执行过程中随时在 Codex 桌面端查看 GPT 的思考、改动与评审进展；新建的桌面协同任务执行完成后默认延迟 30 分钟惰性归档（后续写操作调用脚本时顺手检查并归档，用户事后需要查看时可按要求取消归档）。未授权桌面协同、共享底座离线，或需要 `--sandbox read-only` 强制只读沙箱时，回退到下文的无头只读通道。

- **优先通道：Codex 桌面共享 `app-server` 协同**
  使用 [codex_app_server.py](scripts/codex_app_server.py) 连接本机回环共享 `app-server`（自动从 `CODEX_DESKTOP_HOST_STATE_FILE` / `~/.codex-desktop-host/state.json` 发现端点，也可用 `--endpoint` 或 `--state-file` 指定），支持 `probe`、`list`（加 `--archived` 可查已归档线程）、`status`、`send`、`interrupt`、`archive` 和 `unarchive`（沿用共享底座及桌面侧已下发的工具与 Computer Use 配置，实际工具以目标会话暴露为准）。按动作分别核对授权：
  - **只读探测（`probe` / `list` / `status`）**：有本机 Codex 调用或桌面协同授权即可执行，用来核实底座在线、线程状态和已归档线程 ID（纯只读，不扫描归档队列、不触发 `thread/archive`）。
  - **新建共享桌面会话（`send --cwd`）**：须已获得 Codex 桌面协同（新建桌面会话）授权；仅获准无头只读 CLI 时不走此通道。新建时必须传 `--title <简短会话名>`，通过 `thread/name/set` 在发起回合前设置桌面侧边栏标题：标题应简短直指当前任务（建议 20 个汉字 / 40 个字符以内，如“修复音频卡顿”“评审登录改动”），不要照搬提示词开头或“你现在担任 Sacha……”等角色套话（超长会被脚本折叠并截断到 60 字符，命名 RPC 报错或超时只记警告不阻断回合）。执行期间在桌面活跃可见，独占正常完成（`turn_state="completed"`）后默认执行尽力而为的**延迟 30 分钟惰性归档**（`--archive-delay`，默认 `1800` 秒，设为 `0` 时完成后立即归档）：延迟模式下先确认缓冲无其他轮次并把 `(thread_id, turn_id, archive_after)` 写入本机队列（`~/.sacha/codex-pending-archive.json`，可用 `SACHA_CODEX_ARCHIVE_QUEUE` 覆盖），后续写操作（`send` / `interrupt` / `archive` / `unarchive`）成功后顺手扫描到期条目；真正调用 `thread/archive` 前用 `thread/read` 确认线程仍为 `idle`、无运行中轮次且最新轮次仍为当初已完成的 `turn_id`（若期间用户已继续对话则自动跳过并移出队列；当前协议无服务端原子条件归档，不排除极短竞态窗口）。仅当用户明确要求永久保留在活跃列表时加 `--no-archive`。若回合失败、超时、中断、观察到外来并发输入（`merged_concurrent`）或归档前检查发现其他轮次，保持未归档；归档或入队阶段报错、超时或被中断只记 `archive_status` 与警告，不影响已完成回合的结果。
  - **向既有桌面线程发消息（`send --thread`）**：无论目标线程忙闲，都须有针对该唯一线程的明确发送授权；不得附带 `--title`（避免覆盖用户原会话名），且默认不改变其归档状态（续接本次协作新建的任务线程且希望完成后归档时显式加 `--archive`）。注意：上游 `thread/resume` 可能拒绝已归档线程，需续接已自动归档的桌面线程时，先执行 `unarchive --thread <threadId>` 再 `send --thread <threadId>`。
  - **归档与取消归档（`archive` / `unarchive`）**：用户要求查看已归档的桌面任务线程时，用 `unarchive --thread <threadId>` 恢复到桌面活跃列表（记不清 ID 时先用 `list --archived` 定位）；对用户既有活跃线程执行 `archive` 须获明确要求。
  - **只读与写入复审边界**：共享桌面会话沿用桌面底座权限而非 CLI 强制只读沙箱，用来做只读探索或评审时，要在提示词里写明只读边界并在收回后核对工作区没有越界写入；用来委派 GPT 执行写入或测试验证时，按主任务既有实施授权和[单写入者边界](../../core/invariants.md#职责与写入边界)办理（不属于 `external-agents.md` 的只读外部调用范围），收回后由主会话（Gemini）重点复审过度防御、前端品味和需求完整落地。
  - **并发与中断安全**：脚本严格按自身 `thread_id` 和 `turn_id` 过滤事件，拒绝向已查明忙碌的线程叠发，也不替桌面或其他客户端回答审批或动态工具请求；无论新建还是续接线程，只要观察到外来并发输入都标为 `merged_concurrent` 且超时绝不自动中断（未观察到外来输入时，仅对新建独占线程在超时后尝试中断）；续接线程没观察到本轮 `turn/started` 或命中既有轮次时同样标 `merged_concurrent`，`turn/start` 响应丢失则标 `turn_state="unknown"` 避免盲目重发。脚本只是纯消费者，不启停或替换桌面底座。

  ```text
  python -B <codex_app_server.py 的路径> probe
  python -B <codex_app_server.py 的路径> send --cwd <已核对的目录> --title <简短会话名> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
  python -B <codex_app_server.py 的路径> send --thread <threadId> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
  python -B <codex_app_server.py 的路径> unarchive --thread <threadId>
  ```

  新开桌面会话传 `--cwd <已核对的目录>` 与简短的 `--title <简短会话名>`（默认完成后延迟 30 分钟惰性归档，可按需加 `--archive-delay <秒>`、`--no-archive`、`--model`、`--reasoning-effort`、`--timeout <秒>`）；续接既有线程传 `--thread <threadId>`（不传 `--title`，可按需加 `--archive`）；查已归档线程用 `list --archived`，按需用 `archive` / `unarchive --thread <threadId>` 切换归档状态。

- **既有桌面线程回退通道（未启用共享底座、仅普通打开桌面时）**
  仅对用户明确指定且已授权协作的唯一活跃 Codex 桌面线程使用 [codex_queue.py](scripts/codex_queue.py)，沿用原线程的模型、权限和范围，不要同时用 `exec resume` 驱动。脚本先核对唯一 rollout 并记下完整行基线，再发一次 `codex queue`（默认传 `--resume`，唤醒失败记警告，是否收到回复以 rollout 为准；仅入队等待时加 `--no-resume`）。

  ```text
  python -B <codex_queue.py 的路径> --thread <threadId> --cwd <已核对的目录> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
  ```

  脚本只通过本地文件 IO 增量读取目标 rollout 已换行的记录，先确认消息被消费，再核对回合完成或中断（默认等 600 秒、每 1 秒读一次，可用 `--timeout`、`--poll-interval`、`--codex-home` 调整）。超时或结果未知时保留原回执，用相同的 `--thread` 和 `--codex-home` 加 `--wait-only --after-line <N>` 继续只读等待（确认 `N` 在目标回合内，优先用 `message_line`，只有确认 `baseline_line` 后首个终止事件属于目标回合才从基线续等，并结合 `turn_id` 核对归属），避免盲目重发。

- **无头只读回退通道（共享底座离线、未授权桌面协同，或要求强制只读沙箱时）**
  先用 `--version` 和 `--help` 核对当前 CLI 能力（以下参数已对照 `codex-cli 0.172.0`），再用 [codex_exec.py](scripts/codex_exec.py) 新开无头只读会话。在 UTF-8 提示文件里写明 Explore 或 Reviewer 角色、获准材料和所需证据。脚本以 `codex exec --sandbox read-only --json` 和标准输入运行，通过 `SACHA_CODEX_EXECUTABLE` 可指定绝对路径（支持 Windows `.exe` 和标准 npm `.cmd` shim，缺省从 PATH 查找）。

  ```text
  python -B <codex_exec.py 的路径> --cwd <已核对的目录> --prompt-file <UTF-8 文件> --result-file <新 JSON 回执>
  ```

  可按需传 `--model`、`--reasoning-effort`、`--skip-git-repo-check` 或 `--timeout <秒>`。连续质询或复评满足[复用条件](../../internal/manager/WORKFLOW.md#工作单元与就绪)时，用 `--resume-result <上一次成功回执>` 续接原会话（只传新增材料），脚本用回执中的 `session_id` 调用 `codex exec --sandbox read-only resume` 并沿用原目录、模型和强度（显式传参可覆盖，缺省由 CLI 用本机设置）。

### 4.3 本机 OMP ACP 与 CBC ACP

按[选路共用原则](../external-agents.md#选路共用原则)获准启用 OMP 或 CBC 时：OMP 使用 [omp_acp.py](../../scripts/omp_acp.py)（按 [OMP 配置说明](../external-agents.md#3-ompoh-my-pi-acp)准备仓库外隔离工作目录与获准源目录，默认沿用本机模型与思考强度）；CBC 使用 [cbc_acp.py](../../scripts/cbc_acp.py)（按 [CBC 配置说明](../external-agents.md#4-cbccodebuddy-code-acp显式指定保留)准备隔离目录、CLI 登录和模型）。脑暴或 Grill 传 `--agent sacha-explorer`，评审传 `--agent sacha-reviewer`，材料、续接和回执遵循[共用调用约定](../external-agents.md#1-调用和续接)。

## 5. 独立用户会话：迁移、后续规划与反馈

### 5.1 本机接口与身份

通过本机 Connect HTTP+JSON `ConversationService` 管理独立用户会话：

```text
POST http://$ANTIGRAVITY_LS_ADDRESS/product.v1.ConversationService/<Method>
Content-Type: application/json
Connect-Protocol-Version: 1
x-antigravity-csrf-token: $ANTIGRAVITY_CSRF_TOKEN
```

当前会话 ID、项目 ID 和应用数据目录分别来自环境变量 `ANTIGRAVITY_CONVERSATION_ID`、`ANTIGRAVITY_PROJECT_ID` 和 `ANTIGRAVITY_APP_DATA_DIR`（不要把 CSRF token 写入日志、工作记录或交接正文）。没有活跃工作区时，`ANTIGRAVITY_PROJECT_ID` 的值是哨兵字符串 `outside-of-project`——只有原授权明确涵盖无项目会话时，才在 `CreateConversation` 中省略 `projectId`（绝不能把这个哨兵原样传进去，也不能把项目内迁移静默降级为无项目会话）。调用后必须核对 HTTP 状态、Connect 错误和返回身份，不能只凭请求已发出认定成功。

| RPC | 用途与边界 |
| --- | --- |
| `ListConversations` | 查询候选独立会话，按项目和目标核对，不单凭同名匹配 |
| `GetConversation` | 读取唯一候选及 `state.runState`，核对身份、运行状态和实际结果 |
| `CreateConversation` | 可传 `projectId`、`title`、`tags`、`model`、`prompt`，成功后取 `conversation.id`；须有针对该目标的创建授权 |
| `UpdateConversation` | 按声明更新获准的会话信息；**不能**向已有顶层独立会话追加新消息 |
| `DeleteConversation` | 仅在明确删除授权下使用，不作为恢复或去重的默认手段 |

`model` 只在用户明确指定且当前 RPC 支持时传入；筛选、分页及其他字段以当前接口声明为准。

### 5.2 唯一目标与交接

按[执行任务迁移](../../internal/manager/WORKFLOW.md#执行任务迁移)或[反馈移交](../../internal/manager/WORKFLOW.md#反馈移交)查找并核对唯一目标：已知引用时先 `GetConversation`，否则 `ListConversations` 并排除当前会话及不匹配项目（查询失败或列表不完整不等于“没有匹配”）。

先用 `GetConversation` 和已有交付记录核对去重：对同一已完成的迁移，直接返回原 `conversation://` 引用；对同一反馈标识、已终止且内容完全一致的目标，返回 `no_op` 和原引用。这两种情况无需追加消息，也不报发送能力缺口。

**当前没有向已有顶层独立会话追加新消息的 RPC。** 只有当匹配到的既有目标确实需要接收新交接内容时，才报告“无法向已有顶层会话追加消息”的能力缺口，并给出其 `conversation://` 引用和可复制的交接文本；不要拿 `UpdateConversation` 或另建副本当作已送达。未完成接管前责任留在来源任务，已接管后责任不再退回来源。

确认没有匹配目标且已有创建授权时，用 `CreateConversation` 新建唯一目标：

- **执行迁移**：初始 `prompt` 附已批准 Spec 和记录路径、目标、范围、已有决定、写入与外部动作授权、当前结果、必要验证及接手要求。
- **Roadmap 后续规划**：`prompt` 明确写“使用 Sacha Planner”，附唯一路线图路径、候选 Spec 目标、已确认决定、未决项和只读边界（路线图写入授权不继承为新任务的实施授权）。
- **独立评审**：`prompt` 明确写“使用 Sacha Reviewer”，附评审对象、原始目标与决定、适用规则、基线、原始证据及返回要求，创建后仍须取得实际评审结论。
- **插件反馈**：附已核实问题、原始证据、来源与处理目标，不重复投递。

拿到 `conversation.id` 后向用户交付 `[任务](conversation://<id>)`，再按需要用 `GetConversation` 的 `state.runState` 和实际内容核对启动、接收与结果（创建回执不等于目标已接管或已完成）。创建失败或状态不明时先查是否已建出该目标，不盲目重建，也不为了绕过已有目标的发送缺口去建第二个任务。缺少本机地址、凭据、查询能力或创建授权时，保留已完成工作、目标引用和交接内容，只暂停对应迁移，不改全局配置。

## 6. 证据

按本次声明选择直接证据，不展开未触发的验证矩阵：

- **插件加载与技能发现**：以宿主加载结果（`LanguageServerService/GetAllPlugins`，使用 `x-codeium-csrf-token` 请求头，注意与第 5 节 `ConversationService` 的 `x-antigravity-csrf-token` 区分）、实际插件路径和技能目录为准。
- **会话轨迹与后台任务**：会话轨迹位于 `<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`（`<appDataDir>` 优先取 `ANTIGRAVITY_APP_DATA_DIR`）；其中大字段会被截断（带 `truncated_fields`）且参数带额外转义引号，查完整参数或输出时读取同目录 `transcript_full.jsonl`。后台命令停写以 `manage_task(list/kill)` 终态和实际工作区状态为准。
- **跨模型本机 Codex CLI**：保存 [codex_exec.py](scripts/codex_exec.py) 完整 JSON 回执，核对 `session_id`、`turn_state`、`process_exit_code`、`last_message`、`usage`、错误和警告；需要核对实际模型或强度时查看回执来源（来自 CLI 事件或显式配置，字段为空表示未记录），查原始轨迹时按会话 ID 只读查 `rollout-*.jsonl`。
- **Codex 桌面会话协同**：走共享底座时保存 [codex_app_server.py](scripts/codex_app_server.py) 回执，核对 `endpoint`、`endpoint_source`、`thread_id`、`turn_id`、`turn_state`、`last_message`、警告和错误；`send` 另核对 `title`（新建会话传入 `--title` 并设置成功时记录实际标题，未传或失败时为 `null`）、`archive_status`（`not_requested` / `skipped` / `scheduled` / `succeeded` / `rejected` / `unknown`）、`archive_after`（延迟归档排期成功时记录到期 Unix 时间戳，其余为 `null`）与 `archived`（立即归档 `succeeded` 或 `unknown` 且收到 `thread/archived` 通知时为 `true`，其余未执行或未确认时为 `null`）；走队列回退时保存 [codex_queue.py](scripts/codex_queue.py) 回执，以 `thread_id`、`rollout_path`、`baseline_line`、`last_line` 复核记录范围，以 `message_seen` 和 `message_line` 核对消息消费，已排队时按可用记录核对 `queued_message_id` 与唤醒警告，实际结果以 `turn_state`、`turn_id`、`last_message` 或中断原因核对（仅等待模式只证明观察到终止事件）。
- **跨模型本机 OMP / CBC ACP**：核对回执的 `sessionId`、`confirmed_model`（OMP 含 `confirmed_thinking`）、`turn_state`、`stop_reason`、`process_exit_code`、`usage` / `usage_updates` 及实际回复。
- **实际改动与独立会话**：代码改动以 `cprobe` / VCS 差异、文件回读和原始验证为准；迁移、后续规划与反馈分别记录目标身份、创建或查询结果、`state.runState`、可读接收内容和实际结果，无法向既有会话追加消息时明确说明缺口。

回执保存失败按[保存回执](../external-agents.md#保存回执)处理，主会话进度展示按[结果与证据](../external-agents.md#5-结果与证据)处理。源码与本地测试只证明映射和结构成立，宿主实际行为须有目标 Antigravity 的真实运行轨迹支撑。
