# Sacha Orchestra

> 文档身份：插件发布使用；位于发布 `root` 内。

Sacha Orchestra 是一套跨宿主的项目工作流插件。这里列出安装后可用的入口，以及各项运行规则的位置。

## 默认入口

Codex 与 Antigravity（反重力）先根据 `using-sacha` 的简短说明判断当前任务是否需要专门的探索、规划、协调、评审或恢复。普通请求在当前任务直接处理。你也可以在任一宿主中主动调用入口，具体发现与调用方式见对应适配器。

日常按请求只读探索，或在已确认范围内实施和验证。继续已有任务时沿用有效决定、授权和工作记录。需要专门步骤时由[入口技能](skills/using-sacha/SKILL.md)选择。另开任务、向指定任务发消息、安装和发布分别核对[授权](core/invariants.md#授权与范围)。

## 显式入口

- 高级入口：`planner`、`executor`、`reviewer`；显式 `explore` 在窄授权下只读调查，可按[探索卡](skills/explore/SKILL.md)保存必要决定或预览独立界面草稿。
- 明确调用 `roadmap` 可编写长期项目路线图，必要时用 `explore` 补齐事实。路线图由 `document-project` 保存到配置指定的目录。需要另开任务编写 Spec 时，会说明新任务的目标并沿用已有创建授权。路线图的写入授权只适用于原任务。
- 明确要求写项目文档时，`using-sacha` 直接进入[项目文档流程](internal/document-project/WORKFLOW.md)。
  明确指定的合规发布文档路径覆盖本次写入，其他目标按项目接入配置处理。
  [自动存档](internal/document-project/WORKFLOW.md#自动存档)沿该流程。
- 明确要求「把 Spec 标为已完成」或「存档」时，`using-sacha` 直接进入[收尾流程](internal/closeout/WORKFLOW.md)。完成条件满足时只更新原规格状态行。两项一起请求时，先标记完成，再写入存档。
- `sacha-feedback` 只由 Human 在另一个真实任务手动调用，可提交流程问题、使用反馈或插件开发想法。来源任务交付唯一目标任务 reference 后结束，目标任务按普通任务重新判断。
- [内部协调流程](internal/manager/WORKFLOW.md)仅供主任务在需要统一协调时读取。
- `setup-project`、`setup-agents` 是主流程外显式配置能力，不属于 workflow 入口。

入口不会扩大写入、安装、Git、发布、远程资源或高影响动作授权。

## 一句话技能

这四个技能可独立使用，正文各一句，不依赖工作流或角色切换。

- [crazy](skills/crazy/SKILL.md)：大胆的方向和方案。
- [mirror](skills/mirror/SKILL.md)：复述对目标和问题的理解。
- [talking](skills/talking/SKILL.md)：帮助准确表达想法。
- [cure](skills/cure/SKILL.md)：针对重复错误给出防错方案及验证方法。

`crazy` 和 `cure` 只提供建议和方案。

## 运行规则

- [共同规则](core/invariants.md)定义授权、单写入者、评审独立性、证据和术语。[交互规则](core/interaction.md)规定提问、进度及交付。
- [using-sacha](skills/using-sacha/SKILL.md) 判断入口。
  按任务读取[规划](skills/planner/SKILL.md)、[执行](skills/executor/SKILL.md)、[评审](skills/reviewer/SKILL.md)或[协调与交接](internal/manager/WORKFLOW.md)。

项目接入使用项目根的 `.sacha/project.json`。

- [Codex Adapter](adapters/codex/runtime-adapter.md)支持主任务派发原生子代理。
  [Codex 外部 Agent 调用说明](adapters/codex/runtime-adapter.md#32-antigravity-acp)说明只读探索、评审和续接，日常优先选用获准的 Gemini；OMP（Opus）严格仅用于 L2 双模型评审或用户明确指定（CBC 仅用于显式指定）。
- [Antigravity Adapter](adapters/antigravity/runtime-adapter.md)在主会话完成普通调查、规划、实施和自检。跨模型探索、独立评审与桌面协同自动优先选用获准的本机 Codex（已获桌面协同授权且共享底座在线时优先走 Codex 桌面协同，便于在桌面端查看复核 GPT 内容）；OMP（Opus）严格仅用于 L2 双模型评审或用户明确指定（CBC 仅用于显式指定）。独立顶层会话的评审用途见适配器。
- [外部 Agent 共用约定](adapters/external-agents.md)说明只读调用、续接、回执、失败恢复及 OMP / CBC 配置。

源码和文档用于核对规则与实现。需要确认插件是否已安装、新会话能否发现它、子代理能否派发或实际运行行为时，分别用对应场景的直接证据判断。
