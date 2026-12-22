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
    "policies": {
        "default": {
            "mode": "ask",            # auto | ask | never
            "claims": "ask",          # auto | ask | never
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
    claims: str = "ask"
    channel_mode: str = "auto"
    pin: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Policy":
        data = data or {}
        channel = data.get("channel") or {}
        return cls(
            mode=str(data.get("mode", "ask")),
            claims=str(data.get("claims", "ask")),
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
        return [str(x) for x in (self.data.get("watchlist") or [])]

    def is_watched(self, campaign_name: str, slug: str | None = None) -> bool:
        wanted = {_norm(item) for item in self.watchlist}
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
