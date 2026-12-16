# 外部 Agent 共用调用说明

Codex 和 Antigravity 主任务按本文准备外部只读探索、独立评审和续接。具体候选顺序、本地工具和回退路线见当前宿主适配器。

## 选路共用原则

调用前按[共同规则](../core/invariants.md)核对本次已获准的服务、资料范围、目标、动作、额度和费用；用户指定了服务时按其指定执行。只需一路外部意见时只用一个服务；外部额度紧张时，优先把额度留给重要方案质询、方案评审和高风险结果评审。

### 模型特性与优先级

以下经验只供主任务选路，用当前任务的实际表现校正，不把模型评价、预期缺陷或其他评审者的判断写入首轮请求。

- Gemini 可优先做发散、替代路线与交互方向核对，Opus 可优先看整体设计、精简和需求覆盖。OMP、CBC 是客户端，不能据此推定实际运行 Opus。
- GPT 可重点核对状态变化、并发、入口与真实证据。不同版本的取舍由[Codex 适配器](codex/runtime-adapter.md#3-子代理类型模型与推理强度)维护。所有模型都需检查新增机制的必要性，也允许确认原方案成立。
- **严格优先级**：日常主力在 **Gemini 与 GPT 之间优先互配**（Codex 主任务优先调 Gemini，Antigravity 主任务优先调本机 Codex）；**OMP 严格仅用于 L2 双模型评审或用户手动指定**（主力不可用时不自动降级到 OMP），CBC 仅用于用户明确指定。

具体场景配合方式：

- **脑暴（Brainstorm）**：自动选型优先用主力异构 Agent（Gemini / GPT）提供不同视角；普通调查主任务自己做即可。
- **重要方案质询（Grill）**：主任务与外部 Agent 用不同模型各自独立找遗漏、核对依据，并排查可精简的多余设计；有影响判断的分歧时互转证据并在原会话核实。证据和分歧按 [Explore](../skills/explore/SKILL.md#工作与交付) 处理，只拿到一路时如实说明覆盖情况。
- **方案评审与 L1 结果评审**：按[进入评审](../skills/reviewer/SKILL.md#进入评审)启动，优先选主力异构外部 Reviewer（Codex 优先 Gemini，Antigravity 优先本机 Codex），给出具体核查任务，不预设结论。
- **L2 双模型结果评审**：两路 Reviewer 异构且互相独立，对同一最终基线各自首轮取证。Gemini / Opus 侧重设计精简、界面可用性与需求完整，GPT 侧重边界、并发、失败路径与测试实证，两路各自仍须覆盖全部评审底线。对照实际型号与参与历史，只有客户端名、请求型号或两个会话 ID 都不足以证明异构。重复、未知或缺少一路时暂停验收并报告缺口。核对方式见[基线与证据](../skills/reviewer/SKILL.md#基线与证据)。

## 1. 调用和续接

按[派发条件](../internal/manager/WORKFLOW.md#派发等待与停写)准备获准材料。首次调用先核实角色、模型、工具和规则来源，把提示词写入 UTF-8 文件。带副作用的验证由主任务按原授权另行安排。

初评时按[基线与证据](../skills/reviewer/SKILL.md#基线与证据)提供目标目录、相关文件绝对路径和重点行号。涉及新界面或主要前端视觉、交互变化时，方案评审提供设计与界面草稿，结果评审提供实际渲染截图或关键帧及样式、组件代码路径。当前 ACP 提示只传文本，给出路径不证明对方能看到图片。核对 Reviewer 能否读取本阶段所需的图像，缺少必要证据时按上述规则处理。

审查变更集时，小体量完整差异（几百行以内）直接内联进 `--prompt-file` 减少首轮往返，大差异写入临时文件供按需读取。指导 Reviewer 先读全差异、新增文件正文与测试断言，再按需定点查调用方，避免漫无边界扫描无关目录。

对同一对象连续质询、复评，或对 OMP 超时/主动取消且干净收尾的会话继续评审时，满足[复用条件](../internal/manager/WORKFLOW.md#工作单元与就绪)即沿用原服务和原会话：通过 `--resume-result <上一次可续接回执 JSON>` 续接，新输入只放新增材料或续评指令，同时保留仍有效的规则、资料和证据。复评核对当前基线、直接影响和失效证据，按需附上相关 diff。需要全新的独立评审时另开会话，按初评方式准备材料。

### ACP 客户端

```text
python -B <客户端> --cwd <工作目录> --read-dir <获准源目录> --agent <角色名> --prompt-file <UTF-8 输入路径> --result-file <新回执的绝对路径>
```

探索传 `sacha-explorer`，评审传 `sacha-reviewer`。`--read-dir` 可重复传入，由客户端映射为服务的 `--add-dir`，解析后的目录记录在 `invocation.read_dirs`。省略 `--prompt-file` 可在不消耗模型的情况下核对会话和配置，成功返回 `session_ready`。续接沿用原工作目录、角色和已确认型号，并重新传入仍获准的源目录。OMP 和 CBC 使用下文对应的客户端。

### 保存回执

每轮调用建议指定新的 `--result-file`（父目录须已存在）。客户端在调用前拒绝已有目标，保存时以原子方式写出完整 UTF-8 JSON，防止覆盖并发产生的文件；stdout 也会同时输出完整回执。如果省略了 `--result-file`，调用结束后要立即保存完整 stdout 回执，供核对会话、配置、回合和进程状态。

回执预检或保存失败时退出码为 `4`：预检失败不会发起调用（`turn_state` 为 `not_sent`）；调用后保存失败时，stderr 报错、stdout 保留原回合结果，确认回合已完成时直接从 stdout 另存回执，避免重复评审。正常结束、可捕获错误和受控中断都会按实际结果保存，但外层强杀 Python 进程可能导致回执缺失。

## 2. 失败和恢复

只要求一位独立评审者且未指定服务、型号或异构视角时，可在已有授权下用宿主支持的独立路线，说明实际覆盖。参与设计或实现的主任务不能补位。缺少必需评审时可展示明确标记的未评审草稿，继续无关工作，不得据此批准实施或认定评审通过。重要 Grill 缺一路只能报告已获得的意见与缺口。

- 自动选型时，如果主力外部服务未配置、登录失效、无法确认角色或模型，或确认额度不足，按[选路共用原则](#选路共用原则)不自动改派 OMP 或 CBC，按当前宿主适配器回退到本地路线，或暂停并报告缺口。如果进程已经启动，在停止或改派前先核对直接错误和原进程退出证据。
- 用户明确指定的服务或型号不可用时，暂停依赖该结果的工作并说明恢复条件；登录失效时请用户通过对应官方 CLI 重新登录。L2 覆盖不足按[选路共用原则](#选路共用原则)处理。改派时保留原标识、错误和替代结果。双路评审中一路失败或超时时，先按本节恢复该路，不以另一路连续复评代替其覆盖。
- 用 `--timeout <秒>` 限制单回合等待（OMP 和 CBC 默认均为 `600` 秒），外层命令另留出取消和回收进程的时间。ACP 客户端运行超过 60 秒后会定时向 `stderr` 输出进度心跳（`elapsed`/`silence`/`tools`），外层可在 300 秒左右查看日志判断是在持续工作还是已长期静默卡死，再决定继续等待或提前取消。主动取消时向原命令会话发送 Ctrl+C。遇到超时、断线或状态不明，保留回执和会话标识，先核对 `turn_state`、`process_exit_code`、`stop_reason`、`timing`（`elapsed_seconds`、`max_silence_seconds`、`last_silence_seconds`，用于区分上游长尾等待与多轮工具/思考耗时）和实际输出，再决定续接还是改派；权限拒绝和不支持的回调看 `requests`。OMP 超时或主动取消且干净收尾（`turn_state="terminal"`、`stop_reason="cancelled"`、`process_exit_code=0`）时，优先用 `--resume-result` 续接已读上下文（可按需扩宽 `--read-dir` 或调低 `--thinking`），不必从头重读。

## 3. OMP：Oh My Pi ACP

使用 [omp_acp.py](../scripts/omp_acp.py) 调用本机已配置好模型的 Oh My Pi（`omp`）CLI。`--cwd` 可直接传目标项目目录（如需跨目录查阅，可另附重复的 `--read-dir`）。

客户端以 `omp --mode=acp` 启动，只开放 `read,grep,glob`，关闭自动扩展、技能、规则、上下文文件、LSP、PTY 和在线辅助服务。角色提示词从插件内置的 `sacha-explorer` / `sacha-reviewer` 模板提取并经 `--append-system-prompt` 注入；正文发送前附加固定非斜杠前缀，避免触发 OMP 内置斜杠命令；不传 `--session-dir`，沿用 OMP 默认会话存储以支持跨进程 `session/resume`。对目标 Git 工作区在回合前后自动核对 `HEAD` 与文件快照，发现只读期间有改动会在回执中记入 `readonly_violations` 并以非零退出；正常收尾或遇到鉴权失败时在 `next_action` 给出简短下一步提示。省略 `--prompt-file` 可零模型消耗执行一次 `session_ready` 握手，核对当前生效的 `confirmed_model` 和 `confirmed_thinking`。

- **模型选择顺序**：显式 `--model <OMP 模型 ID>` → 续接回执中的 `confirmed_model` → 环境变量 `SACHA_OMP_MODEL` → 本机私有配置的 `model`；均未指定时沿用 OMP 默认模型，从 `configOptions` 核实后写入 `confirmed_model`。续接回执缺少 `confirmed_model` 时必须显式传 `--model`。
- **思考强度选择顺序**：显式 `--thinking <级别>` → 续接回执中的 `confirmed_thinking` → 环境变量 `SACHA_OMP_THINKING` → 本机私有配置的 `thinking`；均未指定时沿用 OMP 默认思考强度并回写 `confirmed_thinking`（服务公布选项时须确认非空值，续接缺少该字段时须显式传 `--thinking`）。默认 `--timeout` 为 `600` 秒；降低耗时应靠内联小 diff + 标重点行号 + 按需选用 `--thinking medium` / `low`。
- **续接与超时恢复**：除 `session_ready` / `completed` 回执外，超时或主动取消且干净收尾的回执（`status="incomplete"`、`turn_state="terminal"`、`stop_reason="cancelled"`、`process_exit_code=0` 且无 `forced_shutdown`）也可通过 `--resume-result` 续接，避免丢弃已读上下文。

如需覆盖默认模型、思考强度或可执行入口，可在宿主中立的用户级 `~/.sacha/omp.json` 配置，或将 `SACHA_OMP_CONFIG` 设为现有配置文件的绝对路径（放在源码和插件缓存之外）。配置只接受非空的 `model`、`thinking`、`entry` 字符串，不存凭据：

```json
{
  "model": "<provider/model>",
  "thinking": "high",
  "entry": "C:/Users/<user>/AppData/Local/omp/omp.exe"
}
```

入口查找顺序：环境变量 `SACHA_OMP_ENTRY` → 私有配置 `entry` → PATH 中的 `omp` → Windows 下回退检查 `%LOCALAPPDATA%\omp\omp.exe`。显式入口须为原生可执行文件、Bun `.cmd` shim 或 Bun 脚本（`.ts`/`.js`/`.cjs`/`.mjs`）的绝对路径，`.cmd` shim 按无 Shell 方式解析并由 `bun` 启动。

回执只记录续接和取证必需的实际模型、思考强度、获准目录、启动路径、用量和服务返回内容；私有配置和含本机信息的回执保存在仓库外。通过 `stop_reason`、`process_exit_code`、`usage` 和 `usage_updates` 核对回合与进程结果。

## 4. CBC：CodeBuddy Code ACP（显式指定保留）

仅在用户明确指定 CBC 时使用 [cbc_acp.py](../scripts/cbc_acp.py) 和本机已登录的 CodeBuddy CLI。`--cwd` 可直接传目标项目目录（脚本始终在系统临时目录放置 `.codebuddy/agents/<role>.md` 并把项目目录挂入 `--add-dir`，不污染项目工作区；因进程实际运行 CWD 为该临时目录，提示词内引用的目标文件须传绝对路径）。

客户端以 `codebuddy --acp` 启动，在 `--permission-mode dontAsk` 下开放 `Read,Glob,Grep,Bash` 工具（通过角色提示词软约束 `Bash` 仅用于只读批量检索，如脚本批量读多文件有界行段或未内联差异时按需查 `git diff`/`svn diff`，严禁写 `/tmp` 等任何临时文件，减少串行轮次并避免 Prompt Cache 失效）。不要用 `cbc --print` 替代 ACP 会话调用。对目标 Git 工作区在回合前后自动核对 `HEAD` 与文件快照，发现只读期间有改动会记入 `readonly_violations` 并以非零退出（同一 Git 仓库正有另一独立会话并发写入时，可对目标评审文件建立独立只读快照目录作为 `--cwd`，避免其他会话的写入误触快照告警）；鉴权失败时在 `next_action` 提示执行 `codebuddy login` 且不要原地连续重试。

- **模型选择顺序**：显式 `--model <CBC 模型 ID>` → 续接回执中的 `confirmed_model` → 环境变量 `SACHA_CBC_MODEL` → 本机私有配置的 `model`。没有可用模型时在启动 CLI 前报错；续接回执缺少 `confirmed_model` 时须显式传 `--model`。
- **思考强度与软超时收口**：显式 `--thinking <级别>` → 续接回执中的 `confirmed_thinking` → 环境变量 `SACHA_CBC_THINKING` → 本机私有配置的 `thinking`；新会话均未指定且服务支持 `medium` 时默认 `medium`，实际档位回写 `confirmed_thinking`。默认 `--timeout` 为 `600` 秒；未显式传 `--wrapup-timeout` 时常规档默认 `90` 秒、`high`/`xhigh`/`max` 高思考档默认 `180` 秒（显式传 `0` 关闭），并在 `--timeout >= 120` 时按档位比例上限（常规 `25%`、高思考档 `40%`，保底 `30` 秒）预留 `min(wrapup_timeout, max(30, timeout * ratio))` 给收口阶段。探索触达软超时后，以完全相同的工具集与思考档位重启进程 `session/resume`（保持 Prompt Cache 命中）并发送禁调工具的立即收口指令，回执记 `wrapup_triggered: true`；需要深度核查时可显式提升到 `--thinking high`。

如需省略 `--model` 或设置默认思考强度，在宿主中立的用户级 `~/.sacha/cbc.json` 或 `SACHA_CBC_CONFIG` 指定的绝对路径（仓库与插件缓存外）中配置（PATH 已有 `codebuddy` 时可省略 `entry`）：

```json
{
  "model": "<本机模型 ID>",
  "thinking": "medium",
  "entry": "C:/Tools/codebuddy/cli.js"
}
```

配置只接受非空的 `model`、`thinking`、`entry` 字符串，认证复用官方 CLI 已有登录。入口查找顺序：`SACHA_CBC_ENTRY` → 私有配置 `entry` → PATH 中的 `codebuddy`。显式入口须为原生可执行文件、Node.js 入口的绝对路径或 npm `.cmd` shim（只解析基于 `%dp0%` / `%~dp0` 的单一 `.js`/`.cjs`/`.mjs` 或 Node shebang 脚本并直接用 Node.js 启动；无法解析时直接配真实入口）。

回执只保存续接和取证必需的实际模型、启动路径及服务返回内容，保存在仓库外。`forced_shutdown` 表示客户端关闭标准输入后回收了仍在运行的进程；结合 `stop_reason` 和 `process_exit_code` 核对结果。

## 5. 结果与证据

OMP 和 CBC 的 `readonly_check` 只反映 Git 快照中的净变化。`passed` 表示所有目标均完成核对且未检测到变化，`failed` 表示检测到改动，`unverified` 表示缺少完整快照，`not_requested` 表示没有发送任务。必须强制只读时，应选择具有相应限制的已授权通道。

Gemini、OMP 和 CBC 只采信本轮会话的配置更新。模型或推理档位在执行中改变或丢失时，即使随后恢复，客户端也会撤销受影响的确认值并返回错误。保留回复供排查，不计入异构覆盖，不用失败回执续接。

主任务核实回复并保留每次初评、复评的实际模型、核心意见、裁决与原始回执引用。按[交互规则](../core/interaction.md#1-信息顺序与可见性)汇总进度。发生模型错配、覆盖不足或费用变化时及时说明，避免按错误前提继续。

## 6. 派发组织策略（并行分路与靶子聚焦）

- **并行分工**：按[工作单元与就绪](../internal/manager/WORKFLOW.md#工作单元与就绪)判断。相互独立的子系统或对立设计路线可分开调查，共同判断留给主任务。分段检查不能拼成两次覆盖完整基线的 L2 评审。
- **边界清或防盲区 → 给靶子**：审敏感逻辑（锁顺序、资源生命周期、协议对齐）时，先列关键前提的**断言表（Claim Sheet）**让对方定向证伪；做设计且硬边界明确时，先给**约束表（Constraint Sheet）**让对方跳过泛读直奔可行解。对陌生模块边界尚不明朗时不硬写靶子，以免带偏审查视角。
- **组合兜底**：大改动或复杂设计可叠加「靶子聚焦 + 并行分路」，CBC 侧配合两阶段软超时收口避免超时空回。

ACP 回执的 `usage_updates` 按接收顺序保留本轮 `session/prompt` 的原始用量更新（含缓存、积分和扩展字段，加载历史时的回放不计入本轮）；如果服务在回合结束时返回 `usage`，同步记入回执的 `usage` 字段。这些更新可能是累计快照，不要逐条相加；缓存命中以服务用量为准，字段缺失或空列表代表未知，上下文占用、累计输入量和计费用量分别核对。
