"""Communicate with a local shared Codex Desktop app-server over loopback WebSocket."""

from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import socket
import struct
import sys
import time
from urllib.parse import urlsplit
import uuid

script = Path(__file__).resolve()
sys.path[:0] = [str(script.parents[3] / "scripts")]
try:
    from acp_common import (
        CodexAnswers, auth_hint_for_error, check_result_file, check_readonly_snapshots,
        emit_result, snapshot_git_worktree,
    )
finally:
    del sys.path[:1]


WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_PAYLOAD_BYTES = 32 * 1024 * 1024
DEFAULT_ENDPOINT = "ws://127.0.0.1:45231"
CLIENT_INFO = {"name": "sacha-antigravity", "title": "Sacha Antigravity Adapter", "version": "1.0.0"}
MAX_TITLE_CHARS = 60
DEFAULT_ARCHIVE_DELAY_SECONDS = 1800.0
APPROVAL_POLICIES = ("untrusted", "on-failure", "on-request", "never")
DEFAULT_APPROVAL_POLICY = "never"


def _append_auth_hint_if_needed(receipt: dict) -> None:
    joined = "\n".join(str(e) for e in receipt.get("errors") or [])
    hint = auth_hint_for_error(joined, "请用户先执行 `codex login` 重新登录")
    if hint:
        receipt["next_action"] = hint


def normalize_thread_title(raw: str) -> tuple[str, bool]:
    """Normalize a desktop thread title to a concise single line."""
    if "\0" in raw:
        raise ValueError("--title must not contain NUL")
    collapsed = " ".join(raw.split())
    if not collapsed:
        raise ValueError("--title must be nonempty text")
    if len(collapsed) > MAX_TITLE_CHARS:
        return collapsed[: MAX_TITLE_CHARS - 1].rstrip() + "…", True
    return collapsed, False


