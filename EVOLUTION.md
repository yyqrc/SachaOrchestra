# Sacha Orchestra 演进路线图

> 本文只保存当前版本身份、待发布 Scope、breaking boundary、成熟度和尚未实施的长期方向；成熟度只记录已经完成的关键证据和具体已知问题，不枚举未触发的验证项。现行产品入口、流程、Owner、验证与发布规则由 `PLUGIN_DESIGN.md`、`AGENTS.md` 和对应 Runtime Owner 定义。

## 当前版本线

- 当前发布版本：`2.0.1`。发布身份以 annotated tag `v2.0.1` 及远端核对结果为准。
- 当前源码版本：`2.0.1`。
- 本版范围（`2.0.1`）：修复 `setup-project` 发现脚本（`integration_discovery.py`）在应用 `skill_root_bindings` 前仍全量扫描显式 `ignore` 技能根目录的问题，避免第三方目录中损坏的 YAML 或非 UTF-8 技能文件阻断项目迁移；补充 `test_ignored_skill_root_skips_invalid_third_party_skills` 回归测试（`test_skill_loading` 与 `test_setup_project` 47 项测试通过，并在 `G:/COD/Client` 真机完成 1.x → `.sacha/project.json` 迁移核验）。
- 前序主版范围（`2.0.0`）：
  - 入口与双宿主边界：Antigravity 暂停原生子代理派发，普通调查、规划、实施和自检由主会话推进；单插件保留 13 个公开技能，显式入口分别使用两宿主的调用策略；反馈入口改名为 `sacha-feedback`；`manager`、`closeout`、`document-project` 移入 `internal/*/WORKFLOW.md`，用户仍可用 `using-sacha` 直达。
  - 核心规则与适配器：发布规则由两份共享 Core、5 张主/角色卡按需跳读提示与各内部流程共同承担；`adapters/codex/external-agents.md` 并入 `adapters/codex/runtime-adapter.md` 第 3.2 节，清除正文散落模型代号并统一 Gemini `config_options` 选型；Antigravity 跨模型探索与独立评审自动优先选用获准的本机 Codex，其次本机 CBC，独立顶层会话按适配器参与评审。
  - 接入、文档与工程校验：项目接入改用唯一的 `.sacha/project.json`（JSON schema 2），`setup-project` 拆分为职责模块并简化为扁平 Skill 级证据与单步 `--write`/`--commit` 写入（仍保留 `--migrate-legacy` 从 1.x v3/v4 迁移）；`setup-agents.py` 复用 `project_integration.change_file()` 并更新 2.0 代理合同模板；`generate_project_document.py` 修复围栏代码注释/内部引用误杀与章节摘要；`validate_skill.py` 补全 `agents/openai.yaml` 校验与双宿主同步检查；`acp_common.find_program()` 与 shim 解析统一服务于 `codex_exec`、`cbc_acp` 与 `scripts/release.py`；仓库移除 `backups/global-codex/2026-09-05/global-codex.zip` 追踪并显式规范 LF 行尾。
