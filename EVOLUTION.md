# Sacha Orchestra 演进路线图

> 本文只保存当前版本身份、待发布 Scope、breaking boundary、成熟度和尚未实施的长期方向；成熟度只记录已经完成的关键证据和具体已知问题，不枚举未触发的验证项。现行产品入口、流程、Owner、验证与发布规则由 `PLUGIN_DESIGN.md`、`AGENTS.md` 和对应 Runtime Owner 定义。

## 当前版本线

- 当前发布版本：`2.1.12`。发布身份以 annotated tag `v2.1.12` 及远端核对结果为准。
- 当前源码版本：`2.1.12`。
- `2.1.12` 为 Antigravity 侧 Codex 桌面共享 `app-server` 协同（`codex_app_server.py`）新增新建会话简短命名能力：`send` 支持 `--title`（仅用于 `--cwd` 新建会话，禁止与 `--thread` 同用，自动折叠空白、拒绝空值/NUL、超过 60 字符截断并告警），在 `thread/start` 后、`turn/start` 前调用 `thread/name/set` 设置桌面侧边栏标题（服务端拒绝或超时仅记警告不阻断回合，底层 `WebSocketError` 透传失败，回执记录 `title`）；同步修正 `list` 优先读取真实协议字段 `name`；在 `runtime-adapter.md` 明确新建共享桌面会话必传简短直指任务的 `--title` 与回执字段说明，并补齐单测。该版经隔离快照发布一致性检查、16 项 `tests.test_codex_app_server` 单测及隔离临时 `CODEX_HOME` 下本地 `codex app-server`（`codex-cli 0.173.0`）`thread/name/set` 协议实测核实。
- `2.1.11` 吸收 `@poteto`（`pstack`）方法论新增 4 个纯手动一句话技能：`halt`（连试失败时叫停叠补丁并证伪共同隐含前提）、`pure`（纯结构重构护栏，先锁基线并前后对比证明行为零变化）、`sketch`（写实现前先定数据结构、接口签名与模块边界骨架）与 `no-comments`（不改代码清查废话注释与替 hack 辩护的注释）；为 `cure`、`trim`、`day1` 补齐“先别改代码”及为 `echo` 补齐“先别动手”物理刹车词；在 `executor/SKILL.md` 移除跨项目统一的“最小必要改动”措辞（保留反假想防御、反多余抽象与兼容开关底线，大仓最小保守改动交由目标项目自身 `AGENTS.md` 约束），并同步更新 `README.md`、`PLUGIN_DESIGN.md`、`validate_release_coherence.py`（公开技能总数 31，一句话技能 22）与 `test_release.py` 断言。该版经全部 31 项技能元数据校验、发布一致性检查及 41 项 `tests.test_skill_validation` / `tests.test_release` 单测核实。
- `2.1.10` 将全部 18 个独立一句话技能统一关闭隐式调用（双宿主分别设置 `disable-model-invocation: true` 与 `policy.allow_implicit_invocation: false`），使插件仅保留 `using-sacha` 唯一常驻隐式入口；优化 `pick` 推荐规则（排除自身与 `ggo`，改为推荐 1–3 个技能且无合适项时建议直接处理）；将 `restate`、`talking`、`borrow`、`reframe`、`fresh` 分别更名为 `echo`、`decode`、`steal`、`root`、`day1` 并新增第 18 个一句话技能 `map`（不改代码，顺着真实源码为复杂模块画可视化执行链路/状态流转图）；完善 `ggo` 为“小问题自决 + 发现问题打回返修再复审至达标，仅遇方向/范围变更、超授权或僵持时暂停询问”的闭环；在 `PLUGIN_DESIGN.md` 补充三层入口全景图并更新日常主流程图（显式补出 Direct 快车道、`/ggo` 闭环与 Closeout 收尾，收口双宿主统一方案评审路径），同步在 `using-sacha`、`explore`、`planner` 明确探索阶段拍板清楚的中小改动可直接实施而不无谓升级写 `spec.md`，并更新 `README.md`、`validate_release_coherence.py`（公开技能总数 27）与 `test_release.py` 断言。该版经全部 27 项技能元数据校验、发布一致性检查及 41 项 `tests.test_skill_validation` / `tests.test_release` 单测核实。
- `2.1.9` 加固 Antigravity 侧 Codex 桌面协同（`codex_app_server.py`）自动归档生命周期与回执语义：将归档阶段移出轮次等待异常处理并在 `main()` 兜底已完成回合的 `KeyboardInterrupt`，避免归档期中断污染已完成的 `turn_state`、误发 `turn/interrupt` 或丢失回执，同时保留已确认的归档成功/拒绝结果；发 `thread/archive` 前增加缓冲事件（含新轮次事件与 `thread/status/changed` 变为 `active`）与 `thread/read(includeTurns=True)` 轻量只读检查，仅在线程仍为 `idle` 且最新轮次为本轮已完成时归档；为 `send` 统一提供 `archive_status`（`not_requested` / `skipped` / `succeeded` / `rejected` / `unknown`）与 `archived`（仅确认已归档时为 `true`，其余为 `null`），修正 `WebSocketError` 捕获顺序并支持超时/断线时利用已收到的 `thread/archived` 通知确认状态；在 `runtime-adapter.md` 同步上述尽力而为边界、回执字段语义与续接已归档线程前须先 `unarchive` 的上游约束。该版经隔离快照发布一致性检查、15 项 `tests.test_codex_app_server` 单测及本机 Codex CLI 只读独立评审（3 轮复核达成 `Accepted with follow-up`）核实。
- `2.1.8` 为 Antigravity 侧 Codex 桌面共享 `app-server` 协同（`codex_app_server.py`）新增新建任务完成后默认自动归档（执行期间保持桌面活跃可见，独占正常完成后调用 `thread/archive`，加 `--no-archive` 可保留，失败/超时/中断/并发合入时不归档，归档失败只记警告不丢弃回复；续接既有线程默认不改变归档状态，可显式加 `--archive`），并新增 `archive`、`unarchive` 子命令与 `list --archived` 查询；同时移除 `agy_acp.py` 与 `setup_agents.py` 已废弃的 `gemini-api-key` 认证分支与对应脱敏逻辑（仅保留 `cached-login`，`setup_agents.py` 支持旧 API Key 配置平滑迁移或清空，`cbc_acp.py` 子进程同步清理 `GEMINI_API_KEY`），并精简对齐 `runtime-adapter.md` 第 4.3 节、`setup-agents/SKILL.md` 及 `document-project/WORKFLOW.md` 表述。该版经隔离快照发布一致性检查及受影响全部单测模块核实。
- `2.1.7` 新增 5 个独立一句话技能：`pick`（结合当前上下文从发布 `README.md` 清单挑出最适用的 2–3 个其他一句话技能供选，解决技能记忆负担）、`reframe`（质疑问题定义本身，防把症状当原因或把手段当目标）、`ripple`（推演二阶与三阶连锁影响及长期维护隐患）、`fresh`（陌生工程师接手视角查认知成本与简化建议）与 `borrow`（跨领域借鉴成熟机制寻找更优解），并同步更新发布入口、顶层设计、`validate_release_coherence.py` 公开技能清单与 `test_release.py` 技能数断言（公开技能总数更新为 26）。该版经 5 项新增技能元数据校验、发布一致性检查及 31 项 `tests.test_release` 单测核实。
- `2.1.6` 精简润色跨宿主核心规则、内部流程、双宿主适配器、角色技能卡、代理模板及开发文档正文，统一更自然直接的中文表达；将一句话技能 `mirror` 更名为 `restate`，并新增 `roast`（提前挑刺）、`trim`（精简减法）、`sharpen`（打磨指令）、`ggo`（显式委派本机 Codex/GPT 执行并由主会话复审）、`unslop`（去 AI 腔）、`prove`（实证核验）、`why`（设计溯源）与 `repro`（最小复现）共 8 个独立一句话技能，同步更新发布入口、顶层设计及 `validate_release_coherence.py` 公开技能清单。该版经隔离快照发布一致性检查、受影响技能元数据校验及受影响单测核实。
- `2.1.5` 明确 Gemini、GPT 与 OMP/CBC（Opus）三方模型特性互补与严格选路优先级（日常主力在 Gemini 与 GPT 之间优先互配，OMP 严格仅用于 L2 双模型评审或用户明确指定，CBC 仅用于显式指定）；将 Antigravity 侧已获授权且共享底座在线时的 Codex 桌面协同（`codex_app_server.py`）提为优先通道并拆分探测/新建/发送三类授权，同时补齐新建共享线程并发归属校验；在角色技能卡与运行时 Agent 模板同步反过度防御（实现层无依据复杂化判 `Needs Fix`）、最小实现（无论有无 Spec）、2.1.3 严格不跳读复审与前端设计品味把关（方案初评审草稿、结果评审须结合实拍画面否则 `Needs Evidence`）；在 `external-agents.md` 固化 OMP 窄化 `--read-dir`、先读完整 patch 再定点补读与按需 `--thinking medium` 提速策略；修复 `omp_readonly_guard.mjs` 对合法方括号路径、无变体路径行范围（含开放区间 `path:50-`）的误拦与裸 `[]` 拦截，修复 `acp_common.py` 对无后缀 Node shebang `.cmd` shim 的解析及 `cbc_acp.py` 对不含元字符字面 `--read-dir` 的 `Read` 白名单（并记录 CodeBuddy `2.188.x` 上游权限边界），清理 `docs/CONTEXT.md` 旧称谓与失效 `.temp` 链接。该版经 146 项受影响单测、发布一致性与技能校验、45 份文档 0 断链扫描、CBC 实机权限验证及多模型 L2 独立复审（Codex 桌面、OMP Opus 5.5、CBC Opus 5.5）核实。
- `2.1.4` 为 Antigravity 适配器新增零第三方依赖的 Codex 桌面共享 `app-server` 回环客户端（`adapters/antigravity/scripts/codex_app_server.py`），支持从 `~/.codex-desktop-host/state.json` 自动发现端点，提供 `probe` / `list` / `status` / `send` / `interrupt` 能力并保留 `codex_queue.py` 作为未启用共享底座时的回退通道；客户端严格按 `thread_id`/`turn_id` 隔离事件、不代答其他客户端审批或动态工具请求、续接共享线程超时不自动中断、未观察到本轮 `turn/started` 时标记 `merged_concurrent` 避免并发合入误报完成、`turn/start` 响应丢失时标记 `unknown`，并同步补齐单测与 `scripts/release.py` 发布映射。该版经源码单测、发布一致性校验、本机 `CodexDesktopHost` 真实共享桌面会话联调（含只读 `cua_repl` 验证）及只读 Codex CLI 独立复审核实。
- `2.1.3` 在 `reviewer/SKILL.md` 与 `internal/manager/WORKFLOW.md` 固化严格不跳读复审与协调验收纪律（要求读全截断差异、新增文件正文及测试断言/mock，禁止仅凭摘要或总测试通过数放行，判 `Accepted` 前逐条核对原始需求并列出非阻塞瑕疵）；补齐 `acp_common.py` 的 `"thinking"` 只读白名单、`omp_acp.py` Windows 下 `.exe`/`.cmd` 优先查找顺序、`tests/test_cli_contracts.py` 对 `--trusted-extension` 缺文件硬失败的实测契约测试（复用生产 `omp_acp.launcher()`）及 `external-agents.md` 守卫失败与零消耗握手说明。该版经发布快照候选验证（发布一致性检查及 ACP/OMP/CLI 契约测试）与 Codex 独立复审（`Accepted`）核实。
- `2.1.2` 接入 Oh My Pi（OMP）只读 ACP 客户端（`omp_acp.py` 与 `omp_readonly_guard.mjs`）作为 Codex 与 Antigravity 双宿主跨模型探索和独立评审的默认次选，保留 `cbc_acp.py` 供显式指定 CBC 使用；在 `acp_common.py` 补充透传 `session/prompt` 终态 `usage`，并补齐单测、契约测试与发布窄测映射。该版经 254 项源码单测（守卫微调后复跑 `tests.test_omp_acp` 14 项）、技能校验、发布一致性检查、Windows `omp 19.4.1` 实机安全/续接验证及 Codex CLI L1 独立评审（`Accepted`）核实。
- `2.1.1` 支持配置文档目录（含外置绝对路径）的 `mode="update"` 前像更新与原子回滚；将 `L0/L1/L2` 评审覆盖表归位 `reviewer/SKILL.md` 并收拢双适配器跨模型选路原则；按职责拆分 `generate_project_document.py` 为四个清晰模块并复用 `sha256_bytes()`；移除 `integration_discovery.py` 对加粗正文的误抓、清理 57 份 `docs/plan/` 历史归档，并在发布门禁补齐 `EVOLUTION.md` 版本核对。该版经全量 238 项源码单测、17 个技能校验、36 份文档链接与锚点检查及双边独立评审（`Accepted`）核实。
- `2.1.0` 移除文档生成器旧 `SECTIONS` / `ai_handoff` 路径与 1.x `project_integration_legacy.py` / `--migrate-legacy` 迁移路径，拆分文档与发布测试模块并收窄 `scripts/release.py` 映射（232 项单测与双边评审 `Accepted`）。

