# Sacha Antigravity 分流触发规则

本规则只作触发索引；完整档位表、权限边界与长程护栏以[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节为唯一事实来源：

- 准备调用 `define_subagent`、`invoke_subagent` 或 `run_workflow` 前，先读[Antigravity 适配器](../adapters/antigravity/runtime-adapter.md)第 3 节；只读调研、红队与复核角色须关闭写入与非必要 MCP，禁止用 `TypeName="self"` 裸派。
- 需消化大体积原始噪音（长日志/rollout、批量截图、跨仓广搜）或进入多轮编译、打包、真机/Editor 采样循环前，先按该第 3 节判断是否向下分流或隔离到持久子代理，避免在主会话裸扛过程噪音。
- 向下派发时的模型档位（`flash_lite` / `flash` / `pro` / `inherit`）按该第 3.1 节四档表与用户的有效选模授权执行。
