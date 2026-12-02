---
name: setup-project
disable-model-invocation: true
description: 仅在用户明确要求配置或更新 Sacha 项目接入时使用。普通开发、读取项目规则或缺少接入配置不自动触发；用户级代理配置由 setup-agents 处理。
---

# Setup Project（项目接入）

## 功能

按用户明确请求生成或刷新项目接入配置。项目接入、规范技能和项目上下文见[术语定义](../../core/invariants.md#术语)。项目实施、文档正文和用户级代理配置由对应技能处理。

## 输入与首查

1. 按顺序核对项目根候选：用户显式目录、活跃工作区、已有 `.sacha/project.json` 或 `AGENTS.md` 所在目录、SCM 根。
   采用第一个有候选的来源。该来源无法确认唯一项目根时保留 `unresolved`。把确认的根传给生成器的 `--project-root`。
2. 刷新时从项目根的 `.sacha/project.json` 读取并沿用已有的项目规则绑定、技能加载策略、技能根目录策略、文档位置和写入策略。
   核对新发现或实际变化的技能时，用运行环境目录核实 `name`、`description` 与 `path`，必要时用 Provider 资料核对副作用。
   按[领域技能加载规则](../using-sacha/SKILL.md#领域技能加载)确认适用的加载策略。
   完整读取 `authority`/`independent` 正文和调用必需路径，只映射运行环境可见且可独立使用的技能。
3. `project.rules` 使用用户明示或本轮已选 Provider 的正式资源原始字节。

已选技能依赖独立项目数据绑定时，通过 Provider 的只读入口核对，复用有效绑定和已有禁用决定。
缺失或失效时先核对现有授权，在授权内由 Provider 的配置技能处理。
确实需要用户决定时按动作顺序第 6 步处理。
普通项目接入不授权修改用户级配置。
Provider 数据绑定由 Provider 管理，不复制到项目接入配置。

需要从已核实的宿主目录匹配 Provider 或 Skill 时，使用[查询解析器](scripts/resolve_provider_queries.py)。
`--catalog` 读取 UTF-8 JSON 对象，例如 `{"providers":[{"name":"example-provider"}],"skills":[{"name":"example-skill"}]}`。
两项均为数组，无候选时可留空。条目至少有 `name`，规范身份不同于名称时另填 `canonical`。
用可重复的 `--query` 提交查询。仅给已选条目的 `capabilities` 提议的技能传 `--load-policy '<canonical-skill>::<policy>'`。
该 CLI 只匹配所给目录数据。供 Python 调用的 `resolve_project_root()` 只判断已核实的候选。

## 动作顺序

1. [生成器](scripts/generate_project_integration.py)用 PyYAML 校验本地技能元数据，并核对正文、SHA-256、路径和可见性。
   [项目技能证据](references/project-skill-evidence.md)可用 `--project-skill-evidence` 传单个 JSON object，
   或用 `--project-skill-evidence-file <path>` 读取 UTF-8 JSON 文件（单个 object 或 object array）；
   文件参数可重复，并与内联证据合并校验。
   项目接入配置只保存规范技能身份和加载策略。
   发现缺口或冲突时，先用已有配置和可读证据解决。
   仍不满足生成器要求时保留原配置，按第 6 步处理。
   缺少 PyYAML 时报告错误，不自动安装依赖。
2. 配置文档位置：
   - 首次 Spec storage root 默认 `docs/plan`。
   - 沿用已配置的 Spec base、Roadmap root 和 Project Documentation root。
     需要新增或改变位置时使用已明确的项目约定或用户决定。
     Setup 派生 `<spec-base>/plan` 和 `<spec-base>/CONTEXT.md`，原样保存 Roadmap root，并生成 `<YYYY-MM-DD>-<short-slug>-roadmap.md` 文件模式。
   - 外部 path 标记 `non-portable`；文件系统根无效。
3. 模板目录可选。生成器校验 `profiles.json`，项目接入配置只保存其目录类型和路径。模板选择见 [`document-project`](../../internal/document-project/WORKFLOW.md#动作顺序)。
4. 读取受管块，按归属标记保留适用项、刷新同源资源、合并新来源。替换来源不明的旧段须有用户明确指定的来源，并核对原始资源。旧 `SOURCE SHA-256` 随对应内容刷新移除。
5. 刷新时让生成器复用已有配置，只提供本次需要更改的设置。
   必须整组提交的绑定列表保留原有的其他项。
   默认只读预览，可核对 `changed_files` 和 `project_config`；
   已有明确配置或刷新授权时，用 `--write` 或等价的 `--commit` 单步落盘。
   已有文件仍按 `--expected-agents-sha256` / `--expected-project-config-sha256` 核对前像，并执行原子写入与回滚保护。
6. 配置变化时重新核对实际差异。只有变化会影响权限、写入位置或实际行为，而且从已有配置、项目规则和用户决定中仍无法确定做法时，才询问需要用户决定的部分。

### 生成器常用参数

- 规格与路线图用 `--spec-base-kind` / `--spec-base`、`--roadmap-root-kind` / `--roadmap-root`。
- 项目文档用 `--documentation-policy`、`--documentation-root-kind` / `--documentation-root`、`--documentation-write-authorization`。
- 版本控制用 `--scm-provider`。规则用 `--rule-binding '<path>::<purpose>::<load-policy>'`、`--ignore-rule-candidate <path>`。
- 技能用 `--skill-root-binding '<path>::<decision>[::<authority-path>]'`、`--skill-loading '<canonical-skill>::<load-policy>'`。
  合并或移除旧加载策略时使用 `--reconcile-skill-loading`。
- Provider 规则原文用 `--project-rules-file '<canonical-skill>::<path>'`。完整参数以生成器的 `--help` 为准。

## 迁移 1.x 项目

用户授权迁移时，用 `--migrate-legacy` 试运行并核对旧文件、保留的绑定和新配置。
支持 Schema v3/v4 的受管 `workflow-rule.md` 及其 `workflow-rule.state.json`，Schema v2 Markdown 明确拒绝。
生成器优先识别旧 AGENTS 受管块的路径，默认检查 `docs/workflow-rule.md`。
非默认旧路径也可用 `--legacy-workflow-rule-path` 明确指定。
已有受管 AGENTS 时传 `--manage-agents` 与 `--expected-agents-sha256`，在已有迁移授权内用 `--write` 或 `--commit` 落盘。
若旧条目有多种加载策略，先按生成器报告确认仍有效的一项。

迁移提交 `.sacha/project.json`（JSON schema 2）并切换获准更新的 AGENTS 受管块。旧 Markdown 和状态文件原样保留，迁移后由 JSON 提供机器配置。旧文件中仍适用的自定义说明可继续作为历史资料查看，若要作为现行项目规则，应纳入已确认的规则绑定。

## 输出

- 需要用户决定时，按第 6 步询问实际缺项。提问和报告按[交互规则](../../core/interaction.md)处理。
- 说明本次新增、更新、移除或保留了哪些项目配置，并给出相应的验证结果。
  只完成预检时说明尚未写入。
  出现冲突或影响使用的警告时，指出受影响的配置和下一步。
  给出本次涉及的 `non-portable` 路径，说明换环境时需要核对什么。
  需要核对具体配置或排障时，引用工具返回的 `reconciliation`、`transaction` 或 `warning`。

## 停止与禁止边界

- 普通任务不调用；写入只来自本轮显式配置/刷新授权。标记外的 AGENTS 保持不变，写入原子且可恢复。
- 技能提供方可选。没有提供方时，仍检查当前运行环境能读取的项目技能。没有可用的技能绑定时，按项目规则使用已有工具。
- `.sacha/project.json` 保存唯一的项目接入配置与 `project-rules` 来源身份。规则正文保留在 AGENTS 受管块，任务状态及本次授权各有来源。
- Spec base、Roadmap root、Project Documentation root 和 template catalog root 各自独立；Project Context path 由 Spec base 派生。
- 模板目录的 Profile 选择和正文生成由 `document-project` 处理。
- `project-rules` 按规范技能的归属和资源完整内容合并。项目规则文件只保留一个受管区，删除须由用户明确决定。
