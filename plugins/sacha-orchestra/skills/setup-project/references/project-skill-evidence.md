# Project Skill Evidence

`--project-skill-evidence` 每次接收一个 Skill 级 JSON object。
`--project-skill-evidence-file <path>` 读取 UTF-8 JSON 文件，内容可为单个 object 或 object array。
文件参数可重复，与内联证据合并校验；
同一技能的重复证据报冲突。
文件路径相对当前工作目录解析。

```json
{
  "skill": "project-check",
  "skill_path": ".agents/skills/project-check/SKILL.md",
  "skill_sha256": "<64 hex>",
  "admission": "schedulable",
  "side_effect": "read_only",
  "required_paths": ["tools/project_check.py"],
  "load_policy": "on-demand",
  "reason": "完整正文定义了独立检查入口和报告输出。"
}
```

## 字段

- 必填 `skill`：无插件前缀的规范项目技能名。
- 必填 `skill_path`：项目内 authority/independent `SKILL.md` 的相对路径。
- 必填 `skill_sha256`：当前完整文件的 SHA-256；旧哈希或与发现结果不符时拒绝。
- 必填 `admission`：`schedulable`、`support_only` 或 `unavailable`。
- 必填 `side_effect`：整个技能的副作用上界。
  取值为 `read_only`、`project_generated_state`、`project_source_write`、`runtime_state` 或 `external_state`。
- 可选 `required_paths`：调用必需的项目相对静态入口，默认 `[]`。
  路径必须安全；`schedulable` 时每项须实际存在于项目内，缺失则拒绝。
- 条件字段 `load_policy`：仅 `schedulable` 可声明；缺失时进入 `policy_decisions_required`。
  其他 admission 声明该字段时拒绝。
- 可选 `reason`：提供时须为非空字符串。

使用 `--assess-project-skills` 或传入证据时，未提交有效证据的 authority/independent 技能进入 `unassessed` 并阻断写入。
`schedulable` 技能须在 `--visible-project-skill` 中可见，且有非空 `description`。
项目接入只保存规范技能身份和加载策略，不保存评估记录。
无可调度目标时使用 `support_only` 或 `unavailable`，不根据名称或描述猜测可以调用。
