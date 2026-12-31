---
name: call-agent
description: 点名本机外部助手（如 Codex/GPT、Gemini 或当前环境已配置的其他外部 Agent）做单次咨询、出方案、审阅或委派时使用。正式 Spec 评审、重要 Grill、正式独立评审或多阶段编排归 using-sacha。
---

# Call Agent（快捷外部协同）

你是主助手，目标、取舍与最终结论归你。用户点名本机外部助手做单次咨询、看方案、审改动或获授权委派时，按本技能调用当前环境已配置的外部调度通道（本地代理服务、MCP 或已注册外部 CLI），未配置额外通道时回退插件自带的官方原生 CLI 脚本；正式方案评审、重要 Grill、正式独立评审或跨阶段返修仍走 [using-sacha](../using-sacha/SKILL.md)。

## 支持对象与选路

- **Antigravity 宿主默认主路：Codex（GPT）**
  - 只读看方案 / 审改动 / 咨询：优先经当前环境已配置的外部调度通道调用，未配置通道、离线或需强制只读沙箱时回退插件自带的无头 [codex_exec.py](../../adapters/antigravity/scripts/codex_exec.py)。
  - 明确要求派活改代码 / 跑测试 / 交接 / 持续长聊：遵循[单写入者边界](../../core/invariants.md#职责与写入边界)，经当前环境已配置的可写外部调度通道委派（按需建 worktree 或独立会话），收回后必跑 `git status` / `git diff` 与验证核对。
- **Codex 宿主点名 Gemini**：按[Codex 适配器](../../adapters/codex/runtime-adapter.md#32-antigravity-acp)调用（优先已配置外部通道，或回退自带的 `agy_acp.py`）。
- **其他已配置的外部 Agent / CLI（如提供审美/品位视角或轻量快审能力）**
  - 只读看方案 / 审改动 / 咨询：经当前环境已配置的只读外部通道或只读参数调用（角色能力分档见[外部 Agent 共用约定](../../adapters/external-agents.md#3-外部模型角色分档)）。
  - 明确要求改代码 / 跑测试 / 交接 / 持续长聊：遵循[单写入者边界](../../core/invariants.md#职责与写入边界)，经已配置的可写通道委派，收回后必跑 `git status` / `git diff` 与验证核对。

## 收回与核对

- 外部回复一律视作线索，回真实代码或实测证据核实后再采纳；判断有无越界改文件，以收口 `git status` / `git diff` 为准。
- 通道离线、未配置或鉴权失效时直接提示用户处理，不拿只读外部通道顶替可写委派，也不原地反复重试；信任边界与复评约束见[外部 Agent 共用约定](../../adapters/external-agents.md)。
