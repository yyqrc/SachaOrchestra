# Codex 外部 Agent 调用说明

本文负责 Codex 主任务的外部 Agent 选路和 Gemini ACP 调用。调用、续接和回执按[外部 Agent 共用约定](../external-agents.md)处理。

## 1. 选路

规划用 GPT，实施按[原生选型规则](runtime-adapter.md#3-子代理类型模型与推理强度)处理。

Gemini 和 CBC 都承担只读探索和独立评审。先核对本次获准调用的服务、费用和资料范围。用户指定服务时按其选择派发。自动选择时，按 Gemini、CBC 的顺序选第一个可用且获准的服务。只需要一路外部意见时选一个服务。外部额度有限时，优先留给重要方案质询、方案评审和高风险结果评审。

**探索。** 自动选型时，脑暴优先用外部 Agent，普通调查优先用 GPT。探索和简化调查派 `sacha-explorer`。重要方案质询由 GPT 和选中的外部 Agent 各自核对，按 [Explore](../../skills/explore/SKILL.md#工作与交付) 处理证据和分歧。只有一路结果时按实际证据交付。

**评审。** [评审条件](../../skills/reviewer/SKILL.md#进入评审)要求独立方案评审或 L1 结果评审时，优先派外部 `sacha-reviewer`。L2 由独立的外部 Reviewer 和 GPT Reviewer 审查同一基线。

只需要一路结果且没有可用并获准的外部服务时，按 Codex 原生路径处理。其余情况按[共有的失败与恢复规则](../external-agents.md#2-失败和恢复)和 [Codex 错误与恢复映射](runtime-adapter.md#31-错误与恢复)处理。

CBC 调用及本机配置见[共用说明](../external-agents.md#3-cbccodebuddy-code-acp)。

## 2. Gemini：Antigravity ACP

使用 [agy_acp.py](scripts/agy_acp.py)，读取 [setup-agents](../../skills/setup-agents/SKILL.md) 保存的连接和认证并随调用握手。缺少连接或认证选择时返回 `not_configured`。工作目录须已核实角色来源和权限；项目有同名角色或包含超出授权的资料时，使用仅含获准输入与角色配置的隔离目录。

客户端使用 `agy acp --agent <角色名> --sandbox`，每个源目录单独传一次 `--add-dir`。

评审默认用 Neon Mid，传 `--set-config model=gemini-4-neon --set-config thought_level=medium`。有指定型号或推理级别时，按回执的 `config_options` 传入并核对实际选项，两项都指定时先选模型。续接重传已确认的选项。

## 3. 证据

外部回复按[结果与证据](../external-agents.md#4-结果与证据)展示，其他运行证据见 [Codex 适配器](runtime-adapter.md#4-进度与证据边界)。
