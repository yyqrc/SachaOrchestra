# Project Documentation（项目存档）

## 功能

在既有授权内，以原子写入方式生成或更新用户明确请求的项目文档、Roadmap，或符合条件的自动存档。文档正文只写能让项目读者独立看懂并使用的内容。

## 输入与首查

1. **先识别调用入口，再决定是否读取 `.sacha/project.json`**：
   - **用户直接指定符合要求的项目内发布文档路径**：用户在文档请求里直接给出了项目 `root` 内的 Markdown 文件路径，且文档类型是 `change-archive` 或 `system-guide`。这种入口直接沿用该请求的写入授权（`trigger: "human-request"`），无需读取项目接入配置；根据文件是否存在选 `create` 或 `update`（更新时读取原文并算出 `expected_target_sha256`）。由配置派生的目录、Roadmap 和 Project Context 不走这个入口，即使请求里提到了路径，也按下面对应规则处理。
   - **其他显式文档请求**：用户明确要求写文档，但未指定符合上述条件的发布文档路径时，按项目根目录的 `.sacha/project.json` 处理。缺配置时先准备可独立完成的正文。只有已获明确配置授权时才用 [setup-project](../../skills/setup-project/SKILL.md) 补齐，否则暂停依赖该配置的写入并说明缺项。
   - **由 Roadmap 技能调用**：直接沿用 Roadmap 选好的 `template_profile`、完整正文和写入参数（阶段、依赖和对应 Spec 由 Roadmap 决定）。
   - **由 `closeout` 转发的显式存档**：以 `trigger: "human-request"` 按显式请求处理，不读取、修改或替代 Spec。
   - **自动存档**：使用 `trigger: "goal-closeout"`，只采用已完成 Spec 对应的最终事实。
2. **按实际结果匹配文档类型与落盘位置**：
   - 实施报告和证据引用留在 Spec 或任务约定的工作记录位置，不塞进项目文档。
   - `change-archive` 记录值得长期留存的变更或必要的接手说明，`system-guide` 说明长期使用与维护方式；用户直接指定符合要求的路径时写入该 `path`，其他模式写入配置的项目文档目录。
   - `roadmap` 只写入项目接入配置里的 Roadmap `root`，文件名固定为 `<YYYY-MM-DD>-<short-slug>-roadmap.md`。
   - `project-context` 只按项目上下文的内容边界，写入 Project Context path 指定的 `CONTEXT.md` 受管区。

## 自动存档

当项目文档策略为 `on-request` 时，只响应用户明确请求，不做自动存档。只有当策略为 `required-at-closeout`、唯一已批准的 Spec 已经核实完成、且已有本次写入授权时，主任务才考虑自动存档，并且只在确实存在值得长期留存的行为/接口/设计/运维变化，或后续接手者确实需要现状、取舍、限制和入口时才写。如果现有 Spec 或文档已经覆盖了同样目的，直接引用即可；如果只是补充接手说明、没有持久产品变更，用 `change-archive` 并设 `persistent_product_delta: false`。项目上下文的候选项在最终实现和 Review 证据确认后，按写入授权更新。

如果自动存档缺少授权，或者用途、内容还需要用户决定，就直接跳过并说明原因。写入失败时保留 Spec 的完成状态并报告原因。作为验收条件的文档以及组合请求的顺序按[收尾流程](../closeout/WORKFLOW.md)执行。

## 动作顺序

1. **选一次模板**（用于 `change-archive`、`system-guide` 或 `roadmap`）：如果绑定了模板目录，读取其中的 `profiles.json`（写入满足首查条件的发布文档路径时由调用方提供项目内模板目录路径，其他模式沿用接入配置）：
   - 按 `document_type` 过滤，再根据 `primary_purpose`、`primary_question`、`choose_when`、`avoid_when` 和内容要求选出最匹配的模板配置。如果几个候选项只是排版风格不同，更新沿用原文档样式，新建沿用项目同类文档样式；没有可核实先例时，选清单里第一个等价项。
   - 如果根据当前请求和项目先例仍存在实质差异需要用户拍板：自动存档直接跳过；用户明确请求或验收要求的文档按 `tie_policy: ask-human` 只询问这个差异。
   - 选定后只读取该 Profile 的 `template`，正文覆盖 `required_topics`，可选结构按 `generation_policy` 和项目既有样式处理；局部更新时保留范围外的原文和结构。
   - 如果项目没绑定模板目录，直接用插件内置模板：`canonical-change-archive-v1`、`canonical-system-guide-v1` 或 `canonical-roadmap-v1`。
