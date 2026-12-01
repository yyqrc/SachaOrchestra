# Sacha Orchestra

> 文档身份：插件开发使用；不进入发布插件。

Sacha Orchestra 是跨项目、多智能体的工作流协调框架，以 Codex 与 Antigravity（反重力）为双优先运行环境。本仓库包含平台中立的核心协议、两套运行适配、共用的 Agent Plugin 源码与 Codex marketplace 入口。

本文件只负责仓库导航，不定义工作流，也不复制顶层设计；完整流程骨架、Role/Skill 职责和 Core owner 的唯一权威是仓库根的[插件顶层设计](PLUGIN_DESIGN.md)。它与 `AGENTS.md` 同属开发控制面，不随插件发布。

## 当前边界

- 当前 release、当前待发布源码版本、当前 breaking boundary、成熟度与尚未实施的长期方向以[版本演进](EVOLUTION.md)为唯一权威；部署清单只声明当前源码版本。
- [插件顶层设计](PLUGIN_DESIGN.md)定义完整流程骨架、Role/Skill 职责、Core owner 和自上而下变更顺序；[术语规则](plugins/sacha-orchestra/core/terminology-contract.md)、[入口规则](plugins/sacha-orchestra/core/intake-contract.md)、[工作流规则](plugins/sacha-orchestra/core/workflow-contract.md)、[验收规则](plugins/sacha-orchestra/core/assurance-contract.md)、[协调规则](plugins/sacha-orchestra/core/coordination-contract.md)和[交接协议](plugins/sacha-orchestra/core/artifact-protocol.md)分别实现 Runtime 局部语义。
- 运行适配只负责把核心协议映射到具体平台：[Codex 运行适配](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md)与 [Antigravity 运行适配](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md)彼此独立。
- 两个运行环境共用同一 Agent Plugin 源码。发布 root 内的 `plugin.json` 供 Antigravity 按开放标准加载，`.codex-plugin/plugin.json` 供 Codex 加载。`using-sacha` 是默认入口。显式技能在 Antigravity 使用 `disable-model-invocation`，在 Codex 使用 `agents/openai.yaml` 的调用策略。Codex 支持由主任务派发原生子代理，Antigravity 在主会话内直接推进。具体调用与独立评审路径见各自适配器。
- 能力插件如何声明能力目录并与项目接入、任务角色闭环，见开发期[能力提供方接入指南](docs/integrations/capability-provider-guide.md)；该指南不随插件部署。
- Role 与流程行为不靠 Markdown 文本自测；可复现任务包和独立 evaluator 流程见 [Runtime scenarios](tests/runtime-scenarios/README.md)。

## 仓库结构

```text
SachaOrchestra/
├── AGENTS.md
├── PLUGIN_DESIGN.md
├── README.md
├── .agents/plugins/marketplace.json
├── docs/
│   ├── AGENTS.md
│   ├── CONTEXT.md
│   ├── integrations/
│   ├── plan/
│   └── release.md
├── tests/
│   └── runtime-scenarios/
└── plugins/sacha-orchestra/
    ├── plugin.json
    ├── .codex-plugin/plugin.json
    ├── README.md
    ├── core/
    ├── adapters/
    │   ├── codex/
    │   └── antigravity/
    ├── internal/
    ├── scripts/
    └── skills/
```

维护源码前读取[项目规则](AGENTS.md)。它定义权威边界、读取路线、修改纪律、安装授权和验证命令。
