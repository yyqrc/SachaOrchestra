"""Dispatch a read-only Sacha role through the local CodeBuddy Code CLI."""

import argparse
import contextlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Isolated Python omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from acp_common import (
        ROLES, AcpClient, AcpError, RemoteError, auth_hint_for_error, available_values, check_result_file,
        configure, check_readonly_snapshots, emit_result, find_program, load_resume_receipt, npm_shim_entry,
        open_session, resolve_read_dirs, snapshot_git_worktree,
    )
finally:
    del sys.path[0]


TOOLS = "Read,Glob,Grep,Bash"
ALLOWED_TOOLS = ("Read", "Glob", "Grep", "Bash")
CBC_BASH_GUIDANCE = (
    "\n\n## CBC 只读批量检索约定\n"
    "- 本会话开放 `Bash` 工具仅用于只读检索（如 `rg`、单条 Python/PowerShell 命令向标准输出批量打印多文件指定行段，或未内联差异时按需查看 `git diff`/`svn diff`）；严禁修改、创建、删除任何文件（含 `/tmp/*`、`C:\\tmp\\*` 或系统临时目录中的临时文件，禁止输出重定向落盘）或执行带副作用的命令。\n"
    "- 输入已内联完整 diff 时，跳过重复执行 `git diff`/`git status`/`svn diff`；对既有大文件按改动块与直接调用方做定点有界行段读取，避免整文件通读消耗轮次与预算（被截断的 diff、新增文件与测试改动仍按角色要求读全）。\n"
    "- 需核实多处代码上下文时，优先用单条只读 `Bash` 脚本批量输出所需行段，或同轮并行发起多个 `Read`/`Grep`，减少串行轮次，避免超长对话触发 Prompt Cache 失效。\n"
    "- 文本搜索优先使用 `rg`（避免用 `grep -r` 扫描隐藏目录和大型缓存）；确需拉取 SVN 差异时尽量单次 `svn diff` 拉全，不要在循环中逐文件重复调用远程 `svn diff`。\n"
)
CBC_WRAPUP_PROMPT = (
    "时间预算已到：严禁再调用任何工具（禁止调用 Read、Glob、Grep、Bash），请收敛内部推理，"
    "立即基于本会话已获取的证据直接输出结构化发现与最终结论/裁决。"
    "对尚未核查的部分，明确列在“未核查范围”中，严禁编造未读取的内容。"
)
HIGH_EFFORT_THINKING = frozenset({"high", "xhigh", "max"})
DEFAULT_WRAPUP_TIMEOUT = 90.0
HIGH_EFFORT_WRAPUP_TIMEOUT = 180.0
DEFAULT_WRAPUP_MAX_RATIO = 0.25
HIGH_EFFORT_WRAPUP_MAX_RATIO = 0.40
MIN_TOTAL_TIMEOUT_FOR_WRAPUP = 120.0
ROLE_DIR_PREFIX = "sacha-cbc-role-"
ROLE_TOKEN_RE = re.compile(r"sacha-cbc-role-[A-Za-z0-9_-]+")
TEMPLATES = Path(__file__).resolve().parents[1] / "skills/setup-agents/assets/agy"


def local_config():
    override = os.environ.get("SACHA_CBC_CONFIG")
    if override:
        path = Path(override)
        if not path.is_absolute():
            raise AcpError("SACHA_CBC_CONFIG must be an absolute path")
    else:
        path = Path.home() / ".sacha" / "cbc.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if override:
            raise AcpError("SACHA_CBC_CONFIG does not point to an existing file") from None
        return {}
    except (OSError, ValueError):
        raise AcpError("Cannot read local CBC config as UTF-8 JSON") from None
    if (not isinstance(saved, dict) or set(saved) - {"model", "thinking", "entry"}
            or any(not isinstance(value, str) or not value.strip() for value in saved.values())):
        raise AcpError("Local CBC config accepts only nonempty model, thinking, and entry strings; do not store credentials")
    return saved


