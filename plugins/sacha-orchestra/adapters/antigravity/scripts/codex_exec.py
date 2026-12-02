"""Run a read-only Codex turn using the local CLI and save a resumable receipt."""

import argparse
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile

# Both adapters publish these helpers in the same plugin tree.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "codex/scripts"))
try:
    from agy_acp import check_result_file, emit_result
finally:
    del sys.path[0]


def find_program(*names):
    if os.name != "nt":
        return shutil.which(names[0])
    # An absolute candidate keeps Windows executable discovery inside the PATH entries.
    for directory in map(Path, os.environ.get("PATH", "").split(os.pathsep)):
        if directory.is_absolute():
            for name in names:
                if executable := shutil.which(str(directory / name)):
                    return executable
    return None


def launcher():
    override = os.environ.get("SACHA_CODEX_EXECUTABLE")
    if override and not Path(override).expanduser().is_absolute():
        raise ValueError("SACHA_CODEX_EXECUTABLE must be an absolute path")
    command = override or (find_program("codex.exe", "codex.cmd") if os.name == "nt" else find_program("codex"))
    if not command:
        raise FileNotFoundError("Codex CLI was not found on PATH")
    path = Path(command).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("Codex entry must be a file")
    if os.name != "nt":
        return [str(path)]
    if path.suffix.lower() == ".exe":
        return [str(path)]
    if path.suffix.lower() == ".cmd":
        # Read npm's script argument as data. Never pass it or the prompt through cmd.exe.
        targets = {
            match.replace("\\", "/").lstrip("/")
            for match in re.findall(r'"%(?:~dp0|dp0%)([^"\r\n]+)"\s+%\*',
                                    path.read_text(encoding="utf-8-sig"), re.IGNORECASE)
        }
        if len(targets) == 1:
            target = targets.pop()
            entry = (path.parent / target).resolve()
            if "%" not in target and entry.suffix.lower() in {".js", ".cjs", ".mjs"} and entry.is_file():
                bundled_node = path.parent / "node.exe"
                node = str(bundled_node) if bundled_node.is_file() else find_program("node.exe")
                if node:
                    return [node, str(entry)]
                raise FileNotFoundError("Node.js was not found for the Codex npm shim")
    raise ValueError("Use a native Codex .exe or a standard npm .cmd shim for SACHA_CODEX_EXECUTABLE")


