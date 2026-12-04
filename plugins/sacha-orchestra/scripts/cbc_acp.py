"""Dispatch a read-only Sacha role through the local CodeBuddy Code CLI."""

import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

# Isolated Python omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from acp_common import (
        ROLES, AcpClient, AcpError, RemoteError, available_values, check_result_file, configure,
        emit_result, find_program, load_resume_session, npm_shim_entry, open_session, resolve_read_dirs,
    )
finally:
    del sys.path[0]


TOOLS = "Read,Glob,Grep"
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
    return "high", False


def find_thought_option(config_options: list[dict]) -> dict | None:
    for item in config_options:
        if item.get("type") == "select" and (item.get("category") == "thought_level" or item.get("id") == "thought_level"):
            return item
    return None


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


def prepare_role(cwd: Path, role: str):
    if not cwd.is_dir() or any((parent / ".git").exists() for parent in (cwd, *cwd.parents)):
        raise AcpError("Use a staging directory outside the repository containing only approved material")
    frontmatter, _, body = (TEMPLATES / role / "agent.md").read_text(encoding="utf-8").partition("\n---\n")
    description = next(line for line in frontmatter.splitlines() if line.startswith("description: "))
    content = f"---\nname: {role}\n{description}\nmainAgent: true\ntools: [{TOOLS}]\n---\n{body}"
    config = cwd / ".codebuddy"
    agents = config / "agents"
    for directory, expected in ((config, "agents"), (agents, f"{role}.md")):
        directory.mkdir(exist_ok=True)
        if directory.resolve() != directory or any(path.name != expected for path in directory.iterdir()):
            raise AcpError(f"Unexpected CodeBuddy configuration in staging directory: {directory}")
    target = agents / f"{role}.md"
    if target.resolve() != target:
        raise AcpError("CodeBuddy role file must not redirect")
    try:
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    except FileExistsError:
        if target.read_text(encoding="utf-8") != content:
            raise AcpError("Staging directory contains a different CodeBuddy role definition") from None


_CBC_RULE_METACHARS = re.compile(r"[*?\[\]{}()!+,]")


def allowed_read_tool_rules(read_dirs: list[str]) -> list[str]:
    """Scope dontAsk Read rules to staging cwd and each literal approved --read-dir.

    Include both the directory root and its descendants so Grep/Glob targeting an
    approved --read-dir root itself matches alongside descendant file reads.
    """
    rules = ["Read(.)", "Read(./**)"]
    for directory in read_dirs:
        root = Path(directory).as_posix().rstrip("/")
        if _CBC_RULE_METACHARS.search(root):
            raise AcpError(
                f"CBC --read-dir contains glob or rule metacharacters that cannot be safely scoped: {directory}"
            )
        rules.append(f"Read({root})")
        rules.append(f"Read({root}/**)")
    return rules