def select_model(explicit, previous, saved):
    if explicit is not None:
        model = explicit
    elif previous is not None:
        model = previous.get("confirmed_model")
        if not isinstance(model, str) or not model.strip():
            raise AcpError("Continuation result does not identify the confirmed CodeBuddy model; pass --model")
    else:
        model = os.environ.get("SACHA_CBC_MODEL") or saved.get("model")
    if not isinstance(model, str) or not model.strip():
        raise AcpError("No CBC model selected; pass --model, set SACHA_CBC_MODEL, or set model in ~/.sacha/cbc.json or the file selected by SACHA_CBC_CONFIG")
    return model


def select_thinking(explicit, previous, saved):
    if explicit is not None:
        if not isinstance(explicit, str) or not explicit.strip():
            raise AcpError("CBC --thinking must be a non-empty string")
        return explicit.strip(), True
    if previous is not None:
        thinking = previous.get("confirmed_thinking")
        if isinstance(thinking, str) and thinking.strip():
            return thinking.strip(), True
        return None, False
    thinking = os.environ.get("SACHA_CBC_THINKING") or saved.get("thinking")
    if isinstance(thinking, str) and thinking.strip():
        return thinking.strip(), True
    return "medium", False


def find_thought_option(config_options: list[dict]) -> dict | None:
    for item in config_options:
        if item.get("type") == "select" and (item.get("category") == "thought_level" or item.get("id") == "thought_level"):
            return item
    return None


def find_agent_option(config_options: list[dict]) -> dict | None:
    for item in config_options:
        if item.get("type") == "select" and (item.get("category") == "agent" or item.get("id") == "agent"):
            return item
    return None


def resolve_wrapup_budget(timeout: float, wrapup_timeout: float | None, thinking: str | None) -> float:
    high_effort = isinstance(thinking, str) and thinking.strip().lower() in HIGH_EFFORT_THINKING
    target = (
        (HIGH_EFFORT_WRAPUP_TIMEOUT if high_effort else DEFAULT_WRAPUP_TIMEOUT)
        if wrapup_timeout is None else float(wrapup_timeout)
    )
    if not math.isfinite(target) or target <= 0 or timeout < MIN_TOTAL_TIMEOUT_FOR_WRAPUP:
        return 0.0
    ratio = HIGH_EFFORT_WRAPUP_MAX_RATIO if high_effort else DEFAULT_WRAPUP_MAX_RATIO
    budget = min(target, max(30.0, timeout * ratio))
    return 0.0 if budget >= timeout else budget


def launcher(entry=None):
    if entry and not Path(entry).expanduser().is_absolute():
        raise AcpError("CBC entry must be an absolute executable or Node.js entry path")
    if not (command := entry or find_program("codebuddy", "codebuddy.exe", "codebuddy.cmd")):
        raise FileNotFoundError("CodeBuddy Code CLI was not found on PATH")
    path = Path(command).expanduser().resolve(strict=True)
    if not path.is_file():
        raise AcpError("CBC entry must be a file")
    suffix = path.suffix.lower()
    if suffix == ".cmd":
        script = npm_shim_entry(path)
        if script is None:
            raise AcpError("Cannot resolve CBC .cmd shim; set SACHA_CBC_ENTRY or local entry to the executable or Node.js entry")
        path = script
    elif suffix in {".ps1", ".bat"}:
        raise AcpError("Use a native CBC executable, npm .cmd shim, or Node.js entry")
    elif suffix == ".exe" or (os.name != "nt" and suffix not in {".js", ".cjs", ".mjs"}):
        return [str(path)]
    bundled_node = Path(command).expanduser().resolve().parent / "node.exe"
    node_candidates = ("node.exe", "node") if os.name == "nt" else ("node",)
    node = str(bundled_node) if bundled_node.is_file() else find_program(*node_candidates)
    if not node:
        raise AcpError("Node.js was not found for the CBC script entry")
    return [node, str(path)]


def prepare_role(role_root: Path, role: str):
    frontmatter, _, body = (TEMPLATES / role / "agent.md").read_text(encoding="utf-8").partition("\n---\n")
    description = next(line for line in frontmatter.splitlines() if line.startswith("description: "))
    cbc_body = body.replace("不跑命令", "仅执行只读检索命令").rstrip() + CBC_BASH_GUIDANCE
    content = f"---\nname: {role}\n{description}\nmainAgent: true\ntools: [{TOOLS}]\n---\n{cbc_body}"
    agents = role_root / ".codebuddy" / "agents"
    agents.mkdir(parents=True, exist_ok=True)
    target = agents / f"{role}.md"
    target.write_text(content, encoding="utf-8", newline="\n")


