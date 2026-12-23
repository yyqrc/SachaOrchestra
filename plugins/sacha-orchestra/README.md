# Sacha Orchestra

Sacha Orchestra 是一套面向 Codex 与 Antigravity（反重力）的项目工作流插件。这里汇总安装后的全部入口以及各项运行规则的位置。

## 默认入口

Codex 和 Antigravity 会先根据 `using-sacha` 的简短描述，判断当前任务是否需要专门的探索、规划、协调、评审或恢复；日常随口单次叫本机 GPT（Codex）、OMP（或 Codex 下叫 Gemini）帮忙看方案、审改动、出思路或派活时，可直接隐式触发 `call-agent`（也可手动调用）。普通请求直接在当前任务完成。你也可以在任一宿主里手动调用入口，具体发现与调用方式见对应适配器。

日常任务按请求只读探索，或在已确认范围内实施和验证；继续已有任务时沿用有效决定、授权和工作记录。需要专门步骤时由[智能入口](skills/using-sacha/SKILL.md)分流。另开任务、向指定任务发消息、安装和发布均须分别核对[授权](core/invariants.md#授权与范围)。

未指定[实施策略](core/invariants.md#实施策略)时，普通、可回退的局部工作默认自主（`adaptive`），其余按严谨模式（`strict`）执行。可以说“这次按严谨模式实施”，也可以说“用 setup-project 把本项目默认实施策略设为 strict”。高风险部分始终从严，评审与验收要求不变。

升级已有项目时，用 [setup-project](skills/setup-project/SKILL.md) 刷新项目指令受管块，避免直接修改仍按旧版默认值执行。刷新保留显式设置。已配置用户级代理的环境再用 [setup-agents](skills/setup-agents/SKILL.md) 核对并更新旧模板。

## 显式入口

- **核心角色**：`planner`、`executor`、`reviewer`，以及只读探索 `explore`（按 [Explore 规则](skills/explore/SKILL.md)在授权内保存决定或预览界面草稿）。
- **路线图**：明确调用 `roadmap` 编写跨阶段项目路线图，需要时调用 `explore` 补齐事实，最后由 `document-project` 写入配置目录。需要另开任务写 Spec 时会说明新任务目标并核对创建授权；路线图写入授权只限于原任务。
- **项目文档与存档**：明确要求沉淀或写技术文档时，`using-sacha` 直接进入[项目文档流程](internal/document-project/WORKFLOW.md)——先从项目模板目录或内置模板中挑选/推荐合适模板，再用已核实的真实事实套写给人看的技术文档（默认按需触发，不做自动存档）。
- **标记 Spec 完成**：明确要求把 Spec 标为完成或“完成并归档”时，`using-sacha` 进入[收尾流程](internal/closeout/WORKFLOW.md)，仅原位更新状态行或按顺序转交文档沉淀。
- **内部协调与配置**：[内部协调流程](internal/manager/WORKFLOW.md)仅供主任务在需要统一协调时读取；`setup-project` 和 `setup-agents` 是主流程之外的显式配置技能。

## 一句话技能

以下三十四个独立技能保持轻量、仅手动调用，不依赖工作流或角色切换（记不住具体名字时直接调用 `pick`）：

- [pick](skills/pick/SKILL.md)：结合当前上下文从下面清单中（排除自身和 `ggo`）挑出此刻最适用的 1–3 个技能供选，没有合适技能时建议直接处理，选定后再执行。
- [crazy](skills/crazy/SKILL.md)：提供大胆、突破常规的方向和方案（只提建议，不执行）。
- [echo](skills/echo/SKILL.md)：用自己的话复述对目标和问题的理解。
- [decode](skills/decode/SKILL.md)：缺词表达想法时，从原话和文件出发先消歧，给出排序术语、跨领域类比（含失效边界）并重写描述。
- [cure](skills/cure/SKILL.md)：针对同类出现 2 次以上的真实错误或指定规则散文，按架构 → 类型/测试 → lint/CI → 文档优先级给出防重犯/上移删文方案（含选级理由）与违规反验方法（只提建议，不执行）。
- [roast](skills/roast/SKILL.md)：站在最强反对者角度找反例、隐藏前提与失败路径，再核实质疑能否成立（只提建议，不执行）。
- [grill](skills/grill/SKILL.md)：动手前把方案或需求拆成决策树，按前沿分轮编号追问并给推荐（事实自查、决定不代拍，挑明含糊术语与代码矛盾，指出可删步骤），挖空未决分支并确认共识前不动手，高风险可联动双模型核对。
- [trim](skills/trim/SKILL.md)：说明删除各项的具体损失，找出可删除、合并或用简单做法替代的部分（只提建议，不执行）。
- [sharpen](skills/sharpen/SKILL.md)：把粗糙想法打磨成更深而非更大的指令，保留原意不扩范围，先答 4 问补齐原始材料、方法工具与外部客观判据再返回改写稿。
- [ggo](skills/ggo/SKILL.md)：在既有授权与单写入者边界内把实施、必要单测与真实入口实测交给本机 Codex（GPT）执行，由当前会话对照最初目标和已确认调整逐条核账复审把关（揪出擅自缩水、放松标准、遗漏、超范围与过度设计）并核对实测证据、小问题自决并打回返修直到达标；遇方向/范围变更、超授权动作、实测缺少权限/环境前提或僵持时暂停询问，不把未实测或缩水项当达标结案（不进入 `pick` 常规推荐）。
- [unslop](skills/unslop/SKILL.md)：按反模式清单去掉文档、文案或说明里的 AI 套话、空词隐喻与废话句式，按原意直接返回克制自然的改写稿。
- [prove](skills/prove/SKILL.md)：要求拿出真实运行输出或前后对比证据，直接证明改动按预期生效。
- [why](skills/why/SKILL.md)：不改代码，从提交记录、PR 讨论和文档查清当初的来由、取舍与历史包袱（不靠当前代码猜），区分作者原话、推断与记录空白。
- [map](skills/map/SKILL.md)：不改代码，顺着真实源码把复杂模块的执行链路、状态流转、关键分支和数据流向画成清晰的可视化图，并标出决策点、跨层/线程边界与隐蔽副作用。
- [repro](skills/repro/SKILL.md)：暂不动手修复，先用最小步骤稳定复现问题并给出复现路径与直接现象。
- [root](skills/root/SKILL.md)：先质疑当前问题定义本身，判断是否把症状当原因、把手段当目标，指出更值得解决的真问题（只提建议，不执行）。
- [ripple](skills/ripple/SKILL.md)：查改动的真实破坏半径、grep 盲区与二/三阶连锁隐患，找出安全核心事实并用 1–5 级证据标注验证程度（分开列风险与已排除项，只查不改）。
- [day1](skills/day1/SKILL.md)：按陌生工程师明天接手的视角，挑出最难懂、命名混乱、职责不清或依赖隐性上下文的地方并给简化建议（只提建议，不修改）。
- [steal](skills/steal/SKILL.md)：跳出当前领域，借鉴其他行业或技术栈的成熟机制给出更优解法（只提建议，不执行）。
- [copy](skills/copy/SKILL.md)：按“遵循先例、偏离举证、共性问题统一改进”复核当前方案或实现，防止单点自创第二套范式（只提建议，不执行）。
- [halt](skills/halt/SKILL.md)：同一前提连败 2 次以上时先别改代码，叫停叠补丁，写出共同隐含前提并设计可区分真假的最小证伪验证（先查分布规律，只查不改）。
- [handoff](skills/handoff/SKILL.md)：跨阶段换脑或零继承移交前先别改代码，对照原始目标、差异、退出码和落盘产物压缩输出四段交接摘要（含已证伪死胡同）。
- [stage](skills/stage/SKILL.md)：复杂或未知根因的长程任务动手前先别改代码，按独立硬产物与相变点拆成 2–5 个带退出门的阶段骨架（区分施工型与滚动波探案型），写清入口、退出门产物、回退点与执行形态供确认。
- [sswarm](skills/sswarm/SKILL.md)：启动团队并行（Antigravity 原生 Swarm）前先按 Sacha 门禁核对前置调研、契约/Spec、文件归属与并发必要性（不硬拆、不抢单设备），就绪后显式拉起主会话同族内分档选模、中文公告板、禁二级派发且可配外部独立评审 Broker 的蜂群执行（非 Antigravity 宿主退回内部协调流程）。
- [pure](skills/pure/SKILL.md)：纯结构重构护栏，先锁行为基线、重构期间严禁顺手改逻辑，改完拿前后对比证明对外行为零变化。
- [sketch](skills/sketch/SKILL.md)：写新功能或大改前先不写实现代码，只勾勒核心数据结构、接口签名、模块边界与调用关系供确认。
- [no-comments](skills/no-comments/SKILL.md)：先别改代码，按严格白名单清查废话注释、检查抑制注解和替 hack 辩护的注释，区分直接删、改结构，并对声称的约束先核实再给固化方案（类型/断言/测试/lint）。
- [gap](skills/gap/SKILL.md)：对照最初目标和已确认的调整核账，检查落实、缩水、遗漏与超出范围的部分（只提建议，不执行）。
- [invariant](skills/invariant/SKILL.md)：找出隐式不变量和隐藏假设，尝试证明或证伪，标明证据缺口和验证方法（只提建议，不执行）。
- [100x](skills/100x/SKILL.md)：以提速 100 倍为目标，找出根本瓶颈、可能上限、突破条件和量化验证方法（只提建议，不执行）。
- [funnel](skills/funnel/SKILL.md)：先别改代码，检查新增或扩散的平台差异、特判分支和条件编译是否散落到调用方，评估能否收拢到少数明确入口、边界层或提前返回（只提建议，不执行）。
- [delta](skills/delta/SKILL.md)：对照改动前基线逐条重判评审意见或问题，区分本次新引入/加重与原本就存在的历史问题，未加重且不阻塞目标的降级为后续项，仅重大风险单独标出（只提建议，不执行）。
- [real](skills/real/SKILL.md)：先别改代码，按实际运行环境与信任边界复核权限、校验、锁与防御逻辑，区分真实可达风险与假想威胁并建议删去过度防御（只提建议，不执行）。
- [guard](skills/guard/SKILL.md)：先别改代码，检查受灰度、特性或降级开关保护的改动是否用入口早返回或显式双分支隔离新旧路径，确认关开关可一眼退回旧行为并揪出折叠开关或污染关态的写法（只提建议，不执行）。

## 运行规则导航

- [共同规则](core/invariants.md)：授权、单写入者、评审独立性、证据与结果状态、共享术语。
- [交互规则](core/interaction.md)：进度、可见/实测证据、多轮决策对齐和等待用户时的回复要求。
- [using-sacha](skills/using-sacha/SKILL.md)：入口判断与恢复；按需进入[规划](skills/planner/SKILL.md)、[执行](skills/executor/SKILL.md)、[评审](skills/reviewer/SKILL.md)或[协调与交接](internal/manager/WORKFLOW.md)。
- 项目接入配置保存在项目根目录的 `.sacha/project.json`。
- [Codex 适配器](adapters/codex/runtime-adapter.md)：支持主任务派发原生子代理；[外部 Agent 调用说明](adapters/codex/runtime-adapter.md#32-antigravity-acp)覆盖跨模型只读探索、评审与续接（日常优先获准的 Gemini，其他服务按[选路共用原则](adapters/external-agents.md#选路共用原则)选用）。
- [Antigravity 适配器](adapters/antigravity/runtime-adapter.md)：以人类可见主会话作顶层主控，自上而下分流到 Swarm 团队并行（多单元/多波次/多路探索优先载体，含主会话同族优先与同族内查 `models` 分档/配额热切、中文公告板及流水线外部评审 Broker）、原生子代理（硬隔离与单兵载体，含 `send_message` 持续沟通与档位选型）、局部 `run_workflow` 批处理与长程换脑交接；跨模型探索、独立评审与桌面协同优先选用获准的本机 Codex（已获桌面协同授权且共享底座在线时优先走 Codex 桌面协同），纯 Antigravity 下可回退到未参与实现的只读原生子代理或独立顶层会话，其他服务按[选路共用原则](adapters/external-agents.md#选路共用原则)选用。
- [外部 Agent 共用约定](adapters/external-agents.md)：双宿主共用的模型特性与选路优先级（含 OMP 约定）、只读调用、续接、回执及失败恢复。