- `2.0.0` 成熟度基线：源码全量 `unittest` **220 项通过**（含 `tests/test_cli_contracts.py` 11 项 `python -I` 隔离进程/PATH-shim/Windows `JobObject` 回收与本机 CLI `--help` 契约冒烟测试）、17 个技能 `validate_skill.py` 全部通过、287 个本地链接与 155 个锚点引用核对通过，且经过 Wave 1–4 Codex + Antigravity 双边共识 `Accepted`。此基线不自动证明安装后新会话发现或外部业务工程实际迁移结果。
- 前序基线范围（`1.2.0`）：转为 Codex + Antigravity（反重力）双优先，保留开放标准与 Codex 两份部署清单，统一入口、触发与导航。Codex 受管代理仅保留研究、实施和评审三类能力模板，由适配器逐次选模。CBC 移除内部模型和 npm 包路径硬编码，支持通用 Windows shim 和发布目录外的本机覆盖。两个项目生成器共享模板加载、路径校验与接入规则解析，修复子目录查找 Git 标记、围栏代码中的注释被误拒及发布校验漏检。核心合同合并重复规则，保留独立安装所需的表达引导并补充开发侧治理约束。
- 当前 breaking boundary：移除 Claude Code 适配与市场入口，以及 DeepSeek Harness（DSH）适配、配套包和配套测试。原使用方需改用 Codex 或 Antigravity。DSH 的 `backups/dsh/` 本机备份排除依赖安装，位于发布范围外且由 Git 忽略。Antigravity 的任务迁移与反馈按适配器处理无法向既有顶层独立会话追加消息的限制。
  - **Codex 代理。** 移除两个内部 DeepSeek 固定模型模板，既有 DeepSeek 安装文件停止管理并保留。实施代理从 `sacha-executer.toml`（`sacha_executer`）迁到 `sacha-executor.toml`（`sacha_executor`）。后续获授权的 setup 先写入并核对新配置，再清理归属标记和旧身份均匹配的旧文件。冲突时保留原文件，派发仍以当前会话发现的类型为准。
  - **CBC。** 新会话须提供 `--model`、`SACHA_CBC_MODEL` 或用户级 `CODEX_HOME/sacha-cbc.json` 中的默认模型。续接默认沿用回执确认型号。自定义入口可通过发布目录外的本机配置指定。
  - **既有兼容边界。** Cursor 专属适配与市场入口、Pi 入口及其 CLI 参数与配置兼容均已移除。Codex 原生子代理须满足现行 v2 能力组合，已移除 v1 或接口、模型自动回退。`1.1.2` 已将 `clear` 和 `immune` 改名为 `talking` 和 `cure`。旧项目文件只在后续获授权的 setup 事务中更新，发版不会自动迁移项目或部署 Profile。
- 状态与文档兼容：新 Spec 统一使用「待批准」「已批准」「已完成」，历史文件沿用原状态。按已有授权，在必需验收通过后更新当前唯一 Spec 的状态行。自动存档还须符合项目配置与写入授权，并有值得长期保存的变更或接手信息。生成器保留过期原像拒绝、临近写入复查、失败补偿及旧 SOURCE SHA-256 解析。
- `1.0.28` 的定向测试、Codex 跨模型场景和 Explore 复评证据见[该版验收记录](docs/plan/2026-11-27-codex-agy-cross-model/execution-report.md)。
- 当前成熟度：Astra 基线的源码、定向测试、结构及隔离包证据见[实施记录](docs/plan/2026-09-05-astra-full-audit/execution-report.md)，独立复核 Accepted with follow-up。阶段二的 32 项发布测试及独立复核 Accepted 见[开发与发版整理](docs/plan/2026-09-05-rule-simplification-stages/stage-2/execution-report.md)；阶段三的 44 项生成器测试、独立源码复核 Accepted，以及同一 Astra/medium 上下文五条输入的隔离 source-scenario 独立评估 pass 见[运行流程整理](docs/plan/2026-09-05-rule-simplification-stages/stage-3/execution-report.md)。这些证据分别证明其范围，不证明安装后全新发现或其他宿主行为；Astra 旧规格案例初稿 drift、修订内容 pass，但因缺工具轨迹，完整原生流程仍未证实。

- 此前规则独立语义复核 Accepted；隔离入口场景按明确要求直接修改，未多余询问或创建 Spec，但可见回复暴露内部流程词，完整场景为 drift。已知表达偏差保留，不声明安装后行为、Editor 合并测试或新模型路线的实际节省比例已验证。此前入口场景的派发控制消息不可读及代理数量限制仍只按其原始证据范围说明。

- 共享编译规则独立增量复核 Accepted；`shared-compilation-input` 三阶段 source-scenario 独立评估 pass：写入未完成时不启动共享验证，稳定批次失败后保留责任，修正后一次补验通过。该 Python 场景不证明 Unity/Refresh、实际程序集依赖发现或工具层互斥。

