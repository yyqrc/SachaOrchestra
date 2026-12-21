---
name: call-agent
description: 点名本机 GPT/Codex、CBC、OMP 或在 Codex 中点名 Gemini 做单次咨询、出方案、审阅或委派时使用。正式 Spec 评审、重要 Grill、L1/L2 或多阶段编排归 using-sacha。
---

# Call Agent（快捷外部协同）

你是主助手，目标、取舍与最终结论归你。用户点名本机外部助手时，直接经本机 **JOJOHub**（统一 AppServer + ACP 透传）调用；正式方案评审、重要 Grill、L1/L2 或跨阶段返修仍走 [using-sacha](../using-sacha/SKILL.md)。

## 支持对象与选路

覆盖本机 **GPT（Codex）**、**CBC**、**OMP**（Codex 宿主下另支持 **Gemini**）：

- **只读看方案 / 审改动 / 咨询**：
  - 调 **GPT**：优先 JOJOHub（桌面 AppServer），离线退无头 [codex_exec.py](../../adapters/antigravity/scripts/codex_exec.py)。
  - 调 **CBC** / **OMP** 及其他注册 Agent：统一经 JOJOHub ACP 透传。
  - Codex 点名 **Gemini**：按[Codex 适配器](../../adapters/codex/runtime-adapter.md#32-antigravity-acp)调用。
- **派活实施 / 跑验证（写入）**：遵循[单写入者边界](../../core/invariants.md#职责与写入边界)，经 JOJOHub 委派给本机 Codex（用户明确指定 **CBC** / **OMP** 实施或测试时同样经 JOJOHub 可写通道委派），收回后核对 `git diff` 与验证证据。

## 收回与核对

- 外部回复一律视作线索，回真实代码或实测证据核实后再采纳；判断有无越界改文件，以收口 `git status` / `git diff` 为准。
- 鉴权失效或 JOJOHub 离线直接提示用户处理，不原地反复重试；详细规则见[外部 Agent 共用约定](../../adapters/external-agents.md)。