def _codebuddy_project_key(path: Path) -> str:
    raw = str(path)
    if len(raw) >= 2 and raw[1] == ":":
        raw = raw[0].lower() + raw[2:]
    return re.sub(r"[^a-zA-Z0-9-]", "-", raw).lstrip("-")


def _recover_role_token(session_id: str, temp_base: Path) -> str | None:
    projects_dir = Path.home() / ".codebuddy" / "projects"
    if not projects_dir.is_dir():
        return None
    best: tuple[int, int, str] | None = None
    try:
        entries = list(projects_dir.iterdir())
    except OSError:
        return None
    for entry in entries:
        idx = entry.name.rfind(ROLE_DIR_PREFIX)
        if idx <= 0 or entry.name[idx - 1] != "-":
            continue
        token = entry.name[idx:]
        if not ROLE_TOKEN_RE.fullmatch(token):
            continue
        if _codebuddy_project_key(temp_base / token) != entry.name:
            continue
        jsonl = entry / f"{session_id}.jsonl"
        try:
            st = jsonl.stat()
        except OSError:
            continue
        candidate = (st.st_size, st.st_mtime_ns, token)
        if best is None or candidate > best:
            best = candidate
    return best[2] if best is not None else None


@contextlib.contextmanager
def managed_role_root(prior_receipt: dict | None):
    temp_base = Path(tempfile.gettempdir()).resolve()
    token = None
    if isinstance(prior_receipt, dict):
        saved_token = (prior_receipt.get("invocation") or {}).get("role_token")
        if isinstance(saved_token, str) and ROLE_TOKEN_RE.fullmatch(saved_token):
            token = saved_token
        else:
            session_id = (prior_receipt.get("session") or {}).get("sessionId")
            if isinstance(session_id, str) and session_id:
                token = _recover_role_token(session_id, temp_base)
    if token is not None:
        role_root = (temp_base / token).resolve()
        if role_root.parent != temp_base:
            raise AcpError("Invalid CBC role staging token")
        role_root.mkdir(parents=False, exist_ok=False)
        try:
            yield role_root
        finally:
            shutil.rmtree(role_root, ignore_errors=True)
    else:
        with tempfile.TemporaryDirectory(prefix=ROLE_DIR_PREFIX) as temp:
            yield Path(temp).resolve()


