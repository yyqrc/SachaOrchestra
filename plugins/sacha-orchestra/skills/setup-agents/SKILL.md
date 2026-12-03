---
name: setup-agents
disable-model-invocation: true
description: 仅在用户明确要求配置或检查 Sacha 管理的 Codex 或 Antigravity 用户级 Agent 时使用。普通子代理派发不触发本技能，项目接入配置由 setup-project 处理。
---

# Setup Agents（全局 Agent 配置）

## 功能

创建、更新或核对用户选定工具的用户级 Sacha Agent 配置文件，并报告配置验证结果。

## 输入与首查

1. 按用户明确选择配置 Codex、Antigravity 或两者；目标不明确先确认，只要求检查时跑试运行（`--dry-run`）。
2. **Codex**：在 `CODEX_HOME/agents/`（未设 `CODEX_HOME` 时为 `~/.codex/agents/`）下管理三个能力代理模板：
   - [研究代理](assets/sacha-researcher.toml)只读代码、资料和运行状态（可用项目接入确认的只读技能和 MCP），关闭 Shell 与 Apps。
   - [Reviewer](assets/sacha-reviewer.toml)可执行裁决所需验证并产生已授权临时状态；[Executor](assets/sacha-executor.toml)实施并验证获授权工作单元。
   - 三类模板都关闭自动 Skill instructions、bundled Skills、Memory 和权限请求，模型和推理强度由适配器在每次派发时指定。
3. **Antigravity**：在 `~/.gemini/config/agents/<name>/agent.md` 下管理 [Explorer](assets/agy/sacha-explorer/agent.md) 和 [Reviewer](assets/agy/sacha-reviewer/agent.md) 模板，只开放读文件和搜索，关闭命令执行，不固定模型；Reviewer 将需要副作用的验证交回主任务。

## 动作顺序

1. **选择[配置器](scripts/setup_agents.py)参数**：
   - **目标与模式**：`--target codex|agy|both`（省略默认 Codex）；有写入授权传 `--write`，只检查传 `--dry-run`。
   - **CLI 路径**：配置 Antigravity 时沿用已保存路径或官方安装路径，自定义位置用核对后的 `--agy-executable <绝对路径>`。
   - **认证方式**：已有保存的选择时省略参数直接沿用；首次启用登录复用须在 CLI 已登录且用户明确选择复用时传 `--agy-auth cached-login`，已选择并获准使用 API Key 时传 `--agy-auth gemini-api-key`；首次也可省略该参数只验证本机连接。
2. **校验与保存**：配置器自动核对文件归属、身份和冲突。配置 Antigravity 角色或连接有变化时，在用户配置目录核对角色发现、ACP 握手和认证能力，通过后写入 `~/.gemini/config/sacha-acp.json`（只保存可执行文件路径和认证选择，复用登录由官方 CLI 自行读取状态）。失败按事务回滚，配置未变且回读一致时直接复用。
3. **隔离验证**：可用 `--codex-home` 和 `--agy-config` 做隔离验证，但正式角色发现和 Codex 调用 Antigravity 的 ACP 连接仍以正式用户目录配置为准。

## 输出

- 试运行冲突、计划改动或最终结果面向用户展示时遵循[交互规则](../../core/interaction.md)。
- 说明创建、更新、移除或保留了哪些配置、涉及路径及验证结果（只跑预检时写明尚未写入）；有冲突或警告时说明受影响项和下一步；排障时引用 `action`、`transaction`、`delta` 或 `warning`，只在对方需要核对时附哈希。
- 分别报告文件回读、角色发现、握手和 ACP 认证保存状态；真实会话行为另按[外部 Agent 证据要求](../../adapters/external-agents.md#5-结果与证据)核对。

## 停止与禁止边界

- 写入授权限于所选工具的受管文件（选中 Antigravity 时包含供 Codex 调用的 ACP 连接配置）。选中 Codex 且新文件回读通过后，配置器会迁移归属标记与旧身份均匹配的 `sacha-readonly-worker.toml` 和 `sacha-executer.toml`；任一不符时保留旧文件、报告冲突并取消本次写入。
- 已停用的旧 DeepSeek 代理文件（`sacha-deepseek-worker.toml` / `sacha-deepseek-pro-worker.toml`）不再由本技能读取、更新或清理，保留原样。
- 本技能只管用户级代理配置，`setup-project` 管项目接入配置，均由用户明确调用。入口判断、子代理派发以及运行时是否真正只读，仍以主任务和宿主现场证据为准。