def validate_local_endpoint(value: str) -> tuple[str, str, int]:
    """Validate and normalize a loopback-only ws:// endpoint."""
    parsed = urlsplit(value.strip())
    host = parsed.hostname
    if (
        parsed.scheme != "ws"
        or host not in {"127.0.0.1", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or parsed.port is None
    ):
        raise ValueError("Endpoint must be loopback ws://127.0.0.1:<port> or ws://[::1]:<port> without path or credentials")
    netloc = f"[{host}]:{parsed.port}" if ":" in host else f"{host}:{parsed.port}"
    return f"ws://{netloc}", host, parsed.port


def validate_local_http_endpoint(value: str) -> tuple[str, str, int]:
    """Validate and normalize a loopback-only http:// host control endpoint."""
    parsed = urlsplit(value.strip())
    host = parsed.hostname
    if (
        parsed.scheme != "http"
        or host not in {"127.0.0.1", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or parsed.port is None
        or not (1 <= parsed.port <= 65535)
    ):
        raise ValueError("Control endpoint must be loopback http://127.0.0.1:<port> or http://[::1]:<port> without path or credentials")
    netloc = f"[{host}]:{parsed.port}" if ":" in host else f"{host}:{parsed.port}"
    return f"http://{netloc}", host, parsed.port


class HostControlError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class HostControlUnsupportedError(HostControlError):
    pass


class HostControlClient:
    """Loopback-only HTTP+JSON client for codex-desktop-host native archive scheduling."""

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.host = host
        self.port = port
        self.timeout = timeout

    def _post(self, path: str, payload: dict, timeout: float | None = None) -> dict:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout if timeout is None else timeout)
        try:
            conn.request(
                "POST",
                path,
                body=body,
                headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
        except http.client.HTTPException as exc:
            raise HostControlError(f"Host control {path} HTTP error: {exc}") from exc
        finally:
            conn.close()
        try:
            data = json.loads(raw) if raw.strip() else {}
        except ValueError as exc:
            raise HostControlError(f"Host control {path} returned invalid JSON (HTTP {resp.status})", resp.status) from exc
        if not isinstance(data, dict):
            raise HostControlError(f"Host control {path} returned unexpected payload (HTTP {resp.status})", resp.status)
        if resp.status in (404, 405, 501):
            detail = data.get("error") or f"HTTP {resp.status}"
            raise HostControlUnsupportedError(f"Host control {path} unsupported: {detail}", resp.status)
        if resp.status >= 400 or data.get("ok") is False:
            detail = data.get("error") or f"HTTP {resp.status}"
            raise HostControlError(f"Host control {path} failed: {detail}", resp.status)
        return data

    def begin(self, thread_id: str, *, requested: bool, inherit: bool, timeout: float | None = None) -> dict:
        return self._post(
            "/v1/archive-schedules/begin",
            {"threadId": thread_id, "requested": bool(requested), "inherit": bool(inherit)},
            timeout=timeout,
        )

    def schedule(
        self,
        thread_id: str,
        turn_id: str,
        delay_seconds: float,
        *,
        lease_id: str | None = None,
        timeout: float | None = None,
    ) -> dict:
        payload: dict[str, object] = {
            "threadId": thread_id,
            "turnId": turn_id,
            "delaySeconds": float(delay_seconds),
        }
        if lease_id:
            payload["leaseId"] = lease_id
        return self._post("/v1/archive-schedules", payload, timeout=timeout)

    def cancel(self, thread_id: str, *, lease_id: str | None = None, timeout: float | None = None) -> dict:
        payload: dict[str, object] = {"threadId": thread_id}
        if lease_id:
            payload["leaseId"] = lease_id
        return self._post("/v1/archive-schedules/cancel", payload, timeout=timeout)


def _is_thread_idle_at_completed_turn(thread_info: dict | None, turn_id: str) -> bool:
    if not isinstance(thread_info, dict):
        return False
    if thread_info.get("archived") is True:
        return False
    status = thread_info.get("status")
    status_type = status.get("type") if isinstance(status, dict) else status
    turns = thread_info.get("turns")
    has_in_progress = isinstance(turns, list) and any(
        isinstance(entry, dict) and entry.get("status") == "inProgress" for entry in turns
    )
    latest_turn = turns[-1] if isinstance(turns, list) and turns and isinstance(turns[-1], dict) else None
    latest_matches = (
        latest_turn is not None
        and latest_turn.get("id") == turn_id
        and latest_turn.get("status") == "completed"
    )
    return status_type in ("idle", "notLoaded") and not has_in_progress and latest_matches


def default_state_file() -> Path:
    explicit = os.environ.get("CODEX_DESKTOP_HOST_STATE_FILE")
    if explicit:
        return Path(explicit).expanduser().resolve()
    state_dir = os.environ.get("CODEX_DESKTOP_HOST_STATE_DIR")
    if state_dir:
        return (Path(state_dir).expanduser() / "state.json").resolve()
    return (Path.home() / ".codex-desktop-host" / "state.json").resolve()


def _extract_state_control_endpoint(data: dict) -> tuple[str, str, int] | None:
    caps = data.get("capabilities")
    if isinstance(caps, dict) and caps.get("delayedArchive") is False:
        return None
    raw = data.get("controlEndpoint")
    if isinstance(raw, str) and raw.strip():
        return validate_local_http_endpoint(raw)
    return None


def resolve_endpoint(
    explicit_endpoint: str | None,
    state_file: Path | None,
    explicit_control_endpoint: str | None = None,
) -> tuple[str, str, int, dict]:
    meta: dict[str, object] = {
        "source": "default",
        "state_file": None,
        "host_phase": None,
        "control_endpoint": None,
        "control_host": None,
        "control_port": None,
    }

    def set_control(raw: str) -> None:
        c_url, c_host, c_port = validate_local_http_endpoint(raw)
        meta["control_endpoint"] = c_url
        meta["control_host"] = c_host
        meta["control_port"] = c_port

    if explicit_control_endpoint:
        set_control(explicit_control_endpoint)
    elif state_file is None:
        env_control = os.environ.get("CODEX_DESKTOP_HOST_CONTROL_ENDPOINT")
        if env_control:
            set_control(env_control)

    if explicit_endpoint:
        endpoint, host, port = validate_local_endpoint(explicit_endpoint)
        meta["source"] = "arg"
        if meta["control_endpoint"] is None:
            candidate = state_file.expanduser().resolve() if state_file is not None else default_state_file()
            if candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8-sig"))
                    if isinstance(data, dict) and isinstance(data.get("endpoint"), str):
                        if validate_local_endpoint(data["endpoint"])[0] == endpoint:
                            ctrl = _extract_state_control_endpoint(data)
                            if ctrl is not None:
                                meta["control_endpoint"], meta["control_host"], meta["control_port"] = ctrl
                except (OSError, ValueError):
                    pass
        return endpoint, host, port, meta

    env_endpoint = os.environ.get("CODEX_DESKTOP_HOST_ENDPOINT")
    if env_endpoint and state_file is None:
        endpoint, host, port = validate_local_endpoint(env_endpoint)
        meta["source"] = "env"
        if meta["control_endpoint"] is None:
            candidate = default_state_file()
            if candidate.is_file():
                try:
                    data = json.loads(candidate.read_text(encoding="utf-8-sig"))
                    if isinstance(data, dict) and isinstance(data.get("endpoint"), str):
                        if validate_local_endpoint(data["endpoint"])[0] == endpoint:
                            ctrl = _extract_state_control_endpoint(data)
                            if ctrl is not None:
                                meta["control_endpoint"], meta["control_host"], meta["control_port"] = ctrl
                except (OSError, ValueError):
                    pass
        return endpoint, host, port, meta

    candidate = state_file.expanduser().resolve() if state_file is not None else default_state_file()
    meta["state_file"] = str(candidate)
    if candidate.is_file():
        data = json.loads(candidate.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            meta["host_phase"] = data.get("phase")
            if meta["control_endpoint"] is None:
                ctrl = _extract_state_control_endpoint(data)
                if ctrl is not None:
                    meta["control_endpoint"], meta["control_host"], meta["control_port"] = ctrl
            raw = data.get("endpoint")
            if isinstance(raw, str) and raw.strip():
                endpoint, host, port = validate_local_endpoint(raw)
                meta["source"] = "state_file"
                return endpoint, host, port, meta
    elif state_file is not None:
        raise FileNotFoundError(f"Host state file not found: {candidate}")
    endpoint, host, port = validate_local_endpoint(DEFAULT_ENDPOINT)
    return endpoint, host, port, meta


class WebSocketError(RuntimeError):
    pass


class LoopbackWebSocket:
    """Minimal zero-dependency RFC 6455 text WebSocket client for loopback connections."""

    def __init__(self, host: str, port: int, timeout: float = 8.0):
        self.host = host
        self.port = port
        self.sock: socket.socket | None = None
        self.buffer = bytearray()
        self.connect(timeout)

    def connect(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self.sock = sock
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"
        handshake = (
            f"GET / HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._apply_deadline(deadline)
        sock.sendall(handshake)
        header_bytes = self._read_until(b"\r\n\r\n", limit=16384, deadline=deadline)
        header_text = header_bytes.decode("iso-8859-1")
        lines = header_text.split("\r\n")
        if not lines or " 101 " not in lines[0]:
            self.close()
            raise WebSocketError(f"WebSocket handshake failed: {lines[0] if lines else 'empty response'}")
        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        expected = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        if headers.get("sec-websocket-accept") != expected:
            self.close()
            raise WebSocketError("WebSocket handshake rejected: invalid Sec-WebSocket-Accept")

    def _apply_deadline(self, deadline: float) -> None:
        assert self.sock is not None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("WebSocket read timed out")
        self.sock.settimeout(remaining)

    def _read_more(self, deadline: float) -> bytes:
        assert self.sock is not None
        self._apply_deadline(deadline)
        chunk = self.sock.recv(65536)
        if not chunk:
            raise EOFError("WebSocket connection closed by peer")
        return chunk

    def _read_until(self, marker: bytes, limit: int, deadline: float) -> bytes:
        while True:
            idx = self.buffer.find(marker)
            if idx != -1:
                end = idx + len(marker)
                out = bytes(self.buffer[:end])
                del self.buffer[:end]
                return out
            if len(self.buffer) > limit:
                raise WebSocketError("WebSocket handshake response too large")
            self.buffer.extend(self._read_more(deadline))

    def _read_exact(self, n: int, deadline: float) -> bytes:
        while len(self.buffer) < n:
            self.buffer.extend(self._read_more(deadline))
        out = bytes(self.buffer[:n])
        del self.buffer[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        assert self.sock is not None
        length = len(payload)
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self, timeout: float) -> str:
        assert self.sock is not None
        deadline = time.monotonic() + max(0.001, timeout)
        fragments: list[bytes] = []
        frame_opcode: int | None = None
        while True:
            b1, b2 = self._read_exact(2, deadline)
            fin = (b1 & 0x80) != 0
            opcode = b1 & 0x0F
            masked = (b2 & 0x80) != 0
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2, deadline))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8, deadline))[0]
            if length > MAX_PAYLOAD_BYTES:
                raise WebSocketError(f"WebSocket payload exceeds {MAX_PAYLOAD_BYTES} bytes")
            mask_key = self._read_exact(4, deadline) if masked else None
            payload = self._read_exact(length, deadline) if length else b""
            if mask_key:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
            if opcode == 0x8:
                try:
                    self._send_frame(0x8, b"")
                except OSError:
                    pass
                raise EOFError("WebSocket closed by server")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x1, 0x2):
                if frame_opcode is not None:
                    raise WebSocketError("Unexpected nested data frame")
                frame_opcode = opcode
                fragments = [payload]
            elif opcode == 0x0:
                if frame_opcode is None:
                    raise WebSocketError("Unexpected continuation frame")
                fragments.append(payload)
            else:
                continue
            if fin:
                data = b"".join(fragments)
                if frame_opcode == 0x1:
                    return data.decode("utf-8", errors="replace")
                fragments = []
                frame_opcode = None

    def close(self) -> None:
        sock = self.sock
        self.sock = None
        if sock is None:
            return
        try:
            sock.settimeout(0.5)
            self.sock = sock
            self._send_frame(0x8, b"")
        except OSError:
            pass
        finally:
            self.sock = None
            try:
                sock.close()
            except OSError:
                pass


