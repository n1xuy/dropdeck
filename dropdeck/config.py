"""Config: watchlist, per-game policy, engine mode. Plain YAML at %APPDATA%\\dropdeck\\config.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import copy
import yaml

from . import paths

DEFAULT_CONFIG: dict[str, Any] = {
    "engine": "auto",  # auto | http | browser
    "ui": {
        "theme": "light",  # light | dark
    },
    "accounts": {
        "twitch": {"enabled": True},
        "kick": {"enabled": True},
    },
    # Campaigns/games you actually care about. Empty list = nothing is mined in manual mode.
    "watchlist": [],
    # Per-platform watchlists from main; legacy flat entries (with optional twitch:/kick:
    # prefixes) are still honoured everywhere.
    "watchlists": {"twitch": [], "kick": []},
    # manual = watchlist only; connected = any campaign whose game account is linked;
    # all = every active campaign, linked/connected games first.
    "watch_mode": "manual",
    # Campaigns explicitly excluded even when watch_mode is connected/all.
    "excluded": [],
    # Ordered list of games/campaigns to run first (within the watched set).
    "game_priority": [],
    "policies": {
        "default": {
            "mode": "ask",            # auto | ask | never
            "claims": "auto",         # auto | ask | never
            "channel": {"mode": "auto", "pin": None},
        }
    },
    "miner": {
        "health_tick_s": 20,
        "progress_verify_s": 120,
        "stall_minutes": 10,
        "idle_wake_minutes": 60,
        "restart_attempts": 1,
        "challenge_backoff_s": 120,
        "warmup_s": 60,
        "unhealthy_ticks": 2,
        "twitch_heartbeat": False,       # opt-in Twitch heartbeat; auto defaults to HttpEngine
        "kick_websocket": False,         # opt-in Kick WebSocket; auto defaults to HttpEngine
        "heartbeat_grace_minutes": 2,    # wait before judging heartbeat progress
        "heartbeat_fallback_minutes": 4, # no official minutes -> fall back to real playback
    },
    "guard": {
        "enabled": True,
        "quiet_start": "",          # "23:00" or "" (off)
        "quiet_end": "",            # "07:00" or "" (off)
        "daily_minutes_limit": 0,   # 0 = off
        "stop_when_all_claimed": False,
        "tab_reload_minutes": 45,   # 0 = off; refreshes a tab without closing Chrome
        "memory_limit_mib": 0,      # 0 = off; reloads tabs when Chrome exceeds this
        "notifications": True,      # Windows toast on rewards, errors and pauses
        "language": "en",           # en | zh; a saved value always wins
    },
}


MINER_SETTING_KEYS = (
    "health_tick_s", "progress_verify_s", "stall_minutes", "warmup_s",
    "restart_attempts", "challenge_backoff_s", "unhealthy_ticks",
    "twitch_heartbeat", "kick_websocket", "heartbeat_grace_minutes",
    "heartbeat_fallback_minutes",
)


def _norm(value: str) -> str:
    """Match names however the user typed them: case, spaces, hyphens and underscores."""
    return " ".join(str(value).replace("-", " ").replace("_", " ").lower().split())


def scoped_watch_name(platform: str | None, name: str) -> str:
    """Prefix a watchlist entry with its platform so homonymous campaigns stay separate."""
    key = str(platform or "").strip().lower()
    return f"{key}:{str(name).strip()}" if key in ("twitch", "kick") else str(name).strip()


def parse_watch_name(entry: str) -> tuple[str | None, str]:
    """Split 'twitch:Rustmas 2026' into ('twitch', 'Rustmas 2026')."""
    text = str(entry or "").strip()
    head, sep, tail = text.partition(":")
    if sep and head.strip().lower() in ("twitch", "kick") and tail.strip():
        return head.strip().lower(), tail.strip()
    return None, text


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)  # never share nested dicts with the caller's base
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Policy:
    mode: str = "ask"
    claims: str = "auto"
    channel_mode: str = "auto"
    pin: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Policy":
        data = data or {}
        channel = data.get("channel") or {}
        return cls(
            mode=str(data.get("mode", "ask")),
            claims=str(data.get("claims", "auto")),
            channel_mode=str(channel.get("mode", "auto")),
            pin=channel.get("pin"),
        )


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULT_CONFIG))

    @classmethod
    def load(cls) -> "Config":
        paths.ensure_dirs()
        if paths.CONFIG_PATH.exists():
            raw = yaml.safe_load(paths.CONFIG_PATH.read_text(encoding="utf-8")) or {}
            cfg = cls(_merge(DEFAULT_CONFIG, raw))
            # Persist-in-memory migration for configs written before the light/dark rename.
            cfg.data.setdefault("ui", {})["theme"] = cfg.ui_theme
            return cfg
        cfg = cls()
        cfg.save()
        return cfg

    def save(self) -> None:
        paths.ensure_dirs()
        paths.CONFIG_PATH.write_text(
            yaml.safe_dump(self.data, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )

    # ---------- accessors ----------

    @property
    def engine(self) -> str:
        return str(self.data.get("engine", "auto"))

    @property
    def miner(self) -> dict[str, Any]:
        return dict(self.data.get("miner") or {})

    @property
    def guard(self) -> dict[str, Any]:
        return dict(self.data.get("guard") or {})

    @property
    def claims_policy(self) -> str:
        return str(((self.data.get("policies") or {}).get("default") or {}).get("claims", "ask"))

    def platform_enabled(self, platform: str) -> bool:
        block = (self.data.get("accounts") or {}).get(platform) or {}
        return bool(block.get("enabled", True))

    @property
    def watchlist(self) -> list[str]:
        """Every watched name across platforms (legacy flat list included, prefixes stripped)."""
        wl = self.data.get("watchlists") if isinstance(self.data.get("watchlists"), dict) else {}
        legacy = self.data.get("watchlist")
        entries = list(legacy) if isinstance(legacy, list) else []
        for values in wl.values():
            if isinstance(values, list):
                entries.extend(values)
        names: list[str] = []
        seen: set[str] = set()
        for item in entries:
            _, plain = parse_watch_name(str(item))
            key = plain.lower()
            if key not in seen:
                seen.add(key)
                names.append(plain)
        return names

    def platform_watchlist(self, platform: str) -> list[str]:
        """Watched names for one platform. Legacy flat entries without a prefix count for
        every platform; twitch:/kick:-prefixed ones only for their own platform."""
        wl = self.data.get("watchlists") if isinstance(self.data.get("watchlists"), dict) else {}
        legacy = self.data.get("watchlist")
        entries = list(legacy) if isinstance(legacy, list) else []
        entries.extend(wl.get(platform) or [])
        key = str(platform or "").strip().lower()
        names: list[str] = []
        seen: set[str] = set()
        for item in entries:
            entry_platform, plain = parse_watch_name(str(item))
            if entry_platform and entry_platform != key:
                continue
            norm = plain.lower()
            if norm not in seen:
                seen.add(norm)
                names.append(plain)
        return names

    def watch(self, platform: str, name: str) -> bool:
        wl = self.data.setdefault("watchlists", {})
        if not isinstance(wl, dict):
            wl = {"twitch": [], "kick": []}
            self.data["watchlists"] = wl
        items = wl.setdefault(platform, [])
        if name.lower() in [str(x).lower() for x in items]:
            return False
        items.append(name)
        self.save()
        return True

    def unwatch(self, platform: str, name: str) -> bool:
        wl = self.data.get("watchlists")
        if not isinstance(wl, dict):
            return False
        items = wl.get(platform) or []
        kept = [str(x) for x in items if str(x).lower() != name.lower()]
        if len(kept) == len(items):
            return False
        wl[platform] = kept
        self.save()
        return True

    def migrate_watchlist(self, store) -> None:
        """One-time move of the old flat watchlist into per-platform lists."""
        legacy = self.data.get("watchlist")
        wl = self.data.get("watchlists")
        if not isinstance(wl, dict):
            wl = {"twitch": [], "kick": []}
            self.data["watchlists"] = wl
        for key in ("twitch", "kick"):
            wl.setdefault(key, [])
        if not isinstance(legacy, list) or not legacy:
            self.data["watchlist"] = []
            return
        campaigns = store.campaigns() if store is not None else []
        for item in legacy:
            entry_platform, plain = parse_watch_name(str(item))
            name = plain
            norm = _norm(name)
            if entry_platform:
                if name.lower() not in [str(x).lower() for x in wl[entry_platform]]:
                    wl[entry_platform].append(name)
                continue
            matched = False
            for platform in ("twitch", "kick"):
                if any(
                    c.platform.value == platform
                    and (norm == _norm(c.name) or (c.slug and norm == _norm(c.slug)))
                    for c in campaigns
                ):
                    if name.lower() not in [str(x).lower() for x in wl[platform]]:
                        wl[platform].append(name)
                    matched = True
            if not matched:
                # no campaign seen yet: keep the entry on both so nothing is lost
                for platform in ("twitch", "kick"):
                    if name.lower() not in [str(x).lower() for x in wl[platform]]:
                        wl[platform].append(name)
        self.data["watchlist"] = []
        self.save()

    @property
    def excluded(self) -> list[str]:
        return [str(x) for x in (self.data.get("excluded") or [])]

    @property
    def watch_mode(self) -> str:
        mode = str(self.data.get("watch_mode", "manual")).strip().lower()
        return mode if mode in ("manual", "connected", "all") else "manual"

    @property
    def ui_theme(self) -> str:
        theme = str((self.data.get("ui") or {}).get("theme", "light")).strip().lower()
        return "dark" if theme in ("dark", "classic") else "light"

    @property
    def game_priority(self) -> list[str]:
        return [str(x) for x in (self.data.get("game_priority") or [])]

    @staticmethod
    def _matches_entries(entries: list[str], campaign_name: str,
                         slug: str | None, platform: str | None) -> bool:
        candidates = {_norm(campaign_name)}
        if slug:
            candidates.add(_norm(slug))
        key = str(platform or "").strip().lower()
        if key not in ("twitch", "kick"):
            key = ""
        wanted: set[str] = set()
        for entry in entries:
            entry_platform, plain = parse_watch_name(entry)
            if entry_platform is None or entry_platform == key:
                wanted.add(_norm(plain))
        return bool(wanted & candidates)

    def is_excluded(self, campaign_name: str, slug: str | None = None,
                    platform: str | None = None) -> bool:
        return self._matches_entries(self.excluded, campaign_name, slug, platform)

    def is_watched(self, campaign_name: str, slug: str | None = None,
                   platform: str | None = None,
                   app_connected: bool | None = None) -> bool:
        """Manual watchlist plus automatic modes; explicit exclusions always win."""
        if self.is_excluded(campaign_name, slug, platform):
            return False
        mode = self.watch_mode
        if mode == "all" or (mode == "connected" and app_connected is True):
            return True
        items = self.platform_watchlist(platform) if platform else self.watchlist
        wanted = {_norm(item) for item in items}
        if not wanted:
            return False
        candidates = {_norm(campaign_name)}
        if slug:
            candidates.add(_norm(slug))
        return bool(wanted & candidates)

    def priority_rank(self, campaign: Any) -> int:
        """0-based position in game_priority, or len(game_priority) when not listed."""
        entries = self.game_priority
        platform = campaign.platform.value
        candidates = {_norm(campaign.name)}
        if getattr(campaign, "game_name", None):
            candidates.add(_norm(campaign.game_name))
        if getattr(campaign, "slug", None):
            candidates.add(_norm(campaign.slug))
        for index, entry in enumerate(entries):
            entry_platform, plain = parse_watch_name(entry)
            if entry_platform in (None, platform) and _norm(plain) in candidates:
                return index
        return len(entries)

    def campaign_priority(self, campaign: Any) -> tuple[int, int, int, float, int]:
        """Connected first, then user-chosen game order, manual picks, soonest to end, closest reward."""
        manual = self._matches_entries(
            self.platform_watchlist(campaign.platform.value),
            campaign.name, campaign.slug, campaign.platform.value,
        )
        ends = campaign.ends_in_hours()
        return (0 if campaign.app_connected is True else 1,
                self.priority_rank(campaign),
                0 if manual else 1,
                ends if ends is not None else 9e9,
                int(campaign.minutes_left))

    def policy_for(self, campaign_name: str, slug: str | None = None) -> Policy:
        policies = self.data.get("policies") or {}
        default = Policy.from_dict(policies.get("default"))
        key = self._match_policy_key(policies, campaign_name, slug)
        if key is None:
            return default
        return Policy.from_dict(policies[key])

    @staticmethod
    def _match_policy_key(policies: dict[str, Any], campaign_name: str,
                          slug: str | None) -> str | None:
        candidates = {_norm(campaign_name)}
        if slug:
            candidates.add(_norm(slug))
        for key in policies:
            if key == "default":
                continue
            if _norm(key) in candidates:
                return key
        return None
