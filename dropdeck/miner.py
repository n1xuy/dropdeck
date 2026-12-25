"""The miner: a state machine, not a pile of timers.

States: IDLE -> SELECTING -> WATCHING -> (health tick) -> WATCHING | RE-SELECT | BACKOFF -> IDLE
Every transition is written to the decisions table with its reason.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Protocol

from .accounts import session_present
from .config import Config, Policy
from .engine import Engine, make_engine
from .models import Campaign, Channel, Platform, utcnow
from .select import choose, last_mined, penalize
from .store import Store


class State(str, Enum):
    IDLE = "Idle"
    SELECTING = "Selecting"
    WATCHING = "Watching"
    BACKOFF = "Backoff"
    PAUSED = "Paused"


class LiveChecker(Protocol):
    def is_live(self, platform: Platform, login: str) -> bool | None: ...


@dataclass
class Status:
    state: State = State.IDLE
    campaign: str | None = None
    channel: str | None = None
    detail: str = ""
    minutes_mined: int = 0
    last_progress_at: float = field(default_factory=time.time)
    watching_since: float | None = None


class Miner:
    def __init__(
        self,
        store: Store,
        cfg: Config,
        checker: LiveChecker | None = None,
        engine_factory: Callable[[str], Engine] = make_engine,
        clock: Callable[[], float] = time.time,
        platform_filter: Platform | None = None,
    ) -> None:
        self.store = store
        self.platform_filter = platform_filter
        self.cfg = cfg
        self.checker = checker
        self.engine_factory = engine_factory
        self.clock = clock
        self.engine: Engine | None = None
        self.status = Status()
        self.session_id: int | None = None
        self.platform: Platform | None = None
        self.campaign_id: str | None = None
        self.stall_restarts = 0
        self._progress_marker = (0, self.clock())
        self._challenge_until = 0.0
        self._engine_restarts = 0
        self._heartbeat_blocked_until = 0.0
        self.last_verified_at: float | None = None  # set by the service after a successful progress refresh

    # ------------------------------------------------------------------ engine choice

    def _engine_mode(self, campaign: Campaign) -> str:
        """Auto picks the low-memory engine per platform unless disabled or on cooldown."""
        if self.cfg.engine == "auto" and self.clock() >= self._heartbeat_blocked_until:
            if (campaign.platform is Platform.TWITCH
                    and bool(self.cfg.miner.get("twitch_heartbeat", True))):
                return "twitch_heartbeat"
            if (campaign.platform is Platform.KICK
                    and bool(self.cfg.miner.get("kick_websocket", True))):
                return "kick_websocket"
        return self.cfg.engine

    def _switch_to_browser(self, campaign: Campaign, channel: str,
                           reason: str, detail: str) -> None:
        """Fall back from Twitch heartbeat to real browser playback without dropping the session."""
        try:
            if self.engine is not None:
                self.engine.stop()
            engine = self.engine_factory(self.cfg.engine)
            engine.start(campaign.platform, channel)
        except Exception as exc:  # noqa: BLE001 - normal unhealthy handling takes over
            self.engine = None
            self.store.decide(campaign.platform, "engine_error",
                              {"fallback": reason, "error": str(exc)},
                              campaign_id=campaign.campaign_id)
            return
        self.engine = engine
        self._unhealthy_streak = 0
        self._engine_restarts = 0
        self.stall_restarts = 0
        self._progress_marker = (self.status.minutes_mined, self.clock())
        self._heartbeat_blocked_until = self.clock() + 1800.0
        self.status.detail = f"{engine.name} engine (心跳已回退)"
        self.store.decide(campaign.platform, "heartbeat_fallback",
                          {"channel": channel, "reason": reason, "detail": detail},
                          campaign_id=campaign.campaign_id)

    # ------------------------------------------------------------------ selection

    def _live_status(self, platform: Platform, login: str) -> dict | None:
        """{'live', 'category'} from the checker; falls back to is_live-only checkers."""
        if self.checker is None:
            return None
        fn = getattr(self.checker, "channel_status", None)
        if fn is not None:
            try:
                return fn(platform, login)
            except Exception:  # noqa: BLE001 - unknown is a valid answer
                return None
        live = self.checker.is_live(platform, login)
        return None if live is None else {"live": bool(live), "category": None}

    @staticmethod
    def _wrong_category(campaign: Campaign, status: dict | None) -> bool:
        if not status or not campaign.slug:
            return False
        category = status.get("category")
        if not category:
            return False
        return str(category).lower() != str(campaign.slug).lower()

    def candidates(self) -> list[Campaign]:
        """Watched campaigns that still have minutes to make, most urgent first.

        With a platform_filter this miner only ever watches its own platform, and only
        while that platform is enabled and signed in.
        """
        if self.platform_filter is not None:
            if not self.cfg.platform_enabled(self.platform_filter.value):
                return []
            if not session_present(self.platform_filter):
                return []
        out = []
        for campaign in self.store.campaigns():
            if self.platform_filter is not None and campaign.platform is not self.platform_filter:
                continue
            if not self.cfg.platform_enabled(campaign.platform.value):
                continue
            if campaign.is_expired or not campaign.has_progress_to_make:
                continue
            if not self.cfg.is_watched(campaign.name, campaign.slug,
                                       campaign.platform.value, campaign.app_connected):
                continue
            policy = self.cfg.policy_for(campaign.name, campaign.slug)
            if policy.mode == "never":
                continue
            out.append(campaign)
        # Connected/linked game accounts always come first, then manual picks,
        # soonest to end, then the campaign closest to its next reward.
        out.sort(key=self.cfg.campaign_priority)
        return out

    def pick(self) -> tuple[Campaign, Channel] | None:
        skipped = 0
        for campaign in self.candidates():
            policy = self.cfg.policy_for(campaign.name, campaign.slug)
            prefer = last_mined(self.store, campaign.platform, campaign.campaign_id)
            channel, accepted, rejected = choose(campaign, self.store, policy, prefer)
            if not channel:
                skipped += 1
                continue
            self.store.decide(
                campaign.platform,
                "select",
                {
                    "campaign": campaign.name,
                    "chosen": channel.login,
                    "accepted": [(v.channel.login, round(v.score, 1)) for v in accepted],
                    "rejected": [(v.channel.login, v.reasons[-1]) for v in rejected],
                },
                campaign_id=campaign.campaign_id,
            )
            return campaign, channel
        # In auto modes there can be 150+ candidates; one summary row keeps the log readable.
        if skipped:
            platform = self.platform_filter or Platform.KICK
            self.store.decide(platform, "select_none", {"no_live_channel": skipped})
        return None

    # ------------------------------------------------------------------ lifecycle

    def start_watching(self, campaign: Campaign, channel: Channel) -> None:
        mode = self._engine_mode(campaign)
        expected = self.engine_factory(mode)
        self.engine = expected
        reward = campaign.active_reward
        minutes_start = reward.minutes_mined if reward else 0
        try:
            expected.start(campaign.platform, channel.login)
        except Exception as exc:
            self.engine = None
            self.store.decide(campaign.platform, "engine_error", {"error": str(exc)},
                              campaign_id=campaign.campaign_id)
            raise
        self.session_id = self.store.open_session(
            campaign.platform, campaign.campaign_id, channel.login, expected.name, minutes_start
        )
        self._progress_marker = (minutes_start, self.clock())
        self.stall_restarts = 0
        self._engine_restarts = 0
        self._unhealthy_streak = 0
        self.platform = campaign.platform
        self.campaign_id = campaign.campaign_id
        detail = getattr(expected, "detail", None)
        self.status = Status(
            state=State.WATCHING,
            campaign=campaign.name,
            channel=channel.login,
            detail=detail() if callable(detail) else f"{expected.name} engine",
            minutes_mined=minutes_start,
            watching_since=self.clock(),
        )
        self.store.decide(
            campaign.platform,
            "watch_start",
            {"campaign": campaign.name, "channel": channel.login, "engine": expected.name},
            campaign_id=campaign.campaign_id,
        )

    def stop_watching(self, reason: str) -> None:
        if self.engine is not None:
            self.engine.stop()
            self.engine = None
        if self.session_id is not None:
            self.store.close_session(self.session_id, self.status.minutes_mined, reason)
            self.session_id = None
        if self.status.campaign:
            self.store.decide(
                self.platform or Platform.KICK,
                "watch_stop",
                {"reason": reason, "channel": self.status.channel},
            )
        self.campaign_id = None
        self.status = Status(state=State.IDLE)

    # ------------------------------------------------------------------ the tick

    def tick(self) -> Status:
        """One evaluation step. Safe to call on a timer; does one thing per call."""
        if self.status.state is State.WATCHING:
            return self._tick_watching()
        if self.status.state is State.BACKOFF:
            return self.status
        return self._tick_idle()

    def _tick_idle(self) -> Status:
        if self.clock() < self._challenge_until:
            wait = int(self._challenge_until - self.clock())
            self.status = Status(state=State.IDLE, detail=f"waiting {wait}s for bot-check cool-down")
            return self.status
        self.status.state = State.SELECTING
        for _attempt in range(3):
            picked = self.pick()
            if not picked:
                detail = {"manual": "nothing on the watchlist needs minutes",
                          "connected": "no connected game campaign with a live channel",
                          "all": "no active campaign with a live channel"}.get(
                              self.cfg.watch_mode, "no active campaign needs minutes")
                self.status = Status(state=State.IDLE, detail=detail)
                return self.status
            campaign, channel = picked
            status = self._live_status(campaign.platform, channel.login)
            if status is not None and status.get("live") is False:
                # Kick's category lists go stale; trust the live check, not the DB.
                self.store.set_channel_live(campaign.platform, campaign.campaign_id,
                                            channel.login, False, "offline at pick time")
                self.store.decide(campaign.platform, "channel_stale",
                                  {"channel": channel.login},
                                  campaign_id=campaign.campaign_id)
                continue
            if self._wrong_category(campaign, status):
                self.store.set_channel_eligible(
                    campaign.platform, campaign.campaign_id, channel.login, False,
                    f"streams {status['category']}, campaign wants {campaign.slug}",
                )
                self.store.decide(campaign.platform, "channel_wrong_category",
                                  {"channel": channel.login, "category": status["category"],
                                   "expected": campaign.slug},
                                  campaign_id=campaign.campaign_id)
                continue
            try:
                self.start_watching(campaign, channel)
            except RuntimeError as exc:
                self.status = Status(state=State.IDLE, detail=str(exc))
            return self.status
        self.status = Status(state=State.IDLE, detail="every known channel went offline")
        return self.status

    def _tick_watching(self) -> Status:
        campaign_name = self.status.campaign or ""
        channel = self.status.channel or ""

        # 1. is the channel still alive?
        campaign = self._current_campaign(campaign_name)
        if campaign is None:
            self.stop_watching("campaign disappeared")
            return self.status
        # 0. still wanted? unwatching (or disabling the platform) ends the session now
        if not self.cfg.is_watched(campaign.name, campaign.slug,
                                   (self.platform or campaign.platform).value,
                                   campaign.app_connected):
            self.stop_watching("unwatched")
            return self.status
        if not self.cfg.platform_enabled(campaign.platform.value):
            self.stop_watching("platform disabled")
            return self.status
        status = self._live_status(campaign.platform, channel)
        if status is not None and status.get("live") is False:
            minutes = penalize(self.store, campaign.platform, channel, "went offline")
            self.store.decide(campaign.platform, "channel_offline",
                              {"channel": channel, "cooldown_minutes": minutes},
                              campaign_id=campaign.campaign_id)
            self.stop_watching("streamer offline")
            return self.status
        if self._wrong_category(campaign, status):
            # they are live but playing something else: no minutes accrue, don't blame them
            self.store.set_channel_eligible(
                campaign.platform, campaign.campaign_id, channel, False,
                f"streams {status['category']}, campaign wants {campaign.slug}",
            )
            self.store.decide(campaign.platform, "channel_wrong_category",
                              {"channel": channel, "category": status["category"],
                               "expected": campaign.slug},
                              campaign_id=campaign.campaign_id)
            self.stop_watching("streamer changed game")
            return self.status

        # 2. did the engine die?
        if self.engine is not None and getattr(self.engine, "challenged", None) is not None \
                and self.engine.challenged():
            # bot-verification interstitial: the channel is fine, don't penalise it
            self.store.decide(campaign.platform, "engine_challenged",
                              {"channel": channel}, campaign_id=campaign.campaign_id)
            backoff = float(self.cfg.miner.get("challenge_backoff_s", 120))
            self._challenge_until = self.clock() + backoff
            self.stop_watching("blocked by bot-verification challenge")
            return self.status
        warmup = float(self.cfg.miner.get("warmup_s", 60))
        # Grace only for the first page load: a restart that fails is a real failure.
        warming_up = (self._engine_restarts == 0
                      and self.status.watching_since is not None
                      and self.clock() - self.status.watching_since < warmup)
        if warming_up:
            return self.status
        if self.engine is None or not self.engine.healthy():
            self._unhealthy_streak += 1
            if self._unhealthy_streak < int(self.cfg.miner.get("unhealthy_ticks", 2)):
                return self.status       # one bad sample is usually a reload or a GC pause
            self._unhealthy_streak = 0
            # Heartbeat relies on Twitch's private protocol: a failure means real playback,
            # not a penalty on the channel.
            if getattr(self.engine, "name", "") in ("twitch_heartbeat", "kick_websocket"):
                detail = getattr(self.engine, "detail", None)
                self._switch_to_browser(
                    campaign, channel, "heartbeat_unhealthy",
                    detail() if callable(detail) else "heartbeat unhealthy",
                )
                return self.status
            # The stream may well be fine - a crashed page, a locked profile or a killed
            # browser all look identical here. Restart the engine before blaming the channel.
            if self._engine_restarts < int(self.cfg.miner.get("restart_attempts", 1)):
                self._engine_restarts += 1
                self.store.decide(campaign.platform, "engine_restart",
                                  {"channel": channel, "attempt": self._engine_restarts},
                                  campaign_id=campaign.campaign_id)
                try:
                    if self.engine is not None:
                        self.engine.stop()
                    self.engine = self.engine_factory(self.cfg.engine)
                    self.engine.start(campaign.platform, channel)
                    return self.status
                except Exception as exc:  # noqa: BLE001 - a failed restart is a real failure
                    self.engine = None
                    self.store.decide(campaign.platform, "engine_error",
                                      {"channel": channel, "error": str(exc)},
                                      campaign_id=campaign.campaign_id)
        if self.engine is None or not self.engine.healthy():
            self.store.decide(campaign.platform, "engine_unhealthy", {"channel": channel},
                              campaign_id=campaign.campaign_id)
            minutes = penalize(self.store, campaign.platform, channel, "engine unhealthy")
            self.stop_watching(f"engine unhealthy (cooldown {minutes}m)")
            return self.status

        if getattr(self.engine, "name", "") in ("twitch_heartbeat", "kick_websocket"):
            detail_fn = getattr(self.engine, "detail", None)
            if callable(detail_fn):
                try:
                    self.status.detail = detail_fn()
                except Exception:  # noqa: BLE001 - status text must never break watching
                    pass

        # 3. has the server moved? (progress is refreshed elsewhere; here we only detect stalls)
        reward = campaign.active_reward
        if reward is not None:
            self.status.minutes_mined = reward.minutes_mined
            marker_minutes, marker_at = self._progress_marker
            if reward.minutes_mined > marker_minutes:
                self._progress_marker = (reward.minutes_mined, self.clock())
                self.stall_restarts = 0
            else:
                stalled_for = (self.clock() - marker_at) / 60.0
                # Official progress is checked separately. If the heartbeat stops earning
                # minutes, switch to real playback before the channel gets penalised.
                grace = float(self.cfg.miner.get("heartbeat_grace_minutes", 2))
                fallback_min = float(self.cfg.miner.get("heartbeat_fallback_minutes", 4))
                verify_s = float(self.cfg.miner.get("progress_verify_s", 120))
                verified_fresh = (self.last_verified_at is None
                                  or self.clock() - self.last_verified_at <= verify_s + 30)
                if (getattr(self.engine, "name", "") in ("twitch_heartbeat", "kick_websocket")
                        and verified_fresh
                        and self.status.watching_since is not None
                        and self.clock() - self.status.watching_since >= grace * 60
                        and stalled_for >= fallback_min):
                    self._switch_to_browser(
                        campaign, channel, "progress_stalled",
                        f"no official progress for {stalled_for:.1f}m",
                    )
                    return self.status
                limit = float(self.cfg.miner.get("stall_minutes", 10))
                if stalled_for >= limit:
                    if self.stall_restarts < int(self.cfg.miner.get("restart_attempts", 1)):
                        self.stall_restarts += 1
                        self.store.decide(campaign.platform, "stall_restart",
                                          {"channel": channel, "stalled_minutes": round(stalled_for, 1)},
                                          campaign_id=campaign.campaign_id)
                        self.stop_watching("progress stalled - restarting session")
                        return self.status
                    minutes = penalize(self.store, campaign.platform, channel, "progress stalled")
                    self.store.decide(campaign.platform, "stall_abandon",
                                      {"channel": channel, "cooldown_minutes": minutes},
                                      campaign_id=campaign.campaign_id)
                    self.stop_watching(f"no progress for {stalled_for:.0f}m (cooldown {minutes}m)")
                    return self.status

        return self.status

    def progress_age_s(self) -> float | None:
        """Seconds since the last recorded change in mined minutes, while watching."""
        if self.status.state is not State.WATCHING:
            return None
        return max(0.0, self.clock() - self._progress_marker[1])

    def watched_seconds(self) -> int | None:
        """Seconds spent watching the current channel, or None when not watching."""
        if self.status.state is not State.WATCHING or self.status.watching_since is None:
            return None
        return max(0, int(self.clock() - self.status.watching_since))

    def _current_campaign(self, name: str) -> Campaign | None:
        """Resolve by platform + campaign id first: homonymous campaigns exist on both sites."""
        campaigns = self.store.campaigns()
        if self.platform is not None:
            if self.campaign_id:
                for campaign in campaigns:
                    if campaign.platform is self.platform and campaign.campaign_id == self.campaign_id:
                        return campaign
            for campaign in campaigns:
                if campaign.platform is self.platform and campaign.name == name:
                    return campaign
        for campaign in campaigns:
            if campaign.name == name:
                return campaign
        return None

    def refresh_progress(self, campaign_id: str, minutes: int) -> None:
        """Called by the progress verifier with authoritative server numbers."""
        campaign = self._current_campaign(self.status.campaign or "")
        if campaign and campaign.campaign_id == campaign_id and campaign.active_reward:
            self.store.set_reward_progress(campaign.platform, campaign_id,
                                           campaign.active_reward.reward_id, minutes)


def default_policy(cfg: Config, campaign: Campaign) -> Policy:
    return cfg.policy_for(campaign.name, campaign.slug)


def now_iso() -> str:
    return utcnow().isoformat()


def stop_mining_if_needed(miner: Miner) -> None:
    """Close an open watch session (and its browser) when the UI exits, however it exits."""
    if miner.engine is None:
        return
    try:
        miner.stop_watching("interrupted")
    except Exception:
        pass
