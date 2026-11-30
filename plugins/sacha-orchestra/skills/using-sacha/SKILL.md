---
name: using-sacha
description: >-
  需要澄清目标、范围或验收，比较会改变做法的方案，或安排完整 Spec、正式协调、独立评审、交接和恢复时使用。
  在进度里告知使用本技能时，显示短名 `using-sacha`。
  用户直接要求用 CBC（CodeBuddy Code）或 Gemini 探索、review，明确调用本技能，或继续、返修或验收已安排的工作时也使用。
  无需上述协作的普通查询、定位、只读参考 Spec 和可直接完成的开发任务在当前任务处理。
---

# Using Sacha（智能入口）

先读[交互规则第 2 节](../../core/human-interaction-contract.md#2-信息顺序与可见性)和[入口规则第 2–4 节](../../core/intake-contract.md#2-最小加载)。处理显式技能、角色或其他专门请求时，再读入口规则第 4.1 节。

读取 Core 和适配器时，先按标题定位，只取当前动作所需章节的正文。读取正式技能时读完整正文。已读且仍适用的内容直接沿用。

- 准备方案、判断是否需要用户决定或补充授权时，读[交互规则第 3 节](../../core/human-interaction-contract.md#3-human-决定与对话同步)。需要等待时再读[第 4 节](../../core/human-interaction-contract.md#4-等待用户时的最后答复)。
- 需要安排持续探索、正式规划、正式实施、协调或独立评审时，先读[工作流第 2.2–3 节](../../core/workflow-contract.md#22-下游-skill-读取)确定当前步骤，再读该步骤的技能及其直接引用。
- 在 Codex 中通过 CBC 或 Gemini 探索、review 或续接时，直接读[外部 Agent 调用说明](../../adapters/codex/external-agents.md)的共用规则和所选服务章节，按其中的入口调用、保存回执并处理续接。
- 需要调用其他宿主协作工具、移交或恢复时，先读当前宿主的适配器中本次动作的规则：[Codex](../../adapters/codex/runtime-adapter.md)、[Claude Code](../../adapters/claudecode/runtime-adapter.md)或 [DeepSeek Harness](../../adapters/dsh/runtime-adapter.md)。
