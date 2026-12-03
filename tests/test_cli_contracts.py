"""Real, offline subprocess contracts for CLI discovery and read-only wrappers."""

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sacha-orchestra"
sys.path.insert(0, str(PLUGIN / "scripts"))
try:
    from acp_common import find_program, npm_shim_entry
    from omp_acp import launcher as omp_launcher
finally:
    del sys.path[0]

CODEX = PLUGIN / "adapters/antigravity/scripts/codex_exec.py"
QUEUE = CODEX.with_name("codex_queue.py")
AGY = PLUGIN / "adapters/codex/scripts/agy_acp.py"
OMP = PLUGIN / "scripts/omp_acp.py"
CBC = PLUGIN / "scripts/cbc_acp.py"
THREAD = "01ab8000-1000-7000-8000-100000000001"
KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
        "CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN")

FAKE = r'''
import json, os, subprocess, sys, time
from pathlib import Path
root = Path(os.environ["CONTRACT_ROOT"])
mode = os.environ["CONTRACT_MODE"]
args = sys.argv[1:]
(root / "call.json").write_text(json.dumps({"argv": args, "pid": os.getpid(),
    "allowed_roots": os.environ.get("SACHA_OMP_ALLOWED_ROOTS"),
    "keys": [key for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "GEMINI_API_KEY",
                            "CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN",
                            "SACHA_OMP_MODEL", "SACHA_OMP_THINKING", "SACHA_OMP_ENTRY", "SACHA_OMP_CONFIG")
             if key in os.environ]}), encoding="utf-8")
if mode == "queue":
    prompt = args[args.index("--message") + 1]
    records = [
        {"type": "response_item", "payload": {"type": "message", "role": "user",
         "content": [{"type": "input_text", "text": prompt}],
         "internal_chat_message_metadata_passthrough": {"turn_id": "contract-turn"}}},
        {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "contract-turn",
         "last_agent_message": "offline queue result"}},
    ]
    with Path(os.environ["CONTRACT_ROLLOUT"]).open("a", encoding="utf-8") as stream:
        for record in records:
            print(json.dumps(record), file=stream)
    print("Queued message contract-message for thread " + os.environ["CONTRACT_THREAD"] + ".")
elif mode.startswith("codex"):
    prompt = sys.stdin.read()
    print(json.dumps({"type": "thread.started", "thread_id": os.environ["CONTRACT_THREAD"]}), flush=True)
    if mode == "codex-hang":
        child = subprocess.Popen([sys.executable, "-B", "-c",
            "import time; time.sleep(60)"])
        (root / "child.json").write_text(json.dumps({"pid": child.pid}), encoding="utf-8")
        time.sleep(60)
    if mode == "codex-race":
        (root / "receipt.json").write_bytes(b"concurrent receipt")
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": prompt}}), flush=True)
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}}), flush=True)
else:
    options = [
        {"id": "model", "category": "model", "type": "select", "currentValue": "fixture-model",
         "options": [{"value": "fixture-model"}]},
        {"id": "thinking" if mode == "omp" else "thought_level", "category": "thought_level",
         "type": "select", "currentValue": "high",
         "options": [{"value": "high"}, {"value": "medium"}]},
    ]
    def send(**value):
        print(json.dumps({"jsonrpc": "2.0", **value}), flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        method, params = request["method"], request.get("params", {})
        if method == "initialize":
            result = {"protocolVersion": 1, "agentCapabilities": {"mainAgentSupport": True}, "authMethods": []}
        elif method == "_codebuddy.ai/getAgents":
            result = {"agents": [{"name": "sacha-reviewer"}]}
        elif method == "session/new":
            result = {"sessionId": "offline-session", "currentAgentName": "sacha-reviewer", "configOptions": options}
        elif method == "session/set_config_option":
            for option in options:
                if option["id"] == params["configId"]:
                    option["currentValue"] = params["value"]
            result = {"configOptions": options}
        elif method == "session/prompt":
            send(method="session/update", params={"sessionId": "offline-session", "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "offline ACP result"}}})
            result = {"stopReason": "end_turn"}
        else:
            raise AssertionError(method)
        send(id=request["id"], result=result)
'''


def safe_environment(home: Path):
    names = ("SystemRoot", "WINDIR", "TEMP", "TMP", "PATHEXT", "LOCALAPPDATA", "APPDATA")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home / ".codex"),
               DISABLE_AUTOUPDATER="1", DO_NOT_TRACK="1", PYTHONIOENCODING="utf-8")
    return env