def run(args, report):
    cwd = args.cwd.resolve(strict=True)
    if not cwd.is_dir():
        raise AcpError(f"Working directory is not a directory: {cwd}")
    read_dirs = resolve_read_dirs(args.read_dir)
    prompt = args.prompt_file.read_text(encoding="utf-8-sig") if args.prompt_file else None
    if prompt is not None and not prompt.strip():
        raise AcpError("Prompt file is empty")
    identity = {"runtime": "cbc-acp", "cwd": str(cwd), "agent": args.agent, "auth": "cached-login"}
    prior_receipt = load_resume_receipt(args.resume_result, identity, accept_termination=True)
    previous = prior_receipt["session"] if prior_receipt else None
    saved = local_config()
    model = select_model(args.model, previous, saved)
    thinking, strict_thinking = select_thinking(getattr(args, "thinking", None), previous, saved)
    argv = launcher(os.environ.get("SACHA_CBC_ENTRY") or saved.get("entry"))

    watched_dirs = [cwd, *(Path(d) for d in read_dirs if Path(d) != cwd)]
    snapshots_before = {d: snapshot_git_worktree(d) for d in watched_dirs} if prompt is not None else {}
    report["readonly_check"] = "unverified" if prompt is not None else "not_requested"

    with managed_role_root(prior_receipt) as role_root:
        effective_read_dirs = [str(d) for d in watched_dirs]
        prepare_role(role_root, args.agent)
        env = dict(os.environ, DISABLE_AUTOUPDATER="1", CODEBUDDY_DISABLE_PARENT_MEMORY="1",
                   CODEBUDDY_DISABLE_AUTO_MEMORY="1", CODEBUDDY_CODE_DISABLE_AUTO_MEMORY="1")
        for key in ("CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN", "GEMINI_API_KEY", "SACHA_CBC_MODEL",
                    "SACHA_CBC_THINKING", "SACHA_CBC_ENTRY", "SACHA_CBC_CONFIG"):
            env.pop(key, None)
        report["invocation"] = {
            **identity, "launcher": argv, "model": model, "thinking": thinking,
            "read_dirs": read_dirs, "role_token": role_root.name,
        }
        argv = [*argv, "--add-dir", *effective_read_dirs]

        def start_session_client(previous_session):
            session_client = AcpClient(
                [*argv, "--acp", "--setting-sources", "project", "--strict-mcp-config",
                 "--permission-mode", "dontAsk", "--tools", TOOLS,
                 "--allowedTools", *ALLOWED_TOOLS,
                 "--agent", args.agent, "--model", model],
                role_root, env, report,
            )
            try:
                hello = session_client.request(
                    "initialize", protocolVersion=1,
                    clientCapabilities={"_meta": {"codebuddy.ai": {"mainAgentSupport": True}}},
                )
                capabilities = hello.get("agentCapabilities") or {}
                report["initialize"] = hello
                if hello.get("protocolVersion") != 1 or capabilities.get("mainAgentSupport") is not True:
                    raise AcpError("CodeBuddy did not negotiate ACP v1 with main Agent support")
                catalog = session_client.request("_codebuddy.ai/getAgents")
                if not any(item.get("name") == args.agent for item in catalog.get("agents", [])):
                    raise AcpError(f"CodeBuddy did not discover the staged role: {args.agent}")
                opened = open_session(
                    session_client, identity, capabilities, previous_session=previous_session,
                    new_meta={"codebuddy.ai/agent": args.agent}, session_cwd=str(role_root),
                )
                confirmed_agent = opened.get("currentAgentName")
                if confirmed_agent != args.agent and opened.get("sessionBlank") is not False:
                    agent_option = find_agent_option(session_client.report.get("config_options") or [])
                    if agent_option is not None and args.agent in available_values(agent_option):
                        agent_res = session_client.request(
                            "session/set_agent",
                            sessionId=session_client.session_id,
                            agentName=args.agent,
                        )
                        if "configOptions" in agent_res:
                            session_client.report["config_options"] = agent_res.get("configOptions") or []
                        if agent_res.get("agentName") == args.agent or agent_res.get("currentAgentName") == args.agent:
                            confirmed_agent = args.agent
                            updated_agent = find_agent_option(session_client.report.get("config_options") or [])
                            if updated_agent is not None:
                                updated_agent["currentValue"] = args.agent
                report["session"]["confirmed_agent"] = confirmed_agent
                if report["session"]["confirmed_agent"] != args.agent:
                    raise AcpError(f"CodeBuddy did not confirm the selected role: {args.agent}")
                selections = [f"model={model}"]
                thought_option = find_thought_option(session_client.report.get("config_options") or [])
                if thinking is not None:
                    if strict_thinking:
                        thought_id = thought_option.get("id") if thought_option else "thought_level"
                        selections.append(f"{thought_id}={thinking}")
                    elif thought_option is not None and thinking in available_values(thought_option):
                        selections.append(f"{thought_option['id']}={thinking}")
                configure(session_client, selections)
                post_agent_option = find_agent_option(session_client.report.get("config_options") or [])
                if post_agent_option is not None and post_agent_option.get("currentValue") != args.agent:
                    report["session"]["confirmed_agent"] = post_agent_option.get("currentValue")
                    raise AcpError(f"CodeBuddy did not confirm the selected role: {args.agent}")
                report["session"]["confirmed_model"] = model
                thought_option = find_thought_option(session_client.report.get("config_options") or [])
                report["session"]["confirmed_thinking"] = (
                    thought_option.get("currentValue") if thought_option is not None else None
                )
                return session_client
            except Exception:
                session_client.close(accept_termination=True)
                raise

        wrapup_budget = 0.0
        client = start_session_client(previous)
        try:
            if prompt is None:
                report["status"] = "session_ready"
            else:
                effective_thinking = (report.get("session") or {}).get("confirmed_thinking") or thinking
                wrapup_budget = resolve_wrapup_budget(
                    args.timeout, getattr(args, "wrapup_timeout", None), effective_thinking,
                )
                client.prompt(prompt, args.timeout - wrapup_budget)
        finally:
            # CodeBuddy may stay alive after stdin closes, even after end_turn.
            client.close(accept_termination=True)

        if (prompt is not None and wrapup_budget > 0 and report["status"] == "incomplete"
                and report.get("cancel_requested") == "timeout"
                and report.get("turn_state") == "terminal"
                and isinstance((report.get("session") or {}).get("sessionId"), str)):
            first_timing = report.get("timing") or {}
            resume_session = dict(report["session"])
            report["wrapup_triggered"] = True
            for stale_key in ("cancel_requested", "forced_shutdown", "error", "stderr"):
                report.pop(stale_key, None)
            print("[acp] soft-timeout reached, resuming session for wrap-up...",
                  file=sys.stderr, flush=True)
            # Keep identical tools/thinking so the provider prompt cache stays hot on resume.
            wrapup_client = start_session_client(resume_session)
            try:
                wrapup_client.prompt(CBC_WRAPUP_PROMPT, wrapup_budget)
            finally:
                wrapup_client.close(accept_termination=True)
            wrapup_timing = report.get("timing") or {}
            report["timing"] = {
                **wrapup_timing,
                "explore_elapsed_seconds": first_timing.get("elapsed_seconds"),
                "wrapup_elapsed_seconds": wrapup_timing.get("elapsed_seconds"),
                "elapsed_seconds": round(
                    (first_timing.get("elapsed_seconds") or 0.0)
                    + (wrapup_timing.get("elapsed_seconds") or 0.0), 2
                ),
            }

    if prompt is not None:
        check_readonly_snapshots(report, snapshots_before)
        if report["readonly_check"] == "failed":
            report["error"] = "Read-only verification failed: target worktree changed during turn"
    if report["status"] == "completed" and report["readonly_check"] == "passed":
        report["next_action"] = "请逐条回代码核实对方意见后再采纳。"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", type=Path, required=True, help="Target working directory")
    parser.add_argument("--read-dir", type=Path, action="append", default=[],
                        help="Additional source directory for read-only tools; repeat for multiple directories")
    parser.add_argument("--agent", choices=ROLES, required=True)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--resume-result", type=Path)
    parser.add_argument("--result-file", type=Path,
                        help="Save the complete receipt to a new UTF-8 JSON file; parent directory must exist")
    parser.add_argument("--model", help="Exact CBC model ID; otherwise reuse the receipt or local model setting")
    parser.add_argument("--thinking", help="CBC thinking level (e.g. low, medium, high, xhigh, max, enabled); otherwise reuse receipt, env/config, or default medium for new sessions")
    parser.add_argument("--timeout", type=float, default=600, help="Prompt timeout in seconds")
    parser.add_argument("--wrapup-timeout", type=float, default=None,
                        help="Reserved seconds for in-session wrap-up after soft timeout "
                             "(default: 90s, or 180s for high/xhigh/max thinking; 0 disables; active when --timeout >= 120)")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    if args.wrapup_timeout is not None and (not math.isfinite(args.wrapup_timeout) or args.wrapup_timeout < 0):
        parser.error("--wrapup-timeout must be finite and non-negative")

    report = {"status": "error", "turn_state": "not_sent", "requests": [], "tool_updates": [], "readonly_violations": [], "next_action": None}
    try:
        check_result_file(args.result_file)
    except OSError as exc:
        report["error"] = str(exc)
        return emit_result(report, None, 4)
    try:
        run(args, report)
    except (AcpError, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        report.update(status="error", error=str(exc))
        if isinstance(exc, RemoteError):
            report["error_code"] = exc.code
    except KeyboardInterrupt:
        report.update(status="incomplete", error="Interrupted")
    if not report.get("next_action"):
        err_blob = "\n".join(str(x) for x in (report.get("error"), report.get("stderr")) if x)
        if hint := auth_hint_for_error(err_blob, "请用户先执行 `codebuddy login` 重新登录"):
            report["next_action"] = hint
    exit_code = 0 if report["status"] in {"session_ready", "completed"} else 2
    return emit_result(report, args.result_file, exit_code)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
