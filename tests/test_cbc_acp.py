import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "plugins/sacha-orchestra/adapters/codex/scripts/cbc_acp.py"
SPEC = importlib.util.spec_from_file_location("sacha_cbc_acp", SCRIPT)
assert SPEC and SPEC.loader
cbc = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
    SPEC.loader.exec_module(cbc)


class CodeBuddyDispatchTests(unittest.TestCase):
    def test_source_directories_are_available_on_initial_review_and_continuation(self):
        fake = Path(__file__).with_name("test_agy_acp.py")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cwd = root / "session"
            cwd.mkdir()
            sources = [root / "source one", root / "source two"]
            files = []
            for index, directory in enumerate(sources):
                directory.mkdir()
                path = directory / "source.txt"
                path.write_text(f"完整实现 {index}", encoding="utf-8")
                files.append(path)
            prompt = cwd / "prompt.txt"
            prompt.write_text("read-files " + json.dumps([str(path) for path in files]), encoding="utf-8")
            receipt = cwd / "receipt.json"
            resumed_receipt = cwd / "resumed.json"
            first = None
            for resume in (False, True):
                argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                        "--prompt-file", str(prompt), "--result-file", str(resumed_receipt if resume else receipt)]
                for directory in sources:
                    argv.extend(["--read-dir", str(directory)])
                if resume:
                    argv.extend(["--resume-result", str(receipt)])
                    files[0].write_text("追加后的完整实现", encoding="utf-8")
                out = io.StringIO()
                with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                        patch.object(cbc, "launcher", return_value=[sys.executable, "-B", str(fake), "--fake-agent"]):
                    code = cbc.main()
                result = json.loads(out.getvalue())
                saved = resumed_receipt if resume else receipt
                self.assertEqual(out.getvalue(), saved.read_text(encoding="utf-8"))
                self.assertEqual((0, "completed", 0), (code, result["status"], result["process_exit_code"]))
                self.assertEqual([str(directory) for directory in sources], result["invocation"]["read_dirs"])
                self.assertEqual("session/resume" if resume else "session/new", result["session_method"])
                self.assertEqual("\n".join(path.read_text(encoding="utf-8") for path in files), result["text"])
                if resume:
                    self.assertEqual(first["session"], result["session"])
                else:
                    first = result
            self.assertEqual(first, json.loads(receipt.read_text(encoding="utf-8")))
            self.assertEqual(["source.txt"], sorted(path.name for path in sources[0].iterdir()))
            self.assertEqual(["source.txt"], sorted(path.name for path in sources[1].iterdir()))
            self.assertEqual("追加后的完整实现", files[0].read_text(encoding="utf-8"))
            self.assertEqual("完整实现 1", files[1].read_text(encoding="utf-8"))

    def test_result_file_refuses_existing_target_before_preparing_role(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            receipt = cwd / "receipt.json"
            receipt.write_text("original receipt", encoding="utf-8")
            argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                    "--result-file", str(receipt)]
            out = io.StringIO()
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                    patch.object(cbc, "run") as run:
                code = cbc.main()
            result = json.loads(out.getvalue())
            self.assertEqual((4, "error", "not_sent"), (code, result["status"], result["turn_state"]))
            run.assert_not_called()
            self.assertEqual("original receipt", receipt.read_text(encoding="utf-8"))
            self.assertFalse((cwd / ".codebuddy").exists())

    def test_result_save_failure_preserves_call_outcome(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            target = cwd / "receipt.json"
            argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                    "--result-file", str(target)]
            err = io.StringIO()
            for interrupted in (False, True):
                def finish(args, report):
                    if interrupted:
                        raise KeyboardInterrupt
                    report.update(status="completed", turn_state="terminal", stop_reason="end_turn",
                                  process_exit_code=0, text="已完成")

                out = io.StringIO()
                with self.subTest(interrupted=interrupted), patch.object(sys, "argv", argv), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                        patch.object(cbc, "run", side_effect=finish), \
                        patch("os.link", side_effect=PermissionError("denied")):
                    code = cbc.main()
                result = json.loads(out.getvalue())
                self.assertEqual(4, code)
                self.assertEqual("incomplete" if interrupted else "completed", result["status"])
                if interrupted:
                    self.assertEqual("Interrupted", result["error"])
                self.assertFalse(target.exists())
                self.assertEqual([], list(cwd.glob(".*.tmp")))
            self.assertIn("Receipt save failed", err.getvalue())

    def test_invalid_source_directory_fails_before_creating_role_or_starting_agent(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            file = cwd / "source.txt"
            file.write_text("source", encoding="utf-8")
            for directory in (file, cwd / "missing"):
                with self.subTest(directory=directory):
                    argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                            "--read-dir", str(directory)]
                    out = io.StringIO()
                    with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                            patch.object(cbc, "launcher", return_value=["codebuddy"]), \
                            patch.object(cbc, "AcpClient") as start:
                        code = cbc.main()
                    result = json.loads(out.getvalue())
                    self.assertEqual((2, "error", "not_sent"), (code, result["status"], result["turn_state"]))
                    start.assert_not_called()
                    self.assertFalse((cwd / ".codebuddy").exists())

    def test_real_client_entry_retains_usage_and_continues_with_read_only_tools(self):
        fake = Path(__file__).with_name("test_agy_acp.py")
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            prompt = cwd / "prompt.txt"
            prompt.write_text("usage", encoding="utf-8")
            receipt = cwd / "receipt.json"
            first = None
            for resume in (False, True):
                argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                        "--prompt-file", str(prompt)]
                if resume:
                    receipt.write_text(json.dumps(first), encoding="utf-8")
                    argv.extend(["--resume-result", str(receipt)])
                out = io.StringIO()
                with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                        patch.object(cbc, "launcher", return_value=[sys.executable, "-B", str(fake), "--fake-agent"]):
                    code = cbc.main()
                result = json.loads(out.getvalue())
                self.assertEqual((0, "completed", 0), (code, result["status"], result["process_exit_code"]))
                self.assertEqual([1200, 1200], [update["used"] for update in result["usage_updates"]])
                self.assertEqual(900, result["usage_updates"][0]["_meta"]["usage"]["cache_read_input_tokens"])
                self.assertEqual("session/resume" if resume else "session/new", result["session_method"])
                if resume:
                    self.assertEqual(first["session"], result["session"])
                else:
                    first = result

    def test_role_model_and_default_effort_must_match_before_sending_prompt(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp)
            role = "sacha-reviewer"
            prompt = cwd / "prompt.txt"
            prompt.write_text("Synthetic review input", encoding="utf-8")
            args = SimpleNamespace(cwd=cwd, agent=role, prompt_file=prompt, resume_result=None,
                                   model=None, timeout=30, read_dir=[])
            for current_role, offered_model, error in (
                ("cli", cbc.DEFAULT_MODEL, "did not confirm the selected role"),
                (role, "another-model", "Unavailable ACP config selection"),
                (role, cbc.DEFAULT_MODEL, None),
            ):
                with self.subTest(current_role=current_role, offered_model=offered_model):
                    client = Mock()
                    model = {"id": "model", "type": "select", "currentValue": offered_model,
                             "options": [{"value": offered_model}]}
                    effort = {"id": "thought_level", "type": "select", "currentValue": "low",
                              "options": [{"value": "low"}, {"value": "high"}]}
                    client.request.side_effect = [
                        {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True}},
                        {"agents": [{"name": role}]},
                        {"sessionId": "test-session", "currentAgentName": current_role, "configOptions": [model, effort]},
                        {"configOptions": [model, {**effort, "currentValue": "high"}]},
                    ]
                    report = {"status": "error", "turn_state": "not_sent"}
                    client.report = report
                    with patch.object(cbc, "launcher", return_value=["codebuddy"]), \
                            patch.object(cbc, "AcpClient", return_value=client):
                        if error:
                            with self.assertRaisesRegex(cbc.AcpError, error):
                                cbc.run(args, report)
                            client.prompt.assert_not_called()
                        else:
                            cbc.run(args, report)
                            client.request.assert_called_with("session/set_config_option", sessionId="test-session",
                                                              configId="thought_level", value="high")
                            client.prompt.assert_called_once_with("Synthetic review input", 30)
                            self.assertEqual(report["session"]["confirmed_model"], "claude-opus-5.5")
                    client.close.assert_called_once_with(accept_termination=True)

    def test_continuation_reuses_the_confirmed_nondefault_model_after_forced_shutdown(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            role = "sacha-reviewer"
            previous_model = "claude-sonnet-5"
            session_id = "test-session"
            session = {"runtime": "cbc-acp", "cwd": str(cwd), "agent": role, "auth": "cached-login",
                       "sessionId": session_id, "confirmed_model": previous_model}
            receipt = cwd / "receipt.json"
            prior = {"status": "completed", "process_exit_code": 1, "forced_shutdown": True, "session": session}
            receipt.write_text(json.dumps(prior), encoding="utf-8")
            args = SimpleNamespace(cwd=cwd, agent=role, prompt_file=None, resume_result=receipt, model=None,
                                   read_dir=[])
            client = Mock()
            report = {"status": "error", "turn_state": "not_sent"}
            client.report = report
            option = {"id": "model", "type": "select", "currentValue": previous_model,
                      "options": [{"value": previous_model}, {"value": cbc.DEFAULT_MODEL}]}
            client.request.side_effect = [
                {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True, "loadSession": True}},
                {"agents": [{"name": role}]},
                {"sessionId": session_id, "currentAgentName": role, "configOptions": [option]},
            ]
            with patch.object(cbc, "launcher", return_value=["codebuddy"]), \
                    patch.object(cbc, "AcpClient", return_value=client) as start:
                cbc.run(args, report)
                self.assertEqual(start.call_args.args[0][-2:], ["--model", previous_model])
                self.assertEqual((report["session_method"], report["session"]["confirmed_model"]),
                                 ("session/load", previous_model))
                client.request.assert_any_call("session/load", cwd=str(cwd), mcpServers=[], sessionId=session_id)
                self.assertEqual(client.request.call_count, 3)

                receipt.write_text(json.dumps({**prior, "process_exit_code": None}), encoding="utf-8")
                with self.assertRaisesRegex(cbc.AcpError, "matching settled session"):
                    cbc.run(args, report)
                start.assert_called_once()

    def test_staging_directory_reuses_only_the_same_role(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            cbc.prepare_role(cwd, "sacha-explorer")
            cbc.prepare_role(cwd, "sacha-explorer")
            with self.assertRaisesRegex(cbc.AcpError, "Unexpected CodeBuddy configuration"):
                cbc.prepare_role(cwd, "sacha-reviewer")
