---
name: call-agent
description: 日常单次调用本机外部 Agent（GPT/Codex、OMP、CBC，或 Codex 下调用 Gemini）帮忙独立出方案、看方案、审改动、随便问或派活时使用。用户说“让 GPT 看看”“让 Codex 审一下”“让 OMP 查一下”“让 CBC 看看”“问问 Gemini”“这块交给 Codex 做”或调用 call-agent 时触发；正式 Spec 编排、多阶段协调或 L1/L2 流程评审仍归 using-sacha。
---

# Call Agent（快捷外部协同）

你是主助手，目标、取舍、核实与最终结论归你；只在用户点名或同意时才调用外部 Agent，且调用不会扩大原有写入或外部动作授权。

## 支持对象与选路

仅覆盖本机已配置的 **GPT（Codex）**、**OMP**、**CBC**（Codex 宿主下另支持 **Gemini**）：

- **看方案 / 审改动 / 独立出方案 / 随便问（只读）**：
  - Antigravity 主会话优先用本机 Codex 桌面协同（[codex_app_server.py](../../adapters/antigravity/scripts/codex_app_server.py) `send --cwd <项目目录> --title <简短标题> --approval-policy never --verify-readonly`，底座离线时回退 [codex_exec.py](../../adapters/antigravity/scripts/codex_exec.py)）。
  - 指定 **OMP** 或 **CBC** 时，直接用 [omp_acp.py](../../scripts/omp_acp.py) 或 [cbc_acp.py](../../scripts/cbc_acp.py)（直接传 `--cwd <项目目录>`，核对 [Git 快照结果](../../adapters/external-agents.md#5-结果与证据)，CBC 的 Bash 仅靠提示限制用途）。
  - Codex 主会话优先按[Codex 适配器](../../adapters/codex/runtime-adapter.md#32-antigravity-acp)调用 Gemini。
- **派活实施 / 测试验证（写入）**：须已有明确实施或测试授权，按[单写入者边界](../../core/invariants.md#职责与写入边界)用 [codex_app_server.py](../../adapters/antigravity/scripts/codex_app_server.py) 委派给本机 Codex（默认 `--approval-policy never`，不传 `--verify-readonly`）。

## 收回与核对

- 外部回复一律视作线索，逐条回真实代码或实测证据核实后再采纳；用户只让看或审、没让改时，先汇报核实结果和建议。
- 收到 `readonly_violations` 告警先检查工作区改动；收到鉴权失败提示先请用户重新登录，不要原地连续重试。
- 详细参数、续接与回执规范按需查阅[外部 Agent 共用约定](../../adapters/external-agents.md)及当前宿主适配器。
