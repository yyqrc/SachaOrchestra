import base64
import contextlib
import hashlib
import io
import json
import multiprocessing
import os
from pathlib import Path
import runpy
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / (
    "plugins/sacha-orchestra/adapters/antigravity/scripts/codex_app_server.py"
)
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def encode_server_frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    length = len(payload)
    header = bytearray([(0x80 if fin else 0x00) | opcode])
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


def encode_server_text(text: str) -> bytes:
    return encode_server_frame(0x1, text.encode("utf-8"), fin=True)


def read_exact(conn: socket.socket, n: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < n:
        chunk = conn.recv(n - len(chunks))
        if not chunk:
            raise EOFError("closed")
        chunks.extend(chunk)
    return bytes(chunks)


def read_client_frame(conn: socket.socket) -> tuple[int, bytes]:
    b1, b2 = read_exact(conn, 2)
    opcode = b1 & 0x0F
    masked = (b2 & 0x80) != 0
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", read_exact(conn, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", read_exact(conn, 8))[0]
    mask = read_exact(conn, 4) if masked else None
    payload = read_exact(conn, length) if length else b""
    if mask:
        payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return opcode, payload


class FakeAppServer:
    def __init__(self, handler, raw_handler=None):
        self.handler = handler
        self.raw_handler = raw_handler
        self.received = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.endpoint = f"ws://127.0.0.1:{self.port}"
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        self.sock.settimeout(0.2)
        while not self.stop_event.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn: socket.socket):
        try:
            conn.settimeout(5.0)
            req = bytearray()
            while b"\r\n\r\n" not in req:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                req.extend(chunk)
            headers = {}
            for line in req.decode("iso-8859-1").split("\r\n")[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            accept = base64.b64encode(hashlib.sha1((headers["sec-websocket-key"] + WS_GUID).encode("ascii")).digest()).decode("ascii")
            conn.sendall(
                f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
            )
            if self.raw_handler is not None:
                self.raw_handler(conn)
                return
            while not self.stop_event.is_set():
                opcode, payload = read_client_frame(conn)
                if opcode == 0x8:
                    conn.sendall(b"\x88\x00")
                    return
                if opcode == 0x9:
                    conn.sendall(b"\x8a" + bytes([len(payload)]) + payload)
                    continue
                if opcode != 0x1:
                    continue
                msg = json.loads(payload.decode("utf-8"))
                self.received.append(msg)
                self.handler(msg, lambda obj: conn.sendall(encode_server_text(json.dumps(obj, ensure_ascii=False))))
        except (OSError, EOFError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self.stop_event.set()
        try:
            self.sock.close()
        except OSError:
            pass


def _concurrent_sweep_worker(legacy_path, barrier, result):
    cli = runpy.run_path(str(SCRIPT))
    store = cli["ArchiveLifecycle"](Path(legacy_path))
    original_pending = store.pending

    def synchronized_pending(warnings):
        entries = original_pending(warnings)
        barrier.wait(10)
        return entries

    store.pending = synchronized_pending
    calls = []

    class Client:
        inbox = []

        def request(self, method, params, timeout=None):
            calls.append((method, params["threadId"]))
            if method == "thread/read":
                return {"thread": {"status": {"type": "idle"}, "turns": [{"id": "old", "status": "completed"}]}}
            if method == "thread/archive":
                return {}
            raise AssertionError(method)

    warnings = []
    cli["_flush_pending_archives"](Client(), store, 5, warnings)
    result.put((calls, warnings))


class CodexAppServerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.work = self.root / "workspace"
        self.work.mkdir()
        self.prompt = self.root / "prompt.txt"
        self.prompt.write_text("检查桌面窗口并回复结论", encoding="utf-8")
        self.archive_queue = self.root / "pending-archive.json"
        self.cli = runpy.run_path(str(SCRIPT))

    def pending_archives(self):
        return self.cli["ArchiveLifecycle"](self.archive_queue).pending([])

    def invoke(self, *args, env=None):
        out, err = io.StringIO(), io.StringIO()
        clean_env = dict(os.environ)
        for key in (
            "CODEX_DESKTOP_HOST_ENDPOINT",
            "CODEX_DESKTOP_HOST_STATE_FILE",
            "CODEX_DESKTOP_HOST_STATE_DIR",
            "SACHA_CODEX_ARCHIVE_QUEUE",
        ):
            clean_env.pop(key, None)
        clean_env["SACHA_CODEX_ARCHIVE_QUEUE"] = str(self.archive_queue)
        if env:
            clean_env.update(env)
        with patch.object(sys, "argv", [str(SCRIPT), *map(str, args)]), patch.dict(os.environ, clean_env, clear=True):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = self.cli["main"]()
        return code, json.loads(out.getvalue()), err.getvalue()

    def test_rejects_non_loopback_endpoints(self):
        validate = self.cli["validate_local_endpoint"]
        self.assertEqual(validate("ws://127.0.0.1:45231")[0], "ws://127.0.0.1:45231")
        self.assertEqual(validate("ws://[::1]:45231")[0], "ws://[::1]:45231")
        for bad in ("http://127.0.0.1:45231", "ws://0.0.0.0:45231", "ws://example.com:45231", "ws://127.0.0.1:45231/x", "ws://u:p@127.0.0.1:45231"):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_probe_list_and_state_file_discovery(self):
        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"server": "codex-app-server"}})
            elif m == "thread/list":
                send({"id": msg["id"], "result": {"data": [{"id": "t-1", "title": "桌面会话", "cwd": "D:\\Proj", "status": {"type": "idle"}}]}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        state_file = self.root / "state.json"
        state_file.write_text(json.dumps({"endpoint": server.endpoint, "phase": "ready"}), encoding="utf-8")

        code, receipt, _ = self.invoke("--state-file", state_file, "probe")
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "ok")
        self.assertEqual(receipt["endpoint_source"], "state_file")
        self.assertEqual(receipt["host_phase"], "ready")

        code, receipt, _ = self.invoke("list", "--limit", "5", env={"CODEX_DESKTOP_HOST_STATE_FILE": str(state_file)})
        self.assertEqual(code, 0)
        self.assertEqual(receipt["threads"][0]["id"], "t-1")

    def test_send_new_thread_isolates_foreign_events_and_handles_large_payload(self):
        large_reply = "桌面结论：" + ("甲乙丙丁" * 20000)

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-new"}}})
            elif m == "turn/start":
                send({"method": "turn/completed", "params": {"threadId": "thr-other", "turn": {"id": "turn-other", "status": "completed"}}})
                send({"id": 901, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thr-other", "turnId": "turn-other"}})
                send({"id": msg["id"], "result": {"turn": {"id": "turn-1"}}})
                send({"id": 902, "method": "item/commandExecution/requestApproval", "params": {"threadId": "thr-new", "turnId": "turn-1"}})
                send({"method": "turn/completed", "params": {"threadId": "thr-new", "turn": {"id": "turn-old", "status": "completed"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-new", "turnId": "turn-1", "item": {"type": "agentMessage", "text": large_reply}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-new", "turn": {"id": "turn-1", "status": "completed"}}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-new", "status": {"type": "idle"}, "turns": [{"id": "turn-1", "status": "completed"}]}}})
            elif m == "thread/archive":
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        result_file = self.root / "receipt.json"
        code, receipt, _ = self.invoke("--endpoint", server.endpoint, "--result-file", result_file, "send", "--cwd", self.work, "--prompt-file", self.prompt)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["thread_id"], "thr-new")
        self.assertEqual(receipt["turn_id"], "turn-1")
        self.assertEqual(receipt["archive_status"], "scheduled")
        self.assertIsNone(receipt["archived"])
        self.assertIsInstance(receipt["archive_after"], float)
        self.assertEqual(receipt["last_message"], large_reply)
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))
        queued = self.pending_archives()
        self.assertEqual([e["thread_id"] for e in queued], ["thr-new"])
        self.assertEqual(queued[0]["turn_id"], "turn-1")
        self.assertTrue(any("item/commandExecution/requestApproval" in w for w in receipt["warnings"]))
        self.assertFalse(any(m.get("id") in (901, 902) for m in server.received))
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8"))["last_message"], large_reply)

    def test_interrupt_precedes_archive_migration_failure(self):
        def handler(msg, send):
            if msg.get("method") in ("initialize", "turn/interrupt"):
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        self.archive_queue.write_text('{"version":1,"entries":[]}', encoding="utf-8")
        # Prevent creation of the migration lock directory without changing permissions.
        self.cli["ArchiveLifecycle"](self.archive_queue).root.write_bytes(b"occupied")
        code, receipt, _ = self.invoke("interrupt", "--thread", "shared", "--turn", "active",
                                       "--endpoint", server.endpoint)
        self.assertEqual((0, "ok", True), (code, receipt["status"], receipt["interrupted"]))
        self.assertTrue(receipt["warnings"])
        self.assertFalse(receipt["errors"])
        self.assertEqual([{"threadId": "shared", "turnId": "active"}],
                         [m["params"] for m in server.received if m.get("method") == "turn/interrupt"])
        self.assertTrue(self.archive_queue.is_file())

        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt,
                                       "--endpoint", server.endpoint)
        self.assertEqual(2, code)
        self.assertIsNone(receipt["session_model"])
        self.assertIsNone(receipt["session_reasoning_effort"])
        self.assertFalse(any(m.get("method") == "thread/start" for m in server.received))

    def test_resumed_thread_timeout_does_not_auto_interrupt_shared_turn_and_new_thread_does(self):
        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-1", "status": {"type": "idle"}, "turns": [{"id": "turn-pre", "status": "completed"}]}}})
            elif m == "thread/resume":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-1"}}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-owned"}}})
            elif m == "turn/start":
                tid = msg["params"]["threadId"]
                send({"id": msg["id"], "result": {"turn": {"id": "turn-pre" if tid == "thr-1" else "turn-owned"}}})
            elif m == "turn/interrupt":
                send({"id": msg["id"], "result": {"ok": True}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # Resumed shared thread: must NEVER auto-interrupt on timeout.
        code, receipt, _ = self.invoke("--endpoint", server.endpoint, "--timeout", "0.2", "send", "--thread", "thr-1", "--prompt-file", self.prompt)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "timeout")
        self.assertEqual(receipt["interrupted"], False)
        self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received))

        # Newly created thread owned by Sacha: timeout SHOULD interrupt its own turn.
        code, receipt, _ = self.invoke("--endpoint", server.endpoint, "--timeout", "0.2", "send", "--cwd", self.work, "--prompt-file", self.prompt)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "timeout")
        self.assertEqual(receipt["interrupted"], True)
        self.assertTrue(any(m.get("method") == "turn/interrupt" and m["params"]["turnId"] == "turn-owned" for m in server.received))

    def test_turn_start_response_lost_reports_unknown_not_not_sent(self):
        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-lost"}}})
            elif m == "turn/start":
                # Deliberately do not reply so turn/start times out.
                pass

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        code, receipt, _ = self.invoke("--endpoint", server.endpoint, "--timeout", "0.15", "send", "--cwd", self.work, "--prompt-file", self.prompt)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "unknown")
        self.assertEqual(receipt["thread_id"], "thr-lost")

    def test_fragmented_websocket_read_respects_total_deadline(self):
        def raw_handler(conn):
            conn.sendall(encode_server_frame(0x1, b"part1", fin=False))
            for _ in range(10):
                time.sleep(0.03)
                try:
                    conn.sendall(encode_server_frame(0x0, b"x", fin=False))
                except OSError:
                    return

        server = FakeAppServer(None, raw_handler=raw_handler)
        self.addCleanup(server.close)
        ws_cls = self.cli["LoopbackWebSocket"]
        ws = ws_cls("127.0.0.1", server.port, timeout=2.0)
        self.addCleanup(ws.close)
        t0 = time.monotonic()
        with self.assertRaises(TimeoutError):
            ws.recv_text(0.08)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.22)

    def test_options_work_after_subcommand_and_invalid_combinations_fail(self):
        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-post"}}})
            elif m == "turn/start":
                send({"id": msg["id"], "result": {"turn": {"id": "turn-post"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-post", "turnId": "turn-post", "item": {"type": "agentMessage", "text": "POST_OK"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-post", "turn": {"id": "turn-post", "status": "completed"}}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-post", "status": {"type": "idle"}, "turns": [{"id": "turn-post", "status": "completed"}]}}})
            elif m == "thread/archive":
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        result_file = self.root / "post-flags.json"
        code, receipt, _ = self.invoke(
            "send", "--cwd", self.work, "--prompt-file", self.prompt,
            "--endpoint", server.endpoint, "--result-file", result_file, "--timeout", "10", "--archive-delay", "0",
        )
        self.assertEqual(code, 0)
        self.assertEqual(receipt["archive_status"], "succeeded")
        self.assertEqual(receipt["archived"], True)
        self.assertEqual(receipt["last_message"], "POST_OK")
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8"))["last_message"], "POST_OK")

        for bad_args in (
            ("list", "--limit", "0"),
            ("send", "--thread", "thr-1", "--cwd", self.work, "--prompt-file", self.prompt),
            ("send", "--thread", "thr-1", "--model", "gpt-6.2-sol", "--prompt-file", self.prompt),
            ("send", "--thread", "thr-1", "--title", "不能改既有会话名", "--prompt-file", self.prompt),
            ("send", "--cwd", self.work, "--title", "   \n\t  ", "--prompt-file", self.prompt),
            ("send", "--cwd", self.work, "--title", "bad\x00title", "--prompt-file", self.prompt),
            ("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive", "--no-archive"),
            ("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "-1"),
            ("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "nan"),
            ("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "inf"),
            ("archive", "--thread", "../bad"),
            ("unarchive", "--thread", "../bad"),
        ):
            with self.assertRaises(SystemExit) as ctx:
                self.invoke(*bad_args)
            self.assertEqual(ctx.exception.code, 2)

    def test_resumed_thread_detects_concurrent_merge_instead_of_false_completed(self):
        scenario = {"kind": "no_started"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-shared", "status": {"type": "idle"}, "turns": []}}})
            elif m == "thread/resume":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-shared"}}})
            elif m == "turn/start":
                kind = scenario["kind"]
                cid = msg["params"].get("clientUserMessageId")
                if kind == "foreign_image_and_own":
                    send({"method": "turn/started", "params": {"threadId": "thr-shared", "turn": {"id": "turn-race"}}})
                    send({"method": "item/completed", "params": {"threadId": "thr-shared", "turnId": "turn-race", "item": {"type": "userMessage", "id": "u-img", "clientId": None, "content": [{"type": "localImage", "path": "x.png"}]}}})
                elif kind == "foreign_same_text":
                    send({"method": "turn/started", "params": {"threadId": "thr-shared", "turn": {"id": "turn-race"}}})
                    send({"method": "item/completed", "params": {"threadId": "thr-shared", "turnId": "turn-race", "item": {"type": "userMessage", "id": "u-other", "clientId": "other-client", "content": [{"type": "text", "text": self.prompt.read_text(encoding="utf-8")}]}}})
                send({"id": msg["id"], "result": {"turn": {"id": "turn-race"}}})
                if kind == "clean":
                    send({"method": "turn/started", "params": {"threadId": "thr-shared", "turn": {"id": "turn-race"}}})
                    send({"method": "item/completed", "params": {"threadId": "thr-shared", "turnId": "turn-race", "item": {"type": "userMessage", "id": "u-own", "clientId": cid, "content": [{"type": "text", "text": self.prompt.read_text(encoding="utf-8")}]}}})
                elif kind == "foreign_image_and_own":
                    send({"method": "item/completed", "params": {"threadId": "thr-shared", "turnId": "turn-race", "item": {"type": "userMessage", "id": "u-own", "clientId": cid, "content": [{"type": "text", "text": self.prompt.read_text(encoding="utf-8")}]}}})
                send({"method": "item/completed", "params": {"threadId": "thr-shared", "turnId": "turn-race", "item": {"type": "agentMessage", "text": "SHARED_REPLY"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-shared", "turn": {"id": "turn-race", "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        for kind in ("no_started", "foreign_image_and_own", "foreign_same_text"):
            scenario["kind"] = kind
            code, receipt, _ = self.invoke("send", "--thread", "thr-shared", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
            self.assertEqual(code, 2, kind)
            self.assertEqual(receipt["status"], "error", kind)
            self.assertEqual(receipt["turn_state"], "merged_concurrent", kind)

        # Clean resumed turn with matching turn/started and exclusive own clientId.
        scenario["kind"] = "clean"
        code, receipt, _ = self.invoke("send", "--thread", "thr-shared", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["last_message"], "SHARED_REPLY")

    def test_new_thread_detects_concurrent_foreign_input_and_skips_timeout_interrupt(self):
        mode = {"kind": "complete"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-new-shared"}}})
            elif m == "turn/start":
                cid = msg["params"].get("clientUserMessageId")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-new-race"}}})
                send({"method": "turn/started", "params": {"threadId": "thr-new-shared", "turn": {"id": "turn-new-race"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-new-shared", "turnId": "turn-new-race", "item": {"type": "userMessage", "id": "u-own", "clientId": cid, "content": [{"type": "text", "text": self.prompt.read_text(encoding="utf-8")}]}}})
                send({"method": "item/completed", "params": {"threadId": "thr-new-shared", "turnId": "turn-new-race", "item": {"type": "userMessage", "id": "u-steer", "clientId": "desktop-ui", "content": [{"type": "text", "text": "desktop steer"}]}}})
                if mode["kind"] == "complete":
                    send({"method": "item/completed", "params": {"threadId": "thr-new-shared", "turnId": "turn-new-race", "item": {"type": "agentMessage", "text": "MIXED_REPLY"}}})
                    send({"method": "turn/completed", "params": {"threadId": "thr-new-shared", "turn": {"id": "turn-new-race", "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["status"], "error")
        self.assertEqual(receipt["turn_state"], "merged_concurrent")

        mode["kind"] = "timeout"
        server.received.clear()
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint, "--timeout", "0.2")
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "timeout")
        self.assertEqual(receipt["interrupted"], False)
        self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received))

    def test_new_thread_detects_prebuffered_turn_merge_and_skips_timeout_interrupt(self):
        mode = {"kind": "complete"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                # Another client starts turn-prebuf on the newly created thread before our turn/start is sent.
                send({"method": "turn/started", "params": {"threadId": "thr-new-prebuf", "turn": {"id": "turn-prebuf"}}})
                send({"id": msg["id"], "result": {"thread": {"id": "thr-new-prebuf"}}})
            elif m == "turn/start":
                send({"id": msg["id"], "result": {"turn": {"id": "turn-prebuf"}}})
                if mode["kind"] == "complete":
                    send({"method": "item/completed", "params": {"threadId": "thr-new-prebuf", "turnId": "turn-prebuf", "item": {"type": "agentMessage", "text": "PREBUF_REPLY"}}})
                    send({"method": "turn/completed", "params": {"threadId": "thr-new-prebuf", "turn": {"id": "turn-prebuf", "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["status"], "error")
        self.assertEqual(receipt["turn_state"], "merged_concurrent")
        self.assertEqual(receipt["archive_status"], "skipped")
        self.assertIsNone(receipt["archived"])

        mode["kind"] = "timeout"
        server.received.clear()
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint, "--timeout", "0.2")
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "timeout")
        self.assertEqual(receipt["archive_status"], "skipped")
        self.assertIsNone(receipt["archived"])
        self.assertEqual(receipt["interrupted"], False)
        self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received))
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

    def test_archive_lifecycle_no_archive_resumed_failure_and_manual_commands(self):
        behavior = {"archive_error": False, "turn_status": "completed"}
        thread_turns: dict[str, list[dict]] = {"thr-resumed": []}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/list":
                archived = bool(msg["params"].get("archived"))
                tid = "thr-archived" if archived else "thr-active"
                send({"id": msg["id"], "result": {"data": [{"id": tid, "title": tid, "cwd": str(self.work), "status": {"type": "idle"}}]}})
            elif m == "thread/start":
                thread_turns["thr-new"] = []
                send({"id": msg["id"], "result": {"thread": {"id": "thr-new"}}})
            elif m == "thread/read":
                tid = msg["params"]["threadId"]
                send({"id": msg["id"], "result": {"thread": {"id": tid, "status": {"type": "idle"}, "turns": list(thread_turns.get(tid, []))}}})
            elif m == "thread/resume":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-resumed"}}})
            elif m == "turn/start":
                tid = msg["params"]["threadId"]
                cid = msg["params"].get("clientUserMessageId")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-1"}}})
                send({"method": "turn/started", "params": {"threadId": tid, "turn": {"id": "turn-1"}}})
                send({"method": "item/completed", "params": {"threadId": tid, "turnId": "turn-1", "item": {"type": "userMessage", "id": "u-1", "clientId": cid}}})
                send({"method": "item/completed", "params": {"threadId": tid, "turnId": "turn-1", "item": {"type": "agentMessage", "text": "DONE"}}})
                turn_payload = {"id": "turn-1", "status": behavior["turn_status"]}
                if behavior["turn_status"] != "completed":
                    turn_payload["error"] = {"message": "turn failed"}
                thread_turns[tid] = [{"id": "turn-1", "status": behavior["turn_status"]}]
                send({"method": "turn/completed", "params": {"threadId": tid, "turn": turn_payload}})
            elif m == "thread/archive":
                if behavior["archive_error"]:
                    send({"id": msg["id"], "error": {"message": "archive refused"}})
                else:
                    send({"id": msg["id"], "result": {}})
            elif m == "thread/unarchive":
                send({"id": msg["id"], "result": {"thread": {"id": msg["params"]["threadId"], "cwd": str(self.work)}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # 1. --no-archive keeps newly created thread active and reports not_requested / None.
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--no-archive", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["archive_status"], "not_requested")
        self.assertIsNone(receipt["archived"])
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

        # 2. Failed turn is NOT auto-archived and reports skipped / None.
        server.received.clear()
        behavior["turn_status"] = "failed"
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "failed")
        self.assertEqual(receipt["archive_status"], "skipped")
        self.assertIsNone(receipt["archived"])
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))
        behavior["turn_status"] = "completed"

        # 3. Archive RPC error after completed turn (immediate mode) preserves completed result and reports rejected / None.
        server.received.clear()
        behavior["archive_error"] = True
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["last_message"], "DONE")
        self.assertEqual(receipt["archive_status"], "rejected")
        self.assertIsNone(receipt["archived"])
        self.assertTrue(any("archive refused" in w for w in receipt["warnings"]))
        behavior["archive_error"] = False

        # 4. Resumed existing thread defaults to not_requested / None, and --archive opts in.
        server.received.clear()
        thread_turns["thr-resumed"] = []
        code, receipt, _ = self.invoke("send", "--thread", "thr-resumed", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["archive_status"], "not_requested")
        self.assertIsNone(receipt["archived"])
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

        server.received.clear()
        thread_turns["thr-resumed"] = []
        code, receipt, _ = self.invoke("send", "--thread", "thr-resumed", "--prompt-file", self.prompt, "--archive", "--archive-delay", "0", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["archive_status"], "succeeded")
        self.assertEqual(receipt["archived"], True)
        self.assertTrue(any(m.get("method") == "thread/archive" and m["params"] == {"threadId": "thr-resumed"} for m in server.received))

        # 5. list --archived, archive, and unarchive subcommands.
        code, receipt, _ = self.invoke("list", "--archived", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["archived"], True)
        self.assertEqual(receipt["threads"][0]["id"], "thr-archived")

        code, receipt, _ = self.invoke("archive", "--thread", "thr-active", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "ok")
        self.assertEqual(receipt["thread_id"], "thr-active")
        self.assertEqual(receipt["archived"], True)

        code, receipt, _ = self.invoke("unarchive", "--thread", "thr-archived", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "ok")
        self.assertEqual(receipt["thread_id"], "thr-archived")
        self.assertEqual(receipt["archived"], False)
        self.assertEqual(receipt["cwd"], str(self.work))

    def test_auto_archive_skips_when_other_turn_starts_or_completes_before_archive(self):
        scenario = {"kind": "other_running"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-race"}}})
            elif m == "turn/start":
                cid = msg["params"].get("clientUserMessageId")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-A"}}})
                send({"method": "turn/started", "params": {"threadId": "thr-race", "turn": {"id": "turn-A"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-race", "turnId": "turn-A", "item": {"type": "userMessage", "id": "u-A", "clientId": cid}}})
                send({"method": "item/completed", "params": {"threadId": "thr-race", "turnId": "turn-A", "item": {"type": "agentMessage", "text": "DONE_A"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-race", "turn": {"id": "turn-A", "status": "completed"}}})
            elif m == "thread/read":
                kind = scenario["kind"]
                if kind == "other_running":
                    send({"id": msg["id"], "result": {"thread": {"id": "thr-race", "status": {"type": "active"}, "turns": [{"id": "turn-A", "status": "completed"}, {"id": "turn-B", "status": "inProgress"}]}}})
                elif kind == "other_completed":
                    send({"id": msg["id"], "result": {"thread": {"id": "thr-race", "status": {"type": "idle"}, "turns": [{"id": "turn-A", "status": "completed"}, {"id": "turn-B", "status": "completed"}]}}})
                elif kind == "buffered_new_turn":
                    send({"method": "turn/started", "params": {"threadId": "thr-race", "turn": {"id": "turn-B"}}})
                    send({"id": msg["id"], "result": {"thread": {"id": "thr-race", "status": {"type": "idle"}, "turns": [{"id": "turn-A", "status": "completed"}]}}})
                elif kind == "buffered_active_status":
                    send({"method": "thread/status/changed", "params": {"threadId": "thr-race", "status": {"type": "active"}}})
                    send({"id": msg["id"], "result": {"thread": {"id": "thr-race", "status": {"type": "idle"}, "turns": [{"id": "turn-A", "status": "completed"}]}}})
                elif kind == "read_error":
                    send({"id": msg["id"], "error": {"message": "read unavailable"}})
            elif m == "thread/archive":
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        for kind in ("other_running", "other_completed", "buffered_new_turn", "buffered_active_status", "read_error"):
            scenario["kind"] = kind
            server.received.clear()
            code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint)
            self.assertEqual(code, 0, kind)
            self.assertEqual(receipt["status"], "completed", kind)
            self.assertEqual(receipt["turn_state"], "completed", kind)
            self.assertEqual(receipt["last_message"], "DONE_A", kind)
            self.assertEqual(receipt["archive_status"], "skipped", kind)
            self.assertIsNone(receipt["archived"], kind)
            self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received), kind)

    def test_auto_archive_response_lost_reports_unknown_and_respects_archived_notification(self):
        scenario = {"notify": False}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-lost-arc"}}})
            elif m == "turn/start":
                cid = msg["params"].get("clientUserMessageId")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-1"}}})
                send({"method": "turn/started", "params": {"threadId": "thr-lost-arc", "turn": {"id": "turn-1"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-lost-arc", "turnId": "turn-1", "item": {"type": "userMessage", "id": "u-1", "clientId": cid}}})
                send({"method": "item/completed", "params": {"threadId": "thr-lost-arc", "turnId": "turn-1", "item": {"type": "agentMessage", "text": "DONE"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-lost-arc", "turn": {"id": "turn-1", "status": "completed"}}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-lost-arc", "status": {"type": "idle"}, "turns": [{"id": "turn-1", "status": "completed"}]}}})
            elif m == "thread/archive":
                if scenario["notify"]:
                    send({"method": "thread/archived", "params": {"threadId": "thr-lost-arc"}})
                # Deliberately omit RPC response so thread/archive times out.

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # Without thread/archived notification: unknown + archived=None.
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint, "--timeout", "0.2")
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["last_message"], "DONE")
        self.assertEqual(receipt["archive_status"], "unknown")
        self.assertIsNone(receipt["archived"])
        self.assertEqual(receipt["errors"], [])

        # With thread/archived notification observed before timeout: unknown + archived=True.
        scenario["notify"] = True
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint, "--timeout", "0.2")
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["archive_status"], "unknown")
        self.assertEqual(receipt["archived"], True)
        self.assertEqual(receipt["errors"], [])

        # WebSocketError (subclass of RuntimeError) during thread/archive must map to unknown, not rejected.
        client_cls = self.cli["AppServerRpcClient"]
        ws_error_cls = self.cli["WebSocketError"]
        original_request = client_cls.request
        for with_notification, expected_archived in ((False, None), (True, True)):
            def ws_error_request(self_client, method, params=None, timeout=None, _notify=with_notification):
                if method == "thread/archive":
                    if _notify:
                        self_client.inbox.append({"method": "thread/archived", "params": {"threadId": "thr-lost-arc"}})
                    raise ws_error_cls("corrupted frame during archive")
                return original_request(self_client, method, params, timeout)

            with patch.object(client_cls, "request", ws_error_request):
                code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint)
            self.assertEqual(code, 0, with_notification)
            self.assertEqual(receipt["status"], "completed", with_notification)
            self.assertEqual(receipt["turn_state"], "completed", with_notification)
            self.assertEqual(receipt["archive_status"], "unknown", with_notification)
            self.assertEqual(receipt["archived"], expected_archived, with_notification)
            self.assertEqual(receipt["errors"], [], with_notification)

    def test_auto_archive_keyboard_interrupt_does_not_corrupt_completed_turn(self):
        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-ctrlc"}}})
            elif m == "turn/start":
                cid = msg["params"].get("clientUserMessageId")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-1"}}})
                send({"method": "turn/started", "params": {"threadId": "thr-ctrlc", "turn": {"id": "turn-1"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-ctrlc", "turnId": "turn-1", "item": {"type": "userMessage", "id": "u-1", "clientId": cid}}})
                send({"method": "item/completed", "params": {"threadId": "thr-ctrlc", "turnId": "turn-1", "item": {"type": "agentMessage", "text": "DONE_CTRLC"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-ctrlc", "turn": {"id": "turn-1", "status": "completed"}}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-ctrlc", "status": {"type": "idle"}, "turns": [{"id": "turn-1", "status": "completed"}]}}})
            elif m == "thread/archive":
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        client_cls = self.cli["AppServerRpcClient"]
        original_request = client_cls.request

        for interrupt_method, expected_archive_status in (("thread/read", "skipped"), ("thread/archive", "unknown")):
            server.received.clear()

            def interrupting_request(self_client, method, params=None, timeout=None, _target=interrupt_method):
                if method == _target:
                    raise KeyboardInterrupt()
                return original_request(self_client, method, params, timeout)

            with patch.object(client_cls, "request", interrupting_request):
                code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint)
            self.assertEqual(code, 0, interrupt_method)
            self.assertEqual(receipt["status"], "completed", interrupt_method)
            self.assertEqual(receipt["turn_state"], "completed", interrupt_method)
            self.assertEqual(receipt["last_message"], "DONE_CTRLC", interrupt_method)
            self.assertEqual(receipt["archive_status"], expected_archive_status, interrupt_method)
            self.assertIsNone(receipt["archived"], interrupt_method)
            self.assertEqual(receipt["errors"], [], interrupt_method)
            self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received), interrupt_method)

        # Interrupt after thread/read returns (inside _archive_after_turn body) must not escape CLI.
        server.received.clear()
        archive_globals = self.cli["_archive_after_turn"].__globals__
        orig_has_other = archive_globals["_has_other_turn_event"]
        calls = {"n": 0}

        def interrupt_after_read(inbox, thread_id, turn_id, existing_turn_ids):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt()
            return orig_has_other(inbox, thread_id, turn_id, existing_turn_ids)

        with patch.dict(archive_globals, {"_has_other_turn_event": interrupt_after_read}):
            code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["last_message"], "DONE_CTRLC")
        self.assertEqual(receipt["archive_status"], "skipped")
        self.assertIsNone(receipt["archived"])
        self.assertEqual(receipt["errors"], [])
        self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received))
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

        # Interrupt right when handing off turn/completed before exiting the turn wait try block
        # must keep status/turn_state="completed" and never emit turn/interrupt.
        server.received.clear()
        client = client_cls("127.0.0.1", server.port, timeout=5.0)
        self.addCleanup(client.close)
        client.initialize()

        class InterruptOnCompletedReceipt(dict):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self.injected = False

            def update(self, *a, **kw):
                super().update(*a, **kw)
                if not self.injected and kw.get("status") == "completed":
                    self.injected = True
                    raise KeyboardInterrupt()

        direct_receipt = InterruptOnCompletedReceipt(
            status="error",
            turn_state="not_sent",
            archive_status="skipped",
            archived=None,
            last_message=None,
            answer_messages=[],
            model_reroutes=[],
            errors=[],
            warnings=[],
        )
        args = self.cli["build_parser"]().parse_args(
            ["send", "--cwd", str(self.work), "--prompt-file", str(self.prompt)]
        )
        self.cli["handle_send"](client, args, direct_receipt, self.cli["ArchiveLifecycle"](self.archive_queue))
        self.assertTrue(direct_receipt.injected)
        self.assertEqual(direct_receipt["status"], "completed")
        self.assertEqual(direct_receipt["turn_state"], "completed")
        self.assertEqual(direct_receipt["last_message"], "DONE_CTRLC")
        self.assertEqual(direct_receipt["archive_status"], "skipped")
        self.assertIsNone(direct_receipt["archived"])
        self.assertEqual(direct_receipt["errors"], [])
        self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received))
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

        # Interrupt right before entering _archive_after_turn must still emit completed receipt from main().
        server.received.clear()

        def interrupt_at_archive_entry(*_a, **_kw):
            raise KeyboardInterrupt()

        with patch.dict(archive_globals, {"_archive_after_turn": interrupt_at_archive_entry}):
            code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive-delay", "0", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["last_message"], "DONE_CTRLC")
        self.assertEqual(receipt["archive_status"], "skipped")
        self.assertIsNone(receipt["archived"])
        self.assertEqual(receipt["errors"], [])

        # Interrupt after thread/archive already returned succeeded or rejected must preserve that outcome.
        for outcome_mode, expected_status, expected_archived in (
            ("succeeded", "succeeded", True),
            ("rejected", "rejected", None),
        ):
            server.received.clear()
            direct_client = client_cls("127.0.0.1", server.port, timeout=5.0)
            self.addCleanup(direct_client.close)
            direct_client.initialize()

            class InterruptOnArchiveWrite(dict):
                def __init__(self, *a, **kw):
                    super().__init__(*a, **kw)
                    self.injected = False

                def update(self, *a, **kw):
                    if not self.injected and kw.get("archive_status") == expected_status:
                        self.injected = True
                        raise KeyboardInterrupt()
                    super().update(*a, **kw)

            outcome_receipt = InterruptOnArchiveWrite(
                status="completed",
                turn_state="completed",
                archive_status="skipped",
                archived=None,
                last_message="DONE_CTRLC",
                errors=[],
                warnings=[],
            )
            if outcome_mode == "rejected":
                def reject_archive(self_client, method, params=None, timeout=None):
                    if method == "thread/archive":
                        raise RuntimeError("thread/archive: refused")
                    return original_request(self_client, method, params, timeout)

                with patch.object(client_cls, "request", reject_archive):
                    self.cli["_archive_after_turn"](direct_client, "thr-ctrlc", "turn-1", set(), False, 5.0, outcome_receipt)
            else:
                self.cli["_archive_after_turn"](direct_client, "thr-ctrlc", "turn-1", set(), False, 5.0, outcome_receipt)
            self.assertTrue(outcome_receipt.injected, outcome_mode)
            self.assertEqual(outcome_receipt["status"], "completed", outcome_mode)
            self.assertEqual(outcome_receipt["turn_state"], "completed", outcome_mode)
            self.assertEqual(outcome_receipt["archive_status"], expected_status, outcome_mode)
            self.assertEqual(outcome_receipt["archived"], expected_archived, outcome_mode)
            self.assertEqual(outcome_receipt["errors"], [], outcome_mode)

    def test_early_exit_send_branches_report_consistent_archive_status(self):
        mode = {"kind": "busy"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-busy", "status": {"type": "active"}, "turns": [{"id": "t-1", "status": "inProgress"}]}}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-early"}}})
            elif m == "turn/start":
                if mode["kind"] == "rejected":
                    send({"id": msg["id"], "error": {"message": "turn rejected"}})
                elif mode["kind"] == "no_turn_id":
                    send({"id": msg["id"], "result": {"turn": {}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # Busy resumed thread with --archive -> skipped; without --archive -> not_requested.
        code, receipt, _ = self.invoke("send", "--thread", "thr-busy", "--archive", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "busy")
        self.assertEqual(receipt["archive_status"], "skipped")
        self.assertIsNone(receipt["archived"])

        code, receipt, _ = self.invoke("send", "--thread", "thr-busy", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "busy")
        self.assertEqual(receipt["archive_status"], "not_requested")
        self.assertIsNone(receipt["archived"])

        # New thread (default auto-archive) early exits on turn/start error or missing turn id -> skipped.
        for kind, expected_turn_state in (("rejected", "not_sent"), ("no_turn_id", "unknown")):
            mode["kind"] = kind
            code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint)
            self.assertEqual(code, 2, kind)
            self.assertEqual(receipt["turn_state"], expected_turn_state, kind)
            self.assertEqual(receipt["archive_status"], "skipped", kind)
            self.assertIsNone(receipt["archived"], kind)

    def test_send_title_sets_name_normalizes_truncates_handles_failure_and_list_reads_name(self):
        behavior = {"name_mode": "ok"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/list":
                send({
                    "id": msg["id"],
                    "result": {
                        "data": [
                            {"id": "thr-named", "name": "评审渲染改动", "preview": "你现在担任 Sacha Reviewer，负责很长的提示词", "cwd": str(self.work), "status": {"type": "idle"}},
                            {"id": "thr-fallback", "name": None, "preview": "只有预览文本", "cwd": str(self.work), "status": {"type": "idle"}},
                        ]
                    },
                })
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-titled"}}})
            elif m == "thread/name/set":
                mode = behavior["name_mode"]
                if mode == "ok":
                    send({"method": "thread/name/updated", "params": {"threadId": "thr-titled", "threadName": msg["params"]["name"]}})
                    send({"id": msg["id"], "result": {}})
                elif mode == "error":
                    send({"id": msg["id"], "error": {"message": "name rejected"}})
                elif mode == "timeout":
                    pass
            elif m == "turn/start":
                cid = msg["params"].get("clientUserMessageId")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-1"}}})
                send({"method": "turn/started", "params": {"threadId": "thr-titled", "turn": {"id": "turn-1"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-titled", "turnId": "turn-1", "item": {"type": "userMessage", "id": "u-1", "clientId": cid}}})
                send({"method": "item/completed", "params": {"threadId": "thr-titled", "turnId": "turn-1", "item": {"type": "agentMessage", "text": "TITLED_OK"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-titled", "turn": {"id": "turn-1", "status": "completed"}}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-titled", "status": {"type": "idle"}, "turns": [{"id": "turn-1", "status": "completed"}]}}})
            elif m == "thread/archive":
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # 1. list prefers Thread.name over preview.
        code, receipt, _ = self.invoke("list", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual([t["title"] for t in receipt["threads"]], ["评审渲染改动", "只有预览文本"])

        # 2. --title normalizes whitespace and calls thread/name/set before turn/start.
        code, receipt, _ = self.invoke(
            "send", "--cwd", self.work, "--title", "  修复\n  桌面   会话名  ", "--prompt-file", self.prompt, "--endpoint", server.endpoint
        )
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["title"], "修复 桌面 会话名")
        self.assertEqual(receipt["last_message"], "TITLED_OK")
        methods = [m.get("method") for m in server.received]
        self.assertLess(methods.index("thread/start"), methods.index("thread/name/set"))
        self.assertLess(methods.index("thread/name/set"), methods.index("turn/start"))
        set_req = next(m for m in server.received if m.get("method") == "thread/name/set")
        self.assertEqual(set_req["params"], {"threadId": "thr-titled", "name": "修复 桌面 会话名"})

        # 3. Overlong --title is truncated with a warning.
        server.received.clear()
        long_title = "测" * 80
        code, receipt, _ = self.invoke(
            "send", "--cwd", self.work, "--title", long_title, "--prompt-file", self.prompt, "--endpoint", server.endpoint
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(receipt["title"]), self.cli["MAX_TITLE_CHARS"])
        self.assertTrue(receipt["title"].endswith("…"))
        self.assertTrue(any("Truncated desktop thread title" in w for w in receipt["warnings"]))

        # 4. RPC rejection or timeout on thread/name/set warns without blocking turn execution.
        for name_mode, timeout_arg in (("error", "10"), ("timeout", "0.25")):
            server.received.clear()
            behavior["name_mode"] = name_mode
            code, receipt, _ = self.invoke(
                "send", "--cwd", self.work, "--title", "短标题", "--prompt-file", self.prompt,
                "--endpoint", server.endpoint, "--timeout", timeout_arg,
            )
            self.assertEqual(code, 0, name_mode)
            self.assertEqual(receipt["status"], "completed", name_mode)
            self.assertIsNone(receipt["title"], name_mode)
            self.assertEqual(receipt["last_message"], "TITLED_OK", name_mode)
            self.assertTrue(any("Could not set desktop thread title" in w for w in receipt["warnings"]), name_mode)

        # 5. WebSocketError during thread/name/set is not swallowed as a warning.
        behavior["name_mode"] = "ok"
        client_cls = self.cli["AppServerRpcClient"]
        ws_error_cls = self.cli["WebSocketError"]
        original_request = client_cls.request

        def ws_error_on_name_set(self_client, method, params=None, timeout=None):
            if method == "thread/name/set":
                raise ws_error_cls("broken frame on name set")
            return original_request(self_client, method, params, timeout)

        with patch.object(client_cls, "request", ws_error_on_name_set):
            code, receipt, _ = self.invoke(
                "send", "--cwd", self.work, "--title", "短标题", "--prompt-file", self.prompt, "--endpoint", server.endpoint
            )
        self.assertEqual(code, 2)
        self.assertEqual(receipt["status"], "error")
        self.assertIsNone(receipt["title"])
        self.assertTrue(any("broken frame on name set" in e for e in receipt["errors"]))

    def test_lazy_delayed_archive_queue_sweep_skip_and_removal(self):
        thread_states: dict[str, dict] = {
            "thr-due-clean": {
                "id": "thr-due-clean",
                "status": {"type": "idle"},
                "turns": [{"id": "turn-clean", "status": "completed"}],
            },
            "thr-due-not-loaded": {
                "id": "thr-due-not-loaded",
                "status": {"type": "notLoaded"},
                "turns": [{"id": "turn-unloaded", "status": "completed"}],
            },
            "thr-due-continued": {
                "id": "thr-due-continued",
                "status": {"type": "idle"},
                "turns": [
                    {"id": "turn-old", "status": "completed"},
                    {"id": "turn-user-followup", "status": "completed"},
                ],
            },
            "thr-due-active": {
                "id": "thr-due-active",
                "status": {"type": "active"},
                "turns": [{"id": "turn-act", "status": "completed"}],
            },
            "thr-not-due": {
                "id": "thr-not-due",
                "status": {"type": "idle"},
                "turns": [{"id": "turn-fresh", "status": "completed"}],
            },
            "thr-unarchive-me": {
                "id": "thr-unarchive-me",
                "status": {"type": "idle"},
                "turns": [{"id": "turn-u", "status": "completed"}],
            },
            "thr-resume-me": {
                "id": "thr-resume-me",
                "status": {"type": "idle"},
                "turns": [{"id": "turn-r0", "status": "completed"}],
            },
            "thr-resume-no-archive": {
                "id": "thr-resume-no-archive",
                "status": {"type": "idle"},
                "turns": [{"id": "turn-r2", "status": "completed"}],
            },
        }
        archived_ids: list[str] = []

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/list":
                send({"id": msg["id"], "result": {"data": []}})
            elif m == "thread/read":
                tid = msg["params"]["threadId"]
                send({"id": msg["id"], "result": {"thread": thread_states[tid]}})
            elif m == "thread/archive":
                archived_ids.append(msg["params"]["threadId"])
                send({"id": msg["id"], "result": {}})
            elif m == "thread/unarchive":
                tid = msg["params"]["threadId"]
                send({"id": msg["id"], "result": {"thread": {"id": tid, "cwd": str(self.work)}}})
            elif m == "thread/resume":
                tid = msg["params"]["threadId"]
                send({"id": msg["id"], "result": {"thread": {"id": tid}}})
            elif m == "turn/start":
                tid = msg["params"]["threadId"]
                cid = msg["params"].get("clientUserMessageId")
                turn_id = "turn-r1" if tid == "thr-resume-me" else "turn-r3"
                thread_states[tid] = {
                    "id": tid,
                    "status": {"type": "idle"},
                    "turns": [{"id": turn_id, "status": "completed"}],
                }
                send({"id": msg["id"], "result": {"turn": {"id": turn_id}}})
                send({"method": "turn/started", "params": {"threadId": tid, "turn": {"id": turn_id}}})
                send({"method": "item/completed", "params": {"threadId": tid, "turnId": turn_id, "item": {"type": "userMessage", "id": "u-1", "clientId": cid}}})
                send({"method": "item/completed", "params": {"threadId": tid, "turnId": turn_id, "item": {"type": "agentMessage", "text": "RESUMED_OK"}}})
                send({"method": "turn/completed", "params": {"threadId": tid, "turn": {"id": turn_id, "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        now = time.time()
        self.archive_queue.write_text(
            json.dumps({
                "version": 1,
                "entries": [
                    {"thread_id": "thr-due-clean", "turn_id": "turn-clean", "completed_at": now - 2000, "archive_after": now - 200},
                    {"thread_id": "thr-due-not-loaded", "turn_id": "turn-unloaded", "completed_at": now - 2000, "archive_after": now - 200},
                    {"thread_id": "thr-due-continued", "turn_id": "turn-old", "completed_at": now - 2000, "archive_after": now - 200},
                    {"thread_id": "thr-due-active", "turn_id": "turn-act", "completed_at": now - 2000, "archive_after": now - 200},
                    {"thread_id": "thr-not-due", "turn_id": "turn-fresh", "completed_at": now - 60, "archive_after": now + 1740},
                    {"thread_id": "thr-unarchive-me", "turn_id": "turn-u", "completed_at": now - 60, "archive_after": now + 1740},
                    {"thread_id": "thr-resume-me", "turn_id": "turn-r0", "completed_at": now - 2000, "archive_after": now - 200},
                    {"thread_id": "thr-resume-no-archive", "turn_id": "turn-r2", "completed_at": now - 60, "archive_after": now + 1740},
                ],
            }),
            encoding="utf-8",
        )

        # 1. Resuming thr-resume-me (which was pending archive) must NOT archive its old turn;
        #    it reschedules delayed archive for the new turn, while other due entries are swept
        #    (idle & notLoaded clean -> archived, continued/active -> dropped without archiving).
        code, receipt, _ = self.invoke("send", "--thread", "thr-resume-me", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["archive_status"], "scheduled")
        self.assertGreater(receipt["archive_after"], now)
        self.assertEqual(archived_ids, ["thr-due-clean", "thr-due-not-loaded"])
        remaining = self.pending_archives()
        self.assertCountEqual(
            [e["thread_id"] for e in remaining],
            ["thr-not-due", "thr-unarchive-me", "thr-resume-no-archive", "thr-resume-me"],
        )
        resumed_entry = next(e for e in remaining if e["thread_id"] == "thr-resume-me")
        self.assertEqual(resumed_entry["turn_id"], "turn-r1")
        self.assertGreater(resumed_entry["archive_after"], now)

        # 2. Resuming a pending-archive thread with --no-archive cancels its pending entry permanently.
        code, receipt, _ = self.invoke("send", "--thread", "thr-resume-no-archive", "--no-archive", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["archive_status"], "not_requested")
        remaining = self.pending_archives()
        self.assertCountEqual([e["thread_id"] for e in remaining], ["thr-not-due", "thr-unarchive-me", "thr-resume-me"])

        # 3. Manual unarchive removes that thread from pending queue too.
        code, receipt, _ = self.invoke("unarchive", "--thread", "thr-unarchive-me", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        remaining = self.pending_archives()
        self.assertCountEqual([e["thread_id"] for e in remaining], ["thr-not-due", "thr-resume-me"])

        # 3. Corrupted queue file warns without failing a write command.
        self.archive_queue.write_text("{not-json", encoding="utf-8")
        code, receipt, _ = self.invoke("unarchive", "--thread", "thr-unarchive-me", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "ok")
        self.assertTrue(any("Could not read pending archive queue" in w for w in receipt["warnings"]))

    def test_sweep_revalidates_cancelled_or_rescheduled_candidates(self):
        store = self.cli["ArchiveLifecycle"](self.archive_queue)
        for tid in ("cancel", "renew", "due"):
            with store.lock(tid):
                generation = store.begin(tid, requested=True, inherit=False)
                store.complete(tid, generation, "old", 1, 1)
        original_pending = store.pending
        calls = []

        class Client:
            inbox = []

            def request(self, method, params, timeout=None):
                calls.append((method, params["threadId"]))
                if method == "thread/read":
                    return {"thread": {"status": {"type": "idle"}, "turns": [{"id": "old", "status": "completed"}]}}
                if method == "thread/unarchive":
                    return {"thread": {"id": params["threadId"]}}
                if method == "thread/archive":
                    return {}
                raise AssertionError(method)

        client = Client()

        def change_after_snapshot(warnings):
            snapshot = original_pending(warnings)
            from types import SimpleNamespace
            self.cli["handle_unarchive"](client, SimpleNamespace(thread="cancel"), {"warnings": warnings}, store)
            for tid in ("renew", "new"):
                with store.lock(tid):
                    generation = store.begin(tid, requested=True, inherit=False)
                    store.complete(tid, generation, "new-turn", time.time(), 1800)
            return snapshot

        warnings = []
        with patch.object(store, "pending", change_after_snapshot):
            self.cli["_flush_pending_archives"](client, store, 5, warnings)
        self.assertEqual(calls, [("thread/unarchive", "cancel"), ("thread/read", "due"), ("thread/archive", "due")])
        self.assertEqual(warnings, [])
        self.assertCountEqual([e["thread_id"] for e in store.pending([])], ["renew", "new"])
        self.assertEqual(store.read("renew")["turn_id"], "new-turn")

    def test_two_processes_sweeping_same_generation_archive_once(self):
        store = self.cli["ArchiveLifecycle"](self.archive_queue)
        with store.lock("due"):
            generation = store.begin("due", requested=True, inherit=False)
            store.complete("due", generation, "old", 1, 1)
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(2)
        result = ctx.Queue()
        processes = [ctx.Process(target=_concurrent_sweep_worker, args=(str(self.archive_queue), barrier, result)) for _ in range(2)]
        try:
            for proc in processes:
                proc.start()
            outputs = [result.get(timeout=15) for _ in processes]
            for proc in processes:
                proc.join(15)
                self.assertEqual(proc.exitcode, 0)
            calls = [call for process_calls, warnings in outputs for call in process_calls]
            self.assertEqual(calls, [("thread/read", "due"), ("thread/archive", "due")])
            self.assertTrue(all(not warnings for _, warnings in outputs))
            self.assertIsNone(store.read("due"))
        finally:
            for proc in processes:
                if proc.pid is not None:
                    if proc.is_alive():
                        proc.terminate()
                    proc.join(5)
                    proc.close()
            result.close()

    def test_readonly_commands_do_not_sweep_pending_archives(self):
        thread_states: dict[str, dict] = {
            "thr-other": {
                "id": "thr-other",
                "status": {"type": "idle"},
                "cwd": str(self.work),
                "turns": [{"id": "turn-other", "status": "completed"}],
            },
            "thr-due-clean": {
                "id": "thr-due-clean",
                "status": {"type": "idle"},
                "cwd": str(self.work),
                "turns": [{"id": "turn-clean", "status": "completed"}],
            },
        }
        archived_ids: list[str] = []
        read_ids: list[str] = []

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/list":
                send({"id": msg["id"], "result": {"data": [thread_states["thr-other"]]}})
            elif m == "thread/read":
                tid = msg["params"]["threadId"]
                read_ids.append(tid)
                send({"id": msg["id"], "result": {"thread": thread_states[tid]}})
            elif m == "thread/archive":
                archived_ids.append(msg["params"]["threadId"])
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        now = time.time()
        initial_queue = json.dumps({
            "version": 1,
            "entries": [
                {"thread_id": "thr-due-clean", "turn_id": "turn-clean", "completed_at": now - 2000, "archive_after": now - 200},
            ],
        })
        self.archive_queue.write_text(initial_queue, encoding="utf-8")

        for cmd_args in (
            ("probe", "--endpoint", server.endpoint),
            ("list", "--endpoint", server.endpoint),
            ("status", "--thread", "thr-other", "--endpoint", server.endpoint),
        ):
            code, receipt, _ = self.invoke(*cmd_args)
            self.assertEqual(code, 0, cmd_args)
            self.assertEqual(receipt["status"], "ok", cmd_args)
            self.assertEqual(receipt["warnings"], [], cmd_args)

        self.assertEqual(archived_ids, [])
        self.assertEqual(read_ids, ["thr-other"])
        self.assertEqual(self.archive_queue.read_text(encoding="utf-8"), initial_queue)
        self.assertFalse(self.cli["ArchiveLifecycle"](self.archive_queue).root.exists())

    def test_send_approval_policy_passthrough_receipt_and_mismatch_warning(self):
        seen_params: list[tuple[str, dict]] = []
        server_reported_policy = {"value": "never"}

        def handler(msg, send):
            m = msg.get("method")
            params = msg.get("params") or {}
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                seen_params.append((m, dict(params)))
                send({"id": msg["id"], "result": {"thread": {"id": "thr-ap"}, "approvalPolicy": server_reported_policy["value"]}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-ap", "status": {"type": "idle"}, "turns": [{"id": "turn-1", "status": "completed"}]}}})
            elif m == "thread/resume":
                seen_params.append((m, dict(params)))
                send({"id": msg["id"], "result": {"thread": {"id": "thr-ap"}, "approvalPolicy": server_reported_policy["value"]}})
            elif m == "turn/start":
                seen_params.append((m, dict(params)))
                tid = params["threadId"]
                turn_id = f"turn-{len(seen_params)}"
                send({"id": msg["id"], "result": {"turn": {"id": turn_id, "approvalPolicy": server_reported_policy["value"]}}})
                send({"method": "turn/started", "params": {"threadId": tid, "turn": {"id": turn_id}}})
                send({"method": "item/completed", "params": {"threadId": tid, "turnId": turn_id, "item": {"type": "userMessage", "id": f"u-{turn_id}", "clientId": params.get("clientUserMessageId")}}})
                send({"method": "item/completed", "params": {"threadId": tid, "turnId": turn_id, "item": {"type": "agentMessage", "text": "ok"}}})
                send({"method": "turn/completed", "params": {"threadId": tid, "turn": {"id": turn_id, "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # 1. New thread with explicit --approval-policy never
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--cwd", self.work, "--prompt-file", self.prompt,
            "--approval-policy", "never", "--no-archive",
        )
        self.assertEqual(code, 0)
        self.assertEqual(receipt["approval_policy"], "never")
        self.assertEqual(receipt["warnings"], [])
        self.assertEqual(seen_params[0][0], "thread/start")
        self.assertEqual(seen_params[0][1].get("approvalPolicy"), "never")
        self.assertEqual(seen_params[1][0], "turn/start")
        self.assertEqual(seen_params[1][1].get("approvalPolicy"), "never")

        # 2. Resume thread with explicit --approval-policy and mismatched server policy -> warning
        seen_params.clear()
        server_reported_policy["value"] = "on-request"
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--thread", "thr-ap", "--prompt-file", self.prompt,
            "--approval-policy", "never",
        )
        self.assertEqual(code, 0)
        self.assertEqual(receipt["approval_policy"], "on-request")
        self.assertEqual(seen_params[0][0], "thread/resume")
        self.assertEqual(seen_params[0][1].get("approvalPolicy"), "never")
        self.assertEqual(seen_params[1][0], "turn/start")
        self.assertEqual(seen_params[1][1].get("approvalPolicy"), "never")
        self.assertTrue(any("Requested approvalPolicy=never" in w and "on-request" in w for w in receipt["warnings"]))

        # 3. Omitting --approval-policy defaults to approvalPolicy="never", and explicit value overrides it
        seen_params.clear()
        server_reported_policy["value"] = "never"
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--cwd", self.work, "--prompt-file", self.prompt,
            "--no-archive",
        )
        self.assertEqual(code, 0)
        self.assertEqual(seen_params[0][1].get("approvalPolicy"), "never")
        self.assertEqual(seen_params[1][1].get("approvalPolicy"), "never")
        self.assertEqual(receipt["approval_policy"], "never")
        self.assertEqual(receipt["warnings"], [])

        seen_params.clear()
        server_reported_policy["value"] = "on-request"
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--cwd", self.work, "--prompt-file", self.prompt,
            "--approval-policy", "on-request", "--no-archive",
        )
        self.assertEqual(code, 0)
        self.assertEqual(seen_params[0][1].get("approvalPolicy"), "on-request")
        self.assertEqual(seen_params[1][1].get("approvalPolicy"), "on-request")
        self.assertEqual(receipt["approval_policy"], "on-request")
        self.assertEqual(receipt["warnings"], [])

        # 4. Invalid --approval-policy value is rejected by CLI parser
        with self.assertRaises(SystemExit) as ctx:
            self.invoke(
                "--endpoint", server.endpoint,
                "send", "--cwd", self.work, "--prompt-file", self.prompt,
                "--approval-policy", "always",
            )
        self.assertEqual(ctx.exception.code, 2)

    def test_model_and_answer_evidence_belongs_to_current_turn(self):
        phases = [("progress", "commentary"), ("A", "partial_answer"), ("A", "partial_answer"),
                  ("B", "final_answer"), ("late", "commentary")]

        def handler(msg, send):
            method = msg.get("method")
            if method == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif method == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "t"}, "model": "first",
                                                  "reasoningEffort": "high"}})
            elif method == "turn/start":
                send({"id": msg["id"], "result": {"turn": {"id": "r"}}})
                current = {"threadId": "t", "turnId": "r"}
                for turn in ("other", "r"):
                    send({"method": "model/rerouted", "params": {**current, "turnId": turn,
                          "fromModel": "first", "toModel": "second", "reason": "fixture"}})
                for text, phase in phases:
                    item = {"id": text, "type": "agentMessage", "text": text, "phase": phase}
                    send({"method": "item/completed", "params": {**current, "item": item}})
                send({"method": "turn/completed", "params": {"threadId": "t",
                      "turn": {"id": "r", "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        args = ("--endpoint", server.endpoint, "send", "--cwd", self.work, "--prompt-file", self.prompt,
                "--model", "requested", "--reasoning-effort", "medium", "--no-archive")
        code, report, _ = self.invoke(*args)
        self.assertEqual(0, code)
        self.assertEqual(("requested", "first", "medium", "high"), (
            report["requested_model"], report["session_model"],
            report["requested_reasoning_effort"], report["session_reasoning_effort"]))
        self.assertEqual(["second"], [entry["toModel"] for entry in report["model_reroutes"]])
        self.assertEqual(["A", "B"], [item["text"] for item in report["answer_messages"]])
        self.assertEqual("B", report["last_message"])
        phases[:] = phases[:2]
        code, report, _ = self.invoke(*args)
        self.assertEqual((0, "completed", "A"), (code, report["turn_state"], report["last_message"]))
        self.assertTrue(any("No final answer" in warning for warning in report["warnings"]))
        phases[:] = phases[:1]
        code, report, _ = self.invoke(*args)
        self.assertEqual((0, "completed", None, []), (code, report["turn_state"],
                                                     report["last_message"], report["answer_messages"]))
        self.assertTrue(report["warnings"])

    def test_verify_readonly_detects_worktree_mutation_and_auth_error_sets_next_action(self):
        import subprocess
        git_repo = self.root / "repo"
        git_repo.mkdir()
        subprocess.run(["git", "-C", str(git_repo), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_repo), "config", "user.name", "Test"], check=True, capture_output=True)
        tracked = git_repo / "app.txt"
        tracked.write_text("v1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(git_repo), "add", "app.txt"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_repo), "commit", "-m", "init"], check=True, capture_output=True)

        mutate = {"flag": False}
        fail_auth = {"flag": False}

        def handler(msg, send):
            m = msg.get("method")
            params = msg.get("params") or {}
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/start":
                if fail_auth["flag"]:
                    send({"id": msg["id"], "error": {"code": -32000, "message": "401 Unauthorized: login required"}})
                    return
                send({"id": msg["id"], "result": {"thread": {"id": "thr-ro"}}})
            elif m == "turn/start":
                if mutate["flag"] == "delete":
                    tracked.unlink()
                elif mutate["flag"] == "stage":
                    subprocess.run(["git", "-C", str(git_repo), "add", "app.txt"], check=True)
                elif mutate["flag"]:
                    (git_repo / "sneaky.txt").write_text("touched\n", encoding="utf-8")
                send({"id": msg["id"], "result": {"turn": {"id": "turn-ro"}}})
                send({"method": "item/completed", "params": {"threadId": "thr-ro", "turnId": "turn-ro", "item": {"type": "agentMessage", "text": "reviewed"}}})
                send({"method": "turn/completed", "params": {"threadId": "thr-ro", "turn": {"id": "turn-ro", "status": "completed"}}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)

        # Clean read-only turn passes and sets next_action
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--cwd", git_repo, "--prompt-file", self.prompt,
            "--verify-readonly", "--no-archive",
        )
        self.assertEqual(code, 0)
        self.assertEqual(receipt["readonly_violations"], [])
        self.assertIn("只读工作区核对通过", receipt["next_action"])

        # Mutated worktree triggers readonly_violations and non-zero exit
        mutate["flag"] = True
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--cwd", git_repo, "--prompt-file", self.prompt,
            "--verify-readonly", "--no-archive",
        )
        self.assertEqual(code, 2)
        self.assertEqual(receipt["status"], "error")
        self.assertTrue(any("sneaky.txt" in v for v in receipt["readonly_violations"]))
        self.assertIn("只读护栏触发", receipt["next_action"])

        args = ("--endpoint", server.endpoint, "send", "--prompt-file", self.prompt,
                "--verify-readonly", "--no-archive", "--cwd")
        nested = git_repo / "nested"
        nested.mkdir()
        mutate["flag"] = "delete"
        code, receipt, _ = self.invoke(*args, nested)
        self.assertEqual((2, "failed"), (code, receipt["readonly_check"]))
        self.assertIn("app.txt", receipt["readonly_violations"][0])
        tracked.write_text("modified", encoding="utf-8")
        mutate["flag"] = "stage"
        code, receipt, _ = self.invoke(*args, nested)
        self.assertEqual((2, "failed"), (code, receipt["readonly_check"]))
        mutate["flag"] = False
        code, receipt, _ = self.invoke(*args, self.work)
        self.assertEqual((0, "unverified"), (code, receipt["readonly_check"]))
        self.assertNotIn("通过", receipt["next_action"])
        common = sys.modules["acp_common"]
        with patch.object(common, "snapshot_git_worktree", return_value=None):
            code, receipt, _ = self.invoke(*args, git_repo)
        self.assertEqual((0, "unverified"), (code, receipt["readonly_check"]))
        self.assertNotIn("通过", receipt["next_action"])

        # Auth error surfaces login next_action hint
        mutate["flag"] = False
        fail_auth["flag"] = True
        code, receipt, _ = self.invoke(
            "--endpoint", server.endpoint,
            "send", "--cwd", git_repo, "--prompt-file", self.prompt,
            "--no-archive",
        )
        self.assertEqual(code, 2)
        self.assertIn("codex login", receipt["next_action"])


if __name__ == "__main__":
    unittest.main()