@unittest.skipUnless(os.name == "nt", "Windows PATH shims and JobObject")
class IsolatedWrapperContracts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="sacha-cli-contract-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.bin = self.root / "approved bin"
        self.work = self.root / "approved work"
        self.home = self.root / "home"
        for path in (self.bin, self.work, self.home):
            path.mkdir()
        self.env = safe_environment(self.home)
        self.env.update(PATH=str(self.bin) + os.pathsep + str(Path(sys.executable).parent),
                        PYTHONHOME=sys.base_prefix, CONTRACT_ROOT=str(self.root), CONTRACT_THREAD=THREAD)
        self.env.update({key: "fixture-only" for key in KEYS})
        for name in ("node.exe", "agy.exe", "bun.exe"):
            shutil.copyfile(sys.executable, self.bin / name)
        (self.bin / "pyvenv.cfg").write_text(f"home = {Path(sys.executable).parent}\n", encoding="utf-8")
        for name in ("codex.exe", "codebuddy.exe", "omp.exe"):
            shutil.copyfile(sys.executable, self.work / name)
        for name in ("codex", "codebuddy"):
            entry = self.bin / (name + ".js")
            entry.write_text(FAKE, encoding="utf-8")
            # The first line would fail if a shell executed this untrusted batch wrapper.
            (self.bin / (name + ".cmd")).write_text(
                '@exit /b 93\n@"%~dp0node.exe" "%~dp0' + name + '.js" %*\n', encoding="utf-8")
        omp_entry = self.bin / "omp.ts"
        omp_entry.write_text(
            f'import os\nos.environ["CONTRACT_ROOT"] = {str(self.root)!r}\nos.environ["CONTRACT_MODE"] = "omp"\n'
            + FAKE.replace('"CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN",',
                           '"ANTHROPIC_API_KEY", "CODEBUDDY_API_KEY", "CODEBUDDY_AUTH_TOKEN",'),
            encoding="utf-8",
        )
        (self.bin / "omp.cmd").write_text(
            '@exit /b 93\n@"%~dp0bun.exe" "%~dp0omp.ts" %*\n', encoding="utf-8")
        (self.work / "acp").write_text(FAKE, encoding="utf-8")
        self.prompt = self.root / "prompt.txt"
        self.prompt.write_text('offline "quoted" & 中文', encoding="utf-8")
        self.receipt = self.root / "receipt.json"

    def invoke(self, script, *arguments, mode):
        env = dict(self.env, CONTRACT_MODE=mode)
        process = subprocess.run(
            [sys.executable, "-I", "-B", str(script), *map(str, arguments)], cwd=self.work,
            env=env, capture_output=True, text=True, encoding="utf-8", timeout=25,
        )
        self.assertTrue(process.stdout.strip(), process.stderr)
        return process, json.loads(process.stdout)

    def assert_saved(self, process, report, expected_turn_state="completed"):
        self.assertEqual(0, process.returncode, process.stdout + process.stderr)
        self.assertEqual(expected_turn_state, report["turn_state"])
        if expected_turn_state == "terminal":
            self.assertEqual(("completed", "end_turn", "offline ACP result"),
                             (report["status"], report["stop_reason"], report["text"]))
        self.assertEqual(report, json.loads(self.receipt.read_text(encoding="utf-8")))
        self.assertEqual([], list(self.root.glob(".receipt.json.*.tmp")))
        return json.loads((self.root / "call.json").read_text(encoding="utf-8"))

    def test_codex_exec_resolves_path_shim_strips_keys_and_saves_receipt(self):
        process, report = self.invoke(CODEX, "--cwd", self.work, "--prompt-file", self.prompt,
                                      "--result-file", self.receipt, mode="codex")
        call = self.assert_saved(process, report)
        self.assertNotIn("OPENAI_API_KEY", call["keys"])
        self.assertNotIn("CODEX_API_KEY", call["keys"])
        self.assertEqual("exec", call["argv"][0])
        self.assertEqual(self.prompt.read_text(encoding="utf-8"), report["last_message"])

    def test_codex_queue_resolves_same_shim_and_tracks_real_rollout(self):
        rollout = self.home / ".codex/sessions" / ("rollout-contract-" + THREAD + ".jsonl")
        rollout.parent.mkdir(parents=True)
        rollout.write_text(json.dumps({"type": "session_meta", "payload": {"id": THREAD}}) + "\n", encoding="utf-8")
        self.env["CONTRACT_ROLLOUT"] = str(rollout)
        process, report = self.invoke(QUEUE, "--thread", THREAD, "--cwd", self.work,
                                      "--prompt-file", self.prompt, "--result-file", self.receipt,
                                      "--timeout", 5, "--poll-interval", .01, mode="queue")
        call = self.assert_saved(process, report)
        self.assertEqual("queue", call["argv"][0])
        self.assertNotIn("OPENAI_API_KEY", call["keys"])
        self.assertNotIn("CODEX_API_KEY", call["keys"])
        self.assertTrue(report["message_seen"])
        self.assertEqual("offline queue result", report["last_message"])

    def test_agy_cached_login_native_wrapper_strips_key_and_passes_read_dirs(self):
        config = self.home / ".gemini/config/sacha-acp.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"managed_by": "sacha-orchestra/setup-agents",
                                      "executable": str(self.bin / "agy.exe"), "auth": "cached-login"}), encoding="utf-8")
        process, report = self.invoke(AGY, "--cwd", self.work, "--agent", "sacha-reviewer",
                                      "--read-dir", self.root, "--read-dir", self.home, "--prompt-file", self.prompt,
                                      "--result-file", self.receipt, "--set-config", "thought_level=medium", mode="agy")
        call = self.assert_saved(process, report, "terminal")
        self.assertNotIn("GEMINI_API_KEY", call["keys"])
        self.assertIn("--sandbox", call["argv"])
        self.assertEqual([str(self.root), str(self.home)],
                         [call["argv"][index + 1] for index, flag in enumerate(call["argv"]) if flag == "--add-dir"])

    def test_omp_resolves_path_shim_passes_guard_and_saves_receipt(self):
        process, report = self.invoke(OMP, "--cwd", self.work, "--read-dir", self.root,
                                      "--agent", "sacha-reviewer", "--prompt-file", self.prompt,
                                      "--result-file", self.receipt, mode="omp")
        call = self.assert_saved(process, report, "terminal")
        self.assertEqual([], call["keys"])
        self.assertIn("--mode=acp", call["argv"])
        self.assertIn("--no-extensions", call["argv"])
        self.assertEqual("read,grep,glob", call["argv"][call["argv"].index("--tools") + 1])
        self.assertEqual("omp_readonly_guard.mjs",
                         Path(call["argv"][call["argv"].index("--trusted-extension") + 1]).name)
        self.assertEqual([str(self.work), str(self.root)], json.loads(call["allowed_roots"]))
        self.assertEqual([str(self.root)],
                         [call["argv"][index + 1] for index, flag in enumerate(call["argv"]) if flag == "--add-dir"])
        self.assertEqual("fixture-model", report["session"]["confirmed_model"])
        self.assertEqual("high", report["session"]["confirmed_thinking"])
        self.assertEqual([str(self.root)], report["session"]["read_dirs"])

    def test_cbc_resolves_path_shim_strips_provider_keys_and_saves_receipt(self):
        process, report = self.invoke(CBC, "--cwd", self.work, "--agent", "sacha-reviewer",
                                      "--model", "fixture-model", "--prompt-file", self.prompt,
                                      "--result-file", self.receipt, mode="cbc")
        call = self.assert_saved(process, report, "terminal")
        self.assertNotIn("CODEBUDDY_API_KEY", call["keys"])
        self.assertNotIn("CODEBUDDY_AUTH_TOKEN", call["keys"])
        self.assertIn("--acp", call["argv"])
        self.assertEqual("dontAsk", call["argv"][call["argv"].index("--permission-mode") + 1])

    def test_atomic_receipt_does_not_replace_a_competing_writer(self):
        process, report = self.invoke(CODEX, "--cwd", self.work, "--prompt-file", self.prompt,
                                      "--result-file", self.receipt, mode="codex-race")
        self.assertEqual(4, process.returncode, process.stdout + process.stderr)
        self.assertEqual("completed", report["turn_state"])
        self.assertEqual(b"concurrent receipt", self.receipt.read_bytes())
        self.assertEqual([], list(self.root.glob(".receipt.json.*.tmp")))

    def test_release_cli_discovery_uses_the_same_safe_path_lookup(self):
        code = "import json,runpy,sys; print(json.dumps(runpy.run_path(sys.argv[1])['codex_cli']()))"
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-c", code, str(ROOT / "scripts/release.py")],
            cwd=self.work, env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(0, process.returncode, process.stdout + process.stderr)
        self.assertTrue(Path(json.loads(process.stdout)).samefile(self.bin / "codex.cmd"))

    def test_jobobject_timeout_reaps_the_actual_descendant_tree(self):
        process, report = self.invoke(CODEX, "--cwd", self.work, "--prompt-file", self.prompt,
                                      "--result-file", self.receipt, "--timeout", 3, mode="codex-hang")
        self.assertEqual(2, process.returncode, process.stdout + process.stderr)
        self.assertEqual("timeout", report["turn_state"])
        self.assertEqual(report, json.loads(self.receipt.read_text(encoding="utf-8")))
        pids = [json.loads((self.root / name).read_text(encoding="utf-8"))["pid"]
                for name in ("call.json", "child.json")]
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        for pid in pids:
            handle = kernel.OpenProcess(0x00100000, False, pid)
            if handle:
                try:
                    self.assertEqual(0, kernel.WaitForSingleObject(handle, 3000), f"fixture process survived: {pid}")
                finally:
                    kernel.CloseHandle(handle)
            else:
                self.assertIn(ctypes.get_last_error(), (87, 1168), f"cannot inspect fixture PID {pid}")


