---
name: setup-project
disable-model-invocation: true
description: 仅在用户明确要求配置或更新 Sacha 项目接入时使用。普通开发、读取项目规则或缺少接入配置不自动触发；用户级代理配置由 setup-agents 处理。
---

# Setup Project（项目接入）

## 功能

按用户明确请求生成或刷新项目的 Sacha 接入配置（`.sacha/project.json` 及受管的规则块）；项目接入配置、规范技能和项目上下文的定义见[共同规则](../../core/invariants.md#术语)。项目实施、文档正文和用户级代理配置由各自技能负责。

## 输入与首查

1. **确定唯一项目根**：按顺序检查候选来源——用户显式指定的目录 → 活跃工作区 → 已有 `.sacha/project.json` 或 `AGENTS.md` 所在目录 → SCM 根目录，采用第一个有候选的来源。如果该来源无法确定唯一项目根，保持 `unresolved`；确认后传给生成器的 `--project-root`。
2. **刷新时沿用已有配置**：从项目根的 `.sacha/project.json` 读取并沿用已有的项目规则绑定、技能加载策略、技能目录策略、文档位置和写入策略。如果 `AGENTS.md` 受管块已指向该配置但文件缺失，先恢复原配置。核对新发现或有变化的技能时，以当前宿主目录的 `name`、`description`、`path` 为准，必要时查阅 Provider 资料核对副作用，按[领域技能加载规则](../using-sacha/SKILL.md#领域技能加载)确定加载策略；完整读取 `authority`/`independent` 技能正文和必需路径，只映射当前宿主可见且能独立使用的技能。
3. **规则原文来源**：`project.rules` 只采用用户明示或本轮已选 Provider 的正式资源原始字节。

如果已选技能依赖独立的项目数据绑定，通过 Provider 的只读入口核对并复用有效绑定或禁用决定；缺失或失效时先检查授权，在授权内交给 Provider 自己的配置技能处理，需要拍板时按动作顺序第 6 步询问用户。普通项目接入不授权修改用户级配置，也不把 Provider 的数据绑定复制进 `.sacha/project.json`。

需要从宿主目录匹配 Provider 或技能时，使用[查询解析器](scripts/resolve_provider_queries.py)：`--catalog` 读取 UTF-8 JSON 对象（例如 `{"providers":[{"name":"example-provider"}],"skills":[{"name":"example-skill"}]}`，两项均为数组、无候选可留空，条目至少含 `name`，规范身份与名称不同时补填 `canonical`），用可重复的 `--query` 查询，仅对已选条目的 `capabilities` 提议技能传 `--load-policy '<canonical-skill>::<policy>'`。该脚本只匹配传入的目录数据，Python 函数 `resolve_project_root()` 也只判断已核实的候选。

## 动作顺序

1. **校验本地技能与证据**：[生成器](scripts/generate_project_integration.py)用 PyYAML 校验本地技能元数据，核对正文、SHA-256、路径和可见性。[项目技能证据](references/project-skill-evidence.md)可用 `--project-skill-evidence` 传单个 JSON 对象，或用可重复的 `--project-skill-evidence-file <path>` 读取 UTF-8 JSON 文件（单对象或对象数组），合并校验。技能评估只保存规范技能身份和加载策略。发现缺口或冲突先用已有配置和可读证据解决，仍不满足要求时保留原配置并按第 6 步处理。缺少 PyYAML 时直接报错，不自动安装依赖。
2. **配置文档位置**：首次接入默认 Spec 目录为 `docs/plan`；刷新时沿用已配置的 Spec `base`、Roadmap `root` 和 Project Documentation `root`，变更须依据明确项目约定或用户决定。生成器会从 `<spec-base>` 派生 `<spec-base>/plan` 和 `<spec-base>/CONTEXT.md`，原样保存 Roadmap `root`，并生成 `<YYYY-MM-DD>-<short-slug>-roadmap.md` 文件模式。项目根之外的路径标为 `non-portable`，文件系统根目录视为无效。
3. **模板目录（可选）**：绑定模板目录时，直接指定存放 Markdown 模板文件的普通目录（无需 `profiles.json`），接入配置只保存目录类型和路径；具体模板选择见 [`document-project`](../../internal/document-project/WORKFLOW.md#动作顺序)。
4. **更新 AGENTS 受管块**：项目接入或刷新包含受管块时传 `--manage-agents`，确保直接处理也会读取实施策略。仅获准改配置时保留项目指令，说明未刷新受管块的影响。读取受管块，按归属标记保留适用项、刷新同源资源、合并新来源；替换来源不明的旧段必须有用户明确指定的来源并核对原始资源，旧的 `SOURCE SHA-256` 随内容刷新一并移除。
5. **预览与原子落盘**：刷新时让生成器复用已有配置，只传本次要改的项（须整组提交的绑定列表保留原有其他项）。默认先只读预览 `changed_files` 和 `project_config`；有明确配置或刷新授权时，用 `--write`（或等价的 `--commit`）一步落盘。更新已有文件时，通过 `--expected-agents-sha256` / `--expected-project-config-sha256` 核对写入前的原文件哈希，并执行原子写入与回滚保护。
6. **只问真正无法确定的变化**：配置变动后核对实际差异，只有会影响权限、写入位置或实际行为，且靠已有配置、项目规则和用户决定仍无法确定时，才向用户确认缺项。

### 生成器常用参数

- 项目默认[实施策略](../../core/invariants.md#实施策略)用 `--implementation-policy strict` 或 `--implementation-policy adaptive`。仅在用户明确设置项目默认值时传入，刷新省略则保留原值，未配置的项目不补字段。旧版严格校验顶层字段，混用旧版时先升级所有读取此配置的插件。
- 规格与路线图：`--spec-base-kind` / `--spec-base`、`--roadmap-root-kind` / `--roadmap-root`
- 项目文档：`--documentation-policy`、`--documentation-root-kind` / `--documentation-root`、`--documentation-write-authorization`
- 版本控制与规则：`--scm-provider`、`--rule-binding '<path>::<purpose>::<load-policy>'`、`--ignore-rule-candidate <path>`
- 技能：`--skill-root-binding '<path>::<decision>[::<authority-path>]'`、`--skill-loading '<canonical-skill>::<load-policy>'`，合并或清理旧加载策略时加 `--reconcile-skill-loading`
- Provider 规则原文：`--project-rules-file '<canonical-skill>::<path>'`（完整参数以生成器 `--help` 为准）

## 输出

- 需要用户决定时按第 6 步询问缺项，提问和汇报遵循[交互规则](../../core/interaction.md)。
- 说明本次新增、更新、移除或保留了哪些配置以及验证结果；只跑预检时明确说明尚未写入。有冲突或影响使用的警告时，指出受影响项和下一步；列出涉及的 `non-portable` 路径及换环境时要核对什么。需要核对细节或排障时，引用工具返回的 `reconciliation`、`transaction` 或 `warning`。

## 停止与禁止边界

- 普通任务不调用本技能；写入权限仅来自本轮明确的配置或刷新授权。受管标记外的 `AGENTS.md` 内容保持不变，写入原子且可回滚。
- 技能提供方（Provider）是可选的；没有 Provider 时依然检查当前宿主能读取的项目技能，没有可用绑定时按项目规则直接用现有工具。
- `.sacha/project.json` 只保存项目接入配置和 `project-rules` 来源身份，规则正文放在 `AGENTS.md` 受管块，任务状态和本次授权各有独立来源。
- Spec `base`、Roadmap `root`、Project Documentation `root` 和模板目录 `root` 各自独立；Project Context `path` 由 Spec `base` 派生。模板选择和正文生成交给 `document-project`。
- `project-rules` 按规范技能的归属和完整资源内容合并；项目规则文件只保留一个受管区，删除须由用户明确决定。