class WindowsJob:
    """Contain the CLI and its descendants before resuming its initial thread."""

    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)

        def api(name, result, *args):
            function = getattr(kernel, name)
            function.restype, function.argtypes = result, args
            return function

        handle, dword, boolean = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
        self.close_handle = api("CloseHandle", boolean, handle)
        self.assign = api("AssignProcessToJobObject", boolean, handle, handle)
        self.open_process = api("OpenProcess", handle, dword, boolean, dword)
        self.terminate = api("TerminateJobObject", boolean, handle, wintypes.UINT)
        self.snapshot = api("CreateToolhelp32Snapshot", handle, dword, dword)
        self.open_thread = api("OpenThread", handle, dword, boolean, dword)
        self.resume = api("ResumeThread", dword, handle)

        class ThreadEntry(ctypes.Structure):
            _fields_ = [
                ("size", dword), ("usage", dword), ("id", dword), ("owner", dword),
                ("base_priority", wintypes.LONG), ("delta_priority", wintypes.LONG), ("flags", dword),
            ]

        self.entry = ThreadEntry()
        self.first = api("Thread32First", boolean, handle, ctypes.POINTER(ThreadEntry))
        self.next = api("Thread32Next", boolean, handle, ctypes.POINTER(ThreadEntry))
        self.handle = api("CreateJobObjectW", handle, ctypes.c_void_p, wintypes.LPCWSTR)(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.assigned = False

    def start(self, pid):
        process = self.open_process(0x0101, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self.assign(self.handle, process):
                raise ctypes.WinError(ctypes.get_last_error())
            self.assigned = True
        finally:
            self.close_handle(process)

        threads = self.snapshot(4, 0)  # TH32CS_SNAPTHREAD
        if threads is None or threads == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.entry.size = ctypes.sizeof(self.entry)
            found = self.first(threads, ctypes.byref(self.entry))
            while found:
                if self.entry.owner == pid:
                    thread = self.open_thread(2, False, self.entry.id)  # THREAD_SUSPEND_RESUME
                    if not thread:
                        raise ctypes.WinError(ctypes.get_last_error())
                    try:
                        if self.resume(thread) == 0xFFFFFFFF:
                            raise ctypes.WinError(ctypes.get_last_error())
                        return
                    finally:
                        self.close_handle(thread)
                found = self.next(threads, ctypes.byref(self.entry))
            raise OSError("The suspended Codex process has no initial thread")
        finally:
            self.close_handle(threads)

    def close(self):
        try:
            if self.assigned and not self.terminate(self.handle, 1):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.close_handle(self.handle)


def decode_events(stream, receipt):
    completed = failed = False
    expected_session = receipt["session_id"]
    observed_session = None
    for line in stream:
        try:
            event = json.loads(line)
        except ValueError:
            receipt["warnings"].append("Ignored a non-JSON line from Codex stdout")
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind in ("thread.started", "turn.started"):
            session = event.get("thread_id") or event.get("session_id")
            if isinstance(session, str) and session:
                observed_session = session
            for key in ("model", "reasoning_effort"):
                if isinstance(event.get(key), str) and event[key]:
                    receipt[key] = event[key]
        if kind == "turn.completed":
            completed = True
            usage = event.get("usage")
            if isinstance(usage, dict):
                receipt["usage"] = {
                    field: usage[field]
                    for field in ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
                                  "output_tokens", "reasoning_output_tokens")
                    if type(usage.get(field)) is int
                }
        elif kind == "turn.failed":
            failed = True
            error = event.get("error")
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                receipt["errors"].append(error["message"])
        elif kind == "error" and isinstance(event.get("message"), str):
            receipt["errors"].append(event["message"])
        elif kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict):
                if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    receipt["last_message"] = item["text"]
                elif item.get("type") == "error" and isinstance(item.get("message"), str):
                    receipt["errors"].append(item["message"])
    if observed_session:
        if expected_session and expected_session != observed_session:
            receipt["errors"].append("Codex reported a different session ID than the resume receipt")
            return False
        receipt["session_id"] = observed_session
    return completed and not failed and observed_session is not None


def execute(argv, cwd, prompt, timeout, receipt):
    env = dict(os.environ)
    for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "SACHA_CODEX_EXECUTABLE"):
        env.pop(key, None)
    # Real temporary files keep long stdin and partial output available without pipe deadlocks.
    with (tempfile.TemporaryFile() as stdin,
          tempfile.TemporaryFile() as stdout,
          tempfile.TemporaryFile() as stderr):
        stdin.write(prompt)
        stdin.seek(0)
        process = None
        exited = cleanup_failed = False
        job = WindowsJob() if os.name == "nt" else None
        try:
            options = {"creationflags": 0x00000004} if job else {"start_new_session": True}  # CREATE_SUSPENDED
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=stdout,
                                       stderr=stderr, **options)
            if job:
                job.start(process.pid)
            receipt["turn_state"] = "failed"
            process.wait(timeout=timeout)
            exited = True
        except subprocess.TimeoutExpired:
            receipt["turn_state"] = "timeout"
            receipt["errors"].append(f"Codex turn exceeded {timeout:g} seconds")
        except KeyboardInterrupt:
            receipt["errors"].append("Codex turn interrupted")
        except OSError as exc:
            receipt["errors"].append(str(exc))
        finally:
            try:
                if job:
                    job.close()
                elif process:
                    os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as exc:
                cleanup_failed = True
                receipt["errors"].append(f"Codex process tree cleanup failed: {exc}")
            if process:
                if process.poll() is None:
                    process.kill()
                receipt["process_exit_code"] = process.wait(timeout=5)
        stdout.seek(0)
        stderr.seek(0)
        completed = decode_events((line.decode("utf-8", errors="replace") for line in stdout), receipt)
        diagnostics = stderr.read().decode("utf-8", errors="replace").splitlines()
        receipt["warnings"].extend(line for line in diagnostics if line.strip())
        if exited:
            if completed and receipt["process_exit_code"] == 0 and not cleanup_failed:
                receipt["turn_state"] = "completed"
            elif not receipt["errors"]:
                receipt["errors"].append(
                    f"Codex exited with code {receipt['process_exit_code']}"
                    if receipt["process_exit_code"] else "Codex did not report a completed turn and session ID"
                )


