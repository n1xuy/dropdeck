"""Background sign-in for the web dashboard.

The web button calls `start(platform)`; a daemon thread opens the Chrome login window
(login_window.open_login_window) and waits for the session cookie. The page polls
`status()` through the service snapshot. When a session is saved, `take_saved()` tells the
service to refresh accounts and campaigns on its own thread.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from .models import Platform

DEFAULT_TIMEOUT_S = 1800


class AuthFlow:
    def __init__(self, runner: Callable[[Platform, int], tuple[Any, dict[str, Any]]] | None = None) -> None:
        self._runner = runner
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {"platform": None, "state": "idle", "message": ""}
        self._saved: str | None = None
        self._thread: threading.Thread | None = None

    def _default_runner(self, platform: Platform, timeout_s: int) -> tuple[Any, dict[str, Any]]:
        from .login_window import open_login_window

        return open_login_window(platform, timeout_s=timeout_s, cancel=self._cancel)

    def status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def start(self, platform: Platform, timeout_s: int = DEFAULT_TIMEOUT_S) -> str:
        with self._lock:
            if self._state.get("state") == "waiting":
                current = self._state.get("platform")
                if current == platform.value:
                    return f"{platform.label} sign-in is already waiting for the browser window"
                return f"{self._state.get('platform')} sign-in is still in progress; finish or close it first"
            self._cancel.clear()
            self._state = {
                "platform": platform.value,
                "state": "waiting",
                "message": (f"Sign in to {platform.label} in the Chrome window that just opened. "
                            f"Leave it open until the session is detected."),
            }
        thread = threading.Thread(
            target=self._run, args=(platform, timeout_s), name="dropdeck-auth", daemon=True
        )
        self._thread = thread
        thread.start()
        return f"opening Chrome for {platform.label} sign-in"

    def _run(self, platform: Platform, timeout_s: int) -> None:
        try:
            runner = self._runner or self._default_runner
            _path, info = runner(platform, timeout_s)
        except Exception as exc:  # noqa: BLE001 - surface the error to the page
            with self._lock:
                self._state = {
                    "platform": platform.value,
                    "state": "error",
                    "message": f"{platform.label} sign-in failed: {exc}",
                }
            return
        with self._lock:
            self._saved = platform.value
            self._state = {
                "platform": platform.value,
                "state": "saved",
                "message": (f"{platform.label} session saved "
                            f"({info.get('cookies', 0)} cookies, {info.get('hashes', 0)} hashes)"),
            }

    def cancel(self, timeout: float = 8.0) -> None:
        """Stop an active sign-in and wait for its browser window to close."""
        self._cancel.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)

    def take_saved(self) -> str | None:
        with self._lock:
            saved = self._saved
            self._saved = None
            return saved

    def clear(self) -> None:
        with self._lock:
            if self._state.get("state") != "waiting":
                self._state = {"platform": None, "state": "idle", "message": ""}
