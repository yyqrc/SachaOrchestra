# 外部 Agent 共用调用说明

Codex 和 Antigravity 主任务用本文准备只读探索、独立评审及续接。具体候选顺序、工具和回退方式由当前宿主适配器负责。

## 选路共用原则

调用前按[共同规则](../core/invariants.md)核对本次获准的服务、资料范围、目标、动作、额度和费用。用户指定服务时按其指定执行。
只需一路外部意见时用一个服务。外部额度有限时优先用于重要方案质询、方案评审和高风险结果评审。

### 模型特性与优先级

- **Gemini** 偏向规划收敛、前端/界面设计方向与品味把关，以及方案和结果评审（擅长做减法、驳回过度复杂化）；但自己执行实现时相对容易不够谨慎，需要补强边界、失败路径与实证核验。
- **GPT（Codex）** 偏向执行、测试、实证验收，以及通过只读评审排查 Gemini 执行时不够谨慎的边界、契约、并发或测试疏漏；但性格偏谨慎，规划与实现时容易写出过度防御或过度复杂化的设计与代码，前端界面也容易偏保守堆砌。
- **OMP / CBC（Opus）** 偏向独立评审（方案与结果评审，重点把关设计必要性、驳回过度防御、审查前端设计品味并逐条核对需求完整落地）。
- **严格优先级**：日常主力在 **Gemini 与 GPT 之间优先互配**（Codex 主任务优先 Gemini，Antigravity 主任务优先本机 Codex）；**OMP 严格仅用于 L2 双模型评审或用户手动指定**（主力不可用时不自动降级到 OMP），CBC 仅用于用户明确指定。