2. **`project-context`**：结合最终 Spec、真实证据、Review 结论和现有 `CONTEXT.md` 复核本任务候选项，按[项目上下文输入](assets/project-context.json)提交，不走模板目录。
3. **`roadmap`**：直接把[路线图文档输入](assets/roadmap.json)交给生成器校验并写入，章节语义和旧标题兼容遵循 [Roadmap 技能](../../skills/roadmap/SKILL.md)。
4. **整理正文**：写清文档主题和目标读者，保留项目要求的条件、约束和例外。正文只写项目当前真实状态，把任务过程留在工作记录里，并清干净所有占位符和模板说明。如果局部更新时因为范围外的原文导致整篇校验失败，保留原文不变并说明具体原因。
5. **调用生成器校验与落盘**：目标、内容和授权都清楚后，调用[文档生成器](scripts/generate_project_document.py)（以下路径相对本流程文件目录）：
   `python -B scripts/generate_project_document.py --project-root <root> --input-json <json> --write`
   用户要求预览，或需要先只读检查目标、冲突和影响时，去掉 `--write` 试跑。写入时生成器同样会校验目标、模板、授权和文件原状态：
   - `change-archive` 和 `system-guide` 的 JSON 共有字段：`schema_version`（字符串 `"1"`）、`document_type`、`title`、`trigger`、`persistent_product_delta`（布尔值）、`template_profile`（所选 Profile ID）和 `rendered_markdown`（完整正文）。
   - 写入配置的文档目录（含外置目录）时，填相对该目录的 `output_path`。新建时可省略 `mode` 和 `expected_target_sha256`（或成对填 `create` 与 `null`）；更新已有文档时填 `trigger: "human-request"`、`mode: "update"` 和原文件的 `expected_target_sha256`，并在命令里加 `--per-write-confirmed --write`。
   - 写入满足首查条件的发布文档路径时，填 `trigger: "human-request"`，并附相对项目根的 `target_path`、`mode`、`expected_target_sha256`（`create` 填 `null`，`update` 填原文件 SHA-256）和 `template_catalog_path`（项目内相对路径，使用内置模板填 `null`）。
   - 满足首查条件的发布文档路径沿用该请求授权；自动存档在项目策略为 `required-at-closeout` 且 `bounded-closeout` 覆盖本次写入时直接用 `--write`。
   - 项目要求逐次授权，或更新已有项目上下文定义时，传 `--per-write-confirmed --write`；如果原来的显式存档或 Roadmap 请求已经覆盖了目标和改动，直接传入该参数，超范围时只补确认缺项。
6. **原子写入与冲突保护**：生成器按 `mode` 落盘，Context 只更新受管区，新建只占用空路径。更新已有发布文档时保留原件的 CRLF 和 UTF-8 BOM，内容无变化时不写入。写前发现原文件已变化时拒绝写入；系统不支持原子替换时停止更新；在原子替换过程中发现被替换内容已被并发修改时，恢复并发版本并报告冲突；写后校验失败时撤回本次写入（若回滚期间再遇变动或无法安全还原，保留冲突版本并报告 `partial_write`、目标路径和可用恢复位置）。

## 输出

- 按[交互规则](../../core/interaction.md)给出文档状态、路径和影响使用的证据。预检明确写“尚未写入”；遇到冲突、回滚或部分写入时说明实际文件状态和恢复位置，按需引用 `transaction`。
- 只有在需要核对写入前的文件版本、做恢复或用户主动要内容指纹时，才展示 SHA-256。
- 暂未满足事实、使用方或授权条件，以及发生冲突的候选项，留在任务记录里。

## 停止与禁止边界

- 各类文档只写入首查确认的合规目标；工作记录和必要的[交接信息](../manager/WORKFLOW.md#恢复与交接)另随任务材料交付。
- 路线图的内容由 Roadmap 技能决定，本流程只负责校验输入并安全落盘，不代写或改写路线内容。
- 文档正文只能包含可公开留存的项目事实，不要夹带私有任务/线程引用或不可发布的内部证据（普通的 `spec.md` 文件名、项目 `cache` 目录或业务 UUID 本身不代表隐私，但调用方仍要核对真实来源和正文语义）。
- 生成器只负责输入、授权、路径和结构校验，是否该触发、正文是否准确以及外部副作用仍靠实际证据判断。安装、Git、发布、外部消息和 `root` 外写入均需各自明确授权。
