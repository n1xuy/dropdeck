"""One thread owns the database, the miner and the command queue.

The web server runs in another thread; it may only read the cached snapshot and put
commands on the queue. That keeps sqlite3 single-threaded and needs no locking in Store.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable

from .config import Config
from .miner import Miner
from .models import Platform
from .store import Store
from .ui import state as ui_state
from .ui.commands import ACTIONS, run_action, run_command

COMMANDS_PER_TICK = 10
BUSY_MESSAGE = "service busy - the miner is in the middle of a tick"


class Service:
    def __init__(
        self,
        store: Store,
        cfg: Config,
        miner: Miner,
        refresh: Callable[[], None] | None = None,
        tick_s: float = 20.0,
        refresh_s: float = 120.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.cfg = cfg
        self.miner = miner
        self.refresh = refresh
        self.tick_s = max(0.01, float(tick_s))
        self.refresh_s = max(0.01, float(refresh_s))
        self.clock = clock
        self.last_error = ""

        self._queue: queue.Queue[tuple[Any, queue.Queue]] = queue.Queue()
        self._lock = threading.Lock()
        self._snapshot: dict[str, Any] = {}
        self._running = False
        self._last_refresh = float("-inf")  # refresh on the first tick, so the page is never empty
        self._last_tick = float("-inf")
        self.refresh_snapshot()

    # ------------------------------------------------------------------ http side

    @property
    def running(self) -> bool:
        return self._running

    def stop(self) -> None:
        self._running = False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._snapshot)

    def submit(self, line: str, timeout: float = 10.0) -> tuple[int, str]:
        """Hand a terminal command to the service thread and wait for its text answer."""
        return self._submit(lambda: run_command(self.store, self.cfg, line)[1], timeout)

    def submit_action(self, payload: dict[str, Any], timeout: float = 10.0) -> tuple[int, str]:
        """Hand a structured action (the web buttons) to the service thread."""
        return self._submit(lambda: run_action(self.store, self.cfg, payload), timeout)

    def _submit(self, job: Callable[[], object], timeout: float) -> tuple[int, str]:
        reply: queue.Queue = queue.Queue(maxsize=1)
        self._queue.put((job, reply))
        try:
            return reply.get(timeout=timeout)
        except queue.Empty:
            return 503, BUSY_MESSAGE

    # ------------------------------------------------------------------ service side

    def tick(self) -> None:
        self._running = True
        self._last_tick = self.clock()
        self._drain_commands()
        self._maybe_refresh()
        self._tick_miner()
        self.refresh_snapshot()

    def step(self) -> None:
        """Cheap loop entry for `drops serve`: answer commands and rebuild the snapshot
        every call (so the live clock ticks in seconds), but only tick the miner and pull
        the platforms on their own intervals."""
        self._running = True
        self._drain_commands()
        now = self.clock()
        if now - self._last_tick >= self.tick_s:
            self._last_tick = now
            self._maybe_refresh()
            self._tick_miner()
        self.refresh_snapshot()

    def refresh_snapshot(self) -> None:
        snap = ui_state.snapshot(self.store, self.cfg, self.miner)
        with self._lock:
            self._snapshot = snap

    def _drain_commands(self) -> None:
        for _ in range(COMMANDS_PER_TICK):
            try:
                job, reply = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                reply.put((200, ui_state.render_text(job())))
            except Exception as exc:  # noqa: BLE001 - never kill the loop for one command
                reply.put((500, f"command failed: {type(exc).__name__}: {exc}"))

    def _maybe_refresh(self) -> None:
        if self.refresh is None:
            return
        if self.clock() - self._last_refresh < self.refresh_s:
            return
        self._last_refresh = self.clock()
        try:
            self.refresh()
            self.last_error = ""
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"refresh failed: {type(exc).__name__}: {exc}"
            self.store.decide(Platform.KICK, "refresh_failed", {"error": str(exc)})

    def _tick_miner(self) -> None:
        try:
            self.miner.tick()
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"miner failed: {type(exc).__name__}: {exc}"
            self.store.decide(self.miner.platform or Platform.KICK, "tick_error",
                              {"error": str(exc)})
