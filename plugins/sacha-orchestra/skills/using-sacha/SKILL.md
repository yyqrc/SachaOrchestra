---
name: using-sacha
description: >-
  需要澄清关键取舍、编写正式 Spec、重要 Grill、独立评审、多步协调、跨阶段返修、交接或恢复时使用。
  单次点名外部助手做普通咨询、审阅或委派归 call-agent，日常查询与明确局部改动直接处理。
  明确调用本技能、要求标记 Spec 完成、存档或写指定项目文档时也使用，只询问含义时不执行。
---

# Using Sacha（智能入口）

## 入口判断

只点名外部助手执行一次普通咨询、审阅或委派时走 [call-agent](../call-agent/SKILL.md)。正式方案评审、重要 Grill、独立评审和跨阶段返修仍由本入口统筹，保留指定对象与授权边界。

普通查询、代码定位和只读参考 Spec 直接处理。目标、范围、必要设计和验收清楚且已获授权的改动直接在当前任务完成，不用建工作记录或询问“要不要用 Sacha”。文件多、耗时或跨组件，本身不自动触发规划、协调或独立评审。

- **只读探索**：只要求调查、比较方案或澄清需求时，进入 [Explore](../explore/SKILL.md)，保持只读；用户禁止写文件时直接留在对话里交付。
- **规划与写 Spec**：只有涉及多阶段、跨会话/子代理交接、难回退变更、多方取舍，或用户明确需要正式 Spec 留档时，才进入 [Planner](../planner/SKILL.md)。探索阶段已经拍板清楚的中小改动直接实施，不必升级写 `spec.md`。
- **正式实施与独立评审**：按授权范围和批准的 Spec 进入 [Executor](../executor/SKILL.md)；满足[评审条件](../reviewer/SKILL.md#进入评审)时交由零继承的 [Reviewer](../reviewer/SKILL.md) 独立复核。
- **多单元协调与团队并行**：确有 2 个及以上可独立交付切片、多波次并行施工、依赖/并发归属安排，或需多路对照探索时，按 [Manager](../../internal/manager/WORKFLOW.md#进入协调) 与宿主适配器调度；单兵受限委派由主任务直接管理。
- **标记 Spec 完成与项目文档**：用户明确要求把 Spec 标为完成、存档或写项目文档时，直接走[项目文档与 Spec 收尾](../../internal/document-project/WORKFLOW.md)。
- **其他显式功能**：按用户明确请求进入 [Roadmap](../roadmap/SKILL.md) 或 [代理配置](../setup-agents/SKILL.md)。Roadmap 的写入授权只限于那份路线图。

## 最小加载

共同底线始终生效，按需补读对应文件，不用每次重读全套规则：

- 涉及授权冲突、三类红线或需要核对 `implementation_policy` 时，补读[共同规则](../../core/invariants.md)。
- 交付独立评审结论、等待用户拍板或交付可见/实测证据时，补读[交互规则](../../core/interaction.md)。
- 需要协调多个工作单元、派发单或移交任务时，补读[协调流程](../../internal/manager/WORKFLOW.md)。
- 需要调用宿主特有工具（含外部派发、Swarm）或恢复会话时，补读当前宿主适配器（[Codex](../../adapters/codex/runtime-adapter.md)、[Antigravity](../../adapters/antigravity/runtime-adapter.md)）。

## 领域技能使用

直接使用宿主当前可见的所有技能，按任务场景读取对应正文即可；Sacha 不再维护第二套技能注册表或加载策略表。读取后仍遵守各自角色边界和授权范围。

## 恢复

继续、返修或复核已有工作时，从当前对话、Spec、实际 `git status` / `git diff` 和已有说明中恢复已确认的决定、范围和授权，只补查真正缺失的部分。换会话或压缩上下文后，关键事实回原始文件核对，不凭旧摘要恢复已排除做法。确需跨会话交接时，用四段 [handoff](../handoff/SKILL.md) 摘要。
