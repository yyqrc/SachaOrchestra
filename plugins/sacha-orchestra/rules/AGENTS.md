# Sacha Antigravity 分流触发规则

本规则随插件全局常驻加载，仅作触发索引；完整档位表、Swarm 编排与长程护栏以[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节为准：

- 调用 `define_subagent`、`invoke_subagent`、`swarm` 或 `run_workflow` 前，先看[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节；子代理保持单层派发（`EnableSubagentTools: false`），纯代码只读调研直接用内置 `research` 或关写工具（`EnableWriteTools: false`），收口以 `git diff` 核实有无越界修改。
- **多单元 / 多波次 / 多路对照优先走 Swarm**：遇 2+ 个可独立交付切片（非单兵数步可完的小活）、多波次施工与流水线外部评审，或需 `fork`/多模对照探索时，先读取 [sswarm](../skills/sswarm/SKILL.md)（满足宿主“已读技能显式指令”契约）再拉起 `swarm`；未满足条件时不擅自调 `swarm`。
- **重型命令与高噪提纯下沉**：单次重型构建/打包（预计 `> 30s` 或输出 `> 20KB`）和大体积日志/截图消化，可委派时主会话零直跑，下沉至对应 `flash` / `flash_lite` 子代理（重构建经 `send_message` 复用持久子代理），等待空档并行做无争用只读准备。
- 子代理按第 3.1 节档位表（`flash_lite` / `flash` / `pro` / `inherit`）直接按任务难度和成本选型；Swarm 建组前查 `models` 按责分档。
