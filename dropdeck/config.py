"""Config: watchlist, per-game policy, engine mode. Plain YAML at %APPDATA%\\dropdeck\\config.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import copy
import yaml

from . import paths

DEFAULT_CONFIG: dict[str, Any] = {
    "engine": "auto",  # auto | http | browser
    "accounts": {
        "twitch": {"enabled": True},
        "kick": {"enabled": True},
    },
    # Campaigns/games you actually care about. Empty list = nothing is mined (safe default).
    "watchlist": [],
    "watchlists": {"twitch": [], "kick": []},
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
    },
}


MINER_SETTING_KEYS = (
    "health_tick_s", "progress_verify_s", "stall_minutes", "warmup_s",
    "restart_attempts", "challenge_backoff_s", "unhealthy_ticks",
)


def _norm(value: str) -> str:
    """Match names however the user typed them: case, spaces, hyphens and underscores."""
    return " ".join(str(value).replace("-", " ").replace("_", " ").lower().split())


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
            return cls(_merge(DEFAULT_CONFIG, raw))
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

    def platform_enabled(self, platform: str) -> bool:
        block = (self.data.get("accounts") or {}).get(platform) or {}
        return bool(block.get("enabled", True))

    @property
    def watchlist(self) -> list[str]:
        """Every watched name across platforms (legacy flat list included)."""
        wl = self.data.get("watchlists") if isinstance(self.data.get("watchlists"), dict) else {}
        legacy = self.data.get("watchlist")
        entries = list(legacy) if isinstance(legacy, list) else []
        for values in wl.values():
            if isinstance(values, list):
                entries.extend(values)
        names: list[str] = []
        seen: set[str] = set()
        for item in entries:
            name = str(item)
            key = name.lower()
            if key not in seen:
                seen.add(key)
                names.append(name)
        return names

    def platform_watchlist(self, platform: str) -> list[str]:
        """Watched names for one platform (legacy flat entries count for all platforms)."""
        wl = self.data.get("watchlists") if isinstance(self.data.get("watchlists"), dict) else {}
        legacy = self.data.get("watchlist")
        entries = list(legacy) if isinstance(legacy, list) else []
        entries.extend(wl.get(platform) or [])
        names: list[str] = []
        seen: set[str] = set()
        for item in entries:
            name = str(item)
            key = name.lower()
            if key not in seen:
                seen.add(key)
                names.append(name)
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
            name = str(item)
            norm = _norm(name)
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

    def is_watched(self, campaign_name: str, slug: str | None = None,
                   platform: str | None = None) -> bool:
        items = self.platform_watchlist(platform) if platform else self.watchlist
        wanted = {_norm(item) for item in items}
        if not wanted:
            return False
        candidates = {_norm(campaign_name)}
        if slug:
            candidates.add(_norm(slug))
        return bool(wanted & candidates)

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
