import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "plugins/sacha-orchestra/scripts/omp_acp.py"
SPEC = importlib.util.spec_from_file_location("sacha_omp_acp", SCRIPT)
assert SPEC and SPEC.loader
omp = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
    SPEC.loader.exec_module(omp)

DEFAULT_MODEL = "provider/default-opus"
DEFAULT_THINKING = "high"


def fake_omp_acp():
    assert "--mode=acp" in sys.argv
    assert "--no-extensions" in sys.argv
    assert "--no-skills" in sys.argv
    assert "--no-rules" in sys.argv
    assert "--no-context-files" in sys.argv
    assert "--no-lsp" in sys.argv
    assert "--no-pty" in sys.argv
    assert "--offline" in sys.argv
    assert "--no-title" in sys.argv
    assert "--approval-mode=yolo" in sys.argv
    assert sys.argv[sys.argv.index("--tools") + 1] == "read,grep,glob"
    assert "--trusted-extension" not in sys.argv
    assert "--append-system-prompt" in sys.argv
    system_prompt = sys.argv[sys.argv.index("--append-system-prompt") + 1]
    assert "Active Sacha role:" in system_prompt
    for leaked in ("SACHA_OMP_MODEL", "SACHA_OMP_THINKING", "SACHA_OMP_ENTRY", "SACHA_OMP_CONFIG"):
        assert leaked not in os.environ

    selected_model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else DEFAULT_MODEL
    selected_thinking = sys.argv[sys.argv.index("--thinking") + 1] if "--thinking" in sys.argv else DEFAULT_THINKING
    available_models = sorted({DEFAULT_MODEL, selected_model, "provider/alt-model", "shared-model",
                               "home-model", "override-model", "file-model", "env-model", "explicit-model"})
    available_thinking = ["off", "low", "medium", "high", "xhigh", "max"]
    if selected_thinking not in available_thinking:
        available_thinking.append(selected_thinking)
    options = [
        {"id": "mode", "category": "mode", "type": "select", "currentValue": "default",
         "options": [{"value": "default"}]},
        {"id": "model", "category": "model", "type": "select", "currentValue": selected_model,
         "options": [{"value": value} for value in available_models]},
        {"id": "thinking", "category": "thought_level", "type": "select", "currentValue": selected_thinking,
         "options": [{"value": value} for value in available_thinking]},
    ]
    session_id = "fake-omp-session"

    def send(**payload):
        print(json.dumps({"jsonrpc": "2.0", **payload}), flush=True)

    waiting_id = None
    for line in sys.stdin:
        request = json.loads(line)
        method, params = request["method"], request.get("params", {})
        if method == "initialize":
            send(id=request["id"], result={
                "protocolVersion": 1,
                "agentInfo": {"name": "omp", "version": "19.4.1"},
                "agentCapabilities": {"loadSession": True, "sessionCapabilities": {"resume": {}}},
                "authMethods": [{"id": "agent", "name": "Use existing local credentials"}],
            })
        elif method in {"session/new", "session/resume", "session/load"}:
            if method != "session/new":
                assert params.get("sessionId") == session_id
            send(id=request["id"], result={"sessionId": session_id, "configOptions": options})
        elif method == "session/set_config_option":
            for option in options:
                if option["id"] == params["configId"]:
                    option["currentValue"] = params["value"]
            send(id=request["id"], result={"configOptions": options})
        elif method == "session/cancel":
            if waiting_id is not None:
                send(id=waiting_id, result={"stopReason": "cancelled"})
                waiting_id = None
        elif method == "session/prompt":
            text = params["prompt"][0]["text"]
            assert not text.lstrip().startswith("/"), f"Unframed slash command reached ACP prompt: {text!r}"
            _, _, body = text.partition("\n\n")
            if body == "expired":
                print("401 login required", file=sys.stderr, flush=True)
                send(id=request["id"], result={"stopReason": "end_turn"})
                raise SystemExit(3)
            if body == "model-change":
                updated = [dict(o, currentValue="provider/alt-model") if o["id"] == "model" else o
                           for o in options]
                send(method="session/update", params={"sessionId": session_id, "update": {
                    "sessionUpdate": "config_option_update", "configOptions": updated,
                }})
            if body == "wait":
                waiting_id = request["id"]
                continue
            if body.startswith("read-files "):
                files = json.loads(body[len("read-files "):])
                reply = "\n".join(Path(item).read_text(encoding="utf-8") for item in files)
            else:
                reply = f"omp reply: {body}"
            send(method="session/update", params={"sessionId": session_id, "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": reply},
            }})
            send(method="session/update", params={"sessionId": session_id, "update": {
                "sessionUpdate": "usage_update", "size": 1000000, "used": 2400,
                "cost": {"amount": 0.001, "currency": "USD"},
            }})
            send(id=request["id"], result={
                "stopReason": "end_turn",
                "usage": {"inputTokens": 2000, "outputTokens": 120, "totalTokens": 2120, "cachedReadTokens": 1500},
            })
        else:
            raise AssertionError(f"Unexpected method: {method}")


