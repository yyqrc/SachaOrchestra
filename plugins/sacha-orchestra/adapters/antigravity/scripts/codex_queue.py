"""Queue one message to an existing local Codex session and wait on its rollout."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

script = Path(__file__).resolve()
sys.path[:0] = [str(script.parent), str(script.parents[3] / "scripts")]
try:
    from acp_common import CodexAnswers, check_result_file, emit_result
    from codex_exec import launcher
finally:
    del sys.path[:2]


def json_record(raw):
    try:
        record = json.loads(raw)
    except (ValueError, UnicodeError):
        return {}
    return record if isinstance(record, dict) else {}


def object_value(value):
    return value if isinstance(value, dict) else {}


def find_rollout(home, thread):
    sessions = (home / "sessions").resolve()
    matches = sorted(sessions.rglob(f"rollout-*-{thread}.jsonl"))
    if len(matches) != 1:
        raise ValueError(f"Expected one rollout for thread {thread}; found {len(matches)}")
    path = matches[0]
    if not path.is_file() or path != path.resolve():
        raise ValueError("The target rollout must be a regular file without a redirected path")
    return path


def verify_stream(path, stream):
    original, current = os.fstat(stream.fileno()), path.stat()
    if not os.path.samestat(original, current) or current.st_size < stream.tell():
        raise ValueError("The target rollout was replaced or truncated")


def complete_lines(stream, size):
    while (start := stream.tell()) < size:
        line = stream.readline(size - start)
        if not line.endswith(b"\n"):
            stream.seek(start)
            return
        yield line


def locate_baseline(stream, thread, after_line):
    count = 0
    size = os.fstat(stream.fileno()).st_size
    offset = 0
    for count, line in enumerate(complete_lines(stream, size), 1):
        if count == 1:
            record = json_record(line)
            if record.get("type") == "session_meta":
                meta = object_value(record.get("payload"))
                ids = [meta[key] for key in ("id", "session_id") if meta.get(key) is not None]
                if not ids or any(identity != thread for identity in ids):
                    raise ValueError("Rollout session_meta does not match --thread")
        if count == after_line:
            offset = stream.tell()
    if after_line is not None:
        if after_line > count:
            raise ValueError("--after-line is beyond the last complete rollout line")
        stream.seek(offset)
        return after_line
    return count


def queue_message(args, cwd, prompt, home, receipt, timeout):
    argv = [*launcher(), "queue", "--cd", str(cwd), "--thread", args.thread]
    argv.extend([f"--message={prompt}"] if prompt.startswith("-") else ["--message", prompt])
    if not args.no_resume:
        argv.append("--resume")
    env = dict(os.environ, CODEX_HOME=str(home))
    for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "SACHA_CODEX_EXECUTABLE"):
        env.pop(name, None)
    # A child that inherits output handles cannot hold up timeout handling.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        process = subprocess.run(
            argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
            timeout=max(0.01, timeout),
        )
        stdout.seek(0)
        stderr.seek(0)
        output = stdout.read().decode("utf-8", errors="replace").splitlines()
        diagnostics = stderr.read().decode("utf-8", errors="replace").splitlines()
    receipt["queue_exit_code"] = process.returncode
    if process.returncode:
        errors = list(dict.fromkeys(line.strip() for line in diagnostics + output if line.strip()))
        receipt["errors"].extend(errors or [f"codex queue exited with code {process.returncode}"])
        return False
    receipt["warnings"].extend(line for line in diagnostics if line.strip())
    for line in output:
        queued = re.fullmatch(r"Queued message (\S+) for thread (\S+)\.", line.strip())
        if queued and queued[2] == args.thread:
            receipt["queued_message_id"] = queued[1]
        else:
            record = json_record(line)
            identity = record.get("queued_message_id") or record.get("queuedMessageId")
            if isinstance(identity, str) and identity:
                receipt["queued_message_id"] = identity
            elif line.strip().lower().startswith("warning"):
                receipt["warnings"].append(line)
    return True


def message_text(payload):
    content = payload.get("content")
    if isinstance(content, list):
        return "\n".join(item["text"] for item in content
                         if isinstance(item, dict) and isinstance(item.get("text"), str))
    return payload.get("message") or payload.get("text")


class TurnWatch:
    def __init__(self, prompt, receipt):
        self.prompt = prompt
        self.receipt = receipt
        self.active_turn = None
        # In wait-only mode the target turn may first be identified at task_complete.
        self.pending = []

    def observe(self, record):
        payload = object_value(record.get("payload"))
        kind = payload.get("type")
        meta = object_value(payload.get("internal_chat_message_metadata_passthrough"))
        turn = payload.get("turn_id") or meta.get("turn_id")
        if turn and (kind == "task_started" or record.get("type") == "turn_context"):
            self.active_turn = turn
        turn = turn or self.active_turn
        is_user = (
            (record.get("type") == "event_msg" and kind == "user_message")
            or (record.get("type") == "response_item" and kind == "message"
                and payload.get("role") == "user")
        )
        receipt = self.receipt
        if self.prompt is not None and not receipt["message_seen"]:
            if is_user and self.matches_message(payload, meta):
                receipt.update(message_seen=True, message_line=receipt["last_line"], turn_id=turn)
            return False
        if self.prompt is not None and not receipt["turn_id"] and turn and is_user:
            if self.matches_message(payload, meta):
                receipt["turn_id"] = turn

        target = receipt["turn_id"]
        if target and turn and turn != target:
            return False
        if record.get("type") == "response_item" and kind == "message" and payload.get("role") == "assistant":
            text = message_text(payload)
            if isinstance(text, str) and text.strip():
                item_id = payload.get("id") or payload.get("item_id")
                self.pending.append((turn or target, text, payload.get("phase"), item_id))
        if record.get("type") != "event_msg" or kind not in ("task_complete", "turn_aborted"):
            return False
        receipt["turn_id"] = target or turn
        if kind == "turn_aborted":
            receipt.update(turn_state="aborted", reason=payload.get("reason"))
        else:
            answers = CodexAnswers(receipt)
            summary = payload.get("last_agent_message")
            if not isinstance(summary, str):
                summary = None
            for source_turn, text, phase, item_id in self.pending:
                if source_turn and receipt["turn_id"] and source_turn != receipt["turn_id"]:
                    continue
                answers.add(text, phase, item_id)
                # A completion can echo a progress update or partial answer without its phase.
                if summary and summary.strip() == text.strip():
                    summary = None
            if summary and not any(item["phase"] == "final_answer" for item in answers.messages):
                answers.add(summary)
            answers.warn_if_incomplete()
            receipt.update(status="completed", turn_state="completed")
        return True

    def matches_message(self, payload, meta):
        observed = payload.get("queued_message_id") or meta.get("queued_message_id")
        queued = self.receipt["queued_message_id"]
        if observed and queued:
            return observed == queued
        text = message_text(payload)
        if not isinstance(text, str):
            return False
        normalized = text.replace("\r\n", "\n").strip()
        return f"\n{self.prompt.strip()}\n" in f"\n{normalized}\n"


def wait_for_turn(args, path, stream, deadline, prompt, receipt):
    watcher = TurnWatch(prompt, receipt)
    while True:
        verify_stream(path, stream)
        for raw in complete_lines(stream, os.fstat(stream.fileno()).st_size):
            receipt["last_line"] += 1
            if watcher.observe(json_record(raw)):
                return
            if time.monotonic() >= deadline:
                break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            receipt["turn_state"] = "timeout"
            message_line = receipt["message_line"]
            if receipt["message_seen"] and message_line is not None:
                receipt["errors"].append(
                    f"Rollout wait timed out after message consumption was observed at line {message_line}. "
                    f"Continue with --wait-only --after-line {message_line}."
                )
            else:
                receipt["errors"].append(
                    f"Rollout wait timed out without observing message consumption through line {receipt['last_line']}. "
                    "Check the target desktop session and confirm the target turn before continuing with "
                    f"--wait-only --after-line {receipt['baseline_line']}."
                )
            return
        time.sleep(min(remaining, args.poll_interval))


def run(args, receipt):
    home = args.codex_home.expanduser().resolve()
    prompt = None
    if not args.wait_only:
        cwd = args.cwd.resolve(strict=True)
        if not cwd.is_dir():
            raise ValueError("--cwd must be a directory")
        prompt = args.prompt_file.read_text(encoding="utf-8-sig")
        if not prompt.strip() or "\0" in prompt:
            raise ValueError("--prompt-file must contain nonempty text without NUL")
    path = find_rollout(home, args.thread)
    with path.open("rb") as stream:
        baseline = locate_baseline(stream, args.thread, args.after_line)
        receipt.update(rollout_path=str(path), baseline_line=baseline, last_line=baseline)
        verify_stream(path, stream)
        deadline = time.monotonic() + args.timeout
        if prompt is not None:
            # Timeout or interruption can happen after the CLI has sent the message.
            try:
                if not queue_message(args, cwd, prompt, home, receipt, deadline - time.monotonic()):
                    return
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                receipt.update(turn_state="timeout" if isinstance(exc, subprocess.TimeoutExpired) else "interrupted")
                receipt["errors"].append("Queue command did not settle; delivery is unknown")
                return
        receipt["turn_state"] = "unknown"
        wait_for_turn(args, path, stream, deadline, prompt, receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--thread", required=True, help="Exact ID of the authorized Codex desktop session")
    parser.add_argument("--cwd", type=Path)
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--result-file", type=Path)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"))
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--wait-only", action="store_true")
    parser.add_argument("--after-line", type=int)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.thread):
        parser.error("--thread must be an exact session ID")
    if any(not math.isfinite(x) or x <= 0 for x in (args.timeout, args.poll_interval)):
        parser.error("--timeout and --poll-interval must be finite and positive")
    if args.wait_only:
        if args.after_line is None or args.after_line < 0 or args.prompt_file is not None:
            parser.error("--wait-only requires a nonnegative --after-line and no --prompt-file")
    elif args.cwd is None or args.prompt_file is None or args.after_line is not None:
        parser.error("sending requires --cwd and --prompt-file; --after-line is for --wait-only")

    receipt = dict(status="error", turn_state="not_sent", thread_id=args.thread, queued_message_id=None,
                   rollout_path=None, baseline_line=None, last_line=None, message_seen=False,
                   message_line=None, turn_id=None, queue_exit_code=None, last_message=None, reason=None,
                   answer_messages=[], errors=[], warnings=[])
    try:
        check_result_file(args.result_file)
    except OSError as exc:
        receipt["errors"].append(str(exc))
        return emit_result(receipt, None, 4)
    try:
        run(args, receipt)
    except (ValueError, OSError) as exc:
        receipt["errors"].append(str(exc))
    except KeyboardInterrupt:
        if receipt["turn_state"] == "unknown":
            receipt["turn_state"] = "interrupted"
        receipt["errors"].append("Rollout wait interrupted")
    return emit_result(receipt, args.result_file, 0 if receipt["status"] == "completed" else 2)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
