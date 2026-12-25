"""Watch engines: pure-Python HttpEngine only.

`HttpEngine` watches Twitch (HLS playlist + segment HEAD) and Kick (viewer WebSocket)
without a browser. Browser sign-in still uses Chrome through login_window.py.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Protocol

from .models import Platform


class Engine(Protocol):
    name: str

    def start(self, platform: Platform, login: str) -> None: ...
    def stop(self) -> None: ...
    def healthy(self) -> bool: ...


async def _http_runner(platform: Platform, login: str, stop: threading.Event,
                       on_cycle: Any) -> None:
    """Run the platform's pure-Python watch loop until stop is set."""
    from .http_watch import kick_watch_loop, twitch_watch_loop

    event = asyncio.Event()

    async def bridge() -> None:
        while not stop.is_set():
            await asyncio.sleep(0.1)
        event.set()

    watcher = asyncio.create_task(bridge())
    try:
        if platform is Platform.KICK:
            from .clients import KickClient

            client = KickClient()
            await kick_watch_loop(client, login, event, on_cycle)
        else:
            from .clients import TwitchClient

            client = TwitchClient()
            await twitch_watch_loop(client, login, event, on_cycle)
    finally:
        watcher.cancel()


class HttpEngine:
    """Pure-Python watch engine: no browser, one background thread per instance."""

    name = "http"

    def __init__(self, stale_after_s: float = 90.0) -> None:
        self.stale_after_s = stale_after_s
        self._stop: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._last_ok: float | None = None
        self._lock = threading.Lock()

    def _mark(self, ok: bool) -> None:
        if ok:
            with self._lock:
                self._last_ok = time.monotonic()

    def start(self, platform: Platform, login: str) -> None:
        self.stop()
        stop = threading.Event()
        with self._lock:
            self._last_ok = None
        self._stop = stop

        def target() -> None:
            try:
                asyncio.run(_http_runner(platform, login, stop, self._mark))
            except Exception:  # noqa: BLE001 - unhealthy is the answer, never crash the loop
                pass

        thread = threading.Thread(target=target, daemon=True,
                                  name=f"http-watch-{platform.value}")
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        stop, self._stop = self._stop, None
        if stop is not None:
            stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def healthy(self) -> bool:
        thread = self._thread
        if thread is None or not thread.is_alive():
            return False
        with self._lock:
            last = self._last_ok
        return last is not None and time.monotonic() - last <= self.stale_after_s

    def challenged(self) -> bool:
        return False


def make_engine(mode: str) -> Engine:
    if mode not in ("auto", "http"):
        raise ValueError(f"unsupported engine {mode!r}; use auto or http")
    return HttpEngine()
