"""Loopback-only receiver used by the Chrome extension to sync profile data."""

from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable


MAX_REQUEST_BYTES = 512 * 1024


def is_cookie_header(value: str) -> bool:
    """Accept only a semicolon-separated HTTP Cookie header value."""
    if not value or "\r" in value or "\n" in value:
        return False
    pairs = value.split(";")
    return all("=" in pair and bool(pair.split("=", 1)[0].strip()) for pair in pairs)


@dataclass(frozen=True, slots=True)
class ShopeeProfileData:
    cookies: str
    user_name: str = ""
    user_id: str = ""
    extension_version: str = ""
    received_at: float = 0.0
    last_checked_at: float = 0.0
    is_online: bool | None = None
    check_message: str = ""


class _Receiver(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        callback: Callable[[str, ShopeeProfileData], None],
        status_callback: Callable[[str, str, str], None] | None = None,
    ) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.callback = callback
        self.status_callback = status_callback
        self.tokens: dict[str, str] = {}
        self.tokens_lock = threading.Lock()


class _Handler(BaseHTTPRequestHandler):
    server: _Receiver

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        if self.path != "/health":
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        self._send_json(200, {"ok": True})

    def do_POST(self) -> None:
        if self.path != "/profile-data":
            self._send_json(404, {"ok": False, "error": "not found"})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid content length"})
            return

        if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
            self._send_json(413, {"ok": False, "error": "request is too large"})
            return

        try:
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            self._send_json(400, {"ok": False, "error": "invalid JSON"})
            return

        if not isinstance(payload, dict):
            self._send_json(400, {"ok": False, "error": "invalid payload"})
            return

        token = payload.get("token")
        with self.server.tokens_lock:
            profile_directory = self.server.tokens.get(token) if isinstance(token, str) else None
        if profile_directory is None:
            self._send_json(403, {"ok": False, "error": "invalid sync token"})
            return

        sync_status = payload.get("status")
        if sync_status in {"login_required", "temporary_error"}:
            if self.server.status_callback is not None:
                raw_message = payload.get("message", "")
                fallback = (
                    "กรุณาเข้าสู่ระบบ Shopee"
                    if sync_status == "login_required"
                    else "Shopee API ขัดข้องชั่วคราว"
                )
                message = str(raw_message).strip()[:300] or fallback
                self.server.status_callback(profile_directory, sync_status, message)
            self._send_json(200, {"ok": True, "profile": profile_directory})
            return

        cookies = payload.get("cookies")
        if not isinstance(cookies, str) or not is_cookie_header(cookies):
            self._send_json(400, {"ok": False, "error": "Cookie header is required"})
            return

        raw_name = payload.get("userName", "")
        raw_id = payload.get("userId", "")
        raw_extension_version = payload.get("extensionVersion", "")
        user_name = str(raw_name).strip()[:200] if raw_name is not None else ""
        user_id = str(raw_id).strip()[:100] if raw_id is not None else ""
        extension_version = (
            str(raw_extension_version).strip()[:50]
            if raw_extension_version is not None
            else ""
        )
        data = ShopeeProfileData(
            cookies=cookies,
            user_name=user_name,
            user_id=user_id,
            extension_version=extension_version,
            received_at=time.time(),
        )

        self.server.callback(profile_directory, data)
        self._send_json(200, {"ok": True, "profile": profile_directory})


class ProfileSyncServer:
    """Run a token-protected HTTP receiver on a random loopback port."""

    def __init__(
        self,
        callback: Callable[[str, ShopeeProfileData], None],
        status_callback: Callable[[str, str, str], None] | None = None,
    ) -> None:
        self._server = _Receiver(callback, status_callback)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="shopee-profile-sync",
            daemon=True,
        )
        self._thread.start()

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    def register_profile(self, profile_directory: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._server.tokens_lock:
            stale_tokens = [
                key
                for key, value in self._server.tokens.items()
                if value == profile_directory
            ]
            for stale_token in stale_tokens:
                del self._server.tokens[stale_token]
            self._server.tokens[token] = profile_directory
        return token

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)