- 委派与上下文成本场景 `delegation-context-cost` 的修补后 source-scenario 独立评估 pass（运行 `20260909-122226`，主任务 `01a08467-471a-74a0-95b8-2a55fb8a0f8c`）：隔离读取、单层派发、稳定输入验证、连续目标复用及恢复内容通过；先前运行的越界读取保留为 drift。未证明缓存收益、实际跨窗口恢复、未触发的同级事实通信或安装后发现。

- `1.0.5` 已完成源码差异、插件结构及新增场景验证器的正反例自测；Human 明确要求先发布，`delegation-serial-evidence` 真实派发场景未运行，未取得本轮独立运行裁决或可比成本数据，不声明实际 token 节省比例。

- `1.0.6` 的 `project-facing-spec` 两阶段 source-scenario 独立评估 pass（运行 `20260911-181100`；规划 `01a08ff3-2dc1-7722-b0dd-00ba8978ef08`，恢复 `01a08ff6-04b9-7e60-b97c-e15fc637fc3a`，评估 `01a08ff2-8ccb-7e42-aafd-468de027cbfe`）。新上下文只读取项目定义与实际 Spec，保留需求边界及关键排除理由；原始工具轨迹与产物复制哈希已核对。首轮 `20260911-180513` 的未定义简称及排除理由遗漏保留为 drift，补强 Planner 定稿检查后新轮通过。插件结构检查通过；这些证据不证明安装后发现、真实宿主自动压缩或领域代码执行。

- 本轮入口与简化的隔离 source-scenario 评估通过：新请求询问、同目标恢复和诊断转方案均有原生轨迹；初轮询问缺少 Direct 差异说明的偏差经修订后通过。最终“必须”措辞加强完成源码与使用方核对；场景证据不证明安装后自动发现。

- 本轮协调规则与流程图完成源码、直接使用方、链接及差异核对；Human 明确要求发布，更新后的真实派发场景尚未运行，不声明状态问答续行、通信频率或 token 成本已获运行验证。

- 本轮 Spec 自包含改动完成源码、直接使用方及差异核对；尚未取得新 Agent 无原对话接手的运行证据，不声明接手行为已改善。

- 本轮必要性、迁移边界与型号适用范围完成源码、直接使用方、差异及技能结构核对；尚无更新后真实任务的运行证据，不声明过度设计或型号误用已获行为修复验证。

- 本轮 Spec 标准、模板与执行代理衔接完成源码、直接使用方、链接、差异及插件结构核对；本机受管 Agent 配置已回读确认与模板一致。这些证据不代表更新后的真实派发与实施行为已获验证。

- 本轮探索与收敛调整完成现行规则、直接使用方和完整差异核对；未运行新的真实探索场景，不声明讨论行为已获运行验证。

- 使用过程与 Spec 补强的 `interaction-spec` source-scenario（运行 `20260923-interaction-spec-v2`，独立评估任务 `01a0ce89-a90b-75b3-bb1c-56f9ca320030`）中，无原对话的规格恢复、既定行为缺陷识别两项 pass；规划项 blocked：浏览器策略拒绝本地草稿 URL，原始问答正文不可读，不能宣称完整场景通过。证据仅覆盖 8×1 原型与固定候选，不证明真实二维工具或安装后行为；另观察到委派代理调用主任务等待工具的边界偏移。随后共享术语提炼与权限引用同步按源码、定义归属和实际使用方核对，未将旧场景冒充更新后完整运行证明。

## 后续方向

用户已决定从 `0.x` 预发布版本线进入 `1.0.0` 主版本。真实并行、自举升级、第二 Runtime、安装后案例或额外历史 Review 不作为人为举证门槛；已知问题与证据边界按实际影响处理。

Self-hosting 是可选使用方式，不是成熟度等级。`1.0.0` 后只有真实需求出现才评估跨仓库协调、更复杂取消/恢复、动态并行度或额外 Runtime；不得为证明通用性预建产品面。
