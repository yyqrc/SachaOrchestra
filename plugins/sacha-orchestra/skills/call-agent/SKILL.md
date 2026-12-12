---
name: call-agent
description: 点名本机 GPT/Codex、OMP、CBC 或在 Codex 中点名 Gemini 做单次咨询、出方案、审阅或委派时使用。正式 Spec 评审、重要 Grill、L1/L2 或多阶段编排归 using-sacha。
---

# Call Agent（快捷外部协同）

你是主助手，目标、取舍、核实与最终结论归你；只在用户点名或同意时才调用外部 Agent，且调用不会扩大原有写入或外部动作授权。

正式方案初评、重要 Grill、L1/L2 或跨阶段返修走 [using-sacha](../using-sacha/SKILL.md)，普通单次意见不能直接当作正式评审。用户指定的服务、型号、只读要求和是否允许另开任务优先。点名不自动授予创建桌面线程、向已有线程发送或调用其他服务的权限。

## 支持对象与选路

仅覆盖本机已配置的 **GPT（Codex）**、**OMP**、**CBC**（Codex 宿主下另支持 **Gemini**）：

- **看方案 / 审改动 / 独立出方案 / 随便问（只读）**：
  - Antigravity 主会话调用 GPT 时，已有对应桌面协同授权则优先用本机 Codex 桌面协同（[codex_app_server.py](../../adapters/antigravity/scripts/codex_app_server.py) `send --cwd <项目目录> --title <简短标题> --approval-policy never --verify-readonly`，桌面未获授权、底座离线或需要强制只读时，仅在本地 CLI 已获授权的情况下按[适配器](../../adapters/antigravity/runtime-adapter.md#42-本机-codex优先桌面协同回退无头只读)使用 [codex_exec.py](../../adapters/antigravity/scripts/codex_exec.py)）。
  - 指定 **OMP** 或 **CBC** 时，直接用 [omp_acp.py](../../scripts/omp_acp.py) 或 [cbc_acp.py](../../scripts/cbc_acp.py)（直接传 `--cwd <项目目录>`，核对 [Git 快照结果](../../adapters/external-agents.md#5-结果与证据)，CBC 的 Bash 仅靠提示限制用途）。
  - Codex 主会话点名 Gemini 时按[Codex 适配器](../../adapters/codex/runtime-adapter.md#32-antigravity-acp)调用。点名 GPT 且要求留在当前会话时按原范围处理，确需独立视角时核对可用且获准的独立路线，不自动转给 Gemini。
- **派活实施 / 测试验证（写入）**：须已有明确实施或测试授权和相应桌面协同授权，按[单写入者边界](../../core/invariants.md#职责与写入边界)用 [codex_app_server.py](../../adapters/antigravity/scripts/codex_app_server.py) 委派给本机 Codex（默认 `--approval-policy never`，不传 `--verify-readonly`）。

## 收回与核对

- 外部回复一律视作线索，逐条回真实代码或实测证据核实后再采纳；用户只让看或审、没让改时，先汇报核实结果和建议。
- 按实际调用核对模型、完整答复和只读证据。`readonly_check=unverified` 不代表通过，收到 `readonly_violations` 告警先检查工作区改动；收到鉴权失败提示先请用户重新登录，不要原地连续重试。
- 跨桌面线程按[桌面协同回执](../../adapters/antigravity/runtime-adapter.md)核对。详细参数、续接与回执规范按需查阅[外部 Agent 共用约定](../../adapters/external-agents.md)及当前宿主适配器。
