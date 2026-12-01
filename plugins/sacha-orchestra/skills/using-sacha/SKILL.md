---
name: using-sacha
description: >-
  需要澄清目标、范围或验收，比较会改变做法的方案，或安排完整 Spec、正式协调、独立评审、交接和恢复时使用。
  在进度里告知使用本技能时，显示短名 `using-sacha`。
  用户直接要求用 Codex、Gemini 或 CBC（CodeBuddy Code）探索或评审，明确调用本技能，或继续、返修或验收已安排的工作时也使用。
  用户明确要求标记 Spec 完成、存档当前任务或新建、更新指定项目文档时也使用。只询问含义时不执行。
  无需上述协作的普通查询、定位、只读参考 Spec 和可直接完成的开发任务在当前任务处理。
---

# Using Sacha（智能入口）

先读[交互规则第 2 节](../../core/human-interaction-contract.md#2-信息顺序与可见性)和[入口规则第 2–4 节](../../core/intake-contract.md#2-最小加载)。处理显式技能、角色或其他专门请求时，再读入口规则第 4.1 节。

读取 Core 和适配器时，先按标题定位，只取当前动作所需章节的正文。读取正式技能时读完整正文。已读且仍适用的内容直接沿用。

- 准备方案、判断是否需要用户决定或补充授权时，读[交互规则第 3 节](../../core/human-interaction-contract.md#3-human-决定与对话同步)。需要等待时再读[第 4 节](../../core/human-interaction-contract.md#4-等待用户时的最后答复)。
- 用户明确要求标记 Spec 完成或存档时，直接进入[标记完成和存档流程](../../internal/closeout/WORKFLOW.md)。明确要求新建或更新项目文档时，直接进入[项目文档流程](../../internal/document-project/WORKFLOW.md)。沿用当前请求及已有授权。
- 需要安排持续探索、正式规划、正式实施、协调或独立评审时，先读[工作流第 2.2–3 节](../../core/workflow-contract.md#22-下游-skill-读取)确定当前步骤，再读该步骤的技能或内部流程及其直接引用。
- 需要协作工具、外部代理、移交或恢复时，先读当前宿主适配器中本次动作的规则：[Codex](../../adapters/codex/runtime-adapter.md)或 [Antigravity](../../adapters/antigravity/runtime-adapter.md)。使用该宿主实际提供的发现、调用与证据入口。
