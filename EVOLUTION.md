# Sacha Orchestra 演进路线图

> 本文只保存当前版本身份、待发布 Scope、breaking boundary、成熟度和尚未实施的长期方向；成熟度只记录已经完成的关键证据和具体已知问题，不枚举未触发的验证项。现行产品入口、流程、Owner、验证与发布规则由 `PLUGIN_DESIGN.md`、`AGENTS.md` 和对应 Runtime Owner 定义。

## 当前版本线

- 当前发布版本：`2.0.2`。发布身份以 annotated tag `v2.0.2` 及远端核对结果为准。
- 当前源码版本：`2.0.2`。
- `2.0.2` 加固技能与发布校验门禁（图标路径、`skills` 清单与删改技能资产触发校验）、对齐文档/脚本契约与文档生成器代码围栏隔离、统一 Windows CLI 查找顺序、收口高频规则跳读与排版，并补强 `codex_queue.py` / `codex_exec.py` / `acp_common.py` 的超时与异常脱敏诊断。该版经全量 233 项源码单测、17 个技能校验、插件 Markdown 链接与锚点检查及双边独立评审（`Accepted`）核实。
- `2.0.1` 修复 `setup-project` 在应用 `ignore` 前扫描技能目录的问题（47 项定向测试与 `G:/COD/Client` schema 2 迁移核验）。

## 关键基线

- 发布包保留 13 个公开技能和两份宿主清单。Antigravity 的普通调查、规划、实施和自检由主会话推进，原生子代理派发保持暂停。跨模型探索和独立评审以适配器为准。
- 项目接入使用唯一的 `.sacha/project.json`（JSON schema 2），按 Skill 级证据校验并单步写入。获授权时可迁移 1.x Schema v3/v4，原样保留历史文件。
- `2.0.0` 发布基线为 220 项源码单测、17 个技能校验和本地链接与锚点检查通过，Wave 1–4 经 Codex 与 Antigravity 独立复核达成 `Accepted`。这些结果覆盖发布时的源码和对应测试场景。

## 兼容边界

- 支持 Codex 和 Antigravity。Claude Code、DeepSeek Harness（DSH）、Cursor 与 Pi 的旧适配或市场入口已移除。Codex 原生子代理要求当前 v2 能力，旧接口和型号自动回退已移除。
- Codex 实施代理使用 `sacha-executor.toml`（`sacha_executor`）。获授权的 setup 仅清理归属和旧身份均匹配的 `sacha-executer.toml`，归属有冲突的文件及既有 DeepSeek 安装文件保留。
- CBC 新会话需要显式或本机配置提供模型，续接默认沿用回执中的型号。自定义入口由发布目录外的本机配置提供。
- 发版与项目接入各自授权。旧项目文件及部署 Profile 由后续获授权的 setup 单独处理。历史 Spec 保留原状态，新 Spec 统一使用「待批准」「已批准」「已完成」。

## 后续方向

- `2.0.x` 优先修复文档与脚本契约、发布和技能校验、Windows CLI 查找及生成器的局部兼容问题，沿用现有接入与协作边界。
- `2.1` 再评估移除文档生成器旧 `SECTIONS` / `ai_handoff` 路径。跨仓库协调、额外运行环境和更复杂的调度仍按真实需求评估。
