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
import textwrap
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / (
    "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_exec.py"
)
SESSION_ID = "019b0000-0000-7000-8000-000000000001"
STUB = """
import json, os, subprocess, sys, time
from pathlib import Path

root = Path(os.environ["STUB_DIR"])
mode = os.environ["STUB_MODE"]
def emit(event):
    print(json.dumps(event), flush=True)

(root / "start.json").write_text(json.dumps({
    "argv": sys.argv[1:], "cwd": os.getcwd(), "prompt": sys.stdin.buffer.read().decode("utf-8"),
    "api_env": [k for k in ("OPENAI_API_KEY", "CODEX_API_KEY") if k in os.environ],
}), encoding="utf-8")
emit({"type": "thread.started", "thread_id": os.environ["STUB_SESSION"]})
emit({"type": "turn.started"})
if mode == "hang":
    child_code = (
        "from pathlib import Path; import time, sys; "
        "root=Path(sys.argv[1]); (root/'child-ready').touch(); "
        "time.sleep(3); (root/'child-survived').touch()"
    )
    subprocess.Popen([sys.executable, "-B", "-c", child_code, str(root)])
    time.sleep(60)
if mode == "race":
    (root / "receipt.json").write_bytes(b"competing writer")
if mode == "failed":
    emit({"type": "error", "message": "retry warning"})
    emit({"type": "turn.failed", "error": {"message": "upstream unavailable"}})
    print("diagnostic on stderr", file=sys.stderr)
    sys.exit(7)
if mode == "plain-failed":
    print("non-JSON output")
    print("first diagnostic", file=sys.stderr)
    print("x" * 250 + " auth helper unavailable", file=sys.stderr)
    print("  ", file=sys.stderr)
    sys.exit(9)
if mode in ("answers", "progress", "partial"):
    def message(item_id, phase, text):
        emit({"type": "item.completed", "item": {
            "type": "agent_message", "id": item_id, "phase": phase, "text": text}})
    if mode != "progress":
        message("a", "partial_answer", "第一段")
        message("a", "partial_answer", "第一段")
    if mode == "answers":
        message("b", "final_answer", "结论")
    message("c", "commentary", "正在检查")
else:
    emit({"type": "item.completed", "item": {"type": "agent_message", "text": "Earlier"}})
    emit({"type": "item.completed", "item": {"type": "agent_message", "text": "只读结果"}})
emit({"type": "item.completed", "item": {"type": "mcp_tool_call", "result": "unrelated metadata"}})
emit({"type": "turn.completed", "usage": {
    "input_tokens": 12, "cached_input_tokens": 3, "cache_write_input_tokens": 0,
    "output_tokens": 4, "reasoning_output_tokens": 1,
}})
"""


class CodexExecTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.work = self.root / "approved work"
        self.work.mkdir()
        self.prompt = self.root / "prompt.txt"
        self.prompt_text = "核对中英文 '引号'、\r\n" + ('"a&b" ' * 10000)
        self.prompt.write_bytes(self.prompt_text.encode("utf-8"))
        self.stub = self.root / "stub.py"
        self.stub.write_text(textwrap.dedent(STUB), encoding="utf-8")
        self.receipt = self.root / "receipt.json"
        self.cli = runpy.run_path(str(SCRIPT))

    def invoke(self, *args, mode="normal", session=SESSION_ID):
        argv = [str(SCRIPT), "--prompt-file", str(self.prompt), *map(str, args)]
        env = {
            "STUB_DIR": str(self.root), "STUB_MODE": mode, "STUB_SESSION": session,
            "OPENAI_API_KEY": "test-only-openai-key", "CODEX_API_KEY": "test-only-codex-key",
        }
        out, err = io.StringIO(), io.StringIO()
        with (patch.object(sys, "argv", argv), patch.dict(os.environ, env),
              patch.dict(self.cli["main"].__globals__, {
                  "launcher": lambda: [sys.executable, "-B", str(self.stub)],
              }), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = self.cli["main"]()
        return code, json.loads(out.getvalue()), err.getvalue()

    def recorded(self):
        return json.loads((self.root / "start.json").read_text(encoding="utf-8"))

    def previous(self, **changes):
        receipt = {
            "turn_state": "completed", "cwd": str(self.work), "session_id": SESSION_ID,
            "model": "fixture-model", "reasoning_effort": "medium",
        } | changes
        path = self.root / "previous.json"
        path.write_text(json.dumps(receipt), encoding="utf-8")
        return path

    def test_new_read_only_session_preserves_stdin_and_decodes_receipt(self):
        code, report, stderr = self.invoke(
            "--cwd", self.work, "--result-file", self.receipt, "--skip-git-repo-check",
            "--model", "fixture-model", "--reasoning-effort", "high",
        )
        self.assertEqual((code, stderr), (0, ""))
        actual = self.recorded()
        self.assertEqual(actual["argv"], [
            "exec", "--sandbox", "read-only", "-C", str(self.work), "--json",
            "--skip-git-repo-check", "-m", "fixture-model", "-c", 'model_reasoning_effort="high"', "-",
        ])
        self.assertEqual(Path(actual["cwd"]), self.work)
        self.assertEqual(actual["prompt"], self.prompt_text)
        self.assertEqual(actual["api_env"], [])
        self.assertEqual(json.loads(self.receipt.read_text(encoding="utf-8")), report)
        self.assertEqual(report["turn_state"], "completed")
        self.assertEqual(report["process_exit_code"], 0)
        self.assertEqual(report["session_id"], SESSION_ID)
        self.assertEqual(report["last_message"], "只读结果")
        self.assertEqual(["Earlier", "只读结果"], [m["text"] for m in report["answer_messages"]])
        self.assertEqual(report["usage"], {
            "input_tokens": 12, "cached_input_tokens": 3, "cache_write_input_tokens": 0,
            "output_tokens": 4, "reasoning_output_tokens": 1,
        })
        self.assertNotIn("unrelated metadata", json.dumps(report))

    def test_answer_segments_exclude_progress_and_repeated_ids(self):
        code, report, _ = self.invoke("--cwd", self.work, mode="answers")
        self.assertEqual((0, "结论"), (code, report["last_message"]))
        self.assertEqual([
            {"id": "a", "phase": "partial_answer", "text": "第一段"},
            {"id": "b", "phase": "final_answer", "text": "结论"},
        ], report["answer_messages"])
        self.assertEqual([], report["warnings"])

    def test_completed_without_final_answer_warns_but_keeps_partial_evidence(self):
        for mode, expected in (("progress", None), ("partial", "第一段")):
            with self.subTest(mode=mode):
                code, report, _ = self.invoke("--cwd", self.work, mode=mode)
                self.assertEqual((0, "completed", expected), (code, report["turn_state"], report["last_message"]))
                self.assertEqual(int(expected is not None), len(report["answer_messages"]))
                self.assertTrue(any("No final answer" in line for line in report["warnings"]))

    def test_resume_uses_parent_sandbox_and_saved_launch_settings(self):
        code, report, _ = self.invoke("--resume-result", self.previous(), "--skip-git-repo-check")
        self.assertEqual(code, 0)
        actual = self.recorded()
        self.assertEqual(actual["argv"], [
            "exec", "--sandbox", "read-only", "resume", "--json", "--skip-git-repo-check",
            "-m", "fixture-model", "-c", 'model_reasoning_effort="medium"', SESSION_ID, "-",
        ])
        self.assertEqual(Path(actual["cwd"]), self.work)
        self.assertEqual(report["session_id"], SESSION_ID)
        self.assertEqual(report["reasoning_effort"], "medium")

    def test_resume_applies_explicit_overrides(self):
        code, report, _ = self.invoke(
            "--resume-result", self.previous(), "--cwd", self.root, "--model", "override",
            "--reasoning-effort", "low",
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.recorded()["argv"], [
            "exec", "--sandbox", "read-only", "resume", "--json",
            "-m", "override", "-c", 'model_reasoning_effort="low"', SESSION_ID, "-",
        ])
        self.assertEqual(Path(self.recorded()["cwd"]), self.root)
        self.assertEqual((report["model"], report["reasoning_effort"]), ("override", "low"))

    def test_resume_cannot_use_missing_or_option_like_session_id(self):
        for session in (None, "--last"):
            with self.subTest(session=session):
                code, report, _ = self.invoke("--resume-result", self.previous(session_id=session))
                self.assertEqual((code, report["turn_state"]), (2, "not_sent"))
                self.assertIn("session_id", report["errors"][0])
                self.assertFalse((self.root / "start.json").exists())

    def test_resume_rejects_a_different_returned_session(self):
        code, report, _ = self.invoke("--resume-result", self.previous(), session="another-session")
        self.assertEqual((code, report["turn_state"]), (2, "failed"))
        self.assertEqual(report["session_id"], SESSION_ID)
        self.assertIn("different session", report["errors"][0])

    def test_receipt_preflight_blocks_existing_target_or_missing_parent(self):
        self.receipt.write_bytes(b"existing receipt")
        for target in (self.receipt, self.root / "missing" / "receipt.json"):
            with self.subTest(target=target):
                code, report, _ = self.invoke("--cwd", self.work, "--result-file", target)
                self.assertEqual((code, report["turn_state"]), (4, "not_sent"))
                self.assertIsNone(report["process_exit_code"])
                self.assertFalse((self.root / "start.json").exists())
        self.assertEqual(self.receipt.read_bytes(), b"existing receipt")

    def test_receipt_created_during_call_is_preserved_with_completed_stdout(self):
        code, report, stderr = self.invoke("--cwd", self.work, "--result-file", self.receipt, mode="race")
        self.assertEqual((code, report["turn_state"], report["process_exit_code"]), (4, "completed", 0))
        self.assertEqual(report["last_message"], "只读结果")
        self.assertEqual(self.receipt.read_bytes(), b"competing writer")
        self.assertIn("Receipt save failed", stderr)
        self.assertEqual(list(self.root.glob(".receipt.json.*.tmp")), [])

    def test_failed_turn_keeps_exit_code_json_errors_and_stderr_diagnostic(self):
        code, report, _ = self.invoke("--cwd", self.work, mode="failed")
        self.assertEqual((code, report["turn_state"], report["process_exit_code"]), (2, "failed", 7))
        self.assertEqual(report["session_id"], SESSION_ID)
        self.assertEqual(report["errors"], ["retry warning", "upstream unavailable"])
        self.assertEqual(report["warnings"], ["diagnostic on stderr"])
        self.assertIsNone(report["last_message"])

    def test_plain_failure_includes_bounded_stderr_context_without_changing_warnings(self):
        code, report, _ = self.invoke("--cwd", self.work, mode="plain-failed")
        self.assertEqual((2, "failed", 9), (code, report["turn_state"], report["process_exit_code"]))
        diagnostic = "x" * 250 + " auth helper unavailable"
        self.assertEqual(
            ["Ignored a non-JSON line from Codex stdout", "first diagnostic", diagnostic],
            report["warnings"],
        )
        self.assertEqual([f"Codex exited with code 9: {diagnostic[-200:]}"], report["errors"])

    def test_interrupt_while_waiting_marks_receipt_interrupted(self):
        wait = subprocess.Popen.wait

        def interrupt_first_wait(process, timeout=None):
            if timeout == 300:
                raise KeyboardInterrupt
            return wait(process, timeout=timeout)

        with patch.object(subprocess.Popen, "wait", interrupt_first_wait):
            code, report, _ = self.invoke("--cwd", self.work, "--result-file", self.receipt)
        self.assertEqual((2, "error", "interrupted"), (code, report["status"], report["turn_state"]))
        self.assertIsNotNone(report["process_exit_code"])
        self.assertEqual(["Codex turn interrupted"], report["errors"])
        self.assertEqual(report, json.loads(self.receipt.read_bytes()))

    def test_timeout_reaps_cli_and_descendant_and_keeps_partial_receipt(self):
        code, report, _ = self.invoke("--cwd", self.work, "--timeout", 2, mode="hang")
        self.assertEqual((code, report["turn_state"]), (2, "timeout"))
        self.assertEqual(report["session_id"], SESSION_ID)
        self.assertNotIn(report["process_exit_code"], (None, 0))
        self.assertTrue((self.root / "child-ready").is_file())
        time.sleep(3)
        self.assertFalse((self.root / "child-survived").exists())

    def test_explicit_native_executable_and_path_fallback(self):
        native = self.root / ("codex.exe" if os.name == "nt" else "codex")
        native.touch(mode=0o755)
        with patch.dict(os.environ, {"SACHA_CODEX_EXECUTABLE": str(native)}):
            self.assertEqual(self.cli["launcher"](), [str(native)])
        with patch.dict(os.environ, {"SACHA_CODEX_EXECUTABLE": "", "PATH": str(self.root)}):
            self.assertEqual(self.cli["launcher"](), [str(native)])

    def test_cli_imports_receipt_helpers_without_codex_adapter(self):
        plugin = SCRIPT.parents[3]
        copy = self.root / "plugin"
        helpers = (SCRIPT, plugin / "scripts" / "acp_common.py")
        for source in helpers:
            target = copy / source.relative_to(plugin)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(copy / SCRIPT.relative_to(plugin)), "--help"],
            cwd=self.work, capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("--result-file", result.stdout)

    @unittest.skipUnless(os.name == "nt", "Windows npm shim")
    def test_windows_shim_resolves_node_entry_without_executing_batch(self):
        shim = self.root / "codex.cmd"
        node = self.root / "node.exe"
        node.touch()
        entry = self.work / "codex.js"
        entry.touch()
        shim.write_text('@exit 99\n"%_prog%" "%dp0%\\approved work\\codex.js" %*\n', encoding="utf-8")
        with patch.dict(os.environ, {"SACHA_CODEX_EXECUTABLE": str(shim)}):
            self.assertEqual(self.cli["launcher"](), [str(node), str(entry)])
            shim.write_text("@echo no npm entry", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "standard npm .cmd shim"):
                self.cli["launcher"]()


if __name__ == "__main__":
    unittest.main()
