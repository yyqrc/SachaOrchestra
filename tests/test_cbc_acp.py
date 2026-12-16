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


SCRIPT = Path(__file__).resolve().parents[1] / "plugins/sacha-orchestra/scripts/cbc_acp.py"
SPEC = importlib.util.spec_from_file_location("sacha_cbc_acp", SCRIPT)
assert SPEC and SPEC.loader
cbc = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
    SPEC.loader.exec_module(cbc)

DEFAULT_MODEL = "test-default-model"


class CodeBuddyDispatchTests(unittest.TestCase):
    def setUp(self):
        config_dir = tempfile.TemporaryDirectory()
        self.addCleanup(config_dir.cleanup)
        self.user_home = Path(config_dir.name).resolve()
        self.codex_home = self.user_home / ".codex"
        self.codex_home.mkdir()
        self.config = self.user_home / ".sacha" / "cbc.json"
        self.config.parent.mkdir()
        self.enterContext(patch.object(Path, "home", return_value=self.user_home))
        self.enterContext(patch.dict(cbc.os.environ, {
            "SACHA_TEST_SESSION_DIR": str(self.user_home),
            "CODEX_HOME": str(self.codex_home), "SACHA_CBC_CONFIG": "",
            "SACHA_CBC_MODEL": DEFAULT_MODEL, "SACHA_CBC_THINKING": "", "SACHA_CBC_ENTRY": "",
            "GEMINI_API_KEY": "synthetic-parent-gemini-key",
        }))

    def invoke(self, cwd, *extra, client_module=cbc):
        argv = [client_module.__file__, "--cwd", str(cwd), "--agent", "sacha-reviewer", *extra]
        out = io.StringIO()
        fake = Path(__file__).with_name("test_agy_acp.py")
        command = [sys.executable, "-B", str(fake), "--fake-agent"]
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

    def test_source_and_cache_share_user_level_config(self):
        plugin = SCRIPT.parents[1]
        cache = self.codex_home / "plugins" / "cache" / plugin.name
        shutil.copytree(plugin, cache, ignore=shutil.ignore_patterns("adapters", "__pycache__"))
        cached_script = cache / SCRIPT.relative_to(plugin)
        result = subprocess.run(
            [sys.executable, "-E", "-B", str(cached_script), "--help"], cwd=self.codex_home,
            capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("--resume-result", result.stdout)
        cached_spec = importlib.util.spec_from_file_location("cached_cbc_acp", cached_script)
        cached_cbc = importlib.util.module_from_spec(cached_spec)
        cached_spec.loader.exec_module(cached_cbc)

        content = b'{"model": "shared-model"}'
        self.config.write_bytes(content)
        expected_files = {path.relative_to(cache) for path in cache.rglob("*") if path.is_file()}
        with patch.dict(cbc.os.environ, {"SACHA_CBC_MODEL": ""}):
            for index, module in enumerate((cbc, cached_cbc)):
                cwd = self.codex_home / f"session-{index}"
                cwd.mkdir()
                code, result, _ = self.invoke(cwd, client_module=module)
                self.assertEqual((0, "session_ready", "shared-model"), (
                    code, result["status"], result["session"]["confirmed_model"],
                ))
        self.assertEqual(content, self.config.read_bytes())
        self.assertEqual(expected_files, {path.relative_to(cache) for path in cache.rglob("*") if path.is_file()})

    def test_sacha_home_config_ignores_legacy_codex_home_and_supports_override(self):
        legacy = self.codex_home / "sacha-cbc.json"
        legacy.write_text('{"model": "home-model"}', encoding="utf-8")
        override = self.user_home / "private config.json"
        override.write_text('{"model": "override-model"}', encoding="utf-8")
        cwd = self.user_home / "session"
        cwd.mkdir()

        # Legacy ~/.codex/sacha-cbc.json must NOT be read.
        with patch.dict(cbc.os.environ, {"SACHA_CBC_MODEL": ""}):
            code, result, launch = self.invoke(cwd)
            self.assertEqual((2, "not_sent"), (code, result["turn_state"]))
            self.assertIn("~/.sacha/cbc.json", result["error"])
            launch.assert_not_called()

        # Host-neutral ~/.sacha/cbc.json and SACHA_CBC_CONFIG override work independently of CODEX_HOME.
        self.config.write_text('{"model": "home-model"}', encoding="utf-8")
        with patch.dict(cbc.os.environ, {"CODEX_HOME": "", "SACHA_CBC_MODEL": ""}):
            for location, model in (("", "home-model"), (str(override), "override-model")):
                with patch.dict(cbc.os.environ, {"SACHA_CBC_CONFIG": location}):
                    code, result, _ = self.invoke(cwd)
                self.assertEqual((0, model), (code, result["session"]["confirmed_model"]))
                self.assertNotIn(override.name, json.dumps(result))

    def test_invalid_config_override_fails_without_launch_or_fallback(self):
        self.config.write_text('{"model": "fallback-model"}', encoding="utf-8")
        cwd = self.codex_home / "session"
        cwd.mkdir()
        for location, error in (("relative.json", "absolute path"),
                                (str(self.codex_home / "missing.json"), "existing file")):
            with self.subTest(location=location), patch.dict(cbc.os.environ, {"SACHA_CBC_CONFIG": location}):
                code, result, launch = self.invoke(cwd)
                self.assertEqual((2, "not_sent"), (code, result["turn_state"]))
                self.assertIn(error, result["error"])
                self.assertNotIn(Path(location).name, result["error"])
                launch.assert_not_called()
        self.assertFalse((cwd / ".codebuddy").exists())

    def test_missing_model_fails_before_launch_or_role_creation(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.dict(cbc.os.environ, {"SACHA_CBC_MODEL": ""}):
            cwd = Path(temp).resolve()
            code, result, launch = self.invoke(cwd)
            self.assertEqual((2, "error", "not_sent"), (code, result["status"], result["turn_state"]))
            self.assertIn("--model", result["error"])
            self.assertIn("SACHA_CBC_MODEL", result["error"])
            launch.assert_not_called()
            self.assertFalse((cwd / ".codebuddy").exists())

    def test_model_and_entry_overrides_use_cli_then_environment_then_private_config(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            file_entry = str(root / "file-entry.js")
            env_entry = str(root / "env-entry.js")
            self.config.write_text(json.dumps({"model": "file-model", "entry": file_entry}), encoding="utf-8")
            for index, (explicit, env_model, selected, entry) in enumerate((
                (None, "", "file-model", file_entry),
                (None, "env-model", "env-model", env_entry),
                ("explicit-model", "env-model", "explicit-model", env_entry),
            )):
                with self.subTest(selected=selected):
                    cwd = root / str(index)
                    cwd.mkdir()
                    extra = ["--model", explicit] if explicit is not None else []
                    with patch.dict(cbc.os.environ, {
                        "SACHA_CBC_MODEL": env_model,
                        "SACHA_CBC_ENTRY": env_entry if env_model else "",
                    }):
                        code, result, launch = self.invoke(cwd, *extra)
                    self.assertEqual((0, "session_ready"), (code, result["status"]), result)
                    self.assertEqual(selected, result["session"]["confirmed_model"])
                    launch.assert_called_once_with(entry)
                    receipt = json.dumps(result)
                    self.assertNotIn(str(self.config), receipt)
                    self.assertNotIn(file_entry, receipt)
                    self.assertNotIn(env_entry, receipt)
                    if explicit:
                        self.assertNotIn("file-model", receipt)
                        self.assertNotIn("env-model", receipt)

    def test_private_config_errors_do_not_disclose_contents_or_start_agent(self):
        secret = "synthetic-private-value"
        cases = (
            '{"model": "' + secret,
            json.dumps({"model": "test-model", "api_key": secret}),
            json.dumps({"model": [secret]}),
            json.dumps({"model": ""}),
        )
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            for index, content in enumerate(cases):
                with self.subTest(case=index):
                    self.config.write_text(content, encoding="utf-8")
                    target = cwd / f"receipt-{index}.json"
                    code, result, launch = self.invoke(cwd, "--result-file", str(target))
                    self.assertEqual((2, "error", "not_sent"), (code, result["status"], result["turn_state"]))
                    self.assertEqual(result, json.loads(target.read_text(encoding="utf-8")))
                    self.assertNotIn(secret, target.read_text(encoding="utf-8"))
                    self.assertNotIn(str(self.config), json.dumps(result))
                    launch.assert_not_called()
                    self.assertFalse((cwd / ".codebuddy").exists())

    def test_incomplete_resume_model_does_not_silently_use_local_default(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            previous = cwd / "previous.json"
            previous.write_text(json.dumps({
                "status": "session_ready", "process_exit_code": 0,
                "session": {"runtime": "cbc-acp", "cwd": str(cwd), "agent": "sacha-reviewer",
                            "auth": "cached-login", "sessionId": "test-session"},
            }), encoding="utf-8")
            code, result, launch = self.invoke(cwd, "--resume-result", str(previous))
            self.assertEqual(2, code)
            self.assertIn("confirmed CodeBuddy model", result["error"])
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

    @unittest.skipUnless(os.name == "nt", "Windows executable discovery")
    def test_windows_path_discovery_ignores_cwd_and_relative_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            work, trusted = root / "work", root / "trusted"
            work.mkdir()
            trusted.mkdir()
            for name in ("codebuddy.exe", "codebuddy.cmd", "node.exe"):
                (work / name).touch()
            (trusted / "codebuddy.exe").touch()
            (trusted / "node.exe").touch()
            approved = root / "approved"
            approved.mkdir()
            script = approved / "entry.cjs"
            script.touch()
            previous = Path.cwd()
            try:
                os.chdir(work)
                with patch.dict(os.environ, {"PATH": f";.;relative;{trusted}"}):
                    self.assertEqual([str(trusted / "codebuddy.exe")], cbc.launcher())
                    argv = cbc.launcher(str(script))
                    self.assertTrue(Path(argv[0]).samefile(trusted / "node.exe"))
                    self.assertEqual([str(script)], argv[1:])
                with patch.dict(os.environ, {"PATH": ";.;relative"}):
                    with self.assertRaisesRegex(FileNotFoundError, "not found on PATH"):
                        cbc.launcher()
                    with self.assertRaisesRegex(cbc.AcpError, "Node.js"):
                        cbc.launcher(str(script))
            finally:
                os.chdir(previous)

    def test_windows_npm_shims_resolve_without_a_package_scope_or_shell(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            script = root / "any-package" / "bin" / "main.js"
            script.parent.mkdir(parents=True)
            script.write_text("// test fixture", encoding="utf-8")
            shim = root / "codebuddy.cmd"
            node = root / "node.exe"
            for prefix in ("%dp0%", "%~dp0"):
                for bundled in (False, True):
                    with self.subTest(prefix=prefix, bundled=bundled):
                        shim.write_text(f'@"node" "{prefix}\\any-package\\bin\\main.js" %*\n', encoding="utf-8")
                        if bundled:
                            node.touch()
                        elif node.exists():
                            node.unlink()
                        node_command = str(node) if bundled else "node-from-path"
                        with patch.object(cbc, "os", SimpleNamespace(name="nt")), \
                                patch.object(cbc, "find_program", side_effect=lambda *names: {
                                    "codebuddy": str(shim), "node.exe": "node-from-path",
                                }.get(names[0])) as lookup:
                            self.assertEqual([node_command, str(script)], cbc.launcher())
                            if bundled:
                                lookup.assert_called_once_with("codebuddy", "codebuddy.exe", "codebuddy.cmd")
                            else:
                                self.assertEqual(2, lookup.call_count)
                                lookup.assert_called_with("node.exe", "node")

    def test_launcher_accepts_explicit_native_or_node_entry_and_rejects_unknown_shims(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            native, script, shim = (root / name for name in ("cbc.exe", "entry.cjs", "custom.cmd"))
            native.touch()
            script.touch()
            with patch.object(cbc, "os", SimpleNamespace(name="nt")), \
                    patch.object(cbc, "find_program", return_value="node-from-path"):
                self.assertEqual([str(native)], cbc.launcher(str(native)))
                self.assertEqual(["node-from-path", str(script)], cbc.launcher(str(script)))
                with self.assertRaisesRegex(cbc.AcpError, "absolute"):
                    cbc.launcher("relative-entry.cjs")
                for body in ('@echo custom script\n',
                             '@node "%dp0%\\one.js" %*\n@node "%dp0%\\two.js" %*\n'):
                    shim.write_text(body, encoding="utf-8")
                    with self.assertRaisesRegex(cbc.AcpError, "SACHA_CBC_ENTRY"):
                        cbc.launcher(str(shim))
            with patch.object(cbc, "find_program", return_value=None), \
                    self.assertRaisesRegex(cbc.AcpError, "Node.js"):
                cbc.launcher(str(script))

    def test_windows_npm_shim_supports_extensionless_node_shebang_and_rejects_non_node(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            bin_dir = root / "pkg" / "bin"
            bin_dir.mkdir(parents=True)
            node_bin = bin_dir / "codebuddy"
            node_bin.write_text("#!/usr/bin/env node\nconsole.log('ok');\n", encoding="utf-8")
            plain_bin = bin_dir / "not-node"
            plain_bin.write_text("#!/bin/sh\necho nope\n", encoding="utf-8")
            tricky_bin = bin_dir / "python-with-node-arg"
            tricky_bin.write_text("#!/usr/bin/env python3 node\nprint('nope')\n", encoding="utf-8")
            shim = root / "codebuddy.cmd"
            with patch.object(cbc, "os", SimpleNamespace(name="nt")), \
                    patch.object(cbc, "find_program", return_value="node-from-path"):
                shim.write_text('@"%_prog%" "%dp0%\\pkg\\bin\\codebuddy" %*\n', encoding="utf-8")
                self.assertEqual(["node-from-path", str(node_bin)], cbc.launcher(str(shim)))
                for bad_name in ("not-node", "python-with-node-arg"):
                    shim.write_text(f'@"%_prog%" "%dp0%\\pkg\\bin\\{bad_name}" %*\n', encoding="utf-8")
                    with self.assertRaisesRegex(cbc.AcpError, "SACHA_CBC_ENTRY"):
                        cbc.launcher(str(shim))

    def test_plain_cwd_preserves_existing_role_across_handshake_and_resume(self):
        root = self.user_home / "plain"
        role = root / ".codebuddy/agents/sacha-reviewer.md"
        role.parent.mkdir(parents=True)
        role.write_bytes(b"existing role")
        receipt = self.user_home / "handshake.json"
        code, first, _ = self.invoke(root, "--result-file", str(receipt))
        self.assertEqual((0, "session_ready"), (code, first["status"]))
        self.assertEqual(b"existing role", role.read_bytes())
        prompt = self.user_home / "read.txt"
        prompt.write_text("read-files " + json.dumps([str(role)]), encoding="utf-8")
        code, resumed, _ = self.invoke(root, "--resume-result", str(receipt), "--prompt-file", str(prompt))
        self.assertEqual(0, code, resumed)
        self.assertEqual(first["session"], resumed["session"])
        self.assertEqual("existing role", resumed["text"])
        self.assertEqual("unverified", resumed["readonly_check"])
        self.assertEqual([role], [path for path in root.rglob("*") if path.is_file()])
        self.assertEqual(b"existing role", role.read_bytes())

    def test_git_repo_cwd_stages_role_outside_repo_without_polluting_worktree(self):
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
            self.assertFalse((repo / ".codebuddy").exists())
            self.assertEqual([], result["readonly_violations"])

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
                        patch.dict(cbc.os.environ, {"SACHA_CBC_MODEL": "changed-local-default" if resume else DEFAULT_MODEL}), \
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
                ("cli", DEFAULT_MODEL, "did not confirm the selected role"),
                (role, "another-model", "Unavailable ACP config selection"),
                (role, DEFAULT_MODEL, None),
            ):
                with self.subTest(current_role=current_role, offered_model=offered_model):
                    client = Mock()
                    model = {"id": "model", "type": "select", "currentValue": offered_model,
                             "options": [{"value": offered_model}]}
                    effort = {"id": "thought_level", "type": "select", "currentValue": "low",
                              "options": [{"value": "low"}, {"value": "medium"}, {"value": "high"}]}
                    client.request.side_effect = [
                        {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True}},
                        {"agents": [{"name": role}]},
                        {"sessionId": "test-session", "currentAgentName": current_role, "configOptions": [model, effort]},
                        {"configOptions": [model, {**effort, "currentValue": "medium"}]},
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
                                                              configId="thought_level", value="medium")
                            client.prompt.assert_called_once_with("Synthetic review input", 30)
                            self.assertEqual(report["session"]["confirmed_model"], DEFAULT_MODEL)
                    client.close.assert_called_once_with(accept_termination=True)

    def test_continuation_reuses_the_confirmed_nondefault_model_after_forced_shutdown(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            role = "sacha-reviewer"
            previous_model = "test-resumed-model"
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
                      "options": [{"value": previous_model}, {"value": DEFAULT_MODEL}]}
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
                argv, role_root = start.call_args.args[:2]
                self.assertNotEqual(cwd, role_root)
                self.assertFalse(role_root.exists())
                self.assertEqual(str(cwd), argv[argv.index("--add-dir") + 1])
                client.request.assert_any_call("session/load", cwd=str(role_root), mcpServers=[], sessionId=session_id)
                self.assertEqual(client.request.call_count, 3)

                receipt.write_text(json.dumps({**prior, "process_exit_code": None}), encoding="utf-8")
                with self.assertRaisesRegex(cbc.AcpError, "matching settled session"):
                    cbc.run(args, report)
                start.assert_called_once()

    def test_thinking_precedence_defaults_medium_for_explicit_model_and_preserves_on_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            cwd = root / "stage"
            cwd.mkdir()
            # Explicit --model without --thinking defaults to medium for a new session.
            code, explicit_default, _ = self.invoke(cwd, "--model", "explicit-model")
            self.assertEqual((0, "session_ready", "explicit-model", "medium"), (
                code, explicit_default["status"], explicit_default["session"]["confirmed_model"],
                explicit_default["session"]["confirmed_thinking"],
            ))

            # Precedence: CLI --thinking > SACHA_CBC_THINKING > ~/.sacha/cbc.json thinking.
            self.config.write_text(json.dumps({"model": "file-model", "thinking": "low"}), encoding="utf-8")
            for index, (cli_t, env_t, expected_t) in enumerate((
                (None, "", "low"),
                (None, "medium", "medium"),
                ("max", "medium", "max"),
            )):
                with self.subTest(expected=expected_t):
                    sub_cwd = root / f"case-{index}"
                    sub_cwd.mkdir()
                    extra = ["--thinking", cli_t] if cli_t is not None else []
                    with patch.dict(cbc.os.environ, {"SACHA_CBC_MODEL": "", "SACHA_CBC_THINKING": env_t}):
                        code, res, _ = self.invoke(sub_cwd, *extra)
                    self.assertEqual((0, "session_ready", expected_t), (
                        code, res["status"], res["session"]["confirmed_thinking"],
                    ))

            # Continuation reuses confirmed_thinking from prior receipt and allows explicit --thinking override.
            receipt = root / "first.json"
            with patch.dict(cbc.os.environ, {"SACHA_CBC_MODEL": "", "SACHA_CBC_THINKING": ""}):
                code1, first, _ = self.invoke(cwd, "--thinking", "medium", "--result-file", str(receipt))
                self.assertEqual((0, "medium"), (code1, first["session"]["confirmed_thinking"]))
                code2, resumed, _ = self.invoke(cwd, "--resume-result", str(receipt))
                self.assertEqual((0, "session/resume", "medium"), (
                    code2, resumed["session_method"], resumed["session"]["confirmed_thinking"],
                ))
                code3, overridden, _ = self.invoke(cwd, "--resume-result", str(receipt), "--thinking", "low")
                self.assertEqual((0, "session/resume", "low"), (
                    code3, overridden["session_method"], overridden["session"]["confirmed_thinking"],
                ))

            # Blank --thinking fails closed before launching CLI.
            code_bad, bad, launch = self.invoke(cwd, "--thinking", "   ")
            self.assertEqual((2, "not_sent"), (code_bad, bad["turn_state"]))
            self.assertIn("--thinking", bad["error"])
            launch.assert_not_called()

    def test_prepare_role_writes_role_definition_idempotently(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            cbc.prepare_role(cwd, "sacha-explorer")
            cbc.prepare_role(cwd, "sacha-explorer")
            cbc.prepare_role(cwd, "sacha-reviewer")
            explorer_role = cwd / ".codebuddy" / "agents" / "sacha-explorer.md"
            reviewer_role = cwd / ".codebuddy" / "agents" / "sacha-reviewer.md"
            self.assertTrue(explorer_role.is_file())
            self.assertTrue(reviewer_role.is_file())
            for role_file in (explorer_role, reviewer_role):
                text = role_file.read_text(encoding="utf-8")
                self.assertIn("/tmp/*", text)
                self.assertIn("已内联完整 diff", text)

    def test_wrapup_budget_scales_default_for_high_effort_thinking_and_honors_override(self):
        # Default 90s for low/medium/unspecified, capped by max(30, timeout * 0.25).
        for level in (None, "low", "medium", "enabled"):
            with self.subTest(level=level):
                self.assertEqual(90.0, cbc.resolve_wrapup_budget(600.0, None, level))
                self.assertEqual(90.0, cbc.resolve_wrapup_budget(420.0, None, level))
                self.assertEqual(50.0, cbc.resolve_wrapup_budget(200.0, None, level))
                self.assertEqual(0.0, cbc.resolve_wrapup_budget(119.0, None, level))

        # Expanded 180s default for high/xhigh/max, capped safely by max(30, timeout * 0.40).
        for level in ("high", "xhigh", "max", "HIGH"):
            with self.subTest(level=level):
                self.assertEqual(180.0, cbc.resolve_wrapup_budget(600.0, None, level))
                self.assertEqual(168.0, cbc.resolve_wrapup_budget(420.0, None, level))
                self.assertEqual(80.0, cbc.resolve_wrapup_budget(200.0, None, level))
                self.assertEqual(48.0, cbc.resolve_wrapup_budget(120.0, None, level))
                self.assertEqual(0.0, cbc.resolve_wrapup_budget(119.0, None, level))

        # Explicit --wrapup-timeout overrides the default (including 0 to disable).
        self.assertEqual(0.0, cbc.resolve_wrapup_budget(600.0, 0.0, "high"))
        self.assertEqual(60.0, cbc.resolve_wrapup_budget(600.0, 60.0, "high"))
        self.assertEqual(100.0, cbc.resolve_wrapup_budget(420.0, 100.0, "xhigh"))
        self.assertEqual(120.0, cbc.resolve_wrapup_budget(600.0, 120.0, "medium"))

    def test_session_load_preserves_role_staging_dir_and_reselects_via_set_agent_when_blank(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            prompt_file = cwd / "prompt.md"
            prompt_file.write_text("Review changes", encoding="utf-8")
            model = {"id": "model", "type": "select", "category": "model", "currentValue": DEFAULT_MODEL,
                     "options": [{"value": DEFAULT_MODEL}]}
            effort = {"id": "thought_level", "type": "select", "category": "thought_level",
                      "currentValue": "high", "options": [{"value": "medium"}, {"value": "high"}]}
            agent_cli = {"id": "agent", "type": "select", "category": "agent", "currentValue": "cli",
                         "options": [{"value": "cli"}, {"value": "sacha-reviewer"}]}
            agent_reviewer = {**agent_cli, "currentValue": "sacha-reviewer"}

            # 1. Verify cross-process role_token reuse & legacy ~/.codebuddy/projects recovery so
            # CodeBuddy LocalJsonlSessionStore resolves the exact original projectKey on session/load.
            temp_base = Path(tempfile.gettempdir()).resolve()
            legacy_token = "sacha-cbc-role-legacy99"
            legacy_project_dir = (
                self.user_home / ".codebuddy" / "projects"
                / cbc._codebuddy_project_key(temp_base / legacy_token)
            )
            legacy_project_dir.mkdir(parents=True)
            (legacy_project_dir / "legacy-sid.jsonl").write_text('{"type":"session-meta"}\n' * 10, encoding="utf-8")
            stub_project_dir = (
                self.user_home / ".codebuddy" / "projects"
                / cbc._codebuddy_project_key(temp_base / "sacha-cbc-role-stub00")
            )
            stub_project_dir.mkdir(parents=True)
            (stub_project_dir / "legacy-sid.jsonl").write_text("{}", encoding="utf-8")
            with cbc.managed_role_root({"session": {"sessionId": "legacy-sid"}}) as recovered_root:
                self.assertEqual(legacy_token, recovered_root.name)
                self.assertTrue(recovered_root.is_dir())
            self.assertFalse(recovered_root.exists())

            with cbc.managed_role_root({"invocation": {"role_token": "sacha-cbc-role-saved88"}}) as saved_root:
                self.assertEqual("sacha-cbc-role-saved88", saved_root.name)
                self.assertTrue(saved_root.is_dir())
            self.assertFalse(saved_root.exists())

            # 2. Verify blank session/load fallback calls session/set_agent (not set_config_option).
            client1, client2 = Mock(), Mock()
            clients = [client1, client2]
            prompt_calls = []
            seen_role_roots = []

            def make_client(argv, role_root_arg, *_a, **_kw):
                seen_role_roots.append(role_root_arg)
                report_obj = _a[1]
                c = clients.pop(0)
                c.report = report_obj
                if c is client1:
                    c.request.side_effect = [
                        {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True, "loadSession": True}},
                        {"agents": [{"name": "sacha-reviewer"}]},
                        {"sessionId": "load-session", "currentAgentName": "sacha-reviewer",
                         "configOptions": [model, effort, agent_reviewer]},
                    ]
                    c.prompt.side_effect = lambda text, timeout, r=report_obj: (
                        prompt_calls.append((1, text, timeout)),
                        r.update(status="incomplete", turn_state="terminal", stop_reason="cancelled",
                                 cancel_requested="timeout", text="", timing={"elapsed_seconds": timeout}),
                    )
                else:
                    c.request.side_effect = [
                        {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True, "loadSession": True}},
                        {"agents": [{"name": "sacha-reviewer"}]},
                        {"sessionId": "load-session", "currentAgentName": "cli", "sessionBlank": True,
                         "configOptions": [model, effort, agent_cli]},
                        {"agentName": "sacha-reviewer", "sessionBlank": True},
                    ]
                    c.prompt.side_effect = lambda text, timeout, r=report_obj: (
                        prompt_calls.append((2, text, timeout)),
                        r.update(status="completed", turn_state="terminal", stop_reason="end_turn",
                                 text="Wrapped up via session/load.", timing={"elapsed_seconds": 9.0}),
                    )
                return c

            argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                    "--thinking", "high", "--timeout", "420", "--prompt-file", str(prompt_file)]
            out = io.StringIO()
            with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                    patch.object(cbc, "launcher", return_value=["codebuddy"]), \
                    patch.object(cbc, "AcpClient", side_effect=make_client):
                code = cbc.main()
            result = json.loads(out.getvalue())
            self.assertEqual((0, "completed", "session/load", "sacha-reviewer", True), (
                code, result["status"], result["session_method"],
                result["session"]["confirmed_agent"], result["wrapup_triggered"],
            ))
            self.assertEqual(seen_role_roots[0], seen_role_roots[1])
            self.assertEqual(seen_role_roots[0].name, result["invocation"]["role_token"])
            client2.request.assert_any_call(
                "session/set_agent", sessionId="load-session", agentName="sacha-reviewer",
            )
            self.assertEqual((1, "Review changes", 252.0), prompt_calls[0])
            self.assertEqual((2, cbc.CBC_WRAPUP_PROMPT, 168.0), prompt_calls[1])

    def test_high_effort_soft_timeout_uses_expanded_default_wrapup_via_cli_and_forbids_tools(self):
        self.assertIn("严禁再调用任何工具", cbc.CBC_WRAPUP_PROMPT)
        self.assertIn("裁决", cbc.CBC_WRAPUP_PROMPT)
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            prompt_file = cwd / "prompt.md"
            prompt_file.write_text("Review changes", encoding="utf-8")
            model = {"id": "model", "type": "select", "currentValue": DEFAULT_MODEL,
                     "options": [{"value": DEFAULT_MODEL}]}
            effort = {"id": "thought_level", "type": "select", "currentValue": "medium",
                      "options": [{"value": "low"}, {"value": "medium"}, {"value": "high"},
                                  {"value": "xhigh"}, {"value": "max"}]}

            for cli_extra, expected_explore, expected_wrapup in (
                (["--thinking", "medium", "--timeout", "600"], 510.0, 90.0),
                (["--thinking", "high", "--timeout", "600"], 420.0, 180.0),
                (["--thinking", "high", "--timeout", "420"], 252.0, 168.0),
                (["--thinking", "xhigh", "--timeout", "600"], 420.0, 180.0),
                (["--thinking", "max", "--timeout", "600"], 420.0, 180.0),
                (["--thinking", "high", "--timeout", "420", "--wrapup-timeout", "75"], 345.0, 75.0),
            ):
                with self.subTest(cli_extra=cli_extra):
                    chosen_thinking = cli_extra[cli_extra.index("--thinking") + 1]
                    confirmed_effort = {**effort, "currentValue": chosen_thinking}
                    client1, client2 = Mock(), Mock()
                    clients = [client1, client2]
                    prompt_calls = []

                    def make_client(argv, *_a, report_ref=None, **_kw):
                        # AcpClient(argv, role_root, env, report)
                        report_obj = _a[2]
                        c = clients.pop(0)
                        c.report = report_obj
                        if c is client1:
                            c.request.side_effect = [
                                {"protocolVersion": 1, "agentCapabilities": {
                                    "mainAgentSupport": True, "sessionCapabilities": {"resume": {}},
                                }},
                                {"agents": [{"name": "sacha-reviewer"}]},
                                {"sessionId": "test-session", "currentAgentName": "sacha-reviewer",
                                 "configOptions": [model, effort]},
                                {"configOptions": [model, confirmed_effort]},
                            ]
                            c.prompt.side_effect = lambda text, timeout, r=report_obj: (
                                prompt_calls.append((1, text, timeout)),
                                r.update(status="incomplete", turn_state="terminal", stop_reason="cancelled",
                                         cancel_requested="timeout", text="", timing={"elapsed_seconds": timeout}),
                            )
                        else:
                            c.request.side_effect = [
                                {"protocolVersion": 1, "agentCapabilities": {
                                    "mainAgentSupport": True, "sessionCapabilities": {"resume": {}},
                                }},
                                {"agents": [{"name": "sacha-reviewer"}]},
                                {"currentAgentName": "sacha-reviewer",
                                 "configOptions": [model, confirmed_effort]},
                            ]
                            c.prompt.side_effect = lambda text, timeout, r=report_obj: (
                                prompt_calls.append((2, text, timeout)),
                                r.update(status="completed", turn_state="terminal", stop_reason="end_turn",
                                         text="Structured verdict: Accepted", timing={"elapsed_seconds": 12.0}),
                            )
                        return c

                    argv = [str(SCRIPT), "--cwd", str(cwd), "--agent", "sacha-reviewer",
                            "--prompt-file", str(prompt_file), *cli_extra]
                    out = io.StringIO()
                    with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                            patch.object(cbc, "launcher", return_value=["codebuddy"]), \
                            patch.object(cbc, "AcpClient", side_effect=make_client):
                        code = cbc.main()
                    result = json.loads(out.getvalue())
                    self.assertEqual((0, "completed", True), (
                        code, result["status"], result["wrapup_triggered"],
                    ))
                    self.assertEqual((1, "Review changes", expected_explore), prompt_calls[0])
                    self.assertEqual((2, cbc.CBC_WRAPUP_PROMPT, expected_wrapup), prompt_calls[1])

    def test_soft_timeout_triggers_in_session_wrapup(self):
        with tempfile.TemporaryDirectory() as temp:
            cwd = Path(temp).resolve()
            prompt_file = cwd / "prompt.md"
            prompt_file.write_text("Review changes", encoding="utf-8")
            args = SimpleNamespace(
                cwd=cwd, read_dir=[], agent="sacha-reviewer", prompt_file=prompt_file,
                resume_result=None, result_file=None, model=None, thinking=None,
                timeout=200.0, wrapup_timeout=90.0,
            )
            model = {"id": "model", "type": "select", "currentValue": DEFAULT_MODEL,
                     "options": [{"value": DEFAULT_MODEL}]}
            effort = {"id": "thought_level", "type": "select", "currentValue": "medium",
                      "options": [{"value": "low"}, {"value": "medium"}, {"value": "high"}]}
            report = {"status": "error", "turn_state": "not_sent"}

            client1 = Mock()
            client1.report = report
            client1.request.side_effect = [
                {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True, "sessionCapabilities": {"resume": {}}}},
                {"agents": [{"name": "sacha-reviewer"}]},
                {"sessionId": "test-session", "currentAgentName": "sacha-reviewer", "configOptions": [model, effort]},
            ]
            client2 = Mock()
            client2.report = report
            client2.request.side_effect = [
                {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True, "sessionCapabilities": {"resume": {}}}},
                {"agents": [{"name": "sacha-reviewer"}]},
                {"currentAgentName": "sacha-reviewer", "configOptions": [model, effort]},
            ]

            prompt_calls = []
            def fake_prompt1(text, timeout):
                prompt_calls.append((1, text, timeout))
                report.update(
                    status="incomplete", turn_state="terminal", stop_reason="cancelled",
                    cancel_requested="timeout", text="", timing={"elapsed_seconds": 150.0},
                )

            def fake_prompt2(text, timeout):
                prompt_calls.append((2, text, timeout))
                report.update(
                    status="completed", turn_state="terminal", stop_reason="end_turn",
                    text="Final wrapped-up review.", timing={"elapsed_seconds": 18.5},
                )

            client1.prompt.side_effect = fake_prompt1
            client2.prompt.side_effect = fake_prompt2
            spawn_argvs = []
            def make_client(argv, *_a, **_kw):
                spawn_argvs.append(argv)
                return client1 if len(spawn_argvs) == 1 else client2

            with patch.object(cbc, "launcher", return_value=["codebuddy"]), \
                    patch.object(cbc, "AcpClient", side_effect=make_client):
                cbc.run(args, report)

            self.assertEqual(2, len(spawn_argvs))
            self.assertEqual(spawn_argvs[0], spawn_argvs[1])
            self.assertEqual((1, "Review changes", 150.0), prompt_calls[0])
            self.assertEqual((2, cbc.CBC_WRAPUP_PROMPT, 50.0), prompt_calls[1])
            client1.close.assert_called_once_with(accept_termination=True)
            client2.close.assert_called_once_with(accept_termination=True)
            self.assertEqual("completed", report["status"])
            self.assertTrue(report["wrapup_triggered"])
            self.assertEqual("Final wrapped-up review.", report["text"])
            self.assertEqual(168.5, report["timing"]["elapsed_seconds"])
