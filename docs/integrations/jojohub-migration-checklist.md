# JOJOHub 统一外呼对接需求清单

> 文档身份：插件开发使用，不进入发布插件。用于在 JOJOHub 项目中逐条核对能力覆盖；全部确认满足后，可将 Sacha 侧约 2,400 行协议胶水收拢为极薄的 JOJOHub 客户端 + 无头 Fallback。

## 1. 背景与现状

Sacha 侧已清理旧版 `codex_app_server.py`（1,356 行）、`codex_queue.py`（306 行）、`cbc_acp.py`（427 行）与 `omp_acp.py`（328 行）及其配套胶水测试（Git 历史完整保留），当前仅保留无头 `codex_exec.py`（322 行）、Codex 侧 `agy_acp.py` 及 `acp_common.py` 作为最小 Fallback。

**JOJOHub** 负责统一承载：
1. **GPT（AppServer）**：由 JOJOHub 内置“新建/续接/等完整回复/延迟归档”，调用方无需维护 WebSocket 协议胶水。
2. **Pi（原生 RPC）及其他只读 Agent**：经 JOJOHub 原生 Pi RPC（`pi-ro`，底层 `pi --mode rpc`，无 ACP 包装层）与统一通道保持长连接与会话续接；需要改代码、交接或持续长聊的可写委派走 Paseo 已配 Pi profile（`pi`）。
3. **最小 Fallback**：JOJOHub 离线时，GPT 退无头 `codex_exec.py`，单路评审可退本地零继承只读子代理。

---

## 2. 逐项核对清单（去 JOJOHub 项目里打勾确认）

### A. GPT 桌面 AppServer 能力（替代 `codex_app_server.py`）

- [ ] **探活与线程查询**：支持极简健康检查（`probe`），以及按需列出活跃/已归档线程（`list` / `status`）。
- [ ] **一行无脑发送并等完整回复（`send`）**：
  - 新建：传 `cwd`、`title`（简短中文标题）、`prompt`（支持 stdin 或 UTF-8 文件），可选 `model` / `reasoning_effort` / `approval_policy`（默认 `never`）。
  - 续接：传 `thread_id` + `prompt`（若线程已归档可自动或显式 `unarchive`）。
  - 返回：等整个 turn 结束，输出**完整聚合回复**（全部 `answer_messages`，不能只截最后一段）+ `thread_id` + 实际生效的 `model` / `reasoning_effort` + 终态（`completed` / `timeout` / `error`）。
- [ ] **并发安全**：若目标线程正忙，拒绝叠发（不要静默混入）；若中途检测到用户在桌面端手动介入，标记并发合入且**超时不自动中断**用户会话（仅新建独占线程超时才中断）。
- [ ] **自动延迟归档**：新建独占线程干净完成后，默认由 JOJOHub 内部定时器延迟 30 分钟归档（支持 `--archive-delay 0` 立即归档、`--no-archive` 保留活跃）；若期间用户续聊或手动操作，自动取消该归档任务。
- [ ] **可省去（不必在 JOJOHub 里重造）**：
  - 不需要把回执强制写成防竞态原子 JSON 文件（stdout 返回紧凑 JSON 或文本即可）；
  - 不需要复杂的 Git 只读快照强校验（只读审查靠提示词 + Sacha 收口 `git status`/`git diff` 核实更稳）。

### B. 原生 Pi RPC 与外部通道能力（替代旧版 `omp_acp.py` + `cbc_acp.py` + `acp_common.py`）

- [ ] **统一入口与后端路由**：同一个命令或本地 MCP/HTTP 接口（如 `agent_ask`），通过 `agent` 参数（如 `pi-ro` 或其他已注册只读 Agent）切换底层通道，Sacha 侧只需 1 个薄客户端（甚至直接调 JOJOHub MCP/CLI）。
- [ ] **长连接保活与按 `session_id` 续接**：
  - 保持后台长连接，支持首轮返回 `session_id`，复评/多轮质询直接带 `session_id` 续接（跳过冷启动并保住 Prompt Cache 命中）。
- [ ] **角色与只读边界透传**：
  - 支持传入 `cwd`、额外 `read_dirs`、系统提示词/角色（`sacha-explorer` / `sacha-reviewer`）和 `model` / `thinking`；
  - 对 Pi 只读通道（`pi-ro`）经 `pi --mode rpc` 硬锁只读 4 工具（`read,grep,find,ls`），无 ACP 包装层；对其他外部 Agent 不在目标项目根目录写配置污染工作区（放在临时目录或通过系统提示词注入）。
- [ ] **超时心跳、流式防截断与软超时收口（CBC 关键需求）**：
  - 支持单回合 `--timeout`（默认 600s）与周期性进度输出（如每 60s 输出已耗时/静默时长），便于外层区分“还在深度思考”和“卡死”；
  - **三段式超时解耦与后台接续**：区分静默卡死超时（如默认 120s，无 `text`/`thought`/`tool` 更新才判卡死取消）与外层等待超时；外层等待超时不误杀后台活跃回合，返回 `in_progress` 及 `turn_id` / `last_seq`，支持按 `afterSeq` 重新订阅或按 `turn_id` 从后台 journal 取回完整结果；
  - **流式吐字防截断宽限**：到达超时阈值时若最近 5s 内仍在持续流式输出正文且未新起工具调用，给予短宽限（如最多 `+60s`，正文静默超 5s 立即收尾），避免最后一句被截断；
  - **软超时收口**：当探索接近超时（如 CBC 常规预留 90s / 高思考预留 180s）且仍在调工具/思考（未在吐正文）时，优先在**同一存活的温进程会话**直接发一条“停止继续调工具，立刻基于已有发现输出结论”的收口指令，避免 10 分钟跑完空手而归。
- [ ] **显式写入派活与高危审批挂起**：
  - JOJOHub 侧聚焦只读 profile（如 `pi-ro`）；需要改代码、跑测试、交接或持续长聊的可写委派改走 Paseo（`create_agent` + 已配 Pi profile `pi`）；若 JOJOHub 侧保留显式可写 profile 并在用户明确授权时启用，需使 `cwd` 落在目标仓库且与只读回执隔离；
  - 写入回合若触发高危 `permission` / `elicitation` 弹窗，**不自动拒绝**，而是暂停静默超时并挂起等待用户在桌面 / DSH 确认；外层超时返回 `in_progress` 与 `waiting_for_approval` / `pending_permissions`，用户确认后按原 `turn_id` 续接取回。
- [ ] **明确错误与干净退出**：
  - 鉴权失效（未登录 / 401）直接返回明确的 `auth_failed` 与登录提示，不原地重试；
  - 取消或超时能干净终止本次请求且不留下孤儿进程；返回实际生效的 `confirmed_model` / `confirmed_thinking`（避免客户端名冒充实际模型）。

---

## 3. 在 JOJOHub 项目核对完后的收尾动作

1. 逐项勾选上面 A / B 清单，若 JOJOHub 缺少某项（如聚合 `answer_messages`、CBC 软超时收口或延迟归档），直接在 JOJOHub 侧补齐；
2. 补齐后在 Sacha 的 `adapters/antigravity/runtime-adapter.md` 和 `adapters/external-agents.md` 里填上 JOJOHub 的精确 CLI 命令或本地 HTTP 端点即可零摩擦接通。