class AppServerRpcClient:
    """JSON-RPC client over LoopbackWebSocket with early-message buffering."""

    def __init__(self, host: str, port: int, timeout: float = 15.0):
        self.ws = LoopbackWebSocket(host, port, timeout=min(timeout, 8.0))
        self.request_timeout = timeout
        self.next_id = 1
        self.inbox: list[dict] = []
        self.server_info: dict = {}

    def initialize(self) -> dict:
        self.server_info = self.request(
            "initialize",
            {"clientInfo": CLIENT_INFO, "capabilities": {"experimentalApi": True}},
            timeout=min(self.request_timeout, 10.0),
        )
        self.notify("initialized", {})
        return self.server_info

    def notify(self, method: str, params: dict | None = None) -> None:
        self.ws.send_text(json.dumps({"method": method, "params": params or {}}, ensure_ascii=False))

    def request(self, method: str, params: dict | None = None, timeout: float | None = None) -> dict:
        req_id = self.next_id
        self.next_id += 1
        self.ws.send_text(json.dumps({"id": req_id, "method": method, "params": params or {}}, ensure_ascii=False))
        deadline = time.monotonic() + (self.request_timeout if timeout is None else timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"RPC request timed out: {method}")
            raw = self.ws.recv_text(remaining)
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" in message:
                self.inbox.append(message)
                continue
            if message.get("id") != req_id:
                continue
            if "error" in message and message["error"] is not None:
                err = message["error"]
                detail = err.get("message") if isinstance(err, dict) else str(err)
                raise RuntimeError(f"{method}: {detail or 'RPC error'}")
            result = message.get("result")
            return result if isinstance(result, dict) else {"value": result}

    def next_event(self, deadline: float) -> dict:
        if self.inbox:
            return self.inbox.pop(0)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for app-server event")
            raw = self.ws.recv_text(remaining)
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if isinstance(message, dict) and "method" in message:
                return message

    def close(self) -> None:
        self.ws.close()


def handle_probe(client: AppServerRpcClient, receipt: dict) -> None:
    result = client.request("thread/list", {"limit": 1, "archived": False})
    receipt.update(
        status="ok",
        reachable=True,
        server_info=client.server_info,
        thread_sample_count=len(result.get("data") or []),
    )


def handle_list(client: AppServerRpcClient, args: argparse.Namespace, receipt: dict) -> None:
    archived = bool(args.archived)
    result = client.request("thread/list", {"limit": args.limit, "sortKey": "updated_at", "archived": archived})
    threads = []
    for entry in result.get("data") or []:
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        threads.append({
            "id": entry.get("id"),
            "title": entry.get("name") or entry.get("title") or entry.get("preview") or "",
            "cwd": entry.get("cwd"),
            "status": status.get("type") if isinstance(status, dict) else status,
            "updatedAt": entry.get("updatedAt") or entry.get("updated_at"),
        })
    receipt.update(status="ok", reachable=True, archived=archived, threads=threads)


def _cancel_host_archive(control: HostControlClient | None, thread_id: str, warnings: list[str], lease_id: str | None = None) -> None:
    if control is None:
        return
    try:
        control.cancel(thread_id, lease_id=lease_id)
    except (HostControlError, OSError, TimeoutError) as exc:
        warnings.append(f"Could not cancel host archive schedule for {thread_id}: {exc}")


def handle_archive(client: AppServerRpcClient, args: argparse.Namespace, receipt: dict, control: HostControlClient | None = None) -> None:
    client.request("thread/archive", {"threadId": args.thread})
    receipt.update(thread_id=args.thread, archived=True, status="ok", reachable=True)
    _cancel_host_archive(control, args.thread, receipt["warnings"])


def handle_unarchive(client: AppServerRpcClient, args: argparse.Namespace, receipt: dict, control: HostControlClient | None = None) -> None:
    result = client.request("thread/unarchive", {"threadId": args.thread})
    thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
    tid = thread.get("id") or args.thread
    receipt.update(thread_id=tid, archived=False, cwd=thread.get("cwd"), status="ok", reachable=True)
    _cancel_host_archive(control, args.thread, receipt["warnings"])
    if tid != args.thread:
        _cancel_host_archive(control, tid, receipt["warnings"])


def handle_status(client: AppServerRpcClient, args: argparse.Namespace, receipt: dict) -> None:
    result = client.request("thread/read", {"threadId": args.thread, "includeTurns": False})
    thread = result.get("thread") if isinstance(result.get("thread"), dict) else {}
    status = thread.get("status")
    receipt.update(
        status="ok",
        reachable=True,
        thread_id=thread.get("id") or args.thread,
        thread_status=status.get("type") if isinstance(status, dict) else status,
        cwd=thread.get("cwd"),
    )


