from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sacha-orchestra/adapters/codex/scripts/agy_acp.py"
SPEC = importlib.util.spec_from_file_location("sacha_agy_acp", SCRIPT)
assert SPEC and SPEC.loader
acp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(acp)
common = sys.modules["acp_common"]


USAGE_UPDATE = {
    "sessionUpdate": "usage_update", "used": 1200, "size": 1000000,
    "cost": {"amount": 2.5, "currency": "credits"},
    "_meta": {"usage": {"input_tokens": 1200, "cache_read_input_tokens": 900,
                         "cache_creation_input_tokens": 200}},
}


def fake_agent():
    def send(**value):
        print(json.dumps({"jsonrpc": "2.0", **value}), flush=True)

    def receive():
        return json.loads(input())

    def consume_permission(session):
        send(id="permission", method="session/request_permission", params={
            "sessionId": session, "toolCall": {"title": "Write file", "kind": "edit"},
            "options": [
                {"kind": "allow_once", "optionId": "allow"},
                {"kind": "reject_once", "optionId": "reject"},
            ],
        })
        assert receive()["result"]["outcome"] == {"outcome": "selected", "optionId": "reject"}
        send(id="file", method="fs/write_text_file", params={
            "sessionId": session, "path": str(Path.cwd() / "unapproved"), "content": "bad",
        })
        assert receive()["error"]["code"] == -32601

    if os.environ.get("SACHA_TEST_FAIL_START"):
        warning = "noise" * 5000 + "启动失败 detail"
        sys.stderr.buffer.write(warning.encode("utf-8"))
        raise SystemExit(7)
    if os.environ.get("SACHA_TEST_INVALID_STDOUT"):
        print("  Authentication\t banner " + "x" * 165 + " middle " + "y" * 300, flush=True)
        return

    codebuddy = "--acp" in sys.argv
    if codebuddy:
        assert sys.argv[sys.argv.index("--tools") + 1] == "Read,Glob,Grep,Bash"
        allowed_index = sys.argv.index("--allowedTools")
        assert sys.argv[allowed_index + 1:allowed_index + 5] == ["Read", "Glob", "Grep", "Bash"]
        assert sys.argv[sys.argv.index("--permission-mode") + 1] == "dontAsk"
        assert "--no-session-persistence" not in sys.argv
        assert "CODEBUDDY_API_KEY" not in os.environ
        assert "CODEBUDDY_AUTH_TOKEN" not in os.environ
        assert "GEMINI_API_KEY" not in os.environ
        assert "SACHA_CBC_MODEL" not in os.environ
        assert "SACHA_CBC_THINKING" not in os.environ
        assert "SACHA_CBC_ENTRY" not in os.environ
        assert "SACHA_CBC_CONFIG" not in os.environ
    else:
        assert sys.argv[2:4] == ["acp", "--disable-telemetry"]
        assert "GEMINI_API_KEY" not in os.environ
    if "--agent" in sys.argv and not codebuddy:
        assert "--sandbox" in sys.argv
    assert "--dangerously-skip-permissions" not in sys.argv
    cached_login = os.environ.get("SACHA_TEST_CACHED_LOGIN")
    auth = codebuddy
    selected_model = sys.argv[sys.argv.index("--model") + 1] if codebuddy else "gemini-default"
    model = {
        "id": "model", "type": "select", "currentValue": selected_model,
        "options": [{"value": selected_model}, {"value": "gemini-test"}],
    }
    effort = {"id": "thought_level", "type": "select", "currentValue": "enabled" if codebuddy else "high",
              "options": [{"value": v} for v in ("low", "medium", "high", "xhigh", "max", "enabled")]}

    def config_options():
        if os.environ.get("SACHA_TEST_FIXED_DEFAULT") and model["currentValue"] == "gemini-default":
            return [model]
        return [model, effort]

    session = None
    while line := sys.stdin.readline():
        request = json.loads(line)
        method, params = request["method"], request["params"]
        result = {}
        if method == "initialize":
            assert params["clientCapabilities"] == (
                {"_meta": {"codebuddy.ai": {"mainAgentSupport": True}}} if codebuddy else {})
            capabilities = ({"loadSession": True} if os.environ.get("SACHA_TEST_LOAD") else
                            {"sessionCapabilities": {"resume": {}}})
            if codebuddy:
                capabilities["mainAgentSupport"] = True
            result = {
                "protocolVersion": 1, "agentCapabilities": capabilities,
                "authMethods": [{"id": "oauth-personal"}],
            }
        elif method == "_codebuddy.ai/getAgents":
            result = {"agents": [{"name": "sacha-reviewer"}]}
        elif method in {"session/new", "session/resume", "session/load"}:
            assert "--agent" in sys.argv
            assert params["cwd"] == str(Path.cwd().resolve()) and params["mcpServers"] == []
            if cached_login == "expired":
                send(id=request["id"], error={"code": -32000, "message": "Authentication required"})
                continue
            assert auth or cached_login == "active"
            session = params.get("sessionId") or uuid.uuid4().hex
            # CBC stores sessions outside the ephemeral staged role directory.
            storage = Path(os.environ["SACHA_TEST_SESSION_DIR"]) if codebuddy else Path.cwd()
            state = storage / (session + ".fake-session")
            if method == "session/new":
                state.write_text("", encoding="utf-8")
            else:
                assert state.is_file()
                if method == "session/load":
                    send(method="session/update", params={
                        "sessionId": session, "update": {**USAGE_UPDATE, "used": 999999},
                    })
                    send(method="session/update", params={
                        "sessionId": session, "update": {
                            "sessionUpdate": "agent_message_chunk",
                            "content": {"type": "text", "text": "replayed"},
                        },
                    })
            result = {"sessionId": session, "configOptions": config_options()}
            if codebuddy:
                result.update(currentAgentName="sacha-reviewer", configOptions=[model, effort])
        elif method == "session/set_config_option":
            assert params["sessionId"] == session
            if params["configId"] == "thought_level":
                effort["currentValue"] = params["value"]
            else:
                model["currentValue"] = params["value"]
            result = {"configOptions": config_options()}
        elif method == "session/prompt":
            assert params["sessionId"] == session
            text = params["prompt"][0]["text"]
            if os.environ.get("SACHA_TEST_PROMPT_STDERR"):
                ending = "启动诊断 tail".encode("utf-8")
                padding = common.STDERR_LIMIT + 8 - len(ending)
                sys.stderr.buffer.write(b"x" * padding + ending)
                sys.stderr.buffer.flush()
            if text in ("model-change", "model-restore", "thinking-change", "unrelated-update"):
                changed = [dict(model, currentValue="gemini-test"), effort]
                if text == "thinking-change":
                    changed = [model, dict(effort, currentValue="low")]
                if text == "unrelated-update":
                    changed = [effort, model, {"id": "mode", "type": "select", "currentValue": "plan"}]
                for options in ([changed, [model, effort]] if text == "model-restore" else [changed]):
                    send(method="session/update", params={"sessionId": session, "update": {
                        "sessionUpdate": "config_option_update", "configOptions": options,
                    }})
            if text.startswith("usage"):
                send(method="session/update", params={
                    "sessionId": "different-session", "update": {**USAGE_UPDATE, "used": 888888},
                })
                for _ in range(2):
                    send(method="session/update", params={"sessionId": session, "update": USAGE_UPDATE})
            if text in {"wait", "usage-wait"}:
                assert receive() == {
                    "jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session},
                }
                send(id=request["id"], result={"stopReason": "cancelled"})
                continue
            if text == "stream-finish":
                for index in range(5):
                    send(method="session/update", params={"sessionId": session, "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": f"p{index}-"},
                    }})
                    time.sleep(0.08)
                send(id=request["id"], result={"stopReason": "end_turn"})
                continue
            if text == "stream-tool-reset":
                send(method="session/update", params={"sessionId": session, "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": "reading..."},
                }})
                send(method="session/update", params={"sessionId": session, "update": {
                    "sessionUpdate": "tool_call", "toolCallId": "t1", "status": "pending",
                }})
                assert receive() == {
                    "jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session},
                }
                send(id=request["id"], result={"stopReason": "cancelled"})
                continue
            if text in {"disconnect", "usage-disconnect"}:
                return
            if text == "empty-reply":
                send(id=request["id"], result={"stopReason": "end_turn"})
                continue
            if text == "quota":
                send(id=request["id"], error={"code": 429, "message": "test quota exhausted"})
                continue
            if text == "permission":
                consume_permission(session)
            if text.startswith("read-files "):
                directories = []
                if codebuddy and "--add-dir" in sys.argv:
                    for value in sys.argv[sys.argv.index("--add-dir") + 1:]:
                        if value.startswith("--"):
                            break
                        directories.append(Path(value).resolve())
                elif not codebuddy:
                    directories = [Path(sys.argv[index + 1]).resolve()
                                   for index, value in enumerate(sys.argv) if value == "--add-dir"]
                files = [Path(value).resolve() for value in json.loads(text.removeprefix("read-files "))]
                assert all(any(path.is_relative_to(directory) for directory in directories) for path in files)
                text = "\n".join(path.read_text(encoding="utf-8") for path in files)
            previous = state.read_text(encoding="utf-8")
            if text.startswith("remember "):
                state.write_text(previous + text.removeprefix("remember "), encoding="utf-8")
            send(method="session/update", params={
                "sessionId": session, "update": {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"type": "text", "text": previous or text},
                },
            })
            result = {"stopReason": "end_turn"}
        else:
            raise AssertionError(method)
        send(id=request["id"], result=result)
        if method == "session/new" and os.environ.get("SACHA_TEST_STALLED_STDIN"):
            # Keep stdin open, but stop reading so a large prompt fills the pipe.
            time.sleep(60)
        if method == "session/prompt" and params["prompt"][0]["text"] == "hang_after_result":
            time.sleep(60)


class AcpClientTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.popen = subprocess.Popen
        self.connection = self.root / "agy.json"
        self.saved = {
            "managed_by": "sacha-orchestra/setup-agents",
            "executable": str(Path(sys.executable).resolve()),
            "auth": "cached-login",
        }
        self.connection.write_text(json.dumps(self.saved), encoding="utf-8")

    def invoke(self, text=None, previous=None, extra=(), probe=False, load=False):
        args = [str(SCRIPT), "--cwd", str(self.root)]
        if probe:
            args.extend(["--agy", sys.executable, "--probe"])
        else:
            args.extend(["--agent", "sacha-explorer"])
        if text is not None:
            prompt = self.root / "prompt.txt"
            prompt.write_text(text, encoding="utf-8")
            args.extend(["--prompt-file", str(prompt)])
        if previous is not None:
            if isinstance(previous, Path):
                receipt = previous
            else:
                receipt = self.root / "receipt.json"
                receipt.write_text(json.dumps(previous), encoding="utf-8")
            args.extend(["--resume-result", str(receipt)])
        args.extend(extra)

        def start_fake(argv, **kwargs):
            return self.popen([sys.executable, "-B", __file__, "--fake-agent", *argv[1:]], **kwargs)

        key = "fixture-key-only-no-service"
        env = {
            "GEMINI_API_KEY": key,
            "SACHA_TEST_LOAD": "1" if load else "",
            "SACHA_TEST_CACHED_LOGIN": os.environ.get("SACHA_TEST_CACHED_LOGIN", "active"),
        }
        out = io.StringIO()
        with patch.dict(os.environ, env), patch.object(sys, "argv", args), \
                patch.object(acp, "connection_path", return_value=self.connection), \
                patch.object(common.subprocess, "Popen", side_effect=start_fake) as started, \
                contextlib.redirect_stdout(out):
            code = acp.main()
        self.process_starts = started.call_count
        self.raw_result = out.getvalue()
        self.assertNotIn(key, self.raw_result)
        return code, json.loads(self.raw_result)

    def test_probe_and_three_turns_across_processes_with_isolation(self):
        code, probe = self.invoke(probe=True)
        self.assertEqual((0, "initialized", "not_sent", 0),
                         (code, probe["status"], probe["turn_state"], probe["process_exit_code"]))
        self.assertNotIn("session", probe)
        code, first = self.invoke("remember alpha", extra=("--set-config", "model=gemini-test"))
        self.assertEqual((0, "gemini-test"), (code, first["config_options"][0]["currentValue"]))
        code, second = self.invoke("remember beta", first)
        self.assertEqual((0, "session/resume", "alpha"), (code, second["session_method"], second["text"]))
        code, third = self.invoke("recall", second, load=True)
        self.assertEqual((0, "session/load", "alphabeta"),
                         (code, third["session_method"], third["text"]))
        self.assertEqual(first["session"], third["session"])
        code, separate = self.invoke("recall")
        self.assertEqual((0, "recall"), (code, separate["text"]))
        self.assertNotEqual(first["session"], separate["session"])
        first["session"]["agent"] = "sacha-reviewer"
        code, mismatch = self.invoke("recall", first)
        self.assertEqual((2, "not_sent"), (code, mismatch["turn_state"]))

    def test_restore_model_and_effort_before_resume_or_load(self):
        code, first = self.invoke("remember alpha", extra=(
            "--set-config", "thought_level=low", "--set-config", "model=gemini-test"))
        self.assertEqual(0, code, first)
        for load in (False, True):
            code, resumed = self.invoke("recall", first, load=load)
            self.assertEqual(0, code, resumed)
            self.assertEqual("alpha", resumed["text"])
            self.assertEqual("gemini-test", resumed["session"]["confirmed_model"])
            self.assertEqual("low", resumed["session"]["confirmed_thinking"])
            self.assertEqual(first["session"], resumed["session"])
        code, overridden = self.invoke("recall", first, extra=("--set-config", "thought_level=medium"))
        self.assertEqual(0, code, overridden)
        self.assertEqual("medium", overridden["session"]["confirmed_thinking"])
        first["config_options"][0]["currentValue"] = "removed-model"
        code, refused = self.invoke("recall", first)
        self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))

    def test_resume_with_partial_model_evidence_never_silently_defaults(self):
        _, first = self.invoke("remember alpha", extra=(
            "--set-config", "model=gemini-test", "--set-config", "thought_level=low"))
        legacy = {**first, "session": {k: v for k, v in first["session"].items()
                                      if not k.startswith("confirmed_")}}
        for receipt in (legacy, {**first, "config_options": []},
                        {**first, "config_options": first["config_options"][1:]}):
            code, result = self.invoke("recall", receipt)
            self.assertEqual((0, "gemini-test", "low", "alpha"), (
                code, result["session"]["confirmed_model"], result["session"]["confirmed_thinking"], result["text"]))
        unknown = {**legacy, "config_options": []}
        code, refused = self.invoke("remember should-not-run", unknown)
        self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))
        code, explicit = self.invoke("recall", unknown, extra=("--set-config", "model=gemini-test"))
        self.assertEqual((0, "gemini-test", "alpha"), (code, explicit["session"]["confirmed_model"], explicit["text"]))

    def test_resume_uses_effort_options_of_the_selected_model(self):
        with patch.dict(os.environ, {"SACHA_TEST_FIXED_DEFAULT": "1"}):
            code, first = self.invoke("remember alpha", extra=(
                "--set-config", "thought_level=low", "--set-config", "model=gemini-test"))
            self.assertEqual(0, code, first)
            partial = {**first, "config_options": []}
            for args, level in (((), "low"), (("--set-config", "thought_level=medium"), "medium")):
                code, resumed = self.invoke("recall", partial, extra=args)
                self.assertEqual((0, "alpha", "gemini-test", level),
                                 (code, resumed["text"], resumed["session"]["confirmed_model"],
                                  resumed["session"]["confirmed_thinking"]))

            switch = ("--set-config", "model=gemini-default")
            code, fixed = self.invoke("recall", first, extra=switch)
            self.assertEqual((0, "alpha", "gemini-default"),
                             (code, fixed["text"], fixed["session"]["confirmed_model"]))
            self.assertNotIn("confirmed_thinking", fixed["session"])
            code, refused = self.invoke("remember bad", first, extra=(*switch, "--set-config", "thought_level=low"))
            self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))
            # The same model losing a previously confirmed option must still fail closed.
            fixed["session"]["confirmed_thinking"] = "low"
            code, refused = self.invoke("remember bad", fixed)
            self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))

    def test_live_selection_changes_invalidate_only_affected_confirmations(self):
        for prompt, field in (("model-change", "confirmed_model"), ("model-restore", "confirmed_model"),
                              ("thinking-change", "confirmed_thinking")):
            with self.subTest(prompt=prompt):
                code, report = self.invoke(prompt)
                self.assertEqual((2, "error", "terminal"), (code, report["status"], report["turn_state"]))
                self.assertNotIn(field, report["session"])
                self.assertIn("changed during the turn", report["error"])
                code, refused = self.invoke("recall", report)
                self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))
        code, stable = self.invoke("unrelated-update")
        self.assertEqual((0, "completed"), (code, stable["status"]))

    def test_result_file_is_complete_utf8_and_can_be_resumed_without_rewriting(self):
        first_path = self.root / "初评.json"
        code, first = self.invoke("remember 原始上下文", extra=("--result-file", str(first_path)))
        self.assertEqual((0, "completed"), (code, first["status"]))
        original = first_path.read_bytes()
        self.assertEqual(first, json.loads(original.decode("utf-8")))
        self.assertEqual(self.raw_result, first_path.read_text(encoding="utf-8"))
        second_path = self.root / "复评.json"
        code, resumed = self.invoke("recall", first_path, extra=("--result-file", str(second_path)))
        self.assertEqual((0, "session/resume", "原始上下文"),
                         (code, resumed["session_method"], resumed["text"]))
        self.assertEqual(first["session"], resumed["session"])
        self.assertEqual(resumed, json.loads(second_path.read_text(encoding="utf-8")))
        self.assertEqual(original, first_path.read_bytes())
        self.assertEqual([], list(self.root.glob(".*.tmp")))

        code, refused = self.invoke("recall", first_path, extra=("--result-file", str(first_path)))
        self.assertEqual((4, "not_sent", 0), (code, refused["turn_state"], self.process_starts))
        self.assertEqual(original, first_path.read_bytes())

    def test_invalid_result_target_fails_before_starting_agent(self):
        for target in (self.connection, self.root, self.root / "missing" / "receipt.json"):
            with self.subTest(target=target):
                code, refused = self.invoke("fixture prompt", extra=("--result-file", str(target)))
                self.assertEqual((4, "error", "not_sent", 0),
                                 (code, refused["status"], refused["turn_state"], self.process_starts))
        self.assertFalse((self.root / "missing").exists())

    def test_result_publish_failure_keeps_completed_stdout_and_cleans_temporary_file(self):
        target = self.root / "receipt.json"
        link = os.link
        for raced in (False, True):
            def publish(source, destination):
                self.assertEqual("completed", json.loads(Path(source).read_text(encoding="utf-8"))["status"])
                self.assertFalse(target.exists())
                if raced:
                    target.write_text("another caller's receipt", encoding="utf-8")
                    return link(source, destination)
                raise PermissionError("fixture publish denied")

            err = io.StringIO()
            with self.subTest(raced=raced), patch.object(common.os, "link", side_effect=publish), \
                    contextlib.redirect_stderr(err):
                code, result = self.invoke("完成评审", extra=("--result-file", str(target)))
            self.assertEqual((4, "completed", "end_turn", 0),
                             (code, result["status"], result["stop_reason"], result["process_exit_code"]))
            self.assertIn("Receipt save failed", err.getvalue())
            self.assertEqual([], list(self.root.glob(".*.tmp")))
            if raced:
                self.assertEqual("another caller's receipt", target.read_text(encoding="utf-8"))
            else:
                self.assertFalse(target.exists())

    def test_result_file_preserves_session_ready_and_remote_error(self):
        for text, status, exit_code in ((None, "session_ready", 0), ("quota", "error", 2)):
            with self.subTest(status=status):
                target = self.root / f"{status}.json"
                code, result = self.invoke(text, extra=("--result-file", str(target)))
                self.assertEqual((exit_code, status), (code, result["status"]))
                self.assertEqual(result, json.loads(target.read_text(encoding="utf-8")))

    def test_source_directories_are_available_on_initial_review_and_continuation(self):
        with tempfile.TemporaryDirectory() as temp:
            sources = [Path(temp) / "source one", Path(temp) / "source two"]
            files = []
            extra = []
            for index, directory in enumerate(sources):
                directory.mkdir()
                path = directory / "source.txt"
                path.write_text(f"完整实现 {index}", encoding="utf-8")
                files.append(path)
                extra.extend(["--read-dir", str(directory)])
            prompt = "read-files " + json.dumps([str(path) for path in files])
            code, first = self.invoke(prompt, extra=extra)
            self.assertEqual((0, "completed", 0), (code, first["status"], first["process_exit_code"]))
            self.assertEqual([str(directory.resolve()) for directory in sources], first["invocation"]["read_dirs"])
            self.assertEqual("完整实现 0\n完整实现 1", first["text"])
            files[0].write_text("追加后的完整实现", encoding="utf-8")
            code, resumed = self.invoke(prompt, first, extra=extra)
            self.assertEqual((0, "session/resume", 0), (code, resumed["session_method"], resumed["process_exit_code"]))
            self.assertEqual(first["session"], resumed["session"])
            self.assertEqual(first["invocation"]["read_dirs"], resumed["invocation"]["read_dirs"])
            self.assertEqual("追加后的完整实现\n完整实现 1", resumed["text"])
            self.assertEqual("追加后的完整实现", files[0].read_text(encoding="utf-8"))
            self.assertEqual("完整实现 1", files[1].read_text(encoding="utf-8"))
            for directory in sources:
                self.assertEqual(["source.txt"], sorted(path.name for path in directory.iterdir()))

    def test_invalid_source_directory_fails_before_starting_agent(self):
        for directory in (self.connection, self.root / "missing"):
            with self.subTest(directory=directory):
                code, refused = self.invoke("fixture prompt", extra=("--read-dir", str(directory)))
                self.assertEqual((2, "error", "not_sent", 0),
                                 (code, refused["status"], refused["turn_state"], self.process_starts))

    def test_probe_rejects_source_directories(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            self.invoke(probe=True, extra=("--read-dir", str(self.root)))
        self.assertEqual(2, raised.exception.code)

    def test_permissions_and_cancel_leave_no_side_effect(self):
        code, denied = self.invoke("permission")
        self.assertEqual(0, code)
        self.assertEqual(["selected", "unsupported"], [request["outcome"] for request in denied["requests"]])
        self.assertFalse((self.root / "unapproved").exists())
        target = self.root / "cancelled.json"
        code, cancelled = self.invoke("wait", extra=("--timeout", "0.25", "--result-file", str(target)))
        self.assertEqual((2, "timeout", "terminal", "cancelled", 0),
                         (code, cancelled["cancel_requested"], cancelled["turn_state"],
                          cancelled["stop_reason"], cancelled["process_exit_code"]))
        self.assertEqual(cancelled, json.loads(target.read_text(encoding="utf-8")))

    def test_usage_preserves_raw_snapshots_without_counting_replay_or_other_sessions(self):
        code, first = self.invoke("usage")
        self.assertEqual((0, "completed"), (code, first["status"]))
        self.assertEqual([USAGE_UPDATE, USAGE_UPDATE], first["usage_updates"])
        code, resumed = self.invoke("usage", first, load=True)
        self.assertEqual((0, "session/load"), (code, resumed["session_method"]))
        self.assertEqual(first["session"], resumed["session"])
        self.assertEqual([USAGE_UPDATE, USAGE_UPDATE], resumed["usage_updates"])
        code, missing = self.invoke("no usage")
        self.assertEqual((0, []), (code, missing["usage_updates"]))

    def test_usage_already_received_survives_cancel_and_disconnect(self):
        code, cancelled = self.invoke("usage-wait", extra=("--timeout", "0.25"))
        self.assertEqual((2, "cancelled"), (code, cancelled["stop_reason"]))
        self.assertEqual([USAGE_UPDATE, USAGE_UPDATE], cancelled["usage_updates"])
        code, disconnected = self.invoke("usage-disconnect")
        self.assertEqual((2, "unknown"), (code, disconnected["turn_state"]))
        self.assertEqual([USAGE_UPDATE, USAGE_UPDATE], disconnected["usage_updates"])

    def test_remote_error_and_unknown_turn_have_distinct_evidence(self):
        code, quota = self.invoke("quota")
        self.assertEqual((2, "terminal_error", 429, 0),
                         (code, quota["turn_state"], quota["error_code"], quota["process_exit_code"]))
        code, unknown = self.invoke("disconnect")
        self.assertEqual((2, "unknown", 0), (code, unknown["turn_state"], unknown["process_exit_code"]))
        self.assertNotIn("stop_reason", unknown)
        code, refused = self.invoke("recall", unknown)
        self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))

    def test_startup_failure_keeps_a_bounded_and_readable_diagnostic(self):
        target = self.root / "failed.json"
        with patch.dict(os.environ, {"SACHA_TEST_FAIL_START": "1"}):
            code, failed = self.invoke("fixture prompt", extra=("--result-file", str(target)))
        self.assertEqual((2, "not_sent", 7), (code, failed["turn_state"], failed["process_exit_code"]))
        self.assertLessEqual(len(failed["stderr"].encode("utf-8")), common.STDERR_LIMIT)
        self.assertTrue(failed["stderr"].endswith("启动失败 detail"))
        self.assertIn("启动失败", self.raw_result)
        self.assertEqual(self.raw_result, target.read_text(encoding="utf-8"))

    def test_clean_exit_keeps_bounded_stderr_for_incomplete_turns(self):
        for prompt, stop_reason in (("wait", "cancelled"), ("empty-reply", "end_turn"), ("complete", "end_turn")):
            with self.subTest(prompt=prompt), patch.dict(os.environ, {"SACHA_TEST_PROMPT_STDERR": "1"}):
                code, report = self.invoke(prompt, extra=("--timeout", "0.25"))
                self.assertEqual((stop_reason, 0), (report["stop_reason"], report["process_exit_code"]))
                if prompt == "complete":
                    self.assertEqual((0, "completed"), (code, report["status"]))
                    self.assertNotIn("stderr", report)
                else:
                    self.assertEqual((2, "incomplete"), (code, report["status"]))
                    diagnostic = report["stderr"]
                    self.assertLessEqual(len(diagnostic.encode("utf-8")), common.STDERR_LIMIT)
                    self.assertTrue(diagnostic.endswith("启动诊断 tail"))

    def test_invalid_stdout_keeps_a_short_sample(self):
        with patch.dict(os.environ, {"SACHA_TEST_INVALID_STDOUT": "1"}):
            code, report = self.invoke("fixture prompt")
        self.assertEqual((2, "not_sent", 0), (code, report["turn_state"], report["process_exit_code"]))
        label, separator, sample = report["error"].partition(": JSONDecodeError: ")
        self.assertEqual("Invalid ACP stdout", label)
        self.assertTrue(separator)
        self.assertTrue(sample.startswith("Authentication banner "))
        self.assertEqual(200, len(sample))

    def test_timeout_when_the_prompt_cannot_be_written_to_the_pipe(self):
        with patch.dict(os.environ, {"SACHA_TEST_STALLED_STDIN": "1"}), \
                patch.object(common, "CANCEL_GRACE", 0.25):
            code, stalled = self.invoke("x" * 250_000, extra=("--timeout", "0.25"))
        self.assertEqual((2, "timeout", "unknown"),
                         (code, stalled["cancel_requested"], stalled["turn_state"]))
        self.assertTrue(stalled["forced_shutdown"])
        self.assertIsNotNone(stalled["process_exit_code"])
        self.assertNotEqual(0, stalled["process_exit_code"])

    def test_forced_shutdown_does_not_create_a_continuable_result(self):
        with patch.object(common, "CANCEL_GRACE", 0.25):
            code, stalled = self.invoke("hang_after_result")
        self.assertEqual((2, "incomplete", "end_turn", True),
                         (code, stalled["status"], stalled["stop_reason"], stalled["forced_shutdown"]))
        code, resumed = self.invoke("recall", stalled)
        self.assertEqual((2, "not_sent"), (code, resumed["turn_state"]))

    def test_refuses_to_resolve_executable_from_project_directory(self):
        code, refused = self.invoke(probe=True, extra=("--agy", "agy.exe"))
        self.assertEqual((2, "not_sent"), (code, refused["turn_state"]))
        self.assertNotIn("process_id", refused)

    def test_saved_setup_drives_dispatch_without_a_separate_process(self):
        self.connection.unlink()
        target = self.root / "not-configured.json"
        code, result = self.invoke("fixture prompt", extra=("--result-file", str(target)))
        self.assertEqual((3, "not_configured", 0), (code, result["status"], self.process_starts))
        self.assertEqual(result, json.loads(target.read_text(encoding="utf-8")))
        disabled = {**self.saved, "auth": None}
        self.connection.write_text(json.dumps(disabled), encoding="utf-8")
        code, result = self.invoke("fixture prompt")
        self.assertEqual((3, "not_configured", 0), (code, result["status"], self.process_starts))
        self.connection.write_text(json.dumps(self.saved), encoding="utf-8")
        code, result = self.invoke("fixture prompt")
        self.assertEqual((0, "completed", 1), (code, result["status"], self.process_starts))
        self.assertEqual("fixture prompt", result["text"])

    def test_session_cannot_override_the_saved_executable(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            self.invoke("fixture prompt", extra=("--agy", sys.executable))
        self.assertEqual(2, raised.exception.code)

    def test_cached_login_opens_session_and_rejects_removed_api_key_auth(self):
        with patch.dict(os.environ, {"SACHA_TEST_CACHED_LOGIN": "active"}):
            code, result = self.invoke("fixture prompt")
        self.assertEqual((0, "completed", "cached-login", 1), (
            code, result["status"], result["session"]["auth"], self.process_starts,
        ))
        with patch.dict(os.environ, {"SACHA_TEST_CACHED_LOGIN": "expired"}):
            code, result = self.invoke("fixture prompt")
        self.assertEqual((2, -32000, "not_sent", 1), (
            code, result["error_code"], result["turn_state"], self.process_starts,
        ))
        self.connection.write_text(json.dumps({**self.saved, "auth": "gemini-api-key"}), encoding="utf-8")
        code, rejected = self.invoke("fixture prompt")
        self.assertEqual((2, "error", "not_sent", 0), (
            code, rejected["status"], rejected["turn_state"], self.process_starts,
        ))
        self.assertIn("Unsupported saved Antigravity authentication method", rejected["error"])

    def test_saved_setup_does_not_follow_redirects(self):
        resolve = Path.resolve
        for redirected in (self.connection, Path(self.saved["executable"])):
            def resolve_path(path, *args, **kwargs):
                if path == redirected:
                    return self.root / "redirected"
                return resolve(path, *args, **kwargs)

            with self.subTest(redirected=redirected.name), patch.object(Path, "resolve", resolve_path):
                code, result = self.invoke("fixture prompt")
                self.assertEqual((2, "not_sent", 0), (code, result["turn_state"], self.process_starts))
                self.assertIn("redirect", result["error"])

    def test_streaming_grace_extends_text_and_resets_on_tool_call(self):
        with patch.object(common, "STREAMING_ACTIVE_WINDOW", 0.3), \
                patch.object(common, "STREAMING_GRACE_MAX", 1.0):
            code, finished = self.invoke("stream-finish", extra=("--timeout", "0.2"))
        self.assertEqual((0, "completed", "p0-p1-p2-p3-p4-"), (code, finished["status"], finished["text"]))
        self.assertIn("streaming_grace_seconds", finished["timing"])

        with patch.object(common, "STREAMING_ACTIVE_WINDOW", 0.6), \
                patch.object(common, "STREAMING_GRACE_MAX", 1.0), \
                patch.object(common, "CANCEL_GRACE", 0.5):
            code, cancelled = self.invoke("stream-tool-reset", extra=("--timeout", "0.2"))
        self.assertEqual((2, "timeout", "cancelled"), (
            code, cancelled["cancel_requested"], cancelled["stop_reason"],
        ))
        self.assertNotIn("streaming_grace_seconds", cancelled["timing"])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fake-agent"]:
        fake_agent()
    else:
        unittest.main()