## 关键基线

- 发布包保留 31 个公开技能和两份宿主清单。Antigravity 的普通调查、规划、实施和自检由主会话推进，原生子代理派发保持暂停。跨模型探索和独立评审以适配器为准。
- 项目接入仅使用 `.sacha/project.json`（JSON schema 2），按 Skill 级证据校验并单步写入；文档生成统一走 `template_profile` + `rendered_markdown` 主链。
- `2.0.0` 发布基线为 220 项源码单测、17 个技能校验和本地链接与锚点检查通过，Wave 1–4 经 Codex 与 Antigravity 独立复核达成 `Accepted`。这些结果覆盖发布时的源码和对应测试场景。

## 兼容边界

- 支持 Codex 和 Antigravity。Claude Code、DeepSeek Harness（DSH）、Cursor 与 Pi 的旧适配或市场入口已移除。Codex 原生子代理要求当前 v2 能力，旧接口和型号自动回退已移除。
- `2.1.0` 起不再内置 1.x `workflow-rule.md`（Schema v3/v4）迁移参数（`--migrate-legacy`）与文档生成器旧 `sections` / `ai_handoff` 输入格式；既有 `.sacha/project.json` 缺失但受管 `AGENTS.md` 仍引用它的保护，以及 `--replace-legacy-project-rules` 保持不变。
- Codex 实施代理使用 `sacha-executor.toml`（`sacha_executor`）。获授权的 setup 仅清理归属和旧身份均匹配的 `sacha-executer.toml`，归属有冲突的文件及既有 DeepSeek 安装文件保留。
- OMP（Oh My Pi）作为双宿主跨模型评审在 L2 双模型评审或用户明确指定时的外部代理，经 `omp_acp.py` 与 `omp_readonly_guard.mjs` 执行只读 ACP 调用（日常主力在 Gemini 与 GPT 之间优先互配，不自动降级到 OMP）；默认沿用本机 OMP 已配模型与思考强度，支持显式参数、环境变量与发布目录外的 `sacha-omp.json` 覆盖。CBC 入口（`cbc_acp.py`）暂时保留供用户显式指定使用，其新会话仍需显式或本机配置提供模型，续接默认沿用回执中的型号，自定义入口由发布目录外的本机配置提供。
- 发版与项目接入各自授权。旧项目文件及部署 Profile 由后续获授权的 setup 单独处理。历史 Spec 保留原状态，新 Spec 统一使用「待批准」「已批准」「已完成」。

## 后续方向

- 后续维护围绕双宿主日常体验、脚本契约稳定性与测试效率持续迭代。
- Antigravity 原生子代理、跨仓库协调、额外运行环境和更复杂的调度仍按真实需求与宿主能力成熟度评估，不做超前抽象。
