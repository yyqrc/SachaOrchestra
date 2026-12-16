# Sacha Antigravity 分流触发规则

本规则只作触发索引；完整档位表、Swarm 编排铁律、权限边界与长程护栏以[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节为唯一事实来源：

- 准备调用 `define_subagent`、`invoke_subagent`、`swarm` 或 `run_workflow` 前，先读[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节；纯只读调研、红队与独立复核须走 `define_subagent` 关闭写入与非必要 MCP，禁止用 `TypeName="self"` 裸派；未获有效授权、显式 `/swarm`/`/sswarm` 或既有活跃 Swarm 时禁止擅自调用 `swarm`。
- **多单元/多波次/多路探索优先走 Swarm**：遇 2+ 个可切分独立工作单元（含跨仓或单仓零重叠切片）、多波次施工与流水线外部评审，或需 `fork`/精确绑模的多路对照探索，且具备有效授权（含常驻授权或显式 `/sswarm`/`/swarm`）并通过第 3.2 节前置门禁时，优先按第 3.2 节拉起 `swarm`（先查 `models` 按责分档与配额选模、全员中文公告板、禁二级派发、正式独立评审走轻量外部 Broker 或退回第 3.1 节零继承只读子代理、收口核对全量 diff 越界）。
- 遇单次重型编译/链接/打包（预计 `> 30s` 或原始输出 `> 20KB`）及大体积日志/采集记录/rollout 消化时（可委派时）主会话零直跑，连同批量截图、跨仓广搜、多步运行态测试与截图/录屏取证、真机/Editor 采样循环一并按该第 3.1 节对应档位下沉（重型构建与高噪执行经 `send_message` 复用持久 `flash` 子代理）；后台构建或设备采样等待空档，同步重叠无争用的只读准备（目标分支分叉预检、相邻惯例核对、验证与交付准备）。
- 向下派发时的子代理档位（`flash_lite` / `flash` / `pro` / `inherit`）按第 3.1 节四档表与有效选模授权执行；Swarm 精确选模与配额热切按第 3.2 节与有效授权执行。
