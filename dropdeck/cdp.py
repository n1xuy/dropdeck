"""Minimal Chrome DevTools Protocol client over a websocket (synchronous).

Used by the login window: read cookies with Storage.getCookies and watch GQL requests with
the Network domain. No Runtime / JS injection, so Twitch does not flag the window.
"""

from __future__ import annotations

import json
import time
from typing import Any

from websockets.sync.client import connect


class CDPError(RuntimeError):
    pass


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
            self._events.append(data)

    def drain_events(self) -> list[dict[str, Any]]:
        events, self._events = self._events, []
        return events