- **脑暴（Brainstorm）。** 自动选型时优先让主力异构 Agent（Gemini / GPT）提供不同视角。普通调查优先由主任务完成。
- **重要方案质询（Grill）。** 主任务与外部 Agent 使用不同模型，各自独立找遗漏、核对依据，并主动排查可精简的过度防御和前端设计风险。默认互转一轮会改变结论的观点。
  主任务继续核对，外部一路满足续接条件时在原会话反查依据。
  按 [Explore](../skills/explore/SKILL.md#工作与交付)处理证据和分歧，仅取得一路时按实际证据交付并说明覆盖。
- **方案评审与 L1 结果评审。** 按[评审进入条件](../skills/reviewer/SKILL.md#进入评审)启动，优先选主力异构外部 Reviewer（Codex 优先 Gemini，Antigravity 优先本机 Codex）。提供获准读取的路径、当前基线和原始材料。审查 GPT 产物时，由 Gemini / Opus 重点把关设计必要性、驳回无依据过度防御、审查前端设计品味并逐条核对需求完整度；由 GPT 担任只读 Reviewer 排查 Gemini 执行疏漏时，须以当前需求或真实可达风险为据，不借评审要求新增无依据防御。
- **L2 双模型结果评审。** 两路 Reviewer 使用不同模型，来源互相独立，对同一最终基线各自完成首轮取证，并发挥互补侧重：Gemini / Opus 侧重设计精简、反过度防御、前端设计品味与需求语义完整，GPT 侧重边界/并发/失败路径与测试实证（两路各自仍须覆盖全部评审底线）。缺一路时暂停验收并报告缺口。核对方式见[评审基线与证据](../skills/reviewer/SKILL.md#基线与证据)。

## 1. 调用和续接

按[派发条件](../internal/manager/WORKFLOW.md#派发等待与停写)准备获准材料。首次调用核实角色、模型、工具和规则来源，把输入写入 UTF-8 文件。副作用验证由主任务按原授权安排。

初评按[评审卡](../skills/reviewer/SKILL.md#基线与证据)提供获准读取的目录、源文件绝对路径和相关行号。改动文件较少时让 Reviewer 直接读取完整实现、相邻规则及实际使用方；涉及多文件或大差异时，主任务应将完整未截断差异（必要时按模块拆分）放入隔离工作目录，并通过 `--read-dir` 仅挂载受影响的必要源目录（避免暴露历史归档或无关大夹具目录），指导 Reviewer 先完整读全差异、新增文件正文与测试断言，再对核心实现、相邻规则和直接消费者定点补读，避免对整个仓库根目录做无边界 `grep`。涉及新界面或主要前端视觉/交互变化的结果评审时，同步将实际渲染截图或关键帧连同样式、组件路径放入获准目录，画面缺失或无法看图时按[评审卡](../skills/reviewer/SKILL.md#基线与证据)办理。

同一对象连续质询或复评，满足[续接条件](../internal/manager/WORKFLOW.md#工作单元与就绪)时沿用原服务及原会话。
用 `--resume-result <上一次成功返回的 JSON>` 交付完整回执，输入只提供新增材料，并保留仍有效的规则、资料和证据。
复评核对当前基线、直接影响和失效证据，按需附相关 diff。
需要新独立评审时另开会话，按初评准备材料。

### ACP 客户端

```text
python -B <客户端> --cwd <工作目录> --read-dir <获准源目录> --agent <角色名> --prompt-file <UTF-8 输入路径> --result-file <新回执的绝对路径>
```

探索用 `sacha-explorer`，评审用 `sacha-reviewer`。
可重复传入 `--read-dir`，由客户端映射为服务的 `--add-dir`，解析后的目录见 `invocation.read_dirs`。
省略 `--prompt-file` 可核对会话和配置，成功时返回 `session_ready`。
续接沿用原工作目录、角色和已确认型号，重传仍获准的源目录。
使用该服务约定的 ACP 客户端和会话持久化，例如 OMP 和 CBC 使用下文的客户端。

### 保存回执

建议为每轮调用指定新的 `--result-file`，父目录须已存在。
客户端在调用前拒绝已有目标，保存时以原子方式创建完整 UTF-8 JSON，避免覆盖调用期间出现的文件。
stdout 同时返回完整回执。
省略文件参数时，调用结束后立即保存完整 stdout 回执，供核对会话、配置、回合及进程状态。

回执预检或保存失败时退出码为 `4`。
预检失败时不会发起调用，`turn_state` 为 `not_sent`。
调用后保存失败时，stderr 报告错误，stdout 保留原回合结果。
已确认回合完成时从 stdout 另存回执，避免重复评审。
正常结束、可捕获错误和受控中断按实际结果保存，外层强杀 Python 进程时回执可能缺失。

## 2. 失败和恢复

- 自动选型发现主力外部服务未配置、登录失效、无法确认角色或模型，或已确认额度不足时，**不自动改派 OMP 或 CBC**；按当前宿主适配器规则回退本地路径或暂停并报告缺口（仅在 L2 双模型评审或用户明确指定时才使用 OMP，CBC 仅用于用户明确指定）。进程已启动时，停止或改派前核对不可用的直接错误及原进程退出证据。
- 用户指定的服务或型号不可用时，暂停依赖该结果的工作并说明恢复条件。登录失效时请用户通过该服务的官方 CLI 恢复登录。L2 覆盖不足按[选路共用原则](#选路共用原则)处理。改派时保留原标识、错误和替代结果。
- 用 `--timeout <秒>` 限定回合等待，外层命令另留出取消和回收进程的时间。
  主动取消时向原命令会话发送 Ctrl+C。
  超时、断线或状态不明时，保留回执和会话标识，核对 `turn_state`、`process_exit_code` 及实际结果后再决定是否续接或改派。
  ACP 的回合终止原因见 `stop_reason`，权限拒绝和不支持的回调见 `requests`。

## 3. OMP：Oh My Pi ACP

使用 [omp_acp.py](../scripts/omp_acp.py) 和本机已配置好模型的 Oh My Pi（`omp`）CLI。每个角色会话的工作目录必须在仓库外，用于隔离进程工作目录与获准输入，不在工作目录中写入角色配置文件。

客户端以 `omp --mode=acp` 启动，只开放 `read,grep,glob`，禁用自动扩展、技能、规则、上下文文件、LSP、PTY 与在线辅助服务，并通过 `--trusted-extension` 强制加载随插件分发的 [omp_readonly_guard.mjs](../scripts/omp_readonly_guard.mjs)（该参数未列于 `omp --help`，已在 `omp 19.4.1` 实测并由 CLI 契约测试核验其缺文件即硬失败；守卫缺失或加载失败时创建会话失败，且不发送回合，`turn_state` 保持 `not_sent`）。守卫在 `tool_call` 阶段按 `cwd` 与 `--read-dir`（映射为重复的 `--add-dir`）使用原生规范真实路径硬拦截越界路径、不存在目标的模糊解析、复合/多目标路径语法、符号链接逃逸、UNC/设备路径、URL/URI 和非只读工具。角色正文从插件内置的 `sacha-explorer` / `sacha-reviewer` 模板提取并经 `--append-system-prompt` 注入；提示文件发送前附加固定非斜杠前缀，避免正文触发 OMP 内置斜杠管理命令；不传 `--session-dir`，沿用 OMP 默认会话存储以保证跨进程 `session/resume` 正常恢复。省略 `--prompt-file` 可零模型消耗执行一次 `session_ready` 握手，核对当前生效的 `confirmed_model`、`confirmed_thinking` 与只读守卫加载。

子进程仅接收运行所需的最小白名单环境变量与 OMP 配置位置（不继承父进程中的模型提供方 API Key），使 `auth: "local-config"` 严格复用 OMP 本机配置（`~/.omp`）。

模型按以下顺序选择：显式 `--model <OMP 模型 ID>`、续接回执中的 `confirmed_model`、环境变量 `SACHA_OMP_MODEL`、本机私有配置的 `model`；均未指定时沿用 OMP 本机默认模型，并从 `configOptions` 核实后写入回执的 `confirmed_model`。续接回执缺少 `confirmed_model` 时须显式传 `--model`。
思考强度按显式 `--thinking <级别>`、续接回执中的 `confirmed_thinking`、环境变量 `SACHA_OMP_THINKING`、本机私有配置的 `thinking` 顺序选择；均未指定时沿用 OMP 本机默认思考强度并回写 `confirmed_thinking`（服务公布思考强度选项时须确认非空值；续接回执缺少 `confirmed_thinking` 时须显式传 `--thinking`）。多文件评审时若本机默认 `high` 思考在网关侧耗时过长，可显式传 `--thinking medium` 并配合上节的窄化 `--read-dir` 与先读完整差异再定点补读策略，降低超时风险。
续接同时校验 `session.read_dirs`：若本轮删减了上一轮已获准的 `--read-dir`，客户端拒绝恢复旧会话上下文，要求以当前获准材料开启新会话。

如需覆盖默认模型、思考强度或入口，可在用户级 `CODEX_HOME/sacha-omp.json`（未设置 `CODEX_HOME` 时为 `~/.codex/sacha-omp.json`）中配置，或将 `SACHA_OMP_CONFIG` 设为现有配置文件的绝对路径（保存在源码和插件缓存目录之外）。配置只接受非空的 `model`、`thinking`、`entry` 字符串，不保存凭据；认证复用 OMP 本机已有配置（`~/.omp`）。

```json
{
  "model": "<provider/model>",
  "thinking": "high",
  "entry": "C:/Users/<user>/AppData/Local/omp/omp.exe"
}
```

入口优先使用环境变量 `SACHA_OMP_ENTRY`，其次是私有配置的 `entry`，再次从 PATH 查找 `omp`，Windows 下 PATH 未命中时再回退检查 `%LOCALAPPDATA%\omp\omp.exe`。显式入口须为原生可执行文件、Bun `.cmd` shim 或 Bun 脚本入口（`.ts`/`.js`/`.cjs`/`.mjs`）的绝对路径，`.cmd` shim 按无 Shell 方式解析并由 `bun` 启动。

回执只保存续接和取证所需的实际模型、思考强度、获准目录、启动路径、用量及服务返回内容，私有配置和包含本机信息的回执应保存在仓库外。通过 `stop_reason`、`process_exit_code`、`usage` 与 `usage_updates` 核对回合与进程结果。

## 4. CBC：CodeBuddy Code ACP（显式指定保留）

仅在用户明确指定 CBC 时使用 [cbc_acp.py](../scripts/cbc_acp.py) 和已登录的本机 CodeBuddy CLI。每个角色会话的工作目录必须在仓库外，保存获准输入与角色配置。客户端在该目录生成对应角色配置，确认角色和模型后再发送。

客户端使用 `codebuddy --acp`，只开放 `Read/Glob/Grep`，多个源目录合并到一个 `--add-dir` 参数后，并在 `--permission-mode dontAsk` 下为隔离 `cwd` 与不含 glob/规则元字符的字面 `--read-dir` 生成 `Read(<root>/**)` 白名单。直接使用 ACP 客户端，避免用 `cbc --print` 替代会话调用。注意：CodeBuddy `2.188.x` 上游权限匹配固定采用大小写不敏感 `minimatch`，且 `Read` 别名会同时放行 `Glob`/`Grep`（Windows 下搜索默认跟随链接）；CBC 仅限用户显式指定且信任目标目录无越界链接时使用，需要强只读路径隔离时应使用自带 `omp_readonly_guard.mjs` 守卫的 OMP。

模型按以下顺序选择：显式 `--model <CBC 模型 ID>`、续接回执中的 `confirmed_model`、环境变量 `SACHA_CBC_MODEL`、本机私有配置的 `model`。
没有可用模型时在启动 CLI 和生成角色配置前报错。
续接回执缺少确认型号时须显式传 `--model`。
新会话使用本机默认模型时选择 `high` 推理强度。

要省略模型参数，在用户级 `CODEX_HOME/sacha-cbc.json` 中填入本机模型 ID。
未设置 `CODEX_HOME` 时使用 `~/.codex/sacha-cbc.json`。
如需另选文件，将 `SACHA_CBC_CONFIG` 设为现有配置文件的绝对路径，文件保存在源码和插件缓存目录之外。
源码和安装版从同一位置读取配置。
PATH 已有可用的 `codebuddy` 时可省略 `entry`。

```json
{
  "model": "<本机模型 ID>",
  "entry": "C:/Tools/codebuddy/cli.js"
}
```

配置只接受非空的 `model`、`entry` 字符串。认证复用官方 CLI 已有登录。

入口优先使用环境变量 `SACHA_CBC_ENTRY`，其次是私有配置的 `entry`，最后从 PATH 查找 `codebuddy`。
显式入口须为原生可执行文件或 Node.js 入口的绝对路径，也可指定 npm `.cmd` shim。
客户端只解析 shim 中基于 `%dp0%` / `%~dp0` 的单一脚本参数（`.js`/`.cjs`/`.mjs` 或首行为 Node shebang 的无后缀入口），直接启动 Node.js。
无法解析时，在私有配置或环境变量中指定实际入口。

回执只保存续接和取证所需的实际模型、启动路径及服务返回内容，私有配置和包含本机信息的回执应保存在仓库外。CBC 的 `forced_shutdown` 表示客户端在关闭标准输入后回收了仍在运行的进程。通过 `stop_reason` 和 `process_exit_code` 核对回合与进程结果。

## 5. 结果与证据

收到外部 Agent 的探索或评审回复后，主任务核对结果并立即在主会话发一条简短进度，说明实际使用的 Agent 和回复的关键意见。初评和每次复评分别报告，评审时给出该 Agent 的结论。同条进度附本轮原始结果或回执链接，便于查看完整正文。会话 ID 仅在首次展示或有变化时列出。

ACP 回执的 `usage_updates` 按接收顺序保留本轮 `session/prompt` 的原始用量更新，包括服务提供的缓存、积分和扩展字段，加载历史时的回放不计入本轮；若服务在 `session/prompt` 终态返回 `usage`，同步记录在回执的 `usage` 字段。
更新可能是累计快照，不能逐条相加。
缓存命中以服务用量为准。
缺少字段或空列表表示该数据未知。
上下文占用与累计输入量及计费用量分别核对。