class InstalledHelpContracts(unittest.TestCase):
    def resolve_installed_argv(self, program):
        if program == "omp":
            try:
                return omp_launcher()
            except FileNotFoundError:
                self.skipTest("omp was not found in PATH or its supported installation location")
        command = find_program(program + ".exe", program + ".cmd", program) if os.name == "nt" else find_program(program)
        if command is None and program == "agy" and os.name == "nt" and os.environ.get("LOCALAPPDATA"):
            candidate = Path(os.environ["LOCALAPPDATA"]) / "agy/bin/agy.exe"
            if candidate.is_file():
                command = find_program(str(candidate))
        if command is None:
            self.skipTest(program + " was not found in PATH or its supported installation location")
        path = Path(command).resolve()
        argv = [str(path)]
        if path.suffix.lower() == ".cmd":
            entry = npm_shim_entry(path)
            if entry is not None:
                node = path.parent / "node.exe"
                node = str(node) if node.is_file() else find_program("node.exe", "node")
                self.assertIsNotNone(node, "Node.js is required for the installed npm CLI")
                argv = [node, str(entry)]
        return argv

    def check_help(self, program, arguments, required, *, ignore_cleanup_errors=False):
        argv = self.resolve_installed_argv(program)
        with tempfile.TemporaryDirectory(prefix="sacha-cli-help-",
                                         ignore_cleanup_errors=ignore_cleanup_errors) as temp:
            env = safe_environment(Path(temp))
            env["PATH"] = os.environ.get("PATH", "")
            process = subprocess.run([*argv, *arguments], cwd=temp, env=env, capture_output=True,
                                     text=True, encoding="utf-8", timeout=30)
        self.assertEqual(0, process.returncode, process.stdout + process.stderr)
        help_text = process.stdout + process.stderr
        for flag in required:
            self.assertRegex(help_text, r"(?<![\w-])" + re.escape(flag) + r"(?=[\s,=\[\]<]|$)")

    def test_codex_exec_help(self):
        self.check_help("codex", ["exec", "--help"],
                        ["--sandbox", "--json", "-C", "-m", "-c", "--skip-git-repo-check"])

    def test_codex_resume_help(self):
        self.check_help("codex", ["exec", "resume", "--help"],
                        ["--json", "--skip-git-repo-check", "-m", "-c"])

    def test_codex_queue_help(self):
        self.check_help("codex", ["queue", "--help"],
                        ["--thread", "--message", "--resume", "--cd"])

    def test_agy_help(self):
        self.check_help("agy", ["acp", "--help"], ["--agent", "--add-dir", "--sandbox"])

    def test_omp_help(self):
        self.check_help("omp", ["--help"],
                        ["--mode", "--tools", "--no-extensions", "-e", "--no-skills", "--no-rules",
                         "--no-context-files", "--no-lsp", "--no-pty", "--offline", "--no-title",
                         "--approval-mode", "--append-system-prompt", "--add-dir", "--model", "--thinking"],
                        ignore_cleanup_errors=(os.name == "nt"))

    def test_omp_trusted_extension_fails_closed_on_missing_module(self):
        argv = self.resolve_installed_argv("omp")
        with tempfile.TemporaryDirectory(prefix="sacha-omp-trusted-ext-",
                                         ignore_cleanup_errors=(os.name == "nt")) as temp:
            env = safe_environment(Path(temp))
            env["PATH"] = os.environ.get("PATH", "")
            missing_guard = Path(temp) / "missing_guard.mjs"
            process = subprocess.run(
                [*argv, "--mode=acp", "--no-extensions", "--trusted-extension", str(missing_guard),
                 "--offline", "--no-pty", "--no-lsp"],
                cwd=temp, env=env, input="", capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
        output = process.stdout + process.stderr
        self.assertNotEqual(0, process.returncode, f"omp ignored missing --trusted-extension: {output}")
        self.assertIn("trusted extension", output.lower())

    def test_codebuddy_help(self):
        self.check_help("codebuddy", ["--help"],
                        ["--acp", "--model", "--add-dir", "--permission-mode", "--tools", "--allowedTools"])
