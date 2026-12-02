# Project Documentation（项目存档）

## 功能

在既有授权内原子写入用户明确请求的文档、Roadmap 或符合本卡条件的自动存档。正文只存可供项目读者独立使用的内容。

## 输入与首查

1. 先识别入口，再决定是否读取项目根的 `.sacha/project.json`：
   - 显式发布文档目标是用户在文档请求中直接指定的项目 root 内 Markdown 文件，类型须为 `change-archive` 或 `system-guide`。
     配置派生位置、目录、Roadmap 和 Project Context 不走该入口。
     用 `human-request` 沿用此写入授权，无需读取项目接入配置。
     选 `create` 或 `update`，更新时读取原件并提供 `expected_target_sha256`。
   - 用户明确请求文档但未指定发布文档目标时，按已确认的项目接入配置处理。缺少 `.sacha/project.json` 时按 [setup-project](../../skills/setup-project/SKILL.md) 的规则补齐接入配置。只处理该文档请求。
   - Roadmap 调用时沿用其已选定的 `template_profile`、完整正文和写入参数。阶段、依赖和各阶段对应的实施规格由 Roadmap 确定。
   - `closeout` 把“存档”或组合动作的文档分支映射为 `human-request` 时，按同一显式请求处理；不读取、完成或替代 Spec；
   - [自动存档](#自动存档)使用 `goal-closeout`，仅用已完成 Spec 对应的最终事实。
2. 根据实际结果选择文档类型和目标：
   - 实施报告和证据引用留在 Spec 或任务约定的工作记录位置。
   - `change-archive` 记录值得留存的变更或必要的接手说明，`system-guide` 解释长期使用与维护。显式发布文档目标写入其 `path`，其他模式写入配置的项目文档目录；
   - `roadmap` 只写 Project Integration 配置的 Roadmap root，文件名固定为 `<YYYY-MM-DD>-<short-slug>-roadmap.md`；
   - `project-context` 按 Project Context 的内容边界，写入 Project Context path 指定的 `CONTEXT.md` 受管区。

## 自动存档

`on-request` 只响应用户明确请求。
项目为 `required-at-closeout`、唯一已批准的 Spec 已核实完成且已有本次写入授权时，主任务才考虑自动存档。
只在有值得长期留存的行为、接口、设计或运维变化，或接手者确需现状、取舍、限制及入口时写。
已有 Spec 或文档可满足同一目的就引用；
只有接手说明且无持久产品变更时用 `change-archive`，填 `persistent_product_delta: false`。
项目上下文候选从最终实现及 Review 证据确认后，按写入授权更新。

自动存档缺授权、用途或内容仍需用户决定时跳过并说明。写入失败保留完成状态，报告原因。作为验收条件的文档和用户明确要求的组合顺序按[收尾流程](../closeout/WORKFLOW.md)办理。

## 动作顺序

1. 准备 `change-archive`、`system-guide` 或 `roadmap` 正文时选一次模板。使用模板目录时读取 `profiles.json`。显式发布文档目标由调用方提供项目内模板目录路径，其他模式沿用项目接入配置：
   - 按 `document_type` 过滤，再依据 `primary_purpose`、`primary_question`、`choose_when`、`avoid_when` 和内容要求选模板配置。
     并列项只差排版时，更新沿用原样式，新建沿用项目同类文档的样式，优先选择与之匹配的配置。
     没有可核实的先例时，取清单中第一个等价项。
   - 先用当前请求和项目先例判断并列项。仍有实质差异需用户决定时，自动存档跳过；明确请求或验收要求的文档按 `tie_policy: ask-human` 只问该差异。
   - 选定后只读取该 Profile 的 `template`。正文覆盖 `required_topics`，可选结构按 `generation_policy` 和已有样式处理。局部更新时保留范围外的原文和结构。
   - 未绑定模板目录时按文档类型使用插件内 `canonical-change-archive-v1`、`canonical-system-guide-v1` 或 `canonical-roadmap-v1` 内置模板。
2. `project-context` 使用最终 Spec、真实证据、Review 和现有 `CONTEXT.md` 复核当前任务候选，按[项目上下文输入](assets/project-context.json)提交，不使用模板目录。
3. `roadmap` 直接把[路线图文档输入](assets/roadmap.json)交给生成器校验并写入。章节语义和旧标题兼容沿用 [Roadmap 技能](../../skills/roadmap/SKILL.md)。
4. 准备写入内容时，明确文档主题和使用方，保留项目要求的条件、约束与例外。正文说明项目当前状态，任务过程留在任务记录中。清除占位符和模板说明。局部更新遇到范围外的原文导致整篇校验失败时，保留原文并说明具体原因。
5. 目标、内容和写入授权清楚时，调用[文档生成器](scripts/generate_project_document.py)。以下脚本路径相对本流程文件目录。
   `python -B scripts/generate_project_document.py --project-root <root> --input-json <json> --write`
   用户要求预览，或确需只读核对目标、冲突或影响时，去掉 `--write` 试跑。
   生成器在写入时仍校验目标、模板、授权和文件原有状态。
   - `change-archive` 和 `system-guide` 的 JSON 共有字段是 `schema_version`（字符串 `"1"`）、`document_type`、`title`、`trigger`、
     `persistent_product_delta`（布尔值）、`template_profile`（所选 Profile ID）和 `rendered_markdown`（完整正文）。
   - 使用配置的文档目录（含外置目录）时，填相对该目录的 `output_path`。新建可省略 `mode` 和 `expected_target_sha256`，也可成对填写 `create` 和 `null`。
     更新已有文档时，`trigger` 填 `human-request`，`mode` 填 `update`，`expected_target_sha256` 填原文件的 SHA-256。写入时传 `--per-write-confirmed --write`。
   - 使用显式发布目标时，`trigger` 填 `human-request`，另填相对项目根的 `target_path`、`mode`、`expected_target_sha256` 和 `template_catalog_path`。
     `create` 的 SHA-256 填 `null`，`update` 填原文件的 SHA-256。模板目录填项目相对路径，使用内置模板时填 `null`。
   - 显式发布文档目标沿用该请求的授权。自动存档在项目策略为 `required-at-closeout` 且 `bounded-closeout` 覆盖本次写入时，直接使用 `--write`。
   - 项目要求逐次授权，或更新已有项目上下文定义时，用 `--per-write-confirmed --write` 传递具体授权。原显式存档或 Roadmap 请求覆盖目标和改动时直接传入该参数；超出授权只核对缺项。
6. 生成器按 `mode` 写入配置目录中的文档、显式发布文档目标和 Roadmap。Context 只更新受管区。新建只占用空缺路径。
   更新发布文档时保留原件的 CRLF 和 UTF-8 BOM，内容一致时不写入。生成器核对被替换的内容，系统不支持原子替换时停止更新。
   - 替换时发现并发保存，恢复并发保存的版本并报告冲突。
   - 写后验证失败时只撤回本次写入。恢复期间再遇变动或无法安全还原时，保留冲突版本，报告 `partial_write`、目标及可用的恢复位置。

## 输出

- 按[交互规则](../../core/interaction.md)给文档状态、路径和影响使用的证据。预检写明尚未写入；冲突、回滚或部分写入时提供实际文件状态及恢复位置，按需引用 `transaction`。
- 需要核对写入前的文件版本、恢复，或用户明确要求内容指纹时，才展示 SHA-256。
- 未满足事实、消费者或授权条件的候选，以及发生冲突的候选，保留在任务记录。

## 停止与禁止边界

- 各类文档只写首查确定的合规目标；任务记录和必要的[交接信息](../manager/WORKFLOW.md#恢复与交接)另随当前任务材料交付。
- 路线图的目标、阶段、依赖、完成信号和各阶段对应的实施规格由 Roadmap 技能确定。本技能只验证输入并安全写入，不补写或改写路线内容。
- 用户明确请求存档时使用 `human-request`。Spec 完成及与存档的先后顺序见 [`closeout`](../closeout/WORKFLOW.md)。
- 正文只使用可发布事实，不包含私有任务/线程引用或不可发布证据。普通 `spec.md` 文件名、项目 `cache` 目录和业务 UUID 本身不说明内容私有；调用方仍须复核真实来源和正文语义。
- 生成器核对输入、授权、路径和文档结构。实际触发、正文含义和外部副作用各用对应证据判断。
- 安装、Git、发布、外部消息及 root 外写入使用各自授权。
