# 外部 Agent 共用调用说明

Codex 和 Antigravity 主任务按本文调用本机外部只读探索、独立评审与续接：**主通道统一走本机 JOJOHub**（托管 GPT 桌面 AppServer 与 OMP 等长连接 ACP 透传），仅保留无头 `codex_exec.py`、Codex 侧 `agy_acp.py` 与本地零继承只读子代理作 Fallback。

## 选路共用原则

本机已连接的外部通道在当前任务目标内直接按优先级调用；用户指定了服务或型号时按其指定执行。

### 模型特性与优先级

以下经验只供主任务选路，不把模型评价或预期缺陷写入首轮请求：

- **Gemini / Opus**：偏向发散、设计精简、交互方向与需求覆盖；**GPT**：偏向状态变化、并发边界、入口与测试实证。
- **默认优先级**：日常单路外呼在 **Gemini 与 GPT 之间互配**（Codex 主任务优先 Gemini，Antigravity 主任务优先本机 GPT / OMP `gpt-6.2-astra`）；**L2 双模型评审须保持两路异构**（默认本机 GPT 与 OMP 异构互补；若其中一路已用 GPT，另一路 OMP 改用 `tencent-intranet/claude-opus-5.5` / `medium` 或 `tencent-intranet/deepseek-v4.1-flash` / `low`），两路各自独立首轮取证。

## 1. 调用和续接

提示词按[五项精简派发单](../internal/manager/WORKFLOW.md#派发等待与停写)准备：几百行以内的小 diff 直接内联，大 diff 写临时文件并标重点行号；界面/图形改动附渲染截图或关键帧路径。连续复评或质询优先按 `session_id` / `--resume-result` 续接原会话复用上下文；需全新独立视角时另开会话。

### 保存回执

走无头 Fallback 脚本（`codex_exec.py` / `agy_acp.py`）时每轮传新的 `--result-file`；若保存失败但 stdout 已打印完整结果，直接保留 stdout 避免重复调用。

## 2. 失败和恢复

- 主力通道不可用时：GPT 退无头 `codex_exec.py`；单路未限异构可回退当前宿主的本地零继承只读 Reviewer，否则报告缺口并提示启动 JOJOHub 或重新登录。L2 缺一路先恢复该路，不用另一路复评顶替。
- 遇超时或断线先看已输出内容与心跳，能续接则续接；鉴权失效直接提示重新登录，不原地重试。

## 3. OMP（经 JOJOHub 统一 ACP 透传）

OMP 及其他已注册 ACP Agent 统一经 **JOJOHub** 透传调用（一套入口复用长连接、按 `session_id` 续接，角色提示词或只读范围随调用传入，不在目标项目根目录留临时角色文件）。只读评审统一走 `omp-ro`（已通过 `--no-tools --tools=read,grep,glob` 物理裁剪写/执行工具）。

### OMP 模型默认与备选分档

常规深度评审默认使用 **`tencent-intranet/gpt-6.2-astra`** 配 **`medium`** 思考档（响应稳快、避免内网 Claude 通道高排队拖慢耗时；深水区按需升 `high`）。需要 Claude 异构视角（例如 L2 与 GPT 互补或复杂架构/审美深审）时，按需显式选用 **`tencent-intranet/claude-opus-5.5`** 配 **`medium`**（不用于 Swarm 过程内的中途切片快审）。Swarm 过程内经 `@review-broker` 或中途波次调用 OMP 时，默认使用 **`tencent-intranet/deepseek-v4.1-flash`** 配 **`low`** 保持流水线速度。其余 3 个国内备选模型均**不支持 `medium` 且默认 `high` 极易发散空转**，按任务复杂度推荐或选用时必须配对应思考档：

| 档位 | 模型 ID（`omp-ro` / `omp`） | 必配思考档 | 适用复杂度与场景 |
| --- | --- | --- | --- |
| **默认主力（常规深度/终审）** | `tencent-intranet/gpt-6.2-astra` | `medium`（深水区按需 `high`） | 常规外部探索、重要 Grill、正式 Spec 评审、**Swarm 完成后最终整仓把关**与 L1 评审 |
| **深度异构备选（Claude 视角）** | `tencent-intranet/claude-opus-5.5` | `medium`（深水区按需 `high`） | L2 与 GPT 互补异构评审、复杂设计/方案深审（内网通道排队偏慢，不用于 Swarm 中途快审） |
| **Swarm 过程快审 · 中等复核** | `tencent-intranet/deepseek-v4.1-flash` | **`low`**（禁留默认 `high`） | **Swarm 过程内 `@review-broker` 切片/波次快审默认**、中等复杂度代码排查、定向 diff 复核、精确行号与跨模块追踪 |
| **备选 · 轻量极速初筛** | `tencent-intranet/hy4flash` | 默认（免调参） | 轻量检索核对、中小范围代码排查、长日志/文本快速摘要 |
| **备选 · 单仓取证梳理** | `tencent-intranet/hy4std` | **`auto`**（禁留默认 `high`） | 单仓深度取证、中文方案梳理与总结（避开超长跨仓多文件上下文防卡死） |

**OMP 派发提示**：
- 派发审查时小 diff 直接内联，超过 2000 行 / 200KB 的超大文件明确给出起止行号（或提示按行号范围读取），减少分段翻页轮次。
- `hy4flash` / `hy4std` 偶发在正文流前夹带英文读码旁白；派发提示词里要求跳过过程旁白、直接输出最终中文结论。

## 4. 结果与证据

<a name="5-结果与证据"></a>

- **只读与改动核实**：判断工作区实际有无改动，始终以收口 `git status` / `git diff` 为准。
- **有效结论核对**：核对完整回复正文、实际生效模型（`confirmed_model` / `session_model`）与退出码；汇总结论时保留模型身份与核心依据。

## 5. 派发组织策略（并行分路与靶子聚焦）

<a name="6-派发组织策略并行分路与靶子聚焦"></a>

- **并行分路**：相互独立的子系统或对立路线可分开调查，共同判断留主任务；分段检查不能拼成 L2 全基线覆盖。
- **边界清或防盲区 → 给靶子**：审敏感逻辑（锁顺序、资源生命周期、协议对齐）先列关键前提的**断言表（Claim Sheet）**让对方定向证伪；做设计且硬边界明确时先给**约束表（Constraint Sheet）**跳过泛读直奔可行解；陌生模块边界不明时不硬写靶子以免带偏视角。