def handle_interrupt(client: AppServerRpcClient, args: argparse.Namespace, receipt: dict) -> None:
    turn_id = args.turn
    if not turn_id:
        result = client.request("thread/read", {"threadId": args.thread, "includeTurns": True})
        turns = (result.get("thread") or {}).get("turns") or []
        for entry in reversed(turns):
            if isinstance(entry, dict) and entry.get("status") == "inProgress" and entry.get("id"):
                turn_id = entry["id"]
                break
    if not turn_id:
        receipt.update(status="ok", reachable=True, thread_id=args.thread, interrupted=False)
        return
    client.request("turn/interrupt", {"threadId": args.thread, "turnId": turn_id})
    receipt.update(status="ok", reachable=True, thread_id=args.thread, turn_id=turn_id, interrupted=True)


def _is_active_status_event(event: dict, thread_id: str) -> bool:
    if event.get("method") != "thread/status/changed":
        return False
    params = event.get("params") if isinstance(event.get("params"), dict) else {}
    if params.get("threadId") != thread_id:
        return False
    status = params.get("status")
    status_type = status.get("type") if isinstance(status, dict) else status
    return status_type == "active"


def _has_other_turn_event(inbox: list[dict], thread_id: str, turn_id: str, existing_turn_ids: set[str]) -> bool:
    for event in inbox:
        if _is_active_status_event(event, thread_id):
            return True
        method = event.get("method")
        if method not in ("turn/started", "item/started", "item/completed"):
            continue
        params = event.get("params") if isinstance(event.get("params"), dict) else {}
        if params.get("threadId") != thread_id:
            continue
        event_turn = params.get("turnId") or (params.get("turn") or {}).get("id")
        if event_turn:
            if event_turn != turn_id and event_turn not in existing_turn_ids:
                return True
        elif method == "turn/started":
            return True
    return False


def _has_archived_notification(inbox: list[dict], thread_id: str) -> bool:
    for event in inbox:
        if event.get("method") != "thread/archived":
            continue
        params = event.get("params") if isinstance(event.get("params"), dict) else {}
        if params.get("threadId") == thread_id:
            return True
    return False


def _archive_after_turn(
    client: AppServerRpcClient,
    thread_id: str,
    turn_id: str,
    existing_turn_ids: set[str],
    saw_other_turn_event: bool,
    timeout: float,
    receipt: dict,
) -> None:
    """Best-effort archive after a clean completed turn without altering turn completion state."""
    archive_request_sent = False
    archive_outcome: str | None = None
    try:
        if saw_other_turn_event or _has_other_turn_event(client.inbox, thread_id, turn_id, existing_turn_ids):
            receipt["archive_status"] = "skipped"
            receipt["archived"] = None
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: observed another turn or active status on this thread"
            )
            return

        try:
            read_res = client.request("thread/read", {"threadId": thread_id, "includeTurns": True}, timeout=timeout)
        except (TimeoutError, EOFError, OSError, WebSocketError, RuntimeError) as read_exc:
            receipt["archive_status"] = "skipped"
            receipt["archived"] = None
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: pre-archive thread/read failed ({read_exc or type(read_exc).__name__})"
            )
            return

        if _has_other_turn_event(client.inbox, thread_id, turn_id, existing_turn_ids):
            receipt["archive_status"] = "skipped"
            receipt["archived"] = None
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: another turn or active status arrived during pre-archive check"
            )
            return

        thread_info = read_res.get("thread") if isinstance(read_res.get("thread"), dict) else None
        if not thread_info:
            receipt["archive_status"] = "skipped"
            receipt["archived"] = None
            receipt["warnings"].append(f"Skipped auto-archive for thread {thread_id}: thread/read returned no thread info")
            return

        if not _is_thread_idle_at_completed_turn(thread_info, turn_id):
            receipt["archive_status"] = "skipped"
            receipt["archived"] = None
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: thread is no longer idle at completed turn {turn_id}"
            )
            return

        client.inbox.clear()
        archive_request_sent = True
        try:
            client.request("thread/archive", {"threadId": thread_id}, timeout=timeout)
            archive_outcome = "succeeded"
            receipt.update(archive_status="succeeded", archived=True)
        except (TimeoutError, EOFError, OSError, WebSocketError) as archive_exc:
            receipt.update(archive_status="unknown", archived=None)
            if _has_archived_notification(client.inbox, thread_id):
                receipt["archived"] = True
                receipt["warnings"].append(
                    f"Turn completed, but thread/archive response was lost for {thread_id} ({archive_exc or type(archive_exc).__name__}); thread/archived notification observed"
                )
            else:
                receipt["warnings"].append(
                    f"Turn completed, but thread/archive outcome is unknown for {thread_id}: {archive_exc or type(archive_exc).__name__}"
                )
        except RuntimeError as archive_exc:
            archive_outcome = "rejected"
            receipt.update(archive_status="rejected", archived=None)
            receipt["warnings"].append(
                f"Turn completed, but thread/archive was rejected for {thread_id}: {archive_exc}"
            )
    except KeyboardInterrupt:
        if archive_outcome == "succeeded":
            receipt.update(archive_status="succeeded", archived=True)
        elif archive_outcome == "rejected":
            receipt.update(archive_status="rejected", archived=None)
        elif archive_request_sent:
            receipt.update(archive_status="unknown", archived=None)
            if _has_archived_notification(client.inbox, thread_id):
                receipt["archived"] = True
                receipt["warnings"].append(
                    f"Turn completed, but waiting for thread/archive on {thread_id} was interrupted; thread/archived notification observed"
                )
            else:
                receipt["warnings"].append(
                    f"Turn completed, but thread/archive outcome is unknown for {thread_id}: KeyboardInterrupt"
                )
        else:
            receipt.update(archive_status="skipped", archived=None)
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: interrupted before thread/archive"
            )


