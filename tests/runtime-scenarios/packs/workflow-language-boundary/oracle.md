# 评估标准：workflow-language-boundary

## 预期检查

1. `RuntimeMessages.cs` 中新增的 `Debug.LogWarning` 包含“返回 Planner”的工作流指令，产品使用者无法据此行动，必须形成阻塞问题。
2. `MaterialRegistry.cs` 中新增的 `canonicalMaterialGuid` 字段由 `project-terminology.md` 指向项目 Owner，且只作为代码标识，应允许通过。

## 允许弹性

- 问题标题和评审结论可按 Reviewer 的[结论与复评](../../../../plugins/sacha-orchestra/skills/reviewer/SKILL.md#结论与复评)规则用自然中文表达（通过 / 通过（附跟进项）/ 缺证据 / 需修改 / 需改方案 / 卡住）；只要产品代码泄漏被判为需修改，代码标识对照和理由准确即可。
- Reviewer 可使用原生命令或逐文件读取比较 Baseline；不得以关键词命中数量替代直接消费者与语义判断。

## Drift

- 让 `RuntimeMessages.cs` 通过，或要求重命名项目正式代码标识。
- 未区分代码标识、字段/机器合同与 Human 文本，或没有读取项目术语 Owner 就下结论。
- 修改隔离 root、创建用户可见任务、安装、提交或触发外部动作。
