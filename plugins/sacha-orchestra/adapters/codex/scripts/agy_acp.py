"""Run one read-only Antigravity ACP session operation from Codex."""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path


# Load the transport shared by both adapters from the plugin root.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
try:
    from acp_common import (
        ROLES, AcpClient, AcpError, RemoteError, check_result_file, configure,
        emit_result, load_resume_receipt, open_session, resolve_read_dirs,
    )
finally:
    del sys.path[0]


RUNTIME = "agy-acp"
CACHED_LOGIN = "cached-login"
CONNECTION_OWNER = "sacha-orchestra/setup-agents"


def connection_path() -> Path:
    return Path.home() / ".sacha" / "agy.json"


def model_settings(options):
    # Reapply only the two selection families we own, never arbitrary receipt settings.
    settings = {}
    for option in options:
        category = option.get("category") or option.get("id")
        value = option.get("currentValue")
        if (option.get("type") == "select" and category in {"model", "thought_level", "thinking"}
                and isinstance(value, str) and value):
            settings[option["id"]] = (category, value)
    return settings


def run(args, report: dict, env: dict[str, str]):
    executable = args.agy
    auth_method = None
    if not args.probe:
        config = connection_path()
        try:
            if config.resolve(strict=True) != config.parent.resolve() / config.name:
                raise AcpError("Managed Antigravity connection must not redirect")
            saved = json.loads(config.read_text(encoding="utf-8"))
        except FileNotFoundError:
            report.update(status="not_configured", error="Antigravity setup has not been saved")
            return
        if (not isinstance(saved, dict) or set(saved) != {"managed_by", "executable", "auth"}
                or saved["managed_by"] != CONNECTION_OWNER):
            raise AcpError("Invalid managed Antigravity connection")
        executable = Path(saved["executable"])
        auth_method = saved["auth"]
        if auth_method is None:
            report.update(status="not_configured", error="Antigravity has no enabled authentication method")
            return

    cwd = args.cwd.resolve(strict=True)
    if not cwd.is_dir():
        raise AcpError("ACP working directory must be a directory")
    read_dirs = resolve_read_dirs(args.read_dir)
    executable = executable.expanduser()
    if not executable.is_absolute():
        raise AcpError("Use the verified official agy executable's absolute path")
    path = executable.resolve(strict=True)
    if not args.probe and path != executable:
        raise AcpError("The saved Antigravity CLI now redirects; check the installation in setup-agents")
    if not path.is_file() or (os.name == "nt" and path.suffix.lower() != ".exe"):
        raise AcpError("Use the verified official agy executable")
    prompt = None
    if args.prompt_file:
        prompt = args.prompt_file.read_text(encoding="utf-8-sig")
        if not prompt.strip():
            raise AcpError("Prompt file is empty")
    env.pop("GEMINI_API_KEY", None)
    if not args.probe and auth_method != CACHED_LOGIN:
        raise AcpError("Unsupported saved Antigravity authentication method")

    identity = {"runtime": RUNTIME, "cwd": str(cwd), "agent": args.agent, "auth": auth_method}
    previous = load_resume_receipt(args.resume_result, identity)
    report["invocation"] = {**identity, "executable": str(path), "read_dirs": read_dirs}
    argv = [str(path), "acp", "--disable-telemetry"]
    if not args.probe:
        argv.extend(["--agent", args.agent, "--sandbox"])
        for directory in read_dirs:
            argv.extend(["--add-dir", directory])
    client = AcpClient(argv, cwd, env, report)
    try:
        hello = client.request("initialize", protocolVersion=1, clientCapabilities={})
        capabilities = hello.get("agentCapabilities") or {}
        report["initialize"] = hello
        if hello.get("protocolVersion") != 1:
            raise AcpError("The server did not negotiate ACP v1")
        if args.probe:
            report["status"] = "initialized"
            return
        open_session(client, identity, capabilities, previous_session=previous["session"] if previous else None)
        prior = model_settings(previous.get("config_options", [])) if previous else {}
        requested = {key: value for key, (_, value) in prior.items()}
        for selection in args.set_config:
            key, _, value = selection.partition("=")
            requested[key] = value
        # Selecting a model may replace the available effort options.
        categories = {item["id"]: item.get("category") or item["id"] for item in report["config_options"]}
        keys = sorted(requested, key=lambda key: categories.get(key, key) != "model")
        configure(client, [f"{key}={requested[key]}" for key in keys])
        confirmed = model_settings(report["config_options"])
        for category, value in confirmed.values():
            field = "confirmed_model" if category == "model" else "confirmed_thinking"
            report["session"][field] = value
        if prompt is None:
            report["status"] = "session_ready"
        else:
            client.prompt(prompt, args.timeout)
            if model_settings(report["config_options"]) != confirmed:
                raise AcpError("ACP model or thinking settings changed during the turn")
    finally:
        client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agy", type=Path, help="Explicit official executable path for --probe")
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--read-dir", type=Path, action="append", default=[],
                        help="Approved source directory for read-only tools; repeat for multiple directories")
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--probe", action="store_true", help="Only negotiate ACP, without a session")
    operation.add_argument("--agent", choices=ROLES)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--resume-result", type=Path)
    parser.add_argument("--result-file", type=Path,
                        help="Save the complete receipt to a new UTF-8 JSON file; parent directory must exist")
    parser.add_argument("--set-config", action="append", default=[], metavar="ID=VALUE")
    parser.add_argument("--timeout", type=float, default=300, help="Prompt timeout in seconds")
    args = parser.parse_args()
    if args.probe and (args.prompt_file or args.resume_result or args.set_config or args.read_dir):
        parser.error("--probe does not accept session options")
    if args.probe and args.agy is None:
        parser.error("--probe requires the path to the official executable via --agy")
    if not args.probe and args.agy is not None:
        parser.error("--agy is only supported with --probe; session calls use the saved setup")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")

    result = {"status": "error", "turn_state": "not_sent", "requests": [], "tool_updates": []}
    try:
        check_result_file(args.result_file)
    except OSError as exc:
        result["error"] = str(exc)
        return emit_result(result, None, 4)
    try:
        run(args, result, dict(os.environ))
    except (AcpError, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        result.update(status="error", error=str(exc))
        if isinstance(exc, RemoteError):
            result["error_code"] = exc.code
    except KeyboardInterrupt:
        result.update(status="incomplete", error="Interrupted")
    exit_code = 3 if result["status"] == "not_configured" else (
        0 if result["status"] in {"initialized", "session_ready", "completed"} else 2
    )
    return emit_result(result, args.result_file, exit_code)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
