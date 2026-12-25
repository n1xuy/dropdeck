"""Loopback HTTP frontend for the dashboard: stdlib only.

Handlers never touch the database or the miner. They read the service's cached snapshot and
hand actions to the service thread through its queue.
"""

from __future__ import annotations

import ipaddress
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from ..actions import ACTIONS
from ..service import Service
from .page import APP_JS, LOGO_PNG, PAGE, STYLES_CSS

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
ACTION_TIMEOUT_S = 30.0


def _host_is_loopback(value: str | None) -> bool:
    """True for a Host header or origin that names this machine's loopback address."""
    text = (value or "").strip().lower()
    if not text:
        return False
    if "://" in text:
        text = urlsplit(text).netloc
    try:
        host = urlsplit("//" + text).hostname
    except ValueError:
        return False
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _origin_allowed(origin: str | None, host_header: str) -> bool:
    origin = (origin or "").strip()
    if not origin:
        return True
    if origin.lower() == "null":
        return False
    parsed = urlsplit(origin)
    return (parsed.scheme == "http"
            and _host_is_loopback(parsed.netloc)
            and parsed.netloc.lower() == host_header.strip().lower())


class Handler(BaseHTTPRequestHandler):
    server_version = "DropDeck"
    service: Service  # set on the subclass created by make_server

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the console quiet
        return

    # ---------------------------------------------------------------- plumbing

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    # ---------------------------------------------------------------- routes

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if not _host_is_loopback(self.headers.get("Host")):
            self._json(403, {"ok": False, "error": "forbidden host"})
            return
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        if self.path == "/styles.css":
            self._send(200, STYLES_CSS.encode("utf-8"), "text/css; charset=utf-8")
            return
        if self.path == "/app.js":
            self._send(200, APP_JS.encode("utf-8"), "text/javascript; charset=utf-8")
            return
        if self.path in ("/logo.png", "/favicon.ico"):
            self._send(200, LOGO_PNG, "image/png")
            return
        if self.path == "/api/state":
            self._json(200, {"ok": True, "state": self.service.snapshot()})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        host = self.headers.get("Host") or ""
        if not _host_is_loopback(host):
            self._json(403, {"ok": False, "error": "forbidden host"})
            return
        if not _origin_allowed(self.headers.get("Origin"), host):
            self._json(403, {"ok": False, "error": "forbidden origin"})
            return
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self._json(415, {"ok": False, "error": "Content-Type must be application/json"})
            return
        if self.path != "/api/action":
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, TypeError):
            self._json(400, {"ok": False, "error": "body must be JSON"})
            return
        if not isinstance(payload, dict):
            self._json(400, {"ok": False, "error": "body must be a JSON object"})
            return
        action = payload.get("action")
        if action == "quit":
            self.service.request_shutdown()
            self._json(200, {"ok": True, "output": "stopping DropDeck - closing browsers"})
            return
        if action not in ACTIONS:
            self._json(400, {"ok": False, "error": f"unknown action {action!r}"})
            return
        status, output = self.service.submit_action(payload, timeout=ACTION_TIMEOUT_S)
        self._json(status, {"ok": status == 200, "output": output})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets two servers bind the same port, so a stale instance
    # would silently steal it. Keep the Unix behaviour (reuse is harmless there).
    allow_reuse_address = sys.platform != "win32"


def make_server(service: Service, host: str = DEFAULT_HOST,
                port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"service": service})
    try:
        return _Server((host, port), handler)
    except OSError as exc:
        raise OSError(f"port {port} is already in use on {host}: {exc}") from exc


def serve_in_thread(server: ThreadingHTTPServer) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, name="dropdeck-web", daemon=True)
    thread.start()
    return thread
