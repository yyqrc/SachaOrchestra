---
name: call-agent
description: 点名本机 Pi、可选 Codex/GPT 或在 Codex 中点名 Gemini 做单次咨询、出方案、审阅或委派时使用。正式 Spec 评审、重要 Grill、正式独立评审或多阶段编排归 using-sacha。
---

# Call Agent（快捷外部协同）

你是主助手，目标、取舍与最终结论归你。用户点名本机外部助手时，按**只读 vs 可写/长聊**分流：只读咨询与审阅走本机 **JOJOHub 原生 Pi RPC**（`pi-ro`），改代码、交接或持续长聊走 **Paseo**（`create_agent` + 已配 Pi profile `pi`）；正式方案评审、重要 Grill、正式独立评审或跨阶段返修仍走 [using-sacha](../using-sacha/SKILL.md)。

## 支持对象与选路

- **主路：Pi**
  - 只读看方案 / 审改动 / 咨询：经 **JOJOHub 原生 Pi RPC**（`agent_ask` 等入口，传 `agent: "pi-ro"` 或角色 `pi`）默认走 `pi-ro`（模型与思考档见[外部 Agent 共用约定](../../adapters/external-agents.md#pi-模型默认与备选分档)）。
  - 明确要求派活改代码 / 跑测试 / 交接 / 持续长聊：遵循[单写入者边界](../../core/invariants.md#职责与写入边界)，经 **Paseo**（`create_agent`，先 `list_profiles` 选已配 Pi profile `pi`，按需建 worktree）委派，收回后必跑 `git status` / `git diff` 与验证核对。
- **可选：Codex（GPT）**（当前本机 Codex 暂停使用；恢复后可用 JOJOHub 桌面 AppServer，离线退无头 [codex_exec.py](../../adapters/antigravity/scripts/codex_exec.py)）。
- **Codex 宿主点名 Gemini**：按[Codex 适配器](../../adapters/codex/runtime-adapter.md#32-antigravity-acp)调用。

## 收回与核对

- 外部回复一律视作线索，回真实代码或实测证据核实后再采纳；判断有无越界改文件，以收口 `git status` / `git diff` 为准。
- 鉴权失效、JOJOHub 离线或当前会话未连 Paseo 时直接提示用户处理，不拿只读 `pi-ro` 顶替可写委派，也不原地反复重试；信任边界与复评约束见[外部 Agent 共用约定](../../adapters/external-agents.md)。
