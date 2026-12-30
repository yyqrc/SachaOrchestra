# Sacha Orchestra

Sacha Orchestra 是一套面向 Codex 与 Antigravity（反重力）的项目工作流插件，聚焦三件事：**Spec 产出与对齐、执行者派发与任务编排、独立 Review 流程**。

## 默认入口

两个宿主会先根据 `using-sacha` 的简短描述判断当前任务是否需要探索、规划、协调、独立评审或恢复；随口单次叫本机 **Pi**（或恢复后的 Codex、Codex 宿主下的 Gemini）看方案、审改动、出思路或派活时，可直接隐式触发 `call-agent`。普通请求直接在当前任务完成。

未指定[实施策略](core/invariants.md#实施策略)时，普通、可回退的局部工作默认按 `adaptive`，高风险部分按 `strict`。项目根 `.sacha/project.json` 为可选的极简配置（仅放 `implementation_policy`、`scm_provider`、`spec_storage.root`，以及按需的 `documentation.root`），缺失不影响日常开发。

已有用户级代理配置的环境用 [setup-agents](skills/setup-agents/SKILL.md) 核对或更新模板。

## 显式入口

- **核心角色**：`planner`、`executor`、`reviewer`，以及只读探索 `explore`（按 [Explore 规则](skills/explore/SKILL.md)保存决定记录或界面草稿）。
- **项目文档与 Spec 收尾**：明确要求写/沉淀技术文档、归档或把 Spec 标为完成时，`using-sacha` 直接进入[项目文档与 Spec 收尾](internal/document-project/WORKFLOW.md)（默认按需触发，不做自动存档）。
- **内部协调与代理配置**：[内部协调流程](internal/manager/WORKFLOW.md)供主任务统一安排多单元并发与依赖；`setup-agents` 仅在明确要求时维护用户级代理模板。

## 一句话技能

以下三十四个独立技能保持轻量、仅手动调用，不依赖工作流或角色切换（记不住具体名字时直接调用 `pick`）：

- [pick](skills/pick/SKILL.md)：结合当前上下文从下面清单中（排除自身和 `ggo`）挑出此刻最适用的 1–3 个技能供选，没有合适技能时建议直接处理，选定后再执行。
- [crazy](skills/crazy/SKILL.md)：提供大胆、突破常规的方向和方案（只提建议，不执行）。
- [echo](skills/echo/SKILL.md)：用自己的话复述对目标和问题的理解。
- [decode](skills/decode/SKILL.md)：缺词表达想法时，从原话和文件出发先消歧，给出排序术语、跨领域类比（含失效边界）并重写描述。
- [cure](skills/cure/SKILL.md)：针对同类出现 2 次以上的真实错误或指定规则散文，按架构 → 类型/测试 → lint/CI → 文档优先级给出防重犯/上移删文方案（含选级理由）与违规反验方法（只提建议，不执行）。
- [roast](skills/roast/SKILL.md)：站在最强反对者角度找反例、隐藏前提与失败路径，再核实质疑能否成立（只提建议，不执行）。
- [grill](skills/grill/SKILL.md)：动手前把方案或需求拆成决策树，按前沿分轮编号追问并给推荐（事实自查、决定不代拍，挑明含糊术语与代码矛盾，指出可删步骤），挖空未决分支并确认共识前不动手。
- [trim](skills/trim/SKILL.md)：说明删除各项的具体损失，找出可删除、合并或用简单做法替代的部分（只提建议，不执行）。
- [sharpen](skills/sharpen/SKILL.md)：把粗糙想法打磨成更深而非更大的指令，保留原意不扩范围，先答 4 问补齐原始材料、方法工具与外部客观判据再返回改写稿。
- [ggo](skills/ggo/SKILL.md)：在既有授权与单写入者边界内把实施、必要单测与真实入口实测交给本机 Codex（GPT）执行，由当前会话对照最初目标和已确认调整逐条复审把关、小问题自决并打回返修直到达标（不进入 `pick` 常规推荐）。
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
- [handoff](skills/handoff/SKILL.md)：跨阶段换会话或零继承移交前，对照原始目标、差异、退出码和已保存输出压缩输出四段交接摘要（含已证伪死胡同）。
- [stage](skills/stage/SKILL.md)：复杂或未知根因的长程任务动手前先不改代码，按可独立验证的结果与阶段变化点拆出 2–5 个阶段骨架供确认。
- [sswarm](skills/sswarm/SKILL.md)：启动团队并行（Antigravity 原生 Swarm）前先核对调研事实、契约/Spec、文件归属与并发必要性（不硬拆、不抢单设备），就绪后显式拉起主会话同族内按责分档、中文公告板、禁二级派发的蜂群执行（非 Antigravity 宿主退回内部协调流程）。
- [pure](skills/pure/SKILL.md)：纯结构重构护栏，先锁行为基线、重构期间严禁顺手改逻辑，改完拿前后对比证明对外行为零变化。
- [sketch](skills/sketch/SKILL.md)：写新功能或大改前先不写实现代码，只勾勒核心数据结构、接口签名、模块边界与调用关系供确认。
- [no-comments](skills/no-comments/SKILL.md)：先别改代码，按严格白名单清查废话注释、检查抑制注解和替 hack 辩护的注释，区分直接删、改结构，并对声称的约束先核实再给固化方案（类型/断言/测试/lint）。
- [gap](skills/gap/SKILL.md)：对照最初目标和已确认的调整逐条核对，找出已落实、缩水、遗漏与超出范围的部分（只提建议，不执行）。
- [invariant](skills/invariant/SKILL.md)：找出隐式不变量和隐藏假设，尝试证明或证伪，标明证据缺口和验证方法（只提建议，不执行）。
- [100x](skills/100x/SKILL.md)：以提速 100 倍为目标，找出根本瓶颈、可能上限、突破条件和量化验证方法（只提建议，不执行）。
- [funnel](skills/funnel/SKILL.md)：先别改代码，检查新增或扩散的平台差异、特判分支和条件编译是否散落到调用方，评估能否收拢到少数明确入口、边界层或提前返回（只提建议，不执行）。
- [delta](skills/delta/SKILL.md)：对照改动前基线逐条重判评审意见或问题，区分本次新引入/加重与原本就存在的历史问题，未加重且不阻塞目标的降级为后续项，仅重大风险单独标出（只提建议，不执行）。
- [real](skills/real/SKILL.md)：先别改代码，按实际运行环境与信任边界复核权限、校验、锁与防御逻辑，区分真实可达风险与假想威胁并建议删去过度防御（只提建议，不执行）。
- [guard](skills/guard/SKILL.md)：先别改代码，检查受灰度、特性或降级开关保护的改动是否用入口早返回或显式双分支隔离新旧路径，确认关开关可一眼退回旧行为并揪出折叠开关或污染关态的写法（只提建议，不执行）。

## 运行规则导航

- [共同规则](core/invariants.md)：三类红线、七大支柱、实施策略、单层派发/单写入者/评审独立性与极简 `.sacha/project.json` 约定。
- [交互规则](core/interaction.md)：可见/实测证据、多选拍板、界面草稿与等待用户收口。
- [using-sacha](skills/using-sacha/SKILL.md)：入口判断与恢复；按需进入[规划](skills/planner/SKILL.md)、[执行](skills/executor/SKILL.md)、[评审](skills/reviewer/SKILL.md)或[协调与交接](internal/manager/WORKFLOW.md)。
- [Codex 适配器](adapters/codex/runtime-adapter.md)：Codex 原生子代理与[外部 Agent 调用说明](adapters/codex/runtime-adapter.md#32-antigravity-acp)（日常优先 Gemini）。
- [Antigravity 适配器](adapters/antigravity/runtime-adapter.md)：原生子代理、Swarm 团队并行、局部 `run_workflow` 与跨模型外呼（只读默认走 JOJOHub 原生 Pi RPC `pi-ro`，可写/长聊走 Paseo Pi profile `pi`，Codex 恢复后可选）。
- [外部 Agent 共用约定](adapters/external-agents.md)：Pi 选模与思考档唯一维护表、信任边界、续接与失败恢复。
