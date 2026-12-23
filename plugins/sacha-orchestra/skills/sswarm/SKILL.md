---
name: sswarm
description: 需要把多模块、多波次或跨仓任务交给 Sacha 团队并行执行（Antigravity 原生 Swarm），并在启动前先核对调研事实、规格/契约、文件归属与并发必要性时使用；单步小改、强单设备串行或无需并发时不启用。
disable-model-invocation: true
---

先别直接拉起 Swarm 成员，快速核对 3 件事：1) 目标、关键契约或 Spec 已明确（缺关键决定先补查或请拍板）；2) 真有 2 个及以上可独立交付或可 `fork` 对照的切片，且不争抢同一真机、独占运行环境或共享构建目录（单兵数步能完的小活不硬拆）；3) 明确各切片的独占文件路径（跨多仓或零重叠切片默认 `inherit` + 硬所有权清单，高冲突单 Git 仓或需同仓边写边审再选 `share`/`branch`）与验收命令。全部就绪且当前为 Antigravity 宿主时，按[Antigravity 适配器](../../adapters/antigravity/runtime-adapter.md#32-swarm-团队并行编排多单元优先载体)显式调用 `swarm` 执行（默认主会话同族、查 `models` 仅在同族内按责分档不无故跨族、中文公告板、禁二级派发，长跑波次可留轻量进度检查、需要中途审切片时外呼独立只读 Reviewer，收口用 `git diff` 核对全量越界后 `kill` 清理）；非 Antigravity 宿主按[内部协调流程](../../internal/manager/WORKFLOW.md)编排。
