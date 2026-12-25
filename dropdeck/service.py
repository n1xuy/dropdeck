"""One thread owns the database, the miner and the action queue.

The web server runs in another thread; it may only read the cached snapshot and put
actions on the queue. That keeps sqlite3 single-threaded and needs no locking in Store.
"""

from __future__ import annotations

import queue
import threading
import time
from datetime import datetime
from typing import Any, Callable

from . import actions
from . import notify as notify_mod
from . import state as ui_state
from .auth_flow import AuthFlow
from .config import Config
from .guard import Guard, today_stats
from .miner import Miner
from .models import Platform
from .store import Store

ACTIONS_PER_TICK = 10
BUSY_MESSAGE = "service busy - the miner is in the middle of a tick"

REASON_TEXT = {
    "quiet_hours": "Quiet hours active - mining paused",
    "daily_limit": "Daily watch limit reached - mining paused",
    "all_done": "All watched drops claimed - stopped",
}


class Service:
    def __init__(
        self,
        store: Store,
        cfg: Config,
        miners: dict[Platform, Miner] | Miner,
        refresh: Callable[[], None] | None = None,
        claim: Callable[[], object] | None = None,
        tick_s: float | None = None,
        refresh_s: float | None = None,
        clock: Callable[[], float] = time.time,
        notify: Callable[[str, str, Any], bool] | None = None,
    ) -> None:
        self.store = store
        self.cfg = cfg
        if store is not None:
            cfg.migrate_watchlist(store)
        if isinstance(miners, Miner):
            platform = getattr(miners, "platform_filter", None) or Platform.KICK
            self.miners: dict[Platform, Miner] = {platform: miners}
        else:
            self.miners = {Platform(k): v for k, v in miners.items() if v is not None}
        self.refresh = refresh
        self.claim = claim
        # Fixed intervals (tests / callers) win; otherwise read config on every step so
        # Settings changes apply live.
        self._fixed_tick = tick_s
        self._fixed_refresh = refresh_s
        self.clock = clock
        self.last_error = ""
        self.auth = AuthFlow()
        self.guard = Guard()
        self._notify = notify or notify_mod.send
        self._last_decision_id = int(
            store.conn.execute("SELECT COALESCE(MAX(id), 0) FROM decisions").fetchone()[0]
        )
        self._summary_day = datetime.now().astimezone().date().isoformat()
        self._guard_state: dict[str, Any] = {}

        self._queue: queue.Queue[tuple[Callable[[], object], queue.Queue]] = queue.Queue()
        self._lock = threading.Lock()
        self._snapshot: dict[str, Any] = {}
        self._running = False
        self.shutdown_requested = False
        self._last_refresh = float("-inf")
        self._last_tick = float("-inf")
        self.refresh_snapshot()

    # ------------------------------------------------------------------ http side

    @property
    def running(self) -> bool:
        return self._running and not self.shutdown_requested

    def stop(self) -> None:
        self._running = False
        self.auth.cancel()

    def request_shutdown(self) -> None:
        """The Quit button: stop serving, stop mining, let the launcher clean up."""
        self.shutdown_requested = True
        self._running = False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._snapshot)

    def submit_action(self, payload: dict[str, Any], timeout: float = 30.0) -> tuple[int, str]:
        """Hand a structured action (the web buttons) to the service thread."""
        reply: queue.Queue = queue.Queue(maxsize=1)

        def job():
            result = actions.run_action(self.store, self.cfg, payload, auth=self.auth)
            action = payload.get("action")
            if action in ("watch", "unwatch", "unpin", "priority", "set-platform"):
                # re-evaluate the miner right away (unwatch/disable must stop within a
                # second, not at the next health_tick_s)
                self._last_tick = float("-inf")
            if action in ("watch", "unwatch", "unpin", "refresh"):
                # channel discovery happens in refresh; only watching needs it
                self._last_refresh = float("-inf")
            return result

        self._queue.put((job, reply))
        try:
            return reply.get(timeout=timeout)
        except queue.Empty:
            return 503, BUSY_MESSAGE

    # ------------------------------------------------------------------ intervals

    def _tick_interval(self) -> float:
        if self._fixed_tick is not None:
            return max(0.01, float(self._fixed_tick))
        try:
            return max(0.01, float(self.cfg.miner.get("health_tick_s", 20)))
        except (TypeError, ValueError):
            return 20.0

    def _refresh_interval(self) -> float:
        if self._fixed_refresh is not None:
            return max(0.01, float(self._fixed_refresh))
        try:
            return max(0.01, float(self.cfg.miner.get("progress_verify_s", 120)))
        except (TypeError, ValueError):
            return 120.0

    # ------------------------------------------------------------------ service side

    def tick(self) -> None:
        self._running = True
        self._last_tick = self.clock()
        self._drain_actions()
        if self.auth.take_saved():
            self._last_refresh = float("-inf")
        self._maybe_refresh()
        self._tick_miner()
        self.refresh_snapshot()

    def step(self) -> None:
        """Loop entry for the dashboard: every call answers actions and rebuilds the snapshot
        (so the live clock ticks in seconds), while the miner tick and platform refresh run
        on their own intervals."""
        self._running = True
        self._drain_actions()
        if self.auth.take_saved():
            self._last_refresh = float("-inf")
        if self._last_refresh == float("-inf"):
            self.refresh_snapshot()
            self._maybe_refresh()
        now = self.clock()
        if now - self._last_tick >= self._tick_interval():
            self._last_tick = now
            self._maybe_refresh()
            self._tick_miner()
        self.refresh_snapshot()

    def refresh_snapshot(self) -> None:
        snap = ui_state.snapshot(
            self.store, self.cfg, self.miners,
            auth=self.auth.status(), guard_state=self._guard_state,
        )
        with self._lock:
            self._snapshot = snap

    def _drain_actions(self) -> None:
        for _ in range(ACTIONS_PER_TICK):
            try:
                job, reply = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                reply.put((200, str(job() or "")))
            except Exception as exc:  # noqa: BLE001 - never kill the loop for one action
                reply.put((500, f"action failed: {exc}"))

    def _maybe_refresh(self) -> None:
        if self.refresh is None:
            return
        if self.clock() - self._last_refresh < self._refresh_interval():
            return
        self._last_refresh = self.clock()
        try:
            self.refresh()
            self.last_error = ""
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"refresh failed: {type(exc).__name__}: {exc}"
            self.store.decide(Platform.KICK, "refresh_failed", {"error": str(exc)})
            return
        if self.claim is not None:
            try:
                self.claim()
            except Exception as exc:  # noqa: BLE001 - never kill the loop for a claim
                self.last_error = f"claim failed: {type(exc).__name__}: {exc}"
        self._notify_new_decisions()

    def _auto_claim(self) -> None:
        """Honour the saved claims policy without waiting for a button click."""
        if self.claim is None:
            return
        try:
            self.claim()
        except Exception:  # noqa: BLE001 - claiming must never stop watching
            pass

    def _notify_new_decisions(self) -> None:
        rows = self.store.conn.execute(
            "SELECT id, platform, kind, detail FROM decisions WHERE id > ? ORDER BY id",
            (self._last_decision_id,),
        ).fetchall()
        for row in rows:
            self._last_decision_id = max(self._last_decision_id, int(row["id"]))
            if row["kind"] in ("engine_error", "engine_unhealthy", "engine_challenged",
                               "claim_failed", "refresh_failed"):
                self._notify("DropDeck needs attention", f"{row['platform']}: {row['kind']}", self.cfg)

    def _evaluate_guard(self) -> dict[str, Any]:
        self._guard_state = self.guard.evaluate(self.cfg, self.store, self.clock)
        return self._guard_state

    def _daily_summary(self) -> None:
        """One local summary toast per day (on launch and when the date rolls over)."""
        today = datetime.now().astimezone().date().isoformat()
        if today == self._summary_day:
            return
        self._summary_day = today
        if not self.guard.should_notify("daily:" + today):
            return
        stats = today_stats(self.store, self.clock)
        minutes = stats["watched_seconds"] // 60
        self._notify("DropDeck daily summary",
                     f"Watched {minutes} min · Claimed {stats['claimed']} drops · "
                     f"Errors {stats['errors']}", self.cfg)

    def _tick_miner(self) -> None:
        was_paused = self.guard.paused_reason
        state = self._evaluate_guard()
        self._notify_new_decisions()
        self._daily_summary()

        reason = state["reason"]
        if reason:
            if not was_paused and self.guard.should_notify("pause:" + reason + ":" +
                                                           datetime.now().astimezone().date().isoformat()):
                summary = state["summary"]
                text = REASON_TEXT.get(reason, reason)
                self._notify("DropDeck paused",
                             f"{text} (watched {summary['watched_seconds'] // 60} min today, "
                             f"claimed {summary['claimed']})", self.cfg)
            for miner in self.miners.values():
                if miner.status.state.value == "Watching":
                    miner.stop_watching("guard:" + reason)
            return

        for miner in self.miners.values():
            try:
                miner.tick()
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"miner failed: {type(exc).__name__}: {exc}"
                platform = (miner.platform_filter or miner.platform or Platform.KICK)
                self.store.decide(platform, "tick_error", {"error": str(exc)})
