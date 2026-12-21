"""Shared read-only ACP transport and external Agent receipt helpers."""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


ROLES = ("sacha-explorer", "sacha-reviewer")
REQUEST_TIMEOUT = 30
CANCEL_GRACE = 5
STDERR_LIMIT = 4096
HEARTBEAT_INTERVAL = 60
STREAMING_ACTIVE_WINDOW = 5.0
STREAMING_GRACE_MAX = 60.0
AUTH_ERROR_RE = re.compile(
    r"(not logged in|login required|unauthorized|authentication failed|invalid api key|token expired|re-?authenticate|401\b)",
    re.IGNORECASE,
)


WorktreeSnapshot = tuple[str, dict[str, tuple[str, str | None, int | None, int | None]]]


def snapshot_git_worktree(directory: Path) -> WorktreeSnapshot | None:
    """Capture HEAD and dirty/untracked file metadata for a Git worktree; return None if not a Git repo."""
    try:
        head_proc = subprocess.run(
            ["git", "-C", str(directory), "rev-parse", "--show-toplevel", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10.0,
        )
        if head_proc.returncode != 0:
            return None
        status_proc = subprocess.run(
            ["git", "-C", str(directory), "status", "--porcelain=v1", "-uall", "-z"],
            capture_output=True,
            timeout=15.0,
        )
        if status_proc.returncode != 0:
            return None
    except (OSError, subprocess.SubprocessError):
        return None

    root, sep, head = head_proc.stdout.rstrip("\n").rpartition("\n")
    if not sep or not root or not head:
        return None
    # Porcelain v1 -z paths are relative to the repository, even from a subdirectory.
    entries = {}
    tokens = iter(status_proc.stdout.split(b"\0"))
    for token in tokens:
        if not token:
            continue
        code = token[:2].decode("ascii")
        name = os.fsdecode(token[3:])
        source = os.fsdecode(next(tokens, b"")) if "R" in code or "C" in code else None
        if not name or source == "":
            return None
        try:
            st = (Path(root) / name).lstat()
            entries[name] = (code, source, st.st_size, st.st_mtime_ns)
        except FileNotFoundError:
            if "D" not in code:
                return None
            entries[name] = (code, source, None, None)
        except OSError:
            return None
    return head, entries


def diff_worktree_snapshots(before: WorktreeSnapshot, after: WorktreeSnapshot) -> list[str]:
    violations: list[str] = []
    head_before, files_before = before
    head_after, files_after = after
    if head_before != head_after:
        violations.append(f"Git HEAD changed during read-only turn: {head_before} -> {head_after}")
    changed_paths = sorted(
        p for p in files_before.keys() | files_after.keys()
        if p not in files_before or p not in files_after or files_before[p] != files_after[p]
    )
    if changed_paths:
        preview = ", ".join(changed_paths[:20])
        suffix = f" (+{len(changed_paths) - 20} more)" if len(changed_paths) > 20 else ""
        violations.append(f"Worktree files changed during read-only turn: {preview}{suffix}")
    return violations


def check_readonly_snapshots(report: dict, snapshots: dict[Path, WorktreeSnapshot | None]) -> None:
    violations = []
    missing = []
    for directory, before in snapshots.items():
        after = snapshot_git_worktree(directory) if before is not None else None
        if after is None:
            missing.append(str(directory))
        else:
            violations.extend(diff_worktree_snapshots(before, after))
    if missing:
        report.setdefault("warnings", []).append("Git snapshot unavailable: " + ", ".join(missing))
    if violations:
        report.update(readonly_check="failed", readonly_violations=violations, status="error",
                      next_action="只读护栏触发：请先核对工作区意外改动再决定是否采纳本次回复。")
    elif missing or not snapshots:
        report["readonly_check"] = "unverified"
        if report.get("status") == "completed":
            report["next_action"] = "缺少完整 Git 快照，只读未验证。"
    else:
        report["readonly_check"] = "passed"


def auth_hint_for_error(message: str, login_hint: str) -> str | None:
    if AUTH_ERROR_RE.search(message or ""):
        return f"登录态疑似失效：{login_hint}，不要原地连续重试。"
    return None


def find_program(*names):
    if os.name != "nt":
        return shutil.which(names[0])
    # Absolute candidates keep Windows discovery inside explicit PATH entries.
    for directory in map(Path, os.environ.get("PATH", "").split(os.pathsep)):
        if directory.is_absolute():
            for name in names:
                if executable := shutil.which(str(directory / name)):
                    return executable
    return None


def _is_node_shebang(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            first_line = stream.readline(128).strip()
    except OSError:
        return False
    return re.fullmatch(rb"#!\s*(?:/usr/bin/env\s+node|/\S+/node)(?:\s.*)?", first_line) is not None


def npm_shim_entry(path: Path) -> Path | None:
    """Read npm's script argument as data; never execute the batch wrapper."""
    targets = {
        match.replace("\\", "/").lstrip("/")
        for match in re.findall(r'"%(?:~dp0|dp0%)([^"\r\n]+)"\s+%\*',
                                path.read_text(encoding="utf-8-sig"), re.IGNORECASE)
    }
    if len(targets) == 1:
        target = targets.pop()
        entry = (path.parent / target).resolve()
        if "%" not in target and entry.is_file() and (
            entry.suffix.lower() in {".js", ".cjs", ".mjs"}
            or (not entry.suffix and _is_node_shebang(entry))
        ):
            return entry
    return None


class AcpError(RuntimeError):
    pass


class RemoteError(AcpError):
    def __init__(self, request: str, error: dict):
        super().__init__(f"{request}: {error.get('message', 'ACP error')}")
        self.code = error.get("code")


def selection_kind(option: dict) -> str | None:
    if option.get("type") == "select":
        category = option.get("category") or option.get("id")
        if category in ("thought_level", "thinking"):
            return "thinking"
        if category == "model":
            return "model"
    return None


def model_settings(options) -> dict[str, str]:
    settings = {}
    for option in options:
        kind = selection_kind(option)
        value = option.get("currentValue")
        if kind and isinstance(value, str) and value.strip():
            if kind in settings and settings[kind] != value:
                raise AcpError(f"Conflicting ACP {kind} selections")
            settings[kind] = value
    return settings


class AcpClient:
    def __init__(self, argv: list[str], cwd: Path, env: dict[str, str], report: dict):
        self.process = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            start_new_session=os.name != "nt",
        )
        self.report = report
        self.report["process_id"] = self.process.pid
        self.report["usage_updates"] = []
        self.inbox = queue.Queue()
        self.outbox = queue.Queue()
        self.request_id = 0
        self.session_id = None
        self.prompting = False
        self.prompt_started_at = None
        self.last_update_at = None
        self.last_text_chunk_at = None
        self.first_update_seconds = None
        self.max_silence_seconds = 0.0
        self.next_heartbeat_at = math.inf
        self.cancel_reason = None
        self.cancel_deadline = math.inf
        self._streaming_grace_logged = False
        self.streaming_grace_started_at = None
        self.chunks: list[str] = []
        self.stderr_tail = b""
        self.stderr_reader = threading.Thread(target=self.read_stderr, daemon=True)
        self.stderr_reader.start()
        threading.Thread(target=self.read_messages, daemon=True).start()
        threading.Thread(target=self.write_messages, daemon=True).start()

    def read_stderr(self):
        with self.process.stderr as stream:
            while chunk := stream.buffer.read1(1024):
                self.stderr_tail = (self.stderr_tail + chunk)[-STDERR_LIMIT:]

    def read_messages(self):
        try:
            with self.process.stdout as stream:
                for line in stream:
                    try:
                        message = json.loads(line)
                    except ValueError as exc:
                        sample = " ".join(line.split())[:200]
                        detail = f": {sample}" if sample else ""
                        self.inbox.put(AcpError(f"Invalid ACP stdout: {type(exc).__name__}{detail}"))
                        return
                    self.inbox.put(message)
        except (ValueError, OSError) as exc:
            self.inbox.put(AcpError(f"Invalid ACP stdout: {type(exc).__name__}"))
        finally:
            self.inbox.put(None)

    def send(self, **message):
        self.outbox.put({"jsonrpc": "2.0", **message})

    def write_messages(self):
        try:
            with self.process.stdin as stream:
                while (message := self.outbox.get()) is not None:
                    stream.write(json.dumps(message) + "\n")
                    stream.flush()
        except OSError as exc:
            self.inbox.put(AcpError(f"ACP stdin failed: {type(exc).__name__}"))

    def send_request(self, method: str, params: dict) -> int:
        self.request_id += 1
        self.send(id=self.request_id, method=method, params=params)
        return self.request_id

    def request(self, method: str, **params) -> dict:
        request_id = self.send_request(method, params)
        return self.receive(request_id, method, REQUEST_TIMEOUT)

    def receive(
        self,
        request_id: int,
        method: str,
        timeout: float,
        *,
        streaming_grace_max: float | None = None,
    ) -> dict:
        deadline = time.monotonic() + timeout
        grace_max = STREAMING_GRACE_MAX if streaming_grace_max is None else streaming_grace_max
        while True:
            now = time.monotonic()
            if self.prompting and self.prompt_started_at is not None:
                if now >= self.next_heartbeat_at:
                    elapsed = int(now - self.prompt_started_at)
                    silence = int(now - self.last_update_at)
                    tools = len(self.report.get("tool_updates", ()))
                    print(
                        f"[acp] elapsed={elapsed}s silence={silence}s tools={tools}",
                        file=sys.stderr,
                        flush=True,
                    )
                    self.next_heartbeat_at = now + HEARTBEAT_INTERVAL
            effective_deadline = deadline
            if (
                self.prompting
                and self.cancel_reason is None
                and self.last_text_chunk_at is not None
                and STREAMING_ACTIVE_WINDOW > 0
                and grace_max > 0
            ):
                # Extend past deadline only while text chunks continue arriving within the active window.
                streaming_deadline = min(
                    self.last_text_chunk_at + STREAMING_ACTIVE_WINDOW,
                    deadline + grace_max,
                )
                if streaming_deadline > deadline and now < streaming_deadline:
                    effective_deadline = streaming_deadline
                    if now >= deadline:
                        if self.streaming_grace_started_at is None:
                            self.streaming_grace_started_at = deadline
                        if not self._streaming_grace_logged:
                            self._streaming_grace_logged = True
                            print(
                                f"[acp] timeout reached while streaming text; extending grace up to +{int(grace_max)}s",
                                file=sys.stderr,
                                flush=True,
                            )
            remaining = min(effective_deadline, self.cancel_deadline) - now
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for {method}")
            try:
                # A short bounded wait lets Ctrl+C interrupt promptly on Windows.
                message = self.inbox.get(timeout=min(remaining, 0.2))
            except queue.Empty:
                continue
            if message is None:
                raise AcpError(f"ACP process closed stdout before replying to {method}")
            if isinstance(message, Exception):
                raise message
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise AcpError("Invalid ACP message")
            if "method" in message:
                self.handle_message(message)
            elif message.get("id") == request_id:
                if isinstance(message.get("error"), dict):
                    raise RemoteError(method, message["error"])
                if not isinstance(message.get("result"), dict):
                    raise AcpError(f"Missing result for {method}")
                return message["result"]
            else:
                raise AcpError(f"Unexpected ACP response ID while waiting for {method}")

    def handle_message(self, message: dict):
        method = message["method"]
        params = message.get("params") or {}
        same_session = self.session_id is not None and params.get("sessionId") == self.session_id
        if "id" in message:
            request_id = message["id"]
            if method == "session/request_permission" and same_session and self.prompting:
                tool = params.get("toolCall") or {}
                evidence = {key: tool[key] for key in ("toolCallId", "title", "kind") if key in tool}
                reject = next((option["optionId"] for option in params.get("options", ())
                               if option.get("kind") == "reject_once"), None)
                if reject and not self.cancel_reason:
                    outcome = {"outcome": "selected", "optionId": reject}
                else:
                    self.cancel("permission")
                    outcome = {"outcome": "cancelled"}
                self.report["requests"].append({"method": method, "toolCall": evidence, **outcome})
                self.send(id=request_id, result={"outcome": outcome})
            else:
                record = {"method": method, "outcome": "unsupported"}
                if same_session and isinstance(params.get("message"), str):
                    record["message"] = params["message"]
                self.report["requests"].append(record)
                self.send(id=request_id, error={"code": -32601, "message": "Client method unavailable"})
            return
        if method != "session/update" or not same_session or not self.prompting:
            return
        if self.prompt_started_at is not None:
            now = time.monotonic()
            if self.first_update_seconds is None:
                self.first_update_seconds = now - self.prompt_started_at
            gap = now - self.last_update_at
            if gap > self.max_silence_seconds:
                self.max_silence_seconds = gap
            self.last_update_at = now
        update = params.get("update") or {}
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            if content.get("type") == "text" and isinstance(content.get("text"), str):
                text = content["text"]
                self.chunks.append(text)
                if text and self.prompt_started_at is not None:
                    self.last_text_chunk_at = now
        elif kind == "config_option_update":
            # Remember even a temporary switch. A later update may restore the initial model.
            self.report["config_options"] = update.get("configOptions") or []
            current = model_settings(self.report["config_options"])
            if current != self.initial_settings:
                self.selection_error = self.selection_error or (
                    f"ACP model or thinking settings changed during the turn: {self.initial_settings} -> {current}"
                )
                for key, value in self.initial_settings.items():
                    if current.get(key) != value:
                        self.report["session"].pop(f"confirmed_{key}", None)
        elif kind == "usage_update":
            # Keep provider fields and repeated snapshots intact; they are not additive deltas.
            self.report["usage_updates"].append(update)
        elif kind in {"tool_call", "tool_call_update"}:
            if kind == "tool_call" or update.get("status") in {"pending", "in_progress"}:
                self.last_text_chunk_at = None
            keys = ("sessionUpdate", "toolCallId", "title", "kind", "status", "locations")
            self.report["tool_updates"].append({key: update[key] for key in keys if key in update})

    def cancel(self, reason: str):
        if self.cancel_reason is None:
            self.cancel_reason = reason
            self.cancel_deadline = time.monotonic() + CANCEL_GRACE
            self.report["cancel_requested"] = reason
            self.send(method="session/cancel", params={"sessionId": self.session_id})

    def prompt(self, text: str, timeout: float, *, streaming_grace_max: float | None = None):
        now = time.monotonic()
        self.initial_settings = model_settings(self.report["config_options"])
        self.selection_error = None
        self.prompting = True
        self.prompt_started_at = now
        self.last_update_at = now
        self.last_text_chunk_at = None
        self.first_update_seconds = None
        self.max_silence_seconds = 0.0
        self.next_heartbeat_at = now + HEARTBEAT_INTERVAL
        self.cancel_reason = None
        self.cancel_deadline = math.inf
        self._streaming_grace_logged = False
        self.streaming_grace_started_at = None
        self.chunks = []
        self.report["turn_state"] = "unknown"
        try:
            request_id = self.send_request("session/prompt", {
                "sessionId": self.session_id,
                "prompt": [{"type": "text", "text": text}],
            })
            try:
                result = self.receive(
                    request_id, "session/prompt", timeout, streaming_grace_max=streaming_grace_max,
                )
            except (TimeoutError, KeyboardInterrupt) as exc:
                self.cancel("timeout" if isinstance(exc, TimeoutError) else "interrupt")
                result = self.receive(request_id, "session/prompt", CANCEL_GRACE)
            reason = result.get("stopReason")
            if not isinstance(reason, str):
                raise AcpError("session/prompt has no protocol stop reason")
            self.report.update(turn_state="terminal", stop_reason=reason)
            if isinstance(result.get("usage"), dict):
                self.report["usage"] = result["usage"]
        except RemoteError:
            self.report["turn_state"] = "terminal_error"
            raise
        finally:
            finished_at = time.monotonic()
            last_silence = finished_at - self.last_update_at
            timing = {
                "elapsed_seconds": round(finished_at - self.prompt_started_at, 2),
                "first_update_seconds": (
                    round(self.first_update_seconds, 2) if self.first_update_seconds is not None else None
                ),
                "max_silence_seconds": round(max(self.max_silence_seconds, last_silence), 2),
                "last_silence_seconds": round(last_silence, 2),
            }
            if self.streaming_grace_started_at is not None:
                timing["streaming_grace_seconds"] = round(
                    max(0.0, finished_at - self.streaming_grace_started_at), 2
                )
            self.report["timing"] = timing
            self.prompting = False
            self.prompt_started_at = None
            self.next_heartbeat_at = math.inf
            self.report["text"] = "".join(self.chunks)

        # Drain the terminal event and retain the reply for diagnosis, never for coverage.
        if self.selection_error:
            self.report.update(status="error", error=self.selection_error)
            return
        self.report["status"] = (
            "completed" if reason == "end_turn" and self.report["text"].strip()
            and not self.cancel_reason else "incomplete"
        )

    def close(self, *, accept_termination=False):
        self.outbox.put(None)
        try:
            self.process.wait(timeout=CANCEL_GRACE)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            self.report["forced_shutdown"] = True
            self.process.kill()
            self.process.wait(timeout=CANCEL_GRACE)
            if isinstance(exc, KeyboardInterrupt):
                raise
        finally:
            exit_code = self.process.poll()
            self.report["process_exit_code"] = exit_code
            terminated_after_close = accept_termination and self.report.get("forced_shutdown") and exit_code is not None
            successful = self.report["status"] in {"initialized", "session_ready", "completed"}
            if exit_code != 0 and not terminated_after_close and successful:
                self.report.update(status="incomplete", error="ACP process did not exit cleanly")
            if exit_code != 0 or not successful:
                self.stderr_reader.join(timeout=0.2)
                diagnostic = self.stderr_tail[-STDERR_LIMIT:].decode("utf-8", errors="replace").strip()
                if diagnostic:
                    self.report["stderr"] = diagnostic


def available_values(option: dict) -> set[str]:
    values = set()
    for item in option.get("options") or ():
        if "value" in item:
            values.add(item["value"])
        else:
            values.update(child["value"] for child in item.get("options", ()))
    return values


def configure(client: AcpClient, requested: list[str]):
    selections = {}
    for selection in requested:
        config_id, _, value = selection.partition("=")
        option = next((item for item in client.report["config_options"]
                       if item.get("id") == config_id and item.get("type") == "select"), None)
        if option is None or value not in available_values(option):
            raise AcpError(f"Unavailable ACP config selection: {selection}")
        category = option.get("category") or config_id
        if category not in {"model", "thought_level", "thinking"} and (category, value) != ("mode", "plan"):
            raise AcpError(f"Read-only ACP does not permit config selection: {selection}")
        selections[config_id] = value
        if option.get("currentValue") == value:
            continue
        result = client.request("session/set_config_option", sessionId=client.session_id,
                                configId=config_id, value=value)
        client.report["config_options"] = result.get("configOptions", [])
        if not any(item.get("id") == config_id and item.get("currentValue") == value
                   for item in client.report["config_options"]):
            raise AcpError(f"ACP did not confirm config selection: {selection}")
    actual = {item.get("id"): item.get("currentValue") for item in client.report["config_options"]}
    if any(actual.get(config_id) != value for config_id, value in selections.items()):
        raise AcpError("Dependent ACP options changed an explicit selection")


def load_resume_receipt(path: Path | None, identity: dict, *, accept_termination=False, accept_cancelled=False):
    if path is None:
        return None
    previous = json.loads(path.read_text(encoding="utf-8-sig"))
    session = previous.get("session", {})
    forced = previous.get("forced_shutdown")
    exit_code = previous.get("process_exit_code")
    exited = isinstance(exit_code, int) and (accept_termination if forced else exit_code == 0)
    resumable_status = previous.get("status") in {"session_ready", "completed"} or (
        accept_cancelled
        and previous.get("status") == "incomplete"
        and previous.get("turn_state") == "terminal"
        and previous.get("stop_reason") == "cancelled"
    )
    if (
        not resumable_status
        or not exited
        or any(session.get(key) != value for key, value in identity.items())
        or not isinstance(session.get("sessionId"), str)
        or not session["sessionId"]
    ):
        raise AcpError("Continuation requires a matching settled session result")
    return previous


def open_session(
    client: AcpClient,
    identity: dict,
    capabilities: dict,
    *,
    previous_session=None,
    new_meta=None,
    session_cwd: str | None = None,
):
    params = {"cwd": session_cwd or identity["cwd"], "mcpServers": []}
    method = "session/new"
    if previous_session is not None:
        client.session_id = previous_session["sessionId"]
        client.report["session"] = previous_session
        params["sessionId"] = client.session_id
        if (capabilities.get("sessionCapabilities") or {}).get("resume") is not None:
            method = "session/resume"
        elif capabilities.get("loadSession") is True:
            method = "session/load"
        else:
            raise AcpError("ACP server did not negotiate session resume or load")
    elif new_meta:
        params["_meta"] = new_meta
    client.report["session_method"] = method
    opened = client.request(method, **params)
    if method == "session/new":
        client.session_id = opened.get("sessionId")
    elif opened.get("sessionId", client.session_id) != client.session_id:
        raise AcpError("ACP returned a different session ID on continuation")
    if not isinstance(client.session_id, str) or not client.session_id:
        raise AcpError("ACP did not return a session ID")
    client.report["session"] = {**identity, "sessionId": client.session_id}
    client.report["config_options"] = opened.get("configOptions") or []
    return opened


def resolve_read_dirs(directories: list[Path]) -> list[str]:
    read_dirs = []
    for directory in directories:
        directory = directory.resolve(strict=True)
        if not directory.is_dir():
            raise AcpError(f"Read directory is not a directory: {directory}")
        read_dirs.append(str(directory))
    return read_dirs


class CodexAnswers:
    """Collect completed answer items for one Codex turn, including unphased legacy items."""

    def __init__(self, receipt: dict):
        self.receipt = receipt
        self.messages = receipt.setdefault("answer_messages", [])
        self.seen: set[str] = set()

    def add(self, text, phase=None, item_id=None):
        if phase not in (None, "partial_answer", "final_answer") or not isinstance(text, str) or not text.strip():
            return
        if not isinstance(item_id, str) or not item_id:
            item_id = None
        else:
            if item_id in self.seen:
                return
            self.seen.add(item_id)
        self.messages.append({"id": item_id, "phase": phase, "text": text})
        self.receipt["last_message"] = text

    def warn_if_incomplete(self) -> bool:
        if self.messages and self.messages[-1]["phase"] != "partial_answer":
            return False
        self.receipt["warnings"].append(
            "No final answer received; turn completion alone does not establish a review verdict"
        )
        return True


def check_result_file(path: Path | None):
    if path is None:
        return
    if os.path.lexists(path):
        raise FileExistsError(f"Receipt target already exists: {path}")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"Receipt parent directory does not exist: {path.parent}")


def emit_result(result: dict, result_file: Path | None, exit_code: int) -> int:
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if result_file is not None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=result_file.parent,
                                             prefix=f".{result_file.name}.", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(output + "\n")
            # Publish a complete file without replacing a target created during the call.
            os.link(temporary, result_file)
        except OSError as exc:
            print(f"Receipt save failed for {result_file}: {exc}", file=sys.stderr)
            exit_code = 4
        finally:
            if temporary is not None:
                try:
                    temporary.unlink()
                except OSError as exc:
                    print(f"Receipt temporary file cleanup failed for {temporary}: {exc}", file=sys.stderr)
                    exit_code = 4
    print(output)
    return exit_code
