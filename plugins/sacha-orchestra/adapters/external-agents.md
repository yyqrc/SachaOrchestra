# 外部 Agent 共用调用说明

Codex 和 Antigravity 主任务按本文准备外部只读探索、独立评审和续接。具体候选顺序、本地工具和回退路线见当前宿主适配器。

## 选路共用原则

调用前按[共同规则](../core/invariants.md)核对本次已获准的服务、资料范围、目标、动作、额度和费用；用户指定了服务时按其指定执行。只需一路外部意见时只用一个服务；外部额度紧张时，优先把额度留给重要方案质询、方案评审和高风险结果评审。

### 模型特性与优先级

- **Gemini**：偏向规划收敛、前端/界面设计方向与品味把关，以及方案和结果评审（擅长做减法、驳回过度复杂化）；但自己执行实现时容易偏大胆，需要补强边界、失败路径与实证核验。
- **GPT（Codex）**：偏向执行、测试、实证验收，以及通过只读评审排查 Gemini 实现时可能漏掉的边界、契约、并发或测试疏漏；但性格偏谨慎，规划与实现时容易写出过度防御或过度复杂化的设计与代码，前端界面也容易偏保守堆砌。
- **OMP / CBC（Opus）**：偏向独立评审（方案与结果评审，重点把关设计必要性、驳回过度防御、审查前端设计品味并逐条核对需求完整落地）。
- **严格优先级**：日常主力在 **Gemini 与 GPT 之间优先互配**（Codex 主任务优先调 Gemini，Antigravity 主任务优先调本机 Codex）；**OMP 严格仅用于 L2 双模型评审或用户手动指定**（主力不可用时不自动降级到 OMP），CBC 仅用于用户明确指定。

具体场景配合方式：

