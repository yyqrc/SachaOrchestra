import base64
import contextlib
import hashlib
import io
import json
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


class CodexAppServerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.work = self.root / "workspace"
        self.work.mkdir()
        self.prompt = self.root / "prompt.txt"
        self.prompt.write_text("检查桌面窗口并回复结论", encoding="utf-8")
        self.cli = runpy.run_path(str(SCRIPT))

    def invoke(self, *args, env=None):
        out, err = io.StringIO(), io.StringIO()
        clean_env = dict(os.environ)
        for key in ("CODEX_DESKTOP_HOST_ENDPOINT", "CODEX_DESKTOP_HOST_STATE_FILE", "CODEX_DESKTOP_HOST_STATE_DIR"):
            clean_env.pop(key, None)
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
        self.assertEqual(receipt["archived"], True)
        self.assertEqual(receipt["last_message"], large_reply)
        self.assertTrue(any(m.get("method") == "thread/archive" and m["params"] == {"threadId": "thr-new"} for m in server.received))
        self.assertTrue(any("item/commandExecution/requestApproval" in w for w in receipt["warnings"]))
        self.assertFalse(any(m.get("id") in (901, 902) for m in server.received))
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8"))["last_message"], large_reply)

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
            elif m == "thread/archive":
                send({"id": msg["id"], "result": {}})

        server = FakeAppServer(handler)
        self.addCleanup(server.close)
        result_file = self.root / "post-flags.json"
        code, receipt, _ = self.invoke(
            "send", "--cwd", self.work, "--prompt-file", self.prompt,
            "--endpoint", server.endpoint, "--result-file", result_file, "--timeout", "10",
        )
        self.assertEqual(code, 0)
        self.assertEqual(receipt["archived"], True)
        self.assertEqual(receipt["last_message"], "POST_OK")
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8"))["last_message"], "POST_OK")

        for bad_args in (
            ("list", "--limit", "0"),
            ("send", "--thread", "thr-1", "--cwd", self.work, "--prompt-file", self.prompt),
            ("send", "--thread", "thr-1", "--model", "gpt-6.2-sol", "--prompt-file", self.prompt),
            ("send", "--cwd", self.work, "--prompt-file", self.prompt, "--archive", "--no-archive"),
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

        mode["kind"] = "timeout"
        server.received.clear()
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint, "--timeout", "0.2")
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "timeout")
        self.assertEqual(receipt["archived"], False)
        self.assertEqual(receipt["interrupted"], False)
        self.assertFalse(any(m.get("method") == "turn/interrupt" for m in server.received))
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

    def test_archive_lifecycle_no_archive_resumed_failure_and_manual_commands(self):
        behavior = {"archive_error": False, "turn_status": "completed"}

        def handler(msg, send):
            m = msg.get("method")
            if m == "initialize":
                send({"id": msg["id"], "result": {"ok": True}})
            elif m == "thread/list":
                archived = bool(msg["params"].get("archived"))
                tid = "thr-archived" if archived else "thr-active"
                send({"id": msg["id"], "result": {"data": [{"id": tid, "title": tid, "cwd": str(self.work), "status": {"type": "idle"}}]}})
            elif m == "thread/start":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-new"}}})
            elif m == "thread/read":
                send({"id": msg["id"], "result": {"thread": {"id": "thr-resumed", "status": {"type": "idle"}, "turns": []}}})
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

        # 1. --no-archive keeps newly created thread active.
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--no-archive", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["archived"], False)
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

        # 2. Failed turn is NOT auto-archived.
        server.received.clear()
        behavior["turn_status"] = "failed"
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 2)
        self.assertEqual(receipt["turn_state"], "failed")
        self.assertEqual(receipt["archived"], False)
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))
        behavior["turn_status"] = "completed"

        # 3. Archive RPC error after completed turn preserves completed result and records warning.
        server.received.clear()
        behavior["archive_error"] = True
        code, receipt, _ = self.invoke("send", "--cwd", self.work, "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["turn_state"], "completed")
        self.assertEqual(receipt["last_message"], "DONE")
        self.assertEqual(receipt["archived"], False)
        self.assertTrue(any("archive refused" in w for w in receipt["warnings"]))
        behavior["archive_error"] = False

        # 4. Resumed existing thread defaults to not archiving, and --archive opts in.
        server.received.clear()
        code, receipt, _ = self.invoke("send", "--thread", "thr-resumed", "--prompt-file", self.prompt, "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
        self.assertEqual(receipt["archived"], False)
        self.assertFalse(any(m.get("method") == "thread/archive" for m in server.received))

        server.received.clear()
        code, receipt, _ = self.invoke("send", "--thread", "thr-resumed", "--prompt-file", self.prompt, "--archive", "--endpoint", server.endpoint)
        self.assertEqual(code, 0)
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


if __name__ == "__main__":
    unittest.main()