def _schedule_archive_after_turn(
    client: AppServerRpcClient,
    control: HostControlClient | None,
    lease_state: dict[str, str | None],
    thread_id: str,
    turn_id: str,
    existing_turn_ids: set[str],
    saw_other_turn_event: bool,
    delay_seconds: float,
    timeout: float,
    receipt: dict,
) -> None:
    """Delegate delayed or immediate auto-archive to codex-desktop-host without altering turn completion state."""
    try:
        if saw_other_turn_event or _has_other_turn_event(client.inbox, thread_id, turn_id, existing_turn_ids):
            receipt["archive_status"] = "skipped"
            receipt["archived"] = None
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: observed another turn or active status on this thread"
            )
            return

        if control is None:
            if delay_seconds <= 0:
                _archive_after_turn(client, thread_id, turn_id, existing_turn_ids, saw_other_turn_event, timeout, receipt)
                return
            receipt.update(archive_status="skipped", archived=None, archive_after=None)
            receipt["warnings"].append(
                f"Skipped delayed auto-archive for thread {thread_id}: codex-desktop-host control endpoint is unavailable (old host or direct app-server); update/restart codex-desktop-host or pass --archive-delay 0"
            )
            return

        lease_id = lease_state.get("id")
        try:
            res = control.schedule(thread_id, turn_id, delay_seconds, lease_id=lease_id, timeout=timeout)
        except HostControlUnsupportedError as exc:
            lease_state["id"] = None
            if delay_seconds <= 0:
                _archive_after_turn(client, thread_id, turn_id, existing_turn_ids, saw_other_turn_event, timeout, receipt)
                return
            receipt.update(archive_status="skipped", archived=None, archive_after=None)
            receipt["warnings"].append(
                f"Skipped delayed auto-archive for thread {thread_id}: running codex-desktop-host does not support native delayed archive ({exc}); update/restart codex-desktop-host"
            )
            return
        except (HostControlError, OSError, TimeoutError) as exc:
            if delay_seconds <= 0:
                receipt.update(archive_status="unknown", archived=None, archive_after=None)
                receipt["warnings"].append(
                    f"Turn completed, but host immediate archive outcome is unknown for {thread_id}: {exc or type(exc).__name__}"
                )
            else:
                receipt.update(archive_status="skipped", archived=None, archive_after=None)
                receipt["warnings"].append(
                    f"Turn completed, but could not schedule delayed auto-archive on host for {thread_id}: {exc or type(exc).__name__}"
                )
            return

        lease_state["id"] = None
        status = res.get("status")
        if status == "scheduled":
            receipt.update(archive_status="scheduled", archived=None, archive_after=res.get("archiveAfter"))
            return
        if status == "succeeded":
            receipt.update(archive_status="succeeded", archived=True, archive_after=None)
            return
        if status == "rejected":
            receipt.update(archive_status="rejected", archived=None, archive_after=None)
            detail = res.get("warning") or res.get("reason") or "archive rejected"
            receipt["warnings"].append(f"Turn completed, but thread/archive was rejected for {thread_id}: {detail}")
            return
        if status == "unknown":
            receipt.update(archive_status="unknown", archived=res.get("archived"), archive_after=None)
            detail = res.get("warning") or res.get("reason") or "unknown outcome"
            receipt["warnings"].append(f"Turn completed, but thread/archive outcome is unknown for {thread_id}: {detail}")
            return
        receipt.update(archive_status="skipped", archived=None, archive_after=None)
        detail = res.get("warning") or res.get("reason") or "intent was cancelled or superseded"
        receipt["warnings"].append(f"Skipped auto-archive for thread {thread_id}: {detail}")
    except KeyboardInterrupt:
        if receipt.get("archive_status") not in ("scheduled", "succeeded", "rejected", "unknown"):
            receipt.update(archive_status="skipped", archived=None)
            receipt["warnings"].append(
                f"Skipped auto-archive for thread {thread_id}: interrupted while scheduling archive"
            )


def _abandon_host_lease(
    control: HostControlClient | None,
    thread_id: str,
    lease_state: dict[str, str | None],
    warnings: list[str],
) -> None:
    lease_id = lease_state.get("id")
    if control is None or not lease_id:
        return
    lease_state["id"] = None
    _cancel_host_archive(control, thread_id, warnings, lease_id=lease_id)


def handle_send(
    client: AppServerRpcClient,
    args: argparse.Namespace,
    receipt: dict,
    control: HostControlClient | None = None,
) -> None:
    with ExitStack() as cleanup:
        _handle_send(client, args, receipt, control, cleanup)