- **脑暴（Brainstorm）**：自动选型时优先让主力异构 Agent（Gemini / GPT）提供不同视角；普通调查由主任务自己做即可。
- **重要方案质询（Grill）**：主任务与外部 Agent 使用不同模型，各自独立找遗漏、核对依据，并主动排查可精简的过度防御和前端设计风险。默认互转一轮会改变结论的观点，外部一路满足续接条件时在原会话反查依据；证据和分歧按 [Explore](../skills/explore/SKILL.md#工作与交付) 处理，只拿到一路时如实交付并说明覆盖情况。
- **方案评审与 L1 结果评审**：按[进入评审](../skills/reviewer/SKILL.md#进入评审)启动，优先选主力异构外部 Reviewer（Codex 优先 Gemini，Antigravity 优先本机 Codex），提供获准读取的路径、当前基线和原始材料。审查 GPT 产物时，由 Gemini / Opus 重点把关设计必要性、驳回无依据过度防御、审查前端设计品味并逐条核对需求完整度；由 GPT 担任只读 Reviewer 排查 Gemini 实现疏漏时，须以当前需求或真实可达风险为据，不借评审要求新增无依据防御。
- **L2 双模型结果评审**：两路 Reviewer 使用不同模型且互相独立，对同一最终基线各自完成首轮取证并发挥互补侧重——Gemini / Opus 侧重设计精简、反过度防御、前端设计品味与需求语义完整，GPT 侧重边界/并发/失败路径与测试实证（两路各自仍须覆盖全部评审底线）。缺少一路时暂停验收并报告缺口；核对方式见[基线与证据](../skills/reviewer/SKILL.md#基线与证据)。

## 1. 调用和续接

按[派发条件](../internal/manager/WORKFLOW.md#派发等待与停写)准备获准材料。首次调用先核实角色、模型、工具和规则来源，把提示词写入 UTF-8 文件。带副作用的验证由主任务按原授权另行安排。

初评时按[基线与证据](../skills/reviewer/SKILL.md#基线与证据)提供获准读取的目录、源文件绝对路径和重点区段行号。`--read-dir` 应一步到位挂全当前任务所属的**代码源码根**（排除美术、Prefab、打包产物、历史归档或无关大夹具目录），不要为了防超时把代码目录剪成零碎叶子子目录，避免 Reviewer 核查底层基类、相邻配置或跨模块调用方时撞守卫留盲区、被迫多轮补挂返工。控制耗时靠材料组织而非剪权限：小体量完整差异（例如几百行以内）优先直接内联进 `--prompt-file` 减少首轮往返，大差异放进隔离工作目录（必要时按模块拆分）；同时在提示词里标明改动文件绝对路径、重点行号及定点符号核查要求，指导 Reviewer 先读全差异、新增文件正文、测试断言与重点区段，再按需对直接调用方和相邻规则定点 `grep`/补读，避免整文件通读无关大段代码或对非代码大目录无边界扫描。涉及新界面或主要前端视觉/交互变化的结果评审时，把实际渲染截图或关键帧连同样式、组件路径一起放入获准目录；缺少画面或无法看图时按[基线与证据](../skills/reviewer/SKILL.md#基线与证据)处理。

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

- 自动选型时，如果主力外部服务未配置、登录失效、无法确认角色或模型，或确认额度不足，按[选路共用原则](#选路共用原则)不自动改派 OMP 或 CBC，按当前宿主适配器回退到本地路线，或暂停并报告缺口。如果进程已经启动，在停止或改派前先核对直接错误和原进程退出证据。
- 用户明确指定的服务或型号不可用时，暂停依赖该结果的工作并说明恢复条件；登录失效时请用户通过对应官方 CLI 重新登录。L2 覆盖不足按[选路共用原则](#选路共用原则)处理。改派时保留原标识、错误和替代结果。双路评审中一路失败或超时时，先按本节恢复该路，不以另一路连续复评代替其覆盖。
- 用 `--timeout <秒>` 限制单回合等待（OMP 和 CBC 默认均为 `600` 秒），外层命令另留出取消和回收进程的时间。ACP 客户端运行超过 60 秒后会定时向 `stderr` 输出进度心跳（`elapsed`/`silence`/`tools`），外层可在 300 秒左右查看日志判断是在持续工作还是已长期静默卡死，再决定继续等待或提前取消。主动取消时向原命令会话发送 Ctrl+C。遇到超时、断线或状态不明，保留回执和会话标识，先核对 `turn_state`、`process_exit_code`、`stop_reason`、`timing`（`elapsed_seconds`、`max_silence_seconds`、`last_silence_seconds`，用于区分上游长尾等待与多轮工具/思考耗时）和实际输出，再决定续接还是改派；权限拒绝和不支持的回调看 `requests`。OMP 超时或主动取消且干净收尾（`turn_state="terminal"`、`stop_reason="cancelled"`、`process_exit_code=0`）时，优先用 `--resume-result` 续接已读上下文（可按需扩宽 `--read-dir` 或调低 `--thinking`），不必从头重读。

## 3. OMP：Oh My Pi ACP

使用 [omp_acp.py](../scripts/omp_acp.py) 调用本机已配置好模型的 Oh My Pi（`omp`）CLI。每个角色会话的工作目录必须放在仓库外，用来隔离进程工作目录与获准输入，不在工作目录里写角色配置文件。

客户端以 `omp --mode=acp` 启动，只开放 `read,grep,glob`，关闭自动扩展、技能、规则、上下文文件、LSP、PTY 和在线辅助服务，并通过 `--trusted-extension` 强制加载随插件分发的 [omp_readonly_guard.mjs](../scripts/omp_readonly_guard.mjs)（该参数未列于 `omp --help`，已在 `omp 19.4.1` 实测并由 CLI 契约测试核验其缺文件即硬失败；守卫缺失或加载失败时会话创建直接失败，`turn_state` 保持 `not_sent`）。守卫在 `tool_call` 阶段按 `cwd` 和 `--read-dir`（映射为重复的 `--add-dir`）用真实规范路径拦截越界路径、不存在目标的模糊解析、复合/多目标路径语法、符号链接逃逸、UNC/设备路径、URL/URI 和非只读工具。角色提示词从插件内置的 `sacha-explorer` / `sacha-reviewer` 模板提取并经 `--append-system-prompt` 注入；正文发送前附加固定非斜杠前缀，避免触发 OMP 内置斜杠命令；不传 `--session-dir`，沿用 OMP 默认会话存储以支持跨进程 `session/resume`。省略 `--prompt-file` 可零模型消耗执行一次 `session_ready` 握手，核对当前生效的 `confirmed_model`、`confirmed_thinking` 和只读守卫加载。

子进程只接收运行必需的最小白名单环境变量和 OMP 配置位置，不继承父进程的模型 API Key，确保 `auth: "local-config"` 严格复用 OMP 本机配置（`~/.omp`）。

- **模型选择顺序**：显式 `--model <OMP 模型 ID>` → 续接回执中的 `confirmed_model` → 环境变量 `SACHA_OMP_MODEL` → 本机私有配置的 `model`；均未指定时沿用 OMP 默认模型，从 `configOptions` 核实后写入 `confirmed_model`。续接回执缺少 `confirmed_model` 时必须显式传 `--model`。
- **思考强度选择顺序**：显式 `--thinking <级别>` → 续接回执中的 `confirmed_thinking` → 环境变量 `SACHA_OMP_THINKING` → 本机私有配置的 `thinking`；均未指定时沿用 OMP 默认思考强度并回写 `confirmed_thinking`（服务公布选项时须确认非空值，续接缺少该字段时须显式传 `--thinking`）。默认 `--timeout` 为 `600` 秒；降低耗时应靠挂全代码源码根（排除资源/归档/无关大目录）+ 内联小 diff + 标重点行号 + 按需选用 `--thinking medium` / `low`，而非剪碎 `--read-dir`。
- **续接与超时恢复**：除 `session_ready` / `completed` 回执外，超时或主动取消且干净收尾的回执（`status="incomplete"`、`turn_state="terminal"`、`stop_reason="cancelled"`、`process_exit_code=0` 且无 `forced_shutdown`）也可通过 `--resume-result` 续接，避免丢弃已读上下文。续接同时校验 `session.read_dirs`：允许保持或扩宽 `--read-dir`，删减上一轮已获准目录时会拒绝恢复旧会话。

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

仅在用户明确指定 CBC 时使用 [cbc_acp.py](../scripts/cbc_acp.py) 和本机已登录的 CodeBuddy CLI。每个角色会话的工作目录必须放在仓库外，用来保存获准输入和生成的角色配置，确认角色和模型后再发送。

客户端以 `codebuddy --acp` 启动，只开放 `Read/Glob/Grep`，把多个源目录合并到一个 `--add-dir` 参数中，并在 `--permission-mode dontAsk` 下为隔离 `cwd` 和不含 glob/规则元字符的字面 `--read-dir` 生成 `Read(<root>)` 与 `Read(<root>/**)` 白名单（同时覆盖目录根搜索与子文件读取）。不要用 `cbc --print` 替代 ACP 会话调用。注意：CodeBuddy `2.188.x` 的权限匹配是大小写不敏感的 `minimatch`，且 `Read` 别名会同时放行 `Glob`/`Grep`（Windows 下搜索默认跟随链接）；因此 CBC 仅限用户显式指定且信任目标目录无越界链接时使用，需要强只读路径隔离时应使用自带 `omp_readonly_guard.mjs` 守卫的 OMP。

- **模型选择顺序**：显式 `--model <CBC 模型 ID>` → 续接回执中的 `confirmed_model` → 环境变量 `SACHA_CBC_MODEL` → 本机私有配置的 `model`。没有可用模型时在启动 CLI 前报错；续接回执缺少 `confirmed_model` 时须显式传 `--model`。
- **思考强度选择顺序**：显式 `--thinking <级别>` → 续接回执中的 `confirmed_thinking` → 环境变量 `SACHA_CBC_THINKING` → 本机私有配置的 `thinking`；新会话均未指定且服务支持 `high` 时默认 `high`，实际档位回写 `confirmed_thinking`。默认 `--timeout` 为 `600` 秒；超时产生的 `incomplete` 回执不可续接，需重开会话只复核差异，多轮复评或查精简时可按需降到 `--thinking medium`。

如需省略 `--model` 或设置默认思考强度，在宿主中立的用户级 `~/.sacha/cbc.json` 或 `SACHA_CBC_CONFIG` 指定的绝对路径（仓库与插件缓存外）中配置（PATH 已有 `codebuddy` 时可省略 `entry`）：

```json
{
  "model": "<本机模型 ID>",
  "thinking": "high",
  "entry": "C:/Tools/codebuddy/cli.js"
}
```

配置只接受非空的 `model`、`thinking`、`entry` 字符串，认证复用官方 CLI 已有登录。入口查找顺序：`SACHA_CBC_ENTRY` → 私有配置 `entry` → PATH 中的 `codebuddy`。显式入口须为原生可执行文件、Node.js 入口的绝对路径或 npm `.cmd` shim（只解析基于 `%dp0%` / `%~dp0` 的单一 `.js`/`.cjs`/`.mjs` 或 Node shebang 脚本并直接用 Node.js 启动；无法解析时直接配真实入口）。

回执只保存续接和取证必需的实际模型、启动路径及服务返回内容，保存在仓库外。`forced_shutdown` 表示客户端关闭标准输入后回收了仍在运行的进程；结合 `stop_reason` 和 `process_exit_code` 核对结果。

## 5. 结果与证据

收到外部 Agent 的探索或评审回复后，主任务核对结果并立即在主会话发一条简短进度，说明实际使用的 Agent 和回复的核心意见（初评和每次复评分别汇报，评审要写出对方的结论），同时附上本轮原始结果或回执链接。会话 ID 仅在首次展示或发生变化时列出。

ACP 回执的 `usage_updates` 按接收顺序保留本轮 `session/prompt` 的原始用量更新（含缓存、积分和扩展字段，加载历史时的回放不计入本轮）；如果服务在回合结束时返回 `usage`，同步记入回执的 `usage` 字段。这些更新可能是累计快照，不要逐条相加；缓存命中以服务用量为准，字段缺失或空列表代表未知，上下文占用、累计输入量和计费用量分别核对。
