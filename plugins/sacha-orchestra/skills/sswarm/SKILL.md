---
name: sswarm
description: 需要把多模块、多波次或跨仓任务交给 Sacha 团队并行执行（Antigravity 原生 Swarm），并在启动前先核对前置调研、规格/契约、文件归属与并发必要性时使用；单步小改、强单设备串行或无需并发时不启用。
disable-model-invocation: true
---

先别直接撒出 Swarm 成员，按 Sacha 前置门禁逐项核对：1) 目标、授权、前置调研事实与关键契约或 Spec（确需留档或跨阶段交接时）是否已齐备，未齐备先补查或请拍板；2) 是否真有 2 个及以上可独立交付或可 `fork` 对照的工作单元且不争抢同一台真机、单 Unity Editor 或共享构建目录（不足、紧密耦合，或单兵数步/几分钟即可直接完成的小活，走主会话或单兵子代理，不硬拆）；3) 明确各切片的独占文件路径（跨多仓或零重叠切片默认 `inherit` + 硬所有权清单，高冲突单 Git 仓或需同仓边写边审时再选 `share`/`branch`）与验证分工；全部就绪且当前为 Antigravity 宿主时，严格按[Antigravity 适配器](../../adapters/antigravity/runtime-adapter.md#32-swarm-团队并行编排多单元优先载体)显式调用 `swarm` 工具执行（先查 `models` 按责分档与配额选模、全员中文公告板、禁二级派发、按需配轻量外部评审 Broker 与防停滞 `monitor`、收口核对全量 diff 越界后 `kill` 清理），非 Antigravity 宿主则按[内部协调流程](../../internal/manager/WORKFLOW.md)走当前宿主的多单元编排。
