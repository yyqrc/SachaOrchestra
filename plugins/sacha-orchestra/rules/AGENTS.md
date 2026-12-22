# Sacha Antigravity 分流触发规则

本规则随插件全局常驻，只做触发索引；完整档位表、Swarm 编排与护栏看[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节：

- 调 `define_subagent`、`invoke_subagent`、`swarm` 或 `run_workflow` 前，先看适配器第 3 节。子代理保持单层派发（`EnableSubagentTools: false`），纯代码只读调研直接用内置 `research` 或关写工具（`EnableWriteTools: false`），结束后用 `git diff` 核对有没有改到范围外。
- 遇到 2 个以上能独立完成的任务、多波次施工配外部评审，或需要 `fork`/多模型对照探索时，优先走 Swarm：先读 [sswarm](../skills/sswarm/SKILL.md) 再调 `swarm`，不满足条件时不擅自开。
- 预计耗时超过 30 秒或输出超过 20KB 的构建/打包命令，以及大体积日志和截图整理，能委派时主会话不直接跑，交给 `flash` / `flash_lite` 子代理处理（重复构建通过 `send_message` 复用同一个子代理），等待期间并行做无冲突的只读准备。
- 子代理按适配器第 3.1 节档位表（`flash_lite` / `flash` / `pro` / `inherit`）按难度和成本选型；Swarm 默认沿用主会话同族模型（核心开发不传 `model` 或选同族高档，轻量角色查 `models` 后仅选同族低/中档），除非用户指定、异构对照或同族限流/配额告警，不主动跨族选模型。
