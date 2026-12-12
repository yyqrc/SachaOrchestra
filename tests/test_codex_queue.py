import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / (
    "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_queue.py"
)
THREAD = "01ab8000-1000-7000-8000-100000000001"
QUEUED = "queued-test-message"
PROMPT = """请核对 "例子" 和 '引号' & 路径\n仅反馈结论。"""
STUB = """
import json, os, sys
from pathlib import Path

root = Path(os.environ["STUB_ROOT"])
with (root / "calls.jsonl").open("a", encoding="utf-8") as stream:
    print(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "home": os.environ.get("CODEX_HOME"),
                      "keys": [k for k in ("OPENAI_API_KEY", "CODEX_API_KEY") if k in os.environ]}), file=stream)
mode = os.environ["STUB_MODE"]
if mode == "fail":
    print("queue rejected test thread", file=sys.stderr)
    print("  shared diagnostic  ", file=sys.stderr)
    print("shared diagnostic")
    print("  ")
    print("real failure from stdout")
    sys.exit(7)
if mode == "fail-empty":
    print("  ", file=sys.stderr)
    print()
    sys.exit(7)
if mode == "race":
    (root / "receipt.json").write_bytes(b"competing writer")
print("Queued message {} for thread {}.".format(os.environ["STUB_QUEUED"], os.environ["STUB_THREAD"]))
print("Warning: message was queued, but could not resume thread", file=sys.stderr)
"""


def event(kind, **payload):
    return {"type": "event_msg", "payload": {"type": kind, **payload}}


def message(role, text, turn, **fields):
    return {
        "type": "response_item", "payload": {
            "type": "message", "role": role, **fields,
            "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}],
            "internal_chat_message_metadata_passthrough": {"turn_id": turn},
        },
    }


def line(record):
    return json.dumps(record, ensure_ascii=False) + "\n"


class CodexQueueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.home = self.root / "codex home"
        self.work = self.root / "working directory"
        self.work.mkdir()
        self.rollout = self.home / "sessions/2026/12/02" / f"rollout-2026-12-02T00-00-00-{THREAD}.jsonl"
        self.rollout.parent.mkdir(parents=True)
        self.rollout.write_bytes(line({"type": "session_meta", "payload": {"id": THREAD}}).encode("utf-8"))
        self.prompt_file = self.root / "prompt.txt"
        self.prompt_file.write_text(PROMPT, encoding="utf-8")
        self.result_file = self.root / "receipt.json"
        self.calls = self.root / "calls.jsonl"
        self.stub = self.root / "stub.py"
        self.stub.write_text(STUB, encoding="utf-8")
        self.cli = runpy.run_path(str(SCRIPT))

    def invoke(self, *args, mode="ok", chunks=(), wait_only=False, timeout=3):
        written = []

        def append_chunks():
            deadline = time.monotonic() + 4
            while not self.calls.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            if self.calls.exists():
                for chunk in chunks:
                    time.sleep(0.06)
                    with self.rollout.open("ab") as stream:
                        stream.write(chunk.encode("utf-8"))
                    written.append(chunk)

        writer = None
        if chunks:
            writer = threading.Thread(target=append_chunks)
            writer.start()
        argv = [str(SCRIPT), "--thread", THREAD, "--poll-interval", "0.01", "--timeout", str(timeout),
                "--codex-home", str(self.home)]
        if wait_only:
            argv.append("--wait-only")
        else:
            argv.extend(["--cwd", str(self.work), "--prompt-file", str(self.prompt_file)])
        env = {
            "STUB_ROOT": str(self.root), "STUB_MODE": mode,
            "STUB_THREAD": THREAD, "STUB_QUEUED": QUEUED,
            "OPENAI_API_KEY": "fixture-only-key", "CODEX_API_KEY": "fixture-only-key",
        }
        out, err = io.StringIO(), io.StringIO()
        try:
            with (patch.object(sys, "argv", [*argv, *map(str, args)]), patch.dict(os.environ, env),
                  patch.dict(self.cli["main"].__globals__, {
                      "launcher": lambda: [sys.executable, "-B", str(self.stub)],
                  }), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
                code = self.cli["main"]()
        finally:
            if writer:
                writer.join()
                self.assertEqual(list(chunks), written)
        return code, json.loads(out.getvalue()), err.getvalue()

    def append(self, *records):
        with self.rollout.open("ab") as stream:
            stream.write("".join(map(line, records)).encode("utf-8"))

    def test_isolated_cli_requires_only_antigravity_and_shared_helpers(self):
        plugin = SCRIPT.parents[3]
        copy = self.root / "plugin"
        for source in (SCRIPT, SCRIPT.with_name("codex_exec.py"), plugin / "scripts/acp_common.py"):
            target = copy / source.relative_to(plugin)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(copy / SCRIPT.relative_to(plugin)), "--help"],
            cwd=self.work, text=True, encoding="utf-8", capture_output=True, timeout=20,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("--wait-only", result.stdout)

    def test_queue_ignores_old_and_unrelated_turns_and_waits_for_complete_lines(self):
        self.append(event("task_started", turn_id="old"))
        incoming = line(message("user", f"编辑器上下文\n{PROMPT}", "target"))
        chunks = [
            line(event("task_complete", turn_id="old", last_agent_message="旧答复")),
            incoming[:-2],
            incoming[-2:],
            line(event("task_complete", turn_id="another", last_agent_message="别的答复")),
            line(event("task_complete", turn_id="target", last_agent_message="本轮结论")),
        ]
        code, receipt, stderr = self.invoke("--result-file", self.result_file, chunks=chunks)
        actual = json.loads(self.calls.read_bytes())
        self.assertEqual(actual["argv"], [
            "queue", "--cd", str(self.work), "--thread", THREAD, "--message", PROMPT, "--resume",
        ])
        self.assertEqual(Path(actual["cwd"]), self.work)
        self.assertEqual(Path(actual["home"]), self.home)
        self.assertEqual([], actual["keys"])
        self.assertEqual((0, "", "completed"), (code, stderr, receipt["turn_state"]))
        self.assertEqual((THREAD, QUEUED), (receipt["thread_id"], receipt["queued_message_id"]))
        self.assertEqual(self.rollout, Path(receipt["rollout_path"]))
        self.assertEqual((2, 4, 6), (receipt["baseline_line"], receipt["message_line"], receipt["last_line"]))
        self.assertEqual(("本轮结论", "target", True), (
            receipt["last_message"], receipt["turn_id"], receipt["message_seen"],
        ))
        self.assertIn("could not resume", receipt["warnings"][0])
        self.assertEqual(receipt, json.loads(self.result_file.read_bytes()))

    def test_answer_segments_exclude_other_turns_replays_and_late_progress(self):
        first = message("assistant", "第一段", "target", id="a", phase="partial_answer")
        self.append(message("assistant", "旧答复", "other", id="a", phase="final_answer"),
                    first, first,
                    message("assistant", "第一段", "target", id="b", phase="partial_answer"),
                    message("assistant", "结论", "target", id="c", phase="final_answer"),
                    message("assistant", "进度", "target", phase="commentary"),
                    event("task_complete", turn_id="target", last_agent_message="进度"))
        code, receipt, _ = self.invoke("--after-line", 1, wait_only=True)
        self.assertEqual((0, "结论", []), (code, receipt["last_message"], receipt["warnings"]))
        self.assertEqual([
            {"id": "a", "phase": "partial_answer", "text": "第一段"},
            {"id": "b", "phase": "partial_answer", "text": "第一段"},
            {"id": "c", "phase": "final_answer", "text": "结论"},
        ], receipt["answer_messages"])

    def test_task_complete_cannot_promote_progress_or_partial_to_final(self):
        for phase, expected in (("commentary", None), ("partial_answer", "片段")):
            with self.subTest(phase=phase):
                baseline = len(self.rollout.read_bytes().splitlines())
                self.append(message("assistant", "片段", "target", phase=phase),
                            event("task_complete", turn_id="target", last_agent_message=" 片段 "))
                code, receipt, _ = self.invoke("--after-line", baseline, wait_only=True)
                self.assertEqual((0, "completed", expected), (code, receipt["turn_state"], receipt["last_message"]))
                self.assertTrue(any("No final answer" in line for line in receipt["warnings"]))

    def test_wait_only_after_start_handles_items_without_turn_ids(self):
        self.append(message("assistant", "第一段", None, phase="partial_answer"),
                    message("assistant", "进度", None, phase="commentary"),
                    event("task_complete", turn_id="target", last_agent_message="进度"))
        code, receipt, _ = self.invoke("--after-line", 1, wait_only=True)
        self.assertEqual((0, "第一段"), (code, receipt["last_message"]))
        self.assertTrue(any("No final answer" in line for line in receipt["warnings"]))

    def test_queue_uses_distinct_legacy_completion_after_progress(self):
        code, receipt, _ = self.invoke(chunks=[
            line(message("user", PROMPT, "target")),
            line(message("assistant", "进度", "target", phase="commentary")),
            line(event("task_complete", turn_id="target", last_agent_message="结论")),
        ])
        self.assertEqual((0, "结论"), (code, receipt["last_message"]))
        self.assertEqual([{"id": None, "phase": None, "text": "结论"}], receipt["answer_messages"])

    def test_desktop_consumes_queued_user_message_marked_not_client_authored(self):
        queued = message("user", PROMPT, "queued-turn")
        queued["metadata"] = {"client_authored": False}
        code, receipt, _ = self.invoke(timeout=1.5, chunks=[
            line(event("task_started", turn_id="queued-turn", turn_attribution={"turn_trigger": "queue"})),
            line(queued),
            line(event("task_complete", turn_id="queued-turn", last_agent_message="队列任务已完成")),
        ])
        self.assertEqual((0, "completed", True), (code, receipt["turn_state"], receipt["message_seen"]))
        self.assertEqual(("queued-turn", 3, "队列任务已完成"), (
            receipt["turn_id"], receipt["message_line"], receipt["last_message"],
        ))

    def test_matching_abort_reports_reason_and_skips_resume_when_requested(self):
        code, receipt, _ = self.invoke("--no-resume", chunks=[
            line(event("user_message", message=PROMPT, turn_id="target")),
            line(event("turn_aborted", turn_id="old", reason="old abort")),
            line(event("turn_aborted", turn_id="target", reason="interrupted")),
        ])
        self.assertEqual((2, "aborted", "interrupted"), (code, receipt["turn_state"], receipt["reason"]))
        self.assertTrue(receipt["message_seen"])
        self.assertNotIn("--resume", json.loads(self.calls.read_bytes())["argv"])

    def test_nonzero_queue_exits_not_sent(self):
        code, receipt, _ = self.invoke(mode="fail")
        self.assertEqual((2, "not_sent", 7), (code, receipt["turn_state"], receipt["queue_exit_code"]))
        self.assertEqual(["queue rejected test thread", "shared diagnostic", "real failure from stdout"],
                         receipt["errors"])
        self.assertFalse(receipt["message_seen"])

    def test_nonzero_queue_without_output_reports_exit_code(self):
        code, receipt, _ = self.invoke(mode="fail-empty")
        self.assertEqual((2, "not_sent", 7), (code, receipt["turn_state"], receipt["queue_exit_code"]))
        self.assertEqual(["codex queue exited with code 7"], receipt["errors"])

    def test_timeout_keeps_bookmark_and_wait_only_recovers_without_sending(self):
        code, receipt, _ = self.invoke(timeout=0.7, chunks=[line(event("task_started", turn_id="old"))])
        self.assertEqual((2, "timeout", 0), (code, receipt["turn_state"], receipt["queue_exit_code"]))
        self.assertEqual((1, 2, False), (receipt["baseline_line"], receipt["last_line"], receipt["message_seen"]))
        self.assertEqual(QUEUED, receipt["queued_message_id"])
        self.assertIsNone(receipt["message_line"])
        self.assertIsNone(receipt["last_message"])
        self.assertEqual(1, len(receipt["errors"]))
        self.assertIn("without observing message consumption through line 2", receipt["errors"][0])
        self.assertIn("confirm the target turn", receipt["errors"][0])
        self.assertIn("--wait-only --after-line 1", receipt["errors"][0])
        self.assertIn("could not resume", receipt["warnings"][0])
        sent = self.calls.read_bytes()
        self.append(message("assistant", "上一轮文本", "old"),
                    message("assistant", "实际回复", "target"),
                    event("task_complete", turn_id="target"),
                    event("task_complete", turn_id="newer", last_agent_message="未来回合"))
        code, resumed, _ = self.invoke("--after-line", receipt["baseline_line"], wait_only=True)
        self.assertEqual((0, "completed", "实际回复", 5), (
            code, resumed["turn_state"], resumed["last_message"], resumed["last_line"],
        ))
        self.assertFalse(resumed["message_seen"])
        self.assertEqual(["实际回复"], [m["text"] for m in resumed["answer_messages"]])
        self.assertEqual(sent, self.calls.read_bytes())

    def test_timeout_after_consumption_guides_wait_from_message_line(self):
        code, receipt, _ = self.invoke(timeout=0.7, chunks=[
            line(message("user", PROMPT, "target")),
            line(message("assistant", "尚未完成", "target")),
        ])
        self.assertEqual((2, "timeout", True), (code, receipt["turn_state"], receipt["message_seen"]))
        self.assertEqual((1, 2, 3, QUEUED), (
            receipt["baseline_line"], receipt["message_line"], receipt["last_line"], receipt["queued_message_id"],
        ))
        self.assertIsNone(receipt["last_message"])
        self.assertEqual(1, len(receipt["errors"]))
        self.assertIn("consumption was observed at line 2", receipt["errors"][0])
        self.assertIn("--wait-only --after-line 2", receipt["errors"][0])
        sent = self.calls.read_bytes()
        self.append(event("task_complete", turn_id="target"))
        code, resumed, _ = self.invoke("--after-line", receipt["message_line"], wait_only=True)
        self.assertEqual((0, "completed", "尚未完成"), (code, resumed["turn_state"], resumed["last_message"]))
        self.assertEqual(sent, self.calls.read_bytes())

    def test_existing_result_preflight_refuses_before_enqueuing(self):
        self.result_file.write_bytes(b"prior")
        code, receipt, _ = self.invoke("--result-file", self.result_file)
        self.assertEqual((4, "not_sent"), (code, receipt["turn_state"]))
        self.assertFalse(self.calls.exists())
        self.assertEqual(b"prior", self.result_file.read_bytes())

    def test_receipt_save_race_keeps_completed_stdout_and_competing_file(self):
        code, receipt, stderr = self.invoke("--result-file", self.result_file, mode="race", chunks=[
            line(event("user_message", message=PROMPT)),
            line(event("task_complete", last_agent_message="保留输出")),
        ])
        self.assertEqual((4, "completed", "保留输出"), (code, receipt["turn_state"], receipt["last_message"]))
        self.assertEqual(b"competing writer", self.result_file.read_bytes())
        self.assertIn("Receipt save failed", stderr)
        self.assertEqual([], list(self.root.glob(".receipt.json.*.tmp")))

    def test_missing_duplicate_or_mismatched_rollout_refuses_before_send(self):
        content = self.rollout.read_bytes()
        self.rollout.unlink()
        for count in (0, 2):
            with self.subTest(count=count):
                if count:
                    self.rollout.write_bytes(content)
                    self.rollout.with_name(f"rollout-duplicate-{THREAD}.jsonl").write_bytes(content)
                code, receipt, _ = self.invoke()
                self.assertEqual((2, "not_sent"), (code, receipt["turn_state"]))
                self.assertIn(f"found {count}", receipt["errors"][0])
                self.assertFalse(self.calls.exists())
        self.rollout.with_name(f"rollout-duplicate-{THREAD}.jsonl").unlink()
        self.rollout.write_bytes(line({"type": "session_meta", "payload": {"id": "wrong-thread"}}).encode())
        code, receipt, _ = self.invoke()
        self.assertEqual((2, "not_sent"), (code, receipt["turn_state"]))
        self.assertIn("session_meta", receipt["errors"][0])
        self.assertFalse(self.calls.exists())

    def test_wait_only_rejects_a_bookmark_beyond_complete_lines(self):
        with self.rollout.open("ab") as stream:
            stream.write(b'{"type":"event_msg"')
        code, receipt, _ = self.invoke("--after-line", 2, wait_only=True)
        self.assertEqual((2, "not_sent"), (code, receipt["turn_state"]))
        self.assertIn("beyond the last complete", receipt["errors"][0])
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