def run(args, receipt):
    previous = {}
    if args.resume_result:
        previous = json.loads(args.resume_result.read_text(encoding="utf-8-sig"))
        if not isinstance(previous, dict) or previous.get("turn_state") != "completed":
            raise ValueError("Resume requires a successful Codex receipt")
        session = previous.get("session_id")
        if not isinstance(session, str) or not session or session.startswith("-") or any(c.isspace() for c in session):
            raise ValueError("Resume receipt must contain a valid session_id")
        receipt["session_id"] = session
    saved_cwd = previous.get("cwd")
    if args.cwd is None and (not isinstance(saved_cwd, str) or not Path(saved_cwd).is_absolute()):
        raise ValueError("Provide --cwd or a successful receipt with an absolute cwd")
    cwd = (args.cwd or Path(saved_cwd)).resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError(f"Codex cwd is not a directory: {cwd}")
    model = args.model if args.model is not None else previous.get("model")
    effort = args.reasoning_effort if args.reasoning_effort is not None else previous.get("reasoning_effort")
    for name, value in (("model", model), ("reasoning_effort", effort)):
        if value is not None and (not isinstance(value, str) or not value.strip() or value.startswith("-")):
            raise ValueError(f"Invalid {name}")
    receipt.update(cwd=str(cwd), model=model, reasoning_effort=effort)
    prompt = args.prompt_file.read_bytes().decode("utf-8-sig")
    if not prompt.strip():
        raise ValueError("Prompt file is empty")

    argv = [*launcher(), "exec", "--sandbox", "read-only"]
    if args.resume_result:
        argv.append("resume")
    else:
        argv.extend(("-C", str(cwd)))
    argv.append("--json")
    if args.skip_git_repo_check:
        argv.append("--skip-git-repo-check")
    if model is not None:
        argv.extend(("-m", model))
    if effort is not None:
        argv.extend(("-c", "model_reasoning_effort=" + json.dumps(effort, ensure_ascii=False)))
    if args.resume_result:
        argv.append(session)
    execute([*argv, "-"], cwd, prompt.encode("utf-8"), args.timeout, receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", type=Path, help="Working directory (required for a new session)")
    parser.add_argument("--prompt-file", type=Path, required=True, help="Read a UTF-8 prompt and pass it on stdin")
    parser.add_argument("--resume-result", type=Path, help="Successful receipt of the exact session to resume")
    parser.add_argument("--result-file", type=Path, help="Save the receipt to a new UTF-8 JSON file")
    parser.add_argument("--model")
    parser.add_argument("--reasoning-effort")
    parser.add_argument("--skip-git-repo-check", action="store_true")
    parser.add_argument("--timeout", type=float, default=300, help="Turn timeout in seconds")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")

    receipt = dict(status="error", turn_state="not_sent", process_exit_code=None, session_id=None,
                   cwd=None, model=None, reasoning_effort=None, last_message=None, usage=None,
                   errors=[], warnings=[])
    try:
        check_result_file(args.result_file)
    except OSError as exc:
        receipt["errors"].append(str(exc))
        return emit_result(receipt, None, 4)
    try:
        run(args, receipt)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        receipt["errors"].append(str(exc))
    except KeyboardInterrupt:
        receipt["errors"].append("Codex turn interrupted")
    if receipt["turn_state"] == "completed":
        receipt["status"] = "completed"
    return emit_result(receipt, args.result_file, 0 if receipt["status"] == "completed" else 2)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