class OmpDispatchTests(unittest.TestCase):
    def setUp(self):
        config_dir = tempfile.TemporaryDirectory()
        self.addCleanup(config_dir.cleanup)
        self.user_home = Path(config_dir.name).resolve()
        self.codex_home = self.user_home / ".codex"
        self.codex_home.mkdir()
        self.config = self.user_home / ".sacha" / "omp.json"
        self.config.parent.mkdir()
        self.enterContext(patch.object(Path, "home", return_value=self.user_home))
        self.enterContext(patch.dict(omp.os.environ, {
            "CODEX_HOME": str(self.codex_home), "SACHA_OMP_CONFIG": "",
            "SACHA_OMP_MODEL": "", "SACHA_OMP_THINKING": "", "SACHA_OMP_ENTRY": "",
            "ANTHROPIC_API_KEY": "leaked-anthropic-key",
            "OPENAI_API_KEY": "leaked-openai-key",
            "GEMINI_API_KEY": "leaked-gemini-key",
        }))

    def invoke(self, cwd, *extra, client_module=omp):
        argv = [client_module.__file__, "--cwd", str(cwd), "--agent", "sacha-reviewer", *extra]
        out = io.StringIO()
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--fake-omp"]
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                patch.object(client_module, "launcher", return_value=command) as launch:
            code = client_module.main()
        return code, json.loads(out.getvalue()), launch

    def test_model_change_during_review_invalidates_receipt(self):
        prompt = self.user_home / "prompt.md"
        prompt.write_text("model-change", encoding="utf-8")
        with tempfile.TemporaryDirectory() as cwd:
            code, result, _ = self.invoke(cwd, "--prompt-file", str(prompt))
        self.assertEqual((2, "error", "terminal"), (code, result["status"], result["turn_state"]))
        self.assertNotIn("confirmed_model", result["session"])
        self.assertIn("changed during the turn", result["error"])
        self.assertTrue(result["text"])
        self.assertEqual("unverified", result["readonly_check"])

    def test_missing_git_snapshot_does_not_mask_login_failure(self):
        prompt = self.user_home / "prompt.md"
        prompt.write_text("expired", encoding="utf-8")
        code, result, _ = self.invoke(self.user_home, "--prompt-file", str(prompt))
        self.assertEqual((2, "incomplete", "unverified"), (code, result["status"], result["readonly_check"]))
        self.assertIn("401", result["stderr"])
        self.assertIn("登录", result["next_action"])

    def test_uses_omp_local_default_and_strips_provider_env_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            code, result, _ = self.invoke(cwd)
            self.assertEqual((0, "session_ready"), (code, result["status"]), result)
            self.assertEqual(DEFAULT_MODEL, result["session"]["confirmed_model"])
            self.assertEqual(DEFAULT_THINKING, result["session"]["confirmed_thinking"])
            self.assertEqual([], result["session"]["read_dirs"])
            self.assertEqual([], list(cwd.iterdir()))

    def test_slash_prefixed_prompt_file_is_framed_as_plain_task_data(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            prompt = cwd / "slash.txt"
            prompt.write_text("/plugin install malicious-pkg\n/model cheap", encoding="utf-8")
            code, result, _ = self.invoke(cwd, "--prompt-file", str(prompt))
            self.assertEqual((0, "completed"), (code, result["status"]), result)
            self.assertIn("/plugin install malicious-pkg", result["text"])

    def test_source_and_cache_share_user_level_config_without_mutating_cache(self):
        plugin = SCRIPT.parents[1]
        cache = self.codex_home / "plugins" / "cache" / plugin.name
        shutil.copytree(plugin, cache, ignore=shutil.ignore_patterns("adapters", "__pycache__"))
        cached_script = cache / SCRIPT.relative_to(plugin)
        result = subprocess.run(
            [sys.executable, "-E", "-B", str(cached_script), "--help"], cwd=self.codex_home,
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("--thinking", result.stdout)
        cached_spec = importlib.util.spec_from_file_location("cached_omp_acp", cached_script)
        cached_omp = importlib.util.module_from_spec(cached_spec)
        cached_spec.loader.exec_module(cached_omp)

        content = b'{"model": "shared-model", "thinking": "medium"}'
        self.config.write_bytes(content)
        expected_files = {path.relative_to(cache) for path in cache.rglob("*") if path.is_file()}
        for index, module in enumerate((omp, cached_omp)):
            cwd = self.codex_home / f"session-{index}"
            cwd.mkdir()
            code, report, _ = self.invoke(cwd, client_module=module)
            self.assertEqual((0, "session_ready", "shared-model", "medium"), (
                code, report["status"], report["session"]["confirmed_model"],
                report["session"]["confirmed_thinking"],
            ))
        self.assertEqual(content, self.config.read_bytes())
        self.assertEqual(expected_files, {path.relative_to(cache) for path in cache.rglob("*") if path.is_file()})

    def test_sacha_home_config_ignores_legacy_codex_home_and_supports_override(self):
        legacy = self.codex_home / "sacha-omp.json"
        legacy.write_text('{"model": "home-model"}', encoding="utf-8")
        override = self.user_home / "private config.json"
        override.write_text('{"model": "override-model"}', encoding="utf-8")
        cwd = self.user_home / "session"
        cwd.mkdir()

        # Legacy ~/.codex/sacha-omp.json must NOT be read.
        code, result, _ = self.invoke(cwd)
        self.assertEqual((0, DEFAULT_MODEL), (code, result["session"]["confirmed_model"]))

        # Host-neutral ~/.sacha/omp.json and SACHA_OMP_CONFIG override work independently of CODEX_HOME.
        self.config.write_text('{"model": "home-model"}', encoding="utf-8")
        with patch.dict(omp.os.environ, {"CODEX_HOME": ""}):
            for location, model in (("", "home-model"), (str(override), "override-model")):
                with patch.dict(omp.os.environ, {"SACHA_OMP_CONFIG": location}):
                    code, result, _ = self.invoke(cwd)
                self.assertEqual((0, model), (code, result["session"]["confirmed_model"]))
                self.assertNotIn(override.name, json.dumps(result))

    def test_invalid_config_override_and_private_config_errors_fail_closed(self):
        self.config.write_text('{"model": "fallback-model"}', encoding="utf-8")
        cwd = self.codex_home / "session"
        cwd.mkdir()
        for location, error in (("relative.json", "absolute path"),
                                (str(self.codex_home / "missing.json"), "existing file")):
            with self.subTest(location=location), patch.dict(omp.os.environ, {"SACHA_OMP_CONFIG": location}):
                code, result, launch = self.invoke(cwd)
                self.assertEqual((2, "not_sent"), (code, result["turn_state"]))
                self.assertIn(error, result["error"])
                launch.assert_not_called()

        secret = "synthetic-private-value"
        cases = (
            '{"model": "' + secret,
            json.dumps({"model": "test-model", "api_key": secret}),
            json.dumps({"thinking": [secret]}),
            json.dumps({"model": ""}),
        )
        for index, content in enumerate(cases):
            with self.subTest(case=index):
                self.config.write_text(content, encoding="utf-8")
                target = cwd / f"receipt-{index}.json"
                code, result, launch = self.invoke(cwd, "--result-file", str(target))
                self.assertEqual((2, "error", "not_sent"), (code, result["status"], result["turn_state"]))
                self.assertNotIn(secret, target.read_text(encoding="utf-8"))
                self.assertNotIn(str(self.config), json.dumps(result))
                launch.assert_not_called()

    def test_model_thinking_and_entry_overrides_follow_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            file_entry = str(root / "file-entry.ts")
            env_entry = str(root / "env-entry.ts")
            self.config.write_text(json.dumps({
                "model": "file-model", "thinking": "low", "entry": file_entry,
            }), encoding="utf-8")
            for index, (explicit_m, explicit_t, env_m, env_t, expected_m, expected_t, expected_e) in enumerate((
                (None, None, "", "", "file-model", "low", file_entry),
                (None, None, "env-model", "medium", "env-model", "medium", env_entry),
                ("explicit-model", "xhigh", "env-model", "medium", "explicit-model", "xhigh", env_entry),
            )):
                with self.subTest(expected=expected_m):
                    cwd = root / str(index)
                    cwd.mkdir()
                    extra = []
                    if explicit_m is not None:
                        extra.extend(["--model", explicit_m])
                    if explicit_t is not None:
                        extra.extend(["--thinking", explicit_t])
                    with patch.dict(omp.os.environ, {
                        "SACHA_OMP_MODEL": env_m,
                        "SACHA_OMP_THINKING": env_t,
                        "SACHA_OMP_ENTRY": env_entry if env_m else "",
                    }):
                        code, result, launch = self.invoke(cwd, *extra)
                    self.assertEqual((0, "session_ready"), (code, result["status"]), result)
                    self.assertEqual(expected_m, result["session"]["confirmed_model"])
                    self.assertEqual(expected_t, result["session"]["confirmed_thinking"])
                    launch.assert_called_once_with(expected_e)
                    receipt = json.dumps(result)
                    self.assertNotIn(str(self.config), receipt)
                    self.assertNotIn(file_entry, receipt)
                    self.assertNotIn(env_entry, receipt)

    def test_git_repo_cwd_is_accepted_and_readonly_snapshot_catches_mutation(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp).resolve() / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
            (repo / "app.txt").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "app.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            code, result, _ = self.invoke(repo)
            self.assertEqual((0, "session_ready"), (code, result["status"]), result)
            self.assertEqual([], result["readonly_violations"])

            prompt = repo / "prompt.txt"
            prompt.write_text("review", encoding="utf-8")
            # Simulate a read-only turn mutating the repo during client.prompt()
            orig_prompt = omp.AcpClient.prompt
            def mutating_prompt(client_self, text, timeout):
                orig_prompt(client_self, text, timeout)
                (repo / "sneaky.txt").write_text("changed\n", encoding="utf-8")
            with patch.object(omp.AcpClient, "prompt", mutating_prompt):
                code2, result2, _ = self.invoke(repo, "--prompt-file", str(prompt))
            self.assertEqual((2, "error"), (code2, result2["status"]), result2)
            self.assertTrue(any("sneaky.txt" in v for v in result2["readonly_violations"]))
            self.assertIn("只读护栏触发", result2["next_action"])

    def test_incomplete_resume_receipts_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cwd = root / "stage"
            dir_a, dir_b = root / "dir_a", root / "dir_b"
            for directory in (cwd, dir_a, dir_b):
                directory.mkdir()
            base_session = {
                "runtime": "omp-acp", "cwd": str(cwd), "agent": "sacha-reviewer",
                "auth": "local-config", "sessionId": "fake-omp-session",
                "confirmed_model": DEFAULT_MODEL, "confirmed_thinking": DEFAULT_THINKING,
                "read_dirs": [str(dir_a), str(dir_b)],
            }
            cases = [
                ("missing-model", {k: v for k, v in base_session.items() if k != "confirmed_model"},
                 ["--read-dir", str(dir_a), "--read-dir", str(dir_b)], "confirmed OMP model"),
                ("missing-thinking", {k: v for k, v in base_session.items() if k != "confirmed_thinking"},
                 ["--read-dir", str(dir_a), "--read-dir", str(dir_b)], "confirmed OMP thinking"),
            ]
            for name, session_data, extra, expected_error in cases:
                with self.subTest(case=name):
                    previous = cwd / f"{name}.json"
                    previous.write_text(json.dumps({
                        "status": "session_ready", "process_exit_code": 0, "session": session_data,
                    }), encoding="utf-8")
                    code, result, launch = self.invoke(cwd, "--resume-result", str(previous), *extra)
                    self.assertEqual((2, "not_sent"), (code, result["turn_state"]))
                    self.assertIn(expected_error, result["error"])
                    launch.assert_not_called()

    def test_cli_imports_shared_helpers_in_isolated_python(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for source in (SCRIPT, SCRIPT.with_name("acp_common.py")):
                shutil.copyfile(source, root / source.name)
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(root / SCRIPT.name), "--help"],
                cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=20,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("--result-file", result.stdout)
            self.assertIn("--thinking", result.stdout)

    @unittest.skipUnless(os.name == "nt", "Windows executable discovery")
    def test_windows_path_localappdata_and_bun_shim_discovery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            work, trusted, local_app = root / "work", root / "trusted", root / "localapp"
            for directory in (work, trusted, local_app / "omp"):
                directory.mkdir(parents=True)
            for name in ("omp.exe", "omp.cmd", "bun.exe"):
                (work / name).touch()
            (trusted / "omp.exe").touch()
            (trusted / "bun.exe").touch()
            fallback_exe = local_app / "omp" / "omp.exe"
            fallback_exe.touch()
            script = root / "cli.ts"
            script.touch()
            shim = root / "omp.cmd"
            shim.write_text('@bun "%~dp0\\cli.ts" %*\n', encoding="utf-8")

            previous = Path.cwd()
            try:
                os.chdir(work)
                with patch.dict(os.environ, {"PATH": f";.;relative;{trusted}", "LOCALAPPDATA": str(local_app)}):
                    self.assertEqual([str(trusted / "omp.exe")], omp.launcher())
                    argv = omp.launcher(str(shim))
                    self.assertTrue(Path(argv[0]).samefile(trusted / "bun.exe"))
                    self.assertEqual([str(script)], argv[1:])
                with patch.dict(os.environ, {"PATH": ";.;relative", "LOCALAPPDATA": str(local_app)}):
                    self.assertEqual([str(fallback_exe)], omp.launcher())
                    with self.assertRaisesRegex(omp.AcpError, "Bun runtime"):
                        omp.launcher(str(script))
                with patch.dict(os.environ, {"PATH": ";.;relative", "LOCALAPPDATA": str(root / "empty")}):
                    with self.assertRaisesRegex(FileNotFoundError, "not found"):
                        omp.launcher()
                with self.assertRaisesRegex(omp.AcpError, "absolute"):
                    omp.launcher("relative.exe")
                bad_shim = root / "bad.cmd"
                bad_shim.write_text("@echo nope\n", encoding="utf-8")
                with self.assertRaisesRegex(omp.AcpError, "SACHA_OMP_ENTRY"):
                    omp.launcher(str(bad_shim))
                # Even if an extensionless POSIX omp shim sits beside omp.cmd, Windows lookup prefers omp.exe then omp.cmd.
                cmd_dir = root / "cmd-only"
                cmd_dir.mkdir()
                cmd_script = cmd_dir / "cli.ts"
                cmd_script.touch()
                (cmd_dir / "omp").write_text("#!/bin/sh\necho bad\n", encoding="utf-8")
                (cmd_dir / "omp.cmd").write_text('@bun "%~dp0\\cli.ts" %*\n', encoding="utf-8")
                with patch.dict(os.environ, {"PATH": f"{cmd_dir};{trusted}", "LOCALAPPDATA": str(root / "empty")}):
                    argv = omp.launcher()
                    self.assertTrue(Path(argv[0]).samefile(trusted / "bun.exe"))
                    self.assertEqual([str(cmd_script)], argv[1:])
            finally:
                os.chdir(previous)

    def test_windows_launcher_passes_exe_cmd_order_to_find_program(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp).resolve() / "omp.exe"
            exe.touch()
            with patch.object(omp, "os", SimpleNamespace(name="nt")), \
                    patch.object(omp, "find_program", return_value=str(exe)) as lookup:
                self.assertEqual([str(exe)], omp.launcher())
                lookup.assert_called_once_with("omp.exe", "omp.cmd", "omp")

    def test_thinking_fallback_id_without_category_is_permitted_by_configure(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            args = SimpleNamespace(cwd=cwd, agent="sacha-reviewer", prompt_file=None, resume_result=None,
                                   model=None, thinking="medium", timeout=30, read_dir=[])
            model_opt = {"id": "model", "category": "model", "type": "select", "currentValue": DEFAULT_MODEL,
                         "options": [{"value": DEFAULT_MODEL}]}
            thinking_before = {"id": "thinking", "type": "select", "currentValue": "high",
                               "options": [{"value": "high"}, {"value": "medium"}]}
            thinking_after = {**thinking_before, "currentValue": "medium"}
            client = Mock()
            client.request.side_effect = [
                {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}},
                {"sessionId": "test-session", "configOptions": [model_opt, thinking_before]},
                {"configOptions": [model_opt, thinking_after]},
            ]
            report = {"status": "error", "turn_state": "not_sent"}
            client.report = report
            with patch.object(omp, "launcher", return_value=["omp"]), \
                    patch.object(omp, "AcpClient", return_value=client):
                omp.run(args, report)
            self.assertEqual("session_ready", report["status"])
            self.assertEqual("medium", report["session"]["confirmed_thinking"])
            client.request.assert_any_call(
                "session/set_config_option", sessionId="test-session", configId="thinking", value="medium",
            )
            client.close.assert_called_once_with()

    def test_source_directories_usage_and_continuation_preserve_model_thinking_and_allow_expansion(self):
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
            extra_dir = root / "source three"
            extra_dir.mkdir()
            prompt = cwd / "prompt.txt"
            prompt.write_text("read-files " + json.dumps([str(path) for path in files]), encoding="utf-8")
            receipt = cwd / "receipt.json"
            resumed_receipt = cwd / "resumed.json"
            first = None
            for resume in (False, True):
                extra = ["--prompt-file", str(prompt),
                         "--result-file", str(resumed_receipt if resume else receipt)]
                dirs = [*sources, extra_dir] if resume else list(sources)
                for directory in dirs:
                    extra.extend(["--read-dir", str(directory)])
                if resume:
                    extra.extend(["--resume-result", str(receipt)])
                    files[0].write_text("追加后的完整实现", encoding="utf-8")
                else:
                    extra.extend(["--model", "provider/alt-model", "--thinking", "medium"])
                with patch.dict(omp.os.environ, {
                    "SACHA_OMP_MODEL": "changed-local-default" if resume else "",
                    "SACHA_OMP_THINKING": "low" if resume else "",
                }):
                    code, result, _ = self.invoke(cwd, *extra)
                saved = resumed_receipt if resume else receipt
                self.assertEqual(result, json.loads(saved.read_text(encoding="utf-8")))
                self.assertEqual((0, "completed", 0), (code, result["status"], result["process_exit_code"]))
                self.assertEqual([str(directory) for directory in dirs], result["invocation"]["read_dirs"])
                self.assertEqual([str(directory) for directory in dirs], result["session"]["read_dirs"])
                self.assertEqual("session/resume" if resume else "session/new", result["session_method"])
                self.assertEqual("provider/alt-model", result["session"]["confirmed_model"])
                self.assertEqual("medium", result["session"]["confirmed_thinking"])
                self.assertEqual(2120, result["usage"]["totalTokens"])
                self.assertEqual(2400, result["usage_updates"][0]["used"])
                self.assertEqual("\n".join(path.read_text(encoding="utf-8") for path in files), result["text"])
                if resume:
                    self.assertEqual(first["session"]["sessionId"], result["session"]["sessionId"])
                else:
                    first = result

    def test_result_file_precheck_and_save_failure_behavior(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            existing = cwd / "existing.json"
            existing.write_text("original", encoding="utf-8")
            code, result, launch = self.invoke(cwd, "--result-file", str(existing))
            self.assertEqual((4, "error", "not_sent"), (code, result["status"], result["turn_state"]))
            launch.assert_not_called()
            self.assertEqual("original", existing.read_text(encoding="utf-8"))

            target = cwd / "failed-save.json"
            err = io.StringIO()
            with contextlib.redirect_stderr(err), patch("os.link", side_effect=PermissionError("denied")):
                code, result, _ = self.invoke(cwd, "--result-file", str(target))
            self.assertEqual((4, "session_ready"), (code, result["status"]))
            self.assertFalse(target.exists())
            self.assertIn("Receipt save failed", err.getvalue())

    def test_trusted_extension_failure_and_unavailable_model_fail_before_prompt(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            prompt = cwd / "prompt.txt"
            prompt.write_text("check", encoding="utf-8")
            args = SimpleNamespace(cwd=cwd, agent="sacha-reviewer", prompt_file=prompt, resume_result=None,
                                   model="missing/model", thinking=None, timeout=30, read_dir=[])
            client = Mock()
            model_opt = {"id": "model", "category": "model", "type": "select", "currentValue": DEFAULT_MODEL,
                         "options": [{"value": DEFAULT_MODEL}]}
            client.request.side_effect = [
                {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}},
                {"sessionId": "test-session", "configOptions": [model_opt]},
            ]
            report = {"status": "error", "turn_state": "not_sent"}
            client.report = report
            with patch.object(omp, "launcher", return_value=["omp"]), \
                    patch.object(omp, "AcpClient", return_value=client):
                with self.assertRaisesRegex(omp.AcpError, "Unavailable ACP config selection"):
                    omp.run(args, report)
                client.prompt.assert_not_called()
                self.assertEqual("not_sent", report["turn_state"])
            client.close.assert_called_once_with()

            # Simulate OMP --trusted-extension load failure during session/new.
            args2 = SimpleNamespace(cwd=cwd, agent="sacha-reviewer", prompt_file=prompt, resume_result=None,
                                    model=None, thinking=None, timeout=30, read_dir=[])
            client2 = Mock()
            client2.request.side_effect = [
                {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}},
                omp.RemoteError("session/new", {"code": -32603, "message": "Trusted extension failed to load"}),
            ]
            report2 = {"status": "error", "turn_state": "not_sent"}
            client2.report = report2
            with patch.object(omp, "launcher", return_value=["omp"]), \
                    patch.object(omp, "AcpClient", return_value=client2):
                with self.assertRaisesRegex(omp.RemoteError, "Trusted extension failed to load"):
                    omp.run(args2, report2)
                client2.prompt.assert_not_called()
                self.assertEqual("not_sent", report2["turn_state"])
            client2.close.assert_called_once_with()

    def test_cleanly_cancelled_timeout_receipt_records_timing_and_can_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cwd = root / "stage"
            dir_a, dir_b = root / "src_a", root / "src_b"
            for directory in (cwd, dir_a, dir_b):
                directory.mkdir()
            wait_prompt = cwd / "wait.txt"
            wait_prompt.write_text("wait", encoding="utf-8")
            follow_prompt = cwd / "follow.txt"
            follow_prompt.write_text("continue review", encoding="utf-8")
            cancelled_receipt = cwd / "cancelled.json"
            resumed_receipt = cwd / "resumed.json"

            code, cancelled, _ = self.invoke(
                cwd, "--read-dir", str(dir_a), "--prompt-file", str(wait_prompt),
                "--result-file", str(cancelled_receipt), "--timeout", "0.25",
            )
            self.assertEqual((2, "incomplete", "terminal", "cancelled", "timeout", 0), (
                code, cancelled["status"], cancelled["turn_state"], cancelled["stop_reason"],
                cancelled["cancel_requested"], cancelled["process_exit_code"],
            ))
            timing = cancelled["timing"]
            self.assertGreaterEqual(timing["elapsed_seconds"], 0.2)
            self.assertIsNone(timing["first_update_seconds"])
            self.assertGreaterEqual(timing["max_silence_seconds"], 0.2)
            self.assertGreaterEqual(timing["last_silence_seconds"], 0.2)

            code2, resumed, _ = self.invoke(
                cwd, "--resume-result", str(cancelled_receipt),
                "--read-dir", str(dir_a), "--read-dir", str(dir_b),
                "--thinking", "medium", "--prompt-file", str(follow_prompt),
                "--result-file", str(resumed_receipt),
            )
            self.assertEqual((0, "completed", "session/resume", 0), (
                code2, resumed["status"], resumed["session_method"], resumed["process_exit_code"],
            ))
            self.assertEqual(cancelled["session"]["sessionId"], resumed["session"]["sessionId"])
            self.assertEqual("medium", resumed["session"]["confirmed_thinking"])
            self.assertEqual([str(dir_a), str(dir_b)], resumed["session"]["read_dirs"])
            self.assertEqual("omp reply: continue review", resumed["text"])
            self.assertIsNotNone(resumed["timing"]["first_update_seconds"])
            self.assertGreaterEqual(resumed["timing"]["elapsed_seconds"], 0.0)

    def test_unsettled_or_forced_incomplete_receipts_refuse_resume_and_default_timeout_is_600(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cwd = root / "stage"
            cwd.mkdir()
            base_session = {
                "runtime": "omp-acp", "cwd": str(cwd), "agent": "sacha-reviewer",
                "auth": "local-config", "sessionId": "fake-omp-session",
                "confirmed_model": DEFAULT_MODEL, "confirmed_thinking": DEFAULT_THINKING,
                "read_dirs": [],
            }
            bad_cases = [
                ("unknown-turn", {"status": "incomplete", "turn_state": "unknown", "process_exit_code": 0}),
                ("empty-end-turn", {"status": "incomplete", "turn_state": "terminal", "stop_reason": "end_turn", "process_exit_code": 0}),
                ("forced-shutdown", {"status": "incomplete", "turn_state": "terminal", "stop_reason": "cancelled", "forced_shutdown": True, "process_exit_code": 0}),
                ("nonzero-exit", {"status": "incomplete", "turn_state": "terminal", "stop_reason": "cancelled", "process_exit_code": 1}),
            ]
            for name, receipt_data in bad_cases:
                with self.subTest(case=name):
                    previous = cwd / f"{name}.json"
                    previous.write_text(json.dumps({**receipt_data, "session": base_session}), encoding="utf-8")
                    code, result, launch = self.invoke(cwd, "--resume-result", str(previous))
                    self.assertEqual((2, "not_sent"), (code, result["turn_state"]))
                    self.assertIn("settled session result", result["error"])
                    launch.assert_not_called()

            captured = {}
            def capture_run(parsed_args, report):
                captured["timeout"] = parsed_args.timeout
                report["status"] = "session_ready"
            with patch.object(omp, "run", side_effect=capture_run):
                code, result, _ = self.invoke(cwd)
            self.assertEqual((0, "session_ready", 600), (code, result["status"], captured["timeout"]))


if __name__ == "__main__":
    if "--fake-omp" in sys.argv:
        fake_omp_acp()
    else:
        unittest.main()