def run(args, report):
    cwd = args.cwd.resolve(strict=True)
    read_dirs = resolve_read_dirs(args.read_dir)
    prompt = args.prompt_file.read_text(encoding="utf-8-sig") if args.prompt_file else None
    if prompt is not None and not prompt.strip():
        raise AcpError("Prompt file is empty")
    identity = {"runtime": "cbc-acp", "cwd": str(cwd), "agent": args.agent, "auth": "cached-login"}
    previous = load_resume_session(args.resume_result, identity, accept_termination=True)
    saved = local_config()
    model = select_model(args.model, previous, saved)
    thinking, strict_thinking = select_thinking(getattr(args, "thinking", None), previous, saved)
    argv = launcher(os.environ.get("SACHA_CBC_ENTRY") or saved.get("entry"))
    prepare_role(cwd, args.agent)
    env = dict(os.environ, DISABLE_AUTOUPDATER="1", CODEBUDDY_DISABLE_PARENT_MEMORY="1",
               CODEBUDDY_DISABLE_AUTO_MEMORY="1", CODEBUDDY_CODE_DISABLE_AUTO_MEMORY="1")
    for key in ("CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN", "GEMINI_API_KEY", "SACHA_CBC_MODEL",
                "SACHA_CBC_THINKING", "SACHA_CBC_ENTRY", "SACHA_CBC_CONFIG"):
        env.pop(key, None)
    report["invocation"] = {
        **identity, "launcher": argv, "model": model, "thinking": thinking, "read_dirs": read_dirs,
    }
    if read_dirs:
        argv = [*argv, "--add-dir", *read_dirs]
    allowed_rules = allowed_read_tool_rules(read_dirs)
    client = AcpClient([*argv, "--acp", "--setting-sources", "project", "--strict-mcp-config",
                        "--permission-mode", "dontAsk", "--tools", TOOLS, "--allowedTools", *allowed_rules,
                        "--agent", args.agent, "--model", model], cwd, env, report)
    try:
        hello = client.request("initialize", protocolVersion=1,
                               clientCapabilities={"_meta": {"codebuddy.ai": {"mainAgentSupport": True}}})
        capabilities = hello.get("agentCapabilities") or {}
        report["initialize"] = hello
        if hello.get("protocolVersion") != 1 or capabilities.get("mainAgentSupport") is not True:
            raise AcpError("CodeBuddy did not negotiate ACP v1 with main Agent support")
        catalog = client.request("_codebuddy.ai/getAgents")
        if not any(item.get("name") == args.agent for item in catalog.get("agents", [])):
            raise AcpError(f"CodeBuddy did not discover the staged role: {args.agent}")
        opened = open_session(client, identity, capabilities, previous_session=previous,
                              new_meta={"codebuddy.ai/agent": args.agent})
        report["session"]["confirmed_agent"] = opened.get("currentAgentName")
        if report["session"]["confirmed_agent"] != args.agent:
            raise AcpError(f"CodeBuddy did not confirm the selected role: {args.agent}")
        selections = [f"model={model}"]
        thought_option = find_thought_option(client.report.get("config_options") or [])
        if thinking is not None:
            if strict_thinking:
                thought_id = thought_option.get("id") if thought_option else "thought_level"
                selections.append(f"{thought_id}={thinking}")
            elif thought_option is not None and thinking in available_values(thought_option):
                selections.append(f"{thought_option['id']}={thinking}")
        configure(client, selections)
        report["session"]["confirmed_model"] = model
        thought_option = find_thought_option(client.report.get("config_options") or [])
        report["session"]["confirmed_thinking"] = (
            thought_option.get("currentValue") if thought_option is not None else None
        )
        if prompt is None:
            report["status"] = "session_ready"
        else:
            client.prompt(prompt, args.timeout)
    finally:
        # CodeBuddy may stay alive after stdin closes, even after end_turn.
        client.close(accept_termination=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", type=Path, required=True, help="Staging directory with approved material")
    parser.add_argument("--read-dir", type=Path, action="append", default=[],
                        help="Approved source directory for read-only tools; repeat for multiple directories")
    parser.add_argument("--agent", choices=ROLES, required=True)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--resume-result", type=Path)
    parser.add_argument("--result-file", type=Path,
                        help="Save the complete receipt to a new UTF-8 JSON file; parent directory must exist")
    parser.add_argument("--model", help="Exact CBC model ID; otherwise reuse the receipt or local model setting")
    parser.add_argument("--thinking", help="CBC thinking level (e.g. low, medium, high, xhigh, max, enabled); otherwise reuse receipt, env/config, or default high for new sessions")
    parser.add_argument("--timeout", type=float, default=300, help="Prompt timeout in seconds")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")

    report = {"status": "error", "turn_state": "not_sent", "requests": [], "tool_updates": []}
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
    exit_code = 0 if report["status"] in {"session_ready", "completed"} else 2
    return emit_result(report, args.result_file, exit_code)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
