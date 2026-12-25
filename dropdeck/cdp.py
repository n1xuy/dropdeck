"""Minimal Chrome DevTools Protocol client over a websocket (synchronous).

Used by the login window and the watch engine: cookies via Storage/Network, GQL requests via
the Network domain, page health via Runtime.evaluate. Launching our own Chrome and talking CDP
directly avoids Playwright's automation fingerprint (Twitch login) and its one-instance-per-thread
restriction (two watch engines at once).
"""

from __future__ import annotations

import json
import socket
import time
from typing import Any

import httpx
from websockets.sync.client import connect


class CDPError(RuntimeError):
    pass


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_cdp(endpoint: str, timeout_s: float = 40.0, cancel: Any = None) -> str:
    """Wait for Chrome's devtools endpoint and return its browser websocket URL."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if cancel is not None and cancel.is_set():
            raise CDPError("cancelled")
        try:
            response = httpx.get(f"{endpoint}/json/version", timeout=2.0)
            if response.status_code == 200:
                ws = response.json().get("webSocketDebuggerUrl")
                if ws:
                    return ws
        except Exception:
            pass
        if cancel is not None:
            if cancel.wait(0.5):
                raise CDPError("cancelled")
        else:
            time.sleep(0.5)
    raise CDPError("the browser did not expose a devtools endpoint")


class CDP:
    def __init__(self, ws_url: str, timeout: float = 15.0) -> None:
        self._ws = connect(ws_url, max_size=None, open_timeout=timeout)
        self._next_id = 0
        self._events: list[dict[str, Any]] = []

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:
            pass

    def call(self, method: str, params: dict[str, Any] | None = None,
             session_id: str | None = None, timeout: float = 15.0) -> dict[str, Any]:
        self._next_id += 1
        message: dict[str, Any] = {
            "id": self._next_id,
            "method": method,
            "params": params or {},
        }
        if session_id:
            message["sessionId"] = session_id
        self._ws.send(json.dumps(message))
        deadline = time.time() + timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError(f"CDP {method} timed out")
            raw = self._ws.recv(timeout=remaining)
            data = json.loads(raw)
            if data.get("id") == message["id"]:
                if "error" in data:
                    raise CDPError(f"{method}: {data['error']}")
                return data.get("result") or {}
            # Two tabs share this websocket and emit many events; keep only a bounded
            # tail so a long-running session cannot grow memory through this buffer.
            if len(self._events) >= 200:
                del self._events[:100]
            self._events.append(data)

    def drain_events(self) -> list[dict[str, Any]]:
        events, self._events = self._events, []
        return events
