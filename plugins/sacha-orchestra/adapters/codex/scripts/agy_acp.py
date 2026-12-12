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
        emit_result, load_resume_receipt, model_settings, open_session, resolve_read_dirs, selection_kind,
    )
finally:
    del sys.path[0]


RUNTIME = "agy-acp"
CACHED_LOGIN = "cached-login"
CONNECTION_OWNER = "sacha-orchestra/setup-agents"


def connection_path() -> Path:
    return Path.home() / ".sacha" / "agy.json"


def configure_session(client, previous, selections):
    requested = {}
    for selection in selections:
        key, _, value = selection.partition("=")
        requested[key] = value
    session = (previous or {}).get("session", {})
    prior = model_settings((previous or {}).get("config_options") or [])

    def option_id(kind):
        return next((item["id"] for item in client.report["config_options"]
                     if selection_kind(item) == kind), None)

    def previous_value(kind, key):
        confirmed = session.get(f"confirmed_{kind}")
        if confirmed and kind in prior and confirmed != prior[kind]:
            raise AcpError(f"Conflicting previous ACP {kind} settings; pass --set-config {key}=VALUE")
        value = confirmed or prior.get(kind)
        return value if isinstance(value, str) and value.strip() else None

    model_id = option_id("model") or "model"
    model = requested.pop(model_id, None)
    old_model = session.get("confirmed_model") or prior.get("model")
    switching = model is not None and old_model is not None and model != old_model
    if previous and model is None:
        model = previous_value("model", model_id)
        if model is None:
            raise AcpError(f"Missing previous ACP model; pass --set-config {model_id}=VALUE")
    if model is not None:
        configure(client, [f"{model_id}={model}"])

    # Only the selected model can tell us whether an effort option exists and what its ID is.
    effort_id = option_id("thinking")
    if previous and effort_id not in requested and (effort_id or not switching):
        effort = previous_value("thinking", effort_id or "thought_level")
        if effort is not None:
            if not effort_id:
                raise AcpError("Antigravity did not offer the previously confirmed thinking level")
            requested[effort_id] = effort
    configure(client, [f"{key}={value}" for key, value in requested.items()])
    settings = model_settings(client.report["config_options"])
    if "model" not in settings:
        raise AcpError("Antigravity did not confirm the active model")
    if model is not None and settings["model"] != model:
        raise AcpError("Dependent ACP options changed the selected model")
    for kind, value in settings.items():
        client.report["session"][f"confirmed_{kind}"] = value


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
        configure_session(client, previous, args.set_config)
        if prompt is None:
            report["status"] = "session_ready"
        else:
            client.prompt(prompt, args.timeout)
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
