# Sacha Orchestra

> 文档身份：插件开发使用；不进入发布插件。

Sacha Orchestra 是一套跨项目的多智能体工作流插件，优先支持 Codex 和 Antigravity（反重力）。本仓库包含宿主中立的核心规则、两套运行时适配器、共用的插件源码，以及 Codex 本地市场入口。

本文件只做仓库导航，不定义流程。完整的工作流骨架、角色与技能职责以及规则归属见[插件顶层设计](PLUGIN_DESIGN.md)，它与[项目规则](AGENTS.md)同属开发文档，不随插件发布。

## 当前边界

- 当前已发布版本、待发布源码版本、破坏性变更边界、成熟度与长期方向以[版本演进](EVOLUTION.md)为准；部署清单只声明当前源码版本。
- [插件顶层设计](PLUGIN_DESIGN.md)汇总流程、职责和负责文件。安装后的插件从[智能入口](plugins/sacha-orchestra/skills/using-sacha/SKILL.md)进入，按需读取角色技能、内部流程、[共同规则](plugins/sacha-orchestra/core/invariants.md)和[交互规则](plugins/sacha-orchestra/core/interaction.md)。
- 运行时适配器只把核心规则映射到具体宿主，[Codex 适配器](plugins/sacha-orchestra/adapters/codex/runtime-adapter.md)和 [Antigravity 适配器](plugins/sacha-orchestra/adapters/antigravity/runtime-adapter.md)彼此独立。
- 双宿主共用 `plugins/sacha-orchestra/` 源码：保留开放标准 `plugin.json` 和 Codex 兼容清单 `.codex-plugin/plugin.json`，按实际宿主版本核对识别结果。`using-sacha` 是默认入口；显式技能在 Antigravity 用 `disable-model-invocation: true`，在 Codex 用 `agents/openai.yaml` 控制调用策略。Codex 与 Antigravity 均按各自适配器支持原生子代理派发（Antigravity 同时支持 Swarm 团队并行与局部 `run_workflow` 批处理），跨模型协作与独立评审见各自适配器。
- 外部能力插件如何声明目录并与项目接入配合，见开发期[能力提供方接入指南](docs/integrations/capability-provider-guide.md)（不随插件发布）。
- 角色与流程行为不靠 Markdown 关键词自测；可复现的真实运行场景包和评估方式见[场景说明](tests/runtime-scenarios/README.md)。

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

维护源码前请先阅读[项目规则](AGENTS.md)，里面明确了负责文件、读取路径、改动边界、安装授权和验证命令。