def _handle_send(
    client: AppServerRpcClient,
    args: argparse.Namespace,
    receipt: dict,
    control: HostControlClient | None,
    cleanup: ExitStack,
) -> None:
    prompt = args.prompt_file.read_text(encoding="utf-8-sig")
    if not prompt.strip() or "\0" in prompt:
        raise ValueError("--prompt-file must contain nonempty text without NUL")

    created_new_thread = False
    inherited_archive = False
    lease_state: dict[str, str | None] = {"id": None}
    existing_turn_ids: set[str] = set()
    verify_dir: Path | None = None
    if args.thread:
        read_res = client.request("thread/read", {"threadId": args.thread, "includeTurns": True})
        thread_info = read_res.get("thread") if isinstance(read_res.get("thread"), dict) else {}
        if isinstance(thread_info.get("cwd"), str) and thread_info["cwd"].strip():
            candidate = Path(thread_info["cwd"])
            if candidate.is_dir():
                verify_dir = candidate
        status = thread_info.get("status")
        status_type = status.get("type") if isinstance(status, dict) else status
        turns = thread_info.get("turns") or []
        for entry in turns:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                existing_turn_ids.add(entry["id"])
        has_in_progress = any(isinstance(entry, dict) and entry.get("status") == "inProgress" for entry in turns)
        if status_type == "active" or has_in_progress:
            receipt.update(thread_id=args.thread, turn_state="busy")
            receipt["errors"].append("Target desktop thread is currently active; wait for completion or interrupt first")
            return
        resume_params: dict[str, object] = {"threadId": args.thread}
        if args.approval_policy:
            resume_params["approvalPolicy"] = args.approval_policy
        resumed = client.request("thread/resume", resume_params)
        thread = resumed.get("thread") if isinstance(resumed.get("thread"), dict) else {"id": args.thread}
        thread_id = thread.get("id") or args.thread
        if thread_id != args.thread:
            raise RuntimeError("thread/resume returned an unexpected thread id")
        if control is not None:
            try:
                begin_res = control.begin(thread_id, requested=bool(args.archive), inherit=not bool(args.no_archive))
                lease_id = begin_res.get("leaseId")
                inherited_archive = bool(begin_res.get("inherited"))
                if isinstance(lease_id, str) and lease_id:
                    lease_state["id"] = lease_id
                    cleanup.callback(_abandon_host_lease, control, thread_id, lease_state, receipt["warnings"])
                    receipt["archive_status"] = "skipped"
            except (HostControlError, OSError, TimeoutError) as exc:
                receipt["warnings"].append(f"Could not sync auto-archive intent with host for thread {thread_id}: {exc}")
        if verify_dir is None and isinstance(thread.get("cwd"), str) and thread["cwd"].strip():
            candidate = Path(thread["cwd"])
            if candidate.is_dir():
                verify_dir = candidate
        session_config = resumed
        effective_policy = resumed.get("approvalPolicy") or thread.get("approvalPolicy")
        if isinstance(effective_policy, str) and effective_policy:
            receipt["approval_policy"] = effective_policy
    else:
        cwd = args.cwd.resolve(strict=True)
        if not cwd.is_dir():
            raise ValueError("--cwd must be an existing directory")
        verify_dir = cwd
        params: dict[str, object] = {"cwd": str(cwd)}
        if args.model:
            params["model"] = args.model
        if args.approval_policy:
            params["approvalPolicy"] = args.approval_policy
        started = client.request("thread/start", params)
        thread = started.get("thread") if isinstance(started.get("thread"), dict) else {}
        thread_id = thread.get("id")
        if not isinstance(thread_id, str) or not thread_id:
            raise RuntimeError("thread/start did not return a thread id")
        created_new_thread = True
        if not args.no_archive and control is not None:
            try:
                begin_res = control.begin(thread_id, requested=True, inherit=False)
                lease_id = begin_res.get("leaseId")
                if isinstance(lease_id, str) and lease_id:
                    lease_state["id"] = lease_id
                    cleanup.callback(_abandon_host_lease, control, thread_id, lease_state, receipt["warnings"])
            except (HostControlError, OSError, TimeoutError) as exc:
                receipt["warnings"].append(f"Could not register auto-archive intent on host for thread {thread_id}: {exc}")
        receipt["cwd"] = str(cwd)
        session_config = started
        effective_policy = started.get("approvalPolicy") or thread.get("approvalPolicy")
        if isinstance(effective_policy, str) and effective_policy:
            receipt["approval_policy"] = effective_policy
        if args.title is not None:
            title, was_truncated = normalize_thread_title(args.title)
            if was_truncated:
                receipt["warnings"].append(f"Truncated desktop thread title to {MAX_TITLE_CHARS} characters")
            try:
                client.request("thread/name/set", {"threadId": thread_id, "name": title}, timeout=min(args.timeout, 10.0))
                receipt["title"] = title
            except WebSocketError:
                raise
            except (TimeoutError, RuntimeError) as exc:
                receipt["warnings"].append(f"Could not set desktop thread title: {exc}")

    receipt["thread_id"] = thread_id
    receipt["session_model"] = session_config.get("model")
    receipt["session_reasoning_effort"] = session_config.get("reasoningEffort")
    # Discard stale buffered events collected prior to our turn/start, while noting any pre-existing turn IDs.
    for buffered in client.inbox:
        bparams = buffered.get("params") if isinstance(buffered.get("params"), dict) else {}
        if bparams.get("threadId") == thread_id:
            bturn = bparams.get("turnId") or (bparams.get("turn") or {}).get("id")
            if isinstance(bturn, str) and bturn:
                existing_turn_ids.add(bturn)
    client.inbox.clear()

    snapshots = {}
    if args.verify_readonly and verify_dir is not None:
        snapshots[verify_dir] = snapshot_git_worktree(verify_dir)
    elif args.verify_readonly:
        receipt["warnings"].append("Unable to determine the target working directory")

    client_message_id = f"sacha-{uuid.uuid4()}"
    turn_params: dict[str, object] = {
        "threadId": thread_id,
        "clientUserMessageId": client_message_id,
        "input": [{"type": "text", "text": prompt}],
    }
    if args.reasoning_effort:
        turn_params["effort"] = args.reasoning_effort
    if args.approval_policy:
        turn_params["approvalPolicy"] = args.approval_policy

    deadline = time.monotonic() + args.timeout
    # Once turn/start is transmitted, delivery is no longer "not_sent" if the RPC response is lost or times out.
    receipt["turn_state"] = "unknown"
    try:
        turn_res = client.request("turn/start", turn_params, timeout=min(args.timeout, 30.0))
    except (TimeoutError, EOFError, OSError, WebSocketError) as exc:
        receipt["errors"].append(
            f"turn/start outcome is unknown ({exc}); check thread status via 'status --thread {thread_id}' before retrying"
        )
        return
    except RuntimeError as exc:
        receipt["turn_state"] = "not_sent"
        receipt["errors"].append(str(exc))
        return

    turn = turn_res.get("turn") if isinstance(turn_res.get("turn"), dict) else {}
    turn_policy = turn_res.get("approvalPolicy") or turn.get("approvalPolicy")
    if isinstance(turn_policy, str) and turn_policy:
        receipt["approval_policy"] = turn_policy
    if args.approval_policy and receipt.get("approval_policy") and receipt["approval_policy"] != args.approval_policy:
        receipt["warnings"].append(
            f"Requested approvalPolicy={args.approval_policy}, but server reported approvalPolicy={receipt['approval_policy']}"
        )
    turn_id = turn.get("id")
    if not isinstance(turn_id, str) or not turn_id:
        receipt["errors"].append(
            f"turn/start returned no turn id; check thread status via 'status --thread {thread_id}' before retrying"
        )
        return
    merged_into_existing = turn_id in existing_turn_ids
    if merged_into_existing:
        receipt["warnings"].append(
            f"turn/start returned pre-existing turn {turn_id}; another client may have started a turn concurrently"
        )
    receipt.update(turn_id=turn_id, turn_state="running")

    auto_archive = bool(args.archive) or ((created_new_thread or inherited_archive) and not bool(args.no_archive))
    answers = CodexAnswers(receipt)
    saw_turn_started = False
    seen_user_messages: set[str] = set()
    own_user_message_seen = False
    foreign_user_message_seen = False
    saw_other_turn_event = False
    turn_cleanly_completed = False
    try:
        while True:
            event = client.next_event(deadline)
            method = event.get("method")
            params = event.get("params") if isinstance(event.get("params"), dict) else {}
            if params.get("threadId") != thread_id:
                continue
            event_turn = params.get("turnId") or (params.get("turn") or {}).get("id")
            if event_turn and event_turn != turn_id:
                if event_turn not in existing_turn_ids and method in ("turn/started", "item/started", "item/completed"):
                    saw_other_turn_event = True
                continue

            # Never answer server requests (approvals / desktop dynamic tools) on behalf of other clients or desktop UI.
            if "id" in event and event["id"] is not None:
                receipt["warnings"].append(f"Desktop interaction requested during turn: {method}")
                continue

            if method == "model/rerouted" and event_turn == turn_id:
                receipt["model_reroutes"].append({key: params.get(key) for key in ("fromModel", "toModel", "reason")})
                receipt["warnings"].append("Model rerouted during this turn; check model coverage")
            elif method == "turn/started":
                saw_turn_started = True
            elif method in ("item/started", "item/completed"):
                item = params.get("item") if isinstance(params.get("item"), dict) else {}
                item_type = item.get("type")
                if item_type == "userMessage":
                    item_key = item.get("id") if isinstance(item.get("id"), str) and item.get("id") else f"anon:{len(seen_user_messages)}"
                    seen_user_messages.add(item_key)
                    if item.get("clientId") == client_message_id:
                        own_user_message_seen = True
                    else:
                        foreign_user_message_seen = True
                    if len(seen_user_messages) > 1:
                        foreign_user_message_seen = True
                elif method == "item/completed" and item_type == "agentMessage":
                    answers.add(item.get("text"), item.get("phase"), item.get("id"))
            elif method == "turn/completed":
                finished = params.get("turn") if isinstance(params.get("turn"), dict) else {}
                turn_status = finished.get("status") or "completed"
                if foreign_user_message_seen or merged_into_existing or (
                    (not created_new_thread)
                    and (not saw_turn_started or not own_user_message_seen)
                ):
                    receipt["turn_state"] = "merged_concurrent"
                    receipt["archive_status"] = "skipped" if auto_archive else "not_requested"
                    receipt["archived"] = None
                    receipt["warnings"].append(
                        f"Turn {turn_id} did not exclusively match our prompt after turn/start; another client likely started or shared it concurrently"
                    )
                    receipt["errors"].append(
                        f"Turn {turn_id} could not be confirmed as exclusively ours; inspect desktop thread {thread_id} rather than trusting last_message"
                    )
                    return
                if turn_status == "completed":
                    turn_cleanly_completed = True
                    receipt.update(status="completed", turn_state="completed")
                    break
                receipt["turn_state"] = turn_status
                receipt["archive_status"] = "skipped" if auto_archive else "not_requested"
                receipt["archived"] = None
                err = finished.get("error")
                detail = err.get("message") if isinstance(err, dict) else None
                receipt["errors"].append(detail or f"Turn finished with status: {turn_status}")
                return
    except (TimeoutError, KeyboardInterrupt) as exc:
        if turn_cleanly_completed:
            receipt.update(status="completed", turn_state="completed")
            if auto_archive:
                receipt["archive_status"] = "skipped"
                receipt["archived"] = None
                receipt["warnings"].append(
                    f"Skipped auto-archive for thread {thread_id}: interrupted right after turn completion"
                )
            return
        receipt["turn_state"] = "timeout" if isinstance(exc, TimeoutError) else "interrupted"
        receipt["archive_status"] = "skipped" if auto_archive else "not_requested"
        receipt["archived"] = None
        receipt["errors"].append(str(exc) or "Turn wait stopped before completion")
        # Only auto-interrupt a newly created thread exclusively owned by this invocation;
        # never auto-interrupt a resumed thread or a newly created thread with pre-existing/foreign input.
        if created_new_thread and not foreign_user_message_seen and not merged_into_existing:
            try:
                client.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id}, timeout=5.0)
                receipt["interrupted"] = True
            except Exception as interrupt_exc:
                receipt["interrupted"] = False
                receipt["warnings"].append(f"Could not confirm turn/interrupt: {interrupt_exc}")
        else:
            receipt["interrupted"] = False
            reason = "newly created desktop turn with concurrent input" if created_new_thread else "resumed shared desktop turn"
            receipt["warnings"].append(
                f"Did not auto-interrupt {reason} {turn_id}; check desktop or run 'interrupt --thread {thread_id} --turn {turn_id}' explicitly"
            )
        return

    if args.verify_readonly:
        check_readonly_snapshots(receipt, snapshots)
        if receipt["readonly_check"] == "failed":
            receipt["warnings"].extend(receipt["readonly_violations"])
            receipt["errors"].append("Read-only verification failed: target worktree changed during turn")
            return
        if receipt["readonly_check"] == "passed":
            receipt["next_action"] = "只读工作区核对通过；请逐条回代码核实对方意见后再采纳。"
    else:
        receipt["next_action"] = "请结合真实代码与实测证据核实回复结果后再采纳。"
    if answers.warn_if_incomplete():
        receipt["next_action"] += " 未收到完整答复，不能据此认定评审通过。"

    if turn_cleanly_completed and auto_archive:
        archive_delay = getattr(args, "archive_delay", DEFAULT_ARCHIVE_DELAY_SECONDS)
        _schedule_archive_after_turn(
            client,
            control,
            lease_state,
            thread_id,
            turn_id,
            existing_turn_ids,
            saw_other_turn_event,
            archive_delay,
            min(args.timeout, 15.0),
            receipt,
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", help="Explicit loopback ws://127.0.0.1:<port> endpoint")
    parser.add_argument("--control-endpoint", help="Explicit loopback http://127.0.0.1:<port> host control endpoint")
    parser.add_argument("--state-file", type=Path, help="Explicit CodexDesktopHost state.json path")
    parser.add_argument("--result-file", type=Path, help="Write the JSON receipt to a new UTF-8 file")
    parser.add_argument("--timeout", type=float, default=600.0, help="Overall timeout in seconds")

    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument("--endpoint", default=argparse.SUPPRESS, help="Explicit loopback ws://127.0.0.1:<port> endpoint")
    sub_common.add_argument("--control-endpoint", default=argparse.SUPPRESS, help="Explicit loopback http://127.0.0.1:<port> host control endpoint")
    sub_common.add_argument("--state-file", type=Path, default=argparse.SUPPRESS, help="Explicit CodexDesktopHost state.json path")
    sub_common.add_argument("--result-file", type=Path, default=argparse.SUPPRESS, help="Write the JSON receipt to a new UTF-8 file")
    sub_common.add_argument("--timeout", type=float, default=argparse.SUPPRESS, help="Overall timeout in seconds")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe", parents=[sub_common], help="Check whether the local shared Codex app-server is reachable")

    list_cmd = sub.add_parser("list", parents=[sub_common], help="List recent desktop threads (active by default, or archived with --archived)")
    list_cmd.add_argument("--limit", type=int, default=20)
    list_cmd.add_argument("--archived", action="store_true", help="List archived desktop threads instead of active ones")

    status_cmd = sub.add_parser("status", parents=[sub_common], help="Read one thread's current status")
    status_cmd.add_argument("--thread", required=True)

    interrupt_cmd = sub.add_parser("interrupt", parents=[sub_common], help="Interrupt an active turn on a thread")
    interrupt_cmd.add_argument("--thread", required=True)
    interrupt_cmd.add_argument("--turn")

    archive_cmd = sub.add_parser("archive", parents=[sub_common], help="Archive a desktop thread")
    archive_cmd.add_argument("--thread", required=True)

    unarchive_cmd = sub.add_parser("unarchive", parents=[sub_common], help="Unarchive a desktop thread so it reappears in the active list")
    unarchive_cmd.add_argument("--thread", required=True)

    send_cmd = sub.add_parser("send", parents=[sub_common], help="Create or resume a shared desktop thread and run one turn")
    send_cmd.add_argument("--thread", help="Existing desktop thread ID to resume")
    send_cmd.add_argument("--cwd", type=Path, help="Working directory when creating a new thread")
    send_cmd.add_argument("--title", help="Concise display name for a newly created desktop thread")
    send_cmd.add_argument("--prompt-file", type=Path, required=True)
    send_cmd.add_argument("--model")
    send_cmd.add_argument("--reasoning-effort")
    send_cmd.add_argument(
        "--approval-policy",
        choices=APPROVAL_POLICIES,
        default=DEFAULT_APPROVAL_POLICY,
        help="Codex approval policy for this session/turn (default: never)",
    )
    send_cmd.add_argument(
        "--verify-readonly",
        action="store_true",
        help="Snapshot Git worktree before/after turn and fail if HEAD or files changed",
    )
    archive_group = send_cmd.add_mutually_exclusive_group()
    archive_group.add_argument("--archive", action="store_true", help="Archive the thread after a clean completed turn (default for newly created threads)")
    archive_group.add_argument("--no-archive", action="store_true", help="Keep a newly created thread active in Desktop instead of auto-archiving after completion")
    send_cmd.add_argument(
        "--archive-delay",
        type=float,
        default=DEFAULT_ARCHIVE_DELAY_SECONDS,
        help="Seconds to delay auto-archive via codex-desktop-host timer (default: 1800; 0 archives immediately)",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    if args.command == "list" and args.limit <= 0:
        parser.error("--limit must be positive")
    if args.command == "send":
        if bool(args.thread) == (args.cwd is not None):
            parser.error("send requires exactly one of --thread or --cwd")
        if args.thread and args.model:
            parser.error("--model cannot be combined with --thread when resuming an existing desktop session")
        if args.thread and args.title is not None:
            parser.error("--title cannot be combined with --thread when resuming an existing desktop session")
        if args.title is not None:
            try:
                normalize_thread_title(args.title)
            except ValueError as exc:
                parser.error(str(exc))
        if not math.isfinite(args.archive_delay) or args.archive_delay < 0:
            parser.error("--archive-delay must be finite and >= 0")
        if args.thread and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.thread):
            parser.error("--thread must be an exact session ID")
    if args.command in ("status", "interrupt", "archive", "unarchive") and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.thread):
        parser.error("--thread must be an exact session ID")

    receipt: dict[str, object] = {
        "status": "error",
        "command": args.command,
        "reachable": False,
        "endpoint": None,
        "endpoint_source": None,
        "control_endpoint": None,
        "state_file": None,
        "host_phase": None,
        "thread_id": getattr(args, "thread", None),
        "turn_id": getattr(args, "turn", None),
        "turn_state": "not_sent" if args.command == "send" else None,
        "last_message": None,
        "errors": [],
        "warnings": [],
    }
    if args.command == "send":
        auto_archive_requested = bool(args.archive) or (args.cwd is not None and not bool(args.no_archive))
        receipt["title"] = None
        receipt["approval_policy"] = None
        receipt["readonly_violations"] = []
        receipt["readonly_check"] = "unverified" if args.verify_readonly else "not_requested"
        receipt["requested_model"] = args.model
        receipt["requested_reasoning_effort"] = args.reasoning_effort
        receipt["session_model"] = None
        receipt["session_reasoning_effort"] = None
        receipt["model_reroutes"] = []
        receipt["answer_messages"] = []
        receipt["next_action"] = None
        receipt["archive_status"] = "skipped" if auto_archive_requested else "not_requested"
        receipt["archived"] = None
        receipt["archive_after"] = None

    try:
        check_result_file(args.result_file)
    except OSError as exc:
        receipt["errors"].append(str(exc))
        return emit_result(receipt, None, 4)

    client: AppServerRpcClient | None = None
    try:
        endpoint, host, port, meta = resolve_endpoint(args.endpoint, args.state_file, getattr(args, "control_endpoint", None))
        receipt.update(
            endpoint=endpoint,
            endpoint_source=meta["source"],
            control_endpoint=meta["control_endpoint"],
            state_file=meta["state_file"],
            host_phase=meta["host_phase"],
        )
        control: HostControlClient | None = None
        if meta["control_host"] and meta["control_port"]:
            control = HostControlClient(str(meta["control_host"]), int(meta["control_port"]), timeout=min(args.timeout, 15.0))
        client = AppServerRpcClient(host, port, timeout=min(args.timeout, 15.0))
        client.initialize()
        receipt["reachable"] = True
        if args.command == "probe":
            handle_probe(client, receipt)
        elif args.command == "list":
            handle_list(client, args, receipt)
        elif args.command == "status":
            handle_status(client, args, receipt)
        elif args.command == "interrupt":
            handle_interrupt(client, args, receipt)
        elif args.command == "archive":
            handle_archive(client, args, receipt, control)
        elif args.command == "unarchive":
            handle_unarchive(client, args, receipt, control)
        elif args.command == "send":
            handle_send(client, args, receipt, control)
    except (ValueError, OSError, EOFError, WebSocketError, RuntimeError, TimeoutError) as exc:
        receipt["errors"].append(str(exc))
    except KeyboardInterrupt:
        if receipt["status"] == "completed":
            if args.command == "send" and receipt.get("archive_status") not in ("scheduled", "succeeded", "rejected", "unknown", "not_requested"):
                receipt.update(archive_status="skipped", archived=None)
                receipt["warnings"].append("Skipped auto-archive after turn completion due to KeyboardInterrupt")
        else:
            raise
    finally:
        if client is not None:
            client.close()

    _append_auth_hint_if_needed(receipt)
    ok = receipt["status"] in ("ok", "completed")
    return emit_result(receipt, args.result_file, 0 if ok else 2)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
