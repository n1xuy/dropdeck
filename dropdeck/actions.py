"""Actions the web dashboard can trigger. Every action returns plain text.

watch / unwatch / refresh / claim / settings / sign_in / sign_out. All database and network
work happens on the service thread (see service.py); sign_in only *starts* a background login.
"""

from __future__ import annotations

from typing import Any

from . import claim as claim_mod
from .config import Config, MINER_SETTING_KEYS
from .models import Platform
from .store import Store

ACTIONS = {"watch", "unwatch", "refresh", "claim", "settings", "sign_in", "sign_out",
           "set-platform"}

INT_SETTINGS: dict[str, tuple[int, int]] = {
    "miner.health_tick_s": (5, 600),
    "miner.progress_verify_s": (30, 3600),
    "miner.stall_minutes": (1, 120),
    "miner.warmup_s": (0, 600),
    "miner.restart_attempts": (0, 5),
    "miner.challenge_backoff_s": (10, 3600),
    "miner.unhealthy_ticks": (1, 10),
}
BOOL_SETTINGS = ("accounts.twitch.enabled", "accounts.kick.enabled")
ENGINE_SETTINGS = ("auto", "browser", "http")


def _clean(arg: Any) -> str:
    return str(arg or "").strip().strip('"').strip("'").strip()


def _watch(cfg: Config, payload: dict[str, Any]) -> str:
    name = _clean(payload.get("name"))
    platform = str(payload.get("platform") or "").lower()
    if not name:
        return "usage: watch <campaign>"
    if platform:
        if platform not in ("twitch", "kick"):
            raise ValueError(f"unknown platform {platform!r}")
        cfg.watch(platform, name)
        return f"watchlist ({platform}): {', '.join(cfg.platform_watchlist(platform))}"
    watchlist = cfg.watchlist
    if name.lower() not in [w.lower() for w in watchlist]:
        watchlist.append(name)
        cfg.data["watchlist"] = watchlist
        cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist)}"


def _unwatch(cfg: Config, payload: dict[str, Any]) -> str:
    name = _clean(payload.get("name"))
    platform = str(payload.get("platform") or "").lower()
    if not name:
        return "usage: unwatch <campaign>"
    if platform:
        if platform not in ("twitch", "kick"):
            raise ValueError(f"unknown platform {platform!r}")
        removed = cfg.unwatch(platform, name)
        if not removed:
            return f"{name} is not in the {platform} watchlist"
        return f"watchlist ({platform}): {', '.join(cfg.platform_watchlist(platform)) or '(empty)'}"
    watchlist = cfg.watchlist
    if name.lower() not in [w.lower() for w in watchlist]:
        return f"{name} is not in the watchlist"
    cfg.data["watchlist"] = [w for w in watchlist if w.lower() != name.lower()]
    cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist) or '(empty)'}"


def _set_platform(cfg: Config, payload: dict[str, Any]) -> str:
    platform = str(payload.get("platform") or "").lower()
    if platform not in ("twitch", "kick"):
        raise ValueError(f"unknown platform {platform!r}")
    if "enabled" in payload:
        enabled = bool(payload.get("enabled"))
    else:
        # flip whatever the server currently has - the UI label may be a second stale
        enabled = not cfg.platform_enabled(platform)
    accounts = cfg.data.setdefault("accounts", {})
    block = accounts.setdefault(platform, {})
    block["enabled"] = enabled
    cfg.save()
    label = platform.capitalize()
    if not enabled:
        return f"{label} disabled - any current watch on it will stop"
    return f"{label} enabled"


def _refresh() -> str:
    from .discover import refresh as do_refresh

    try:
        return do_refresh()
    except Exception as exc:  # noqa: BLE001 - the dashboard must survive a bad pull
        return f"refresh failed: {exc}"


def _claim_clients(store: Store) -> dict[Platform, Any]:
    from .auth import load_session
    from .clients import KickClient, TwitchClient

    clients: dict[Platform, Any] = {}
    for platform, cls in ((Platform.TWITCH, TwitchClient), (Platform.KICK, KickClient)):
        if not load_session(platform):
            continue
        try:
            clients[platform] = cls(store=store)
        except Exception:
            continue
    return clients


def auto_claim(store: Store, cfg: Config) -> list[dict]:
    """Background claiming: only campaigns whose policy is claims=auto."""
    return claim_mod.execute(
        store, cfg, _claim_clients(store), approve_ask=False, only_modes=("auto",),
        retry_cooldown_s=900,
    )


def _claim(store: Store, cfg: Config, payload: dict[str, Any]) -> str:
    results = claim_mod.execute(
        store, cfg, _claim_clients(store),
        only_campaign=str(payload.get("campaign") or "") or None,
        only_reward=str(payload.get("reward_id") or "") or None,
        approve_ask=True,
    )
    if not results:
        return "nothing to claim"
    return "\n".join(
        f"{result['outcome']}: {result['action'].campaign_name} / "
        f"{result['action'].reward_name} - {result['detail']}"
        for result in results
    )


# --------------------------------------------------------------------------- settings

def _set_path(cfg: Config, path: str, value: Any) -> None:
    parts = path.split(".")
    node = cfg.data
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ValueError(f"bad settings path {path!r}")
    node[parts[-1]] = value


def apply_settings(cfg: Config, values: dict[str, Any]) -> str:
    """Validate and persist settings edits; returns a short summary of what changed."""
    if not isinstance(values, dict):
        raise ValueError("settings must be an object")
    changes: list[tuple[str, Any]] = []
    for key, raw in values.items():
        if key == "engine":
            value = str(raw).lower()
            if value not in ENGINE_SETTINGS:
                raise ValueError(f"engine must be one of {', '.join(ENGINE_SETTINGS)}")
        elif key in BOOL_SETTINGS:
            if isinstance(raw, str):
                value = raw.strip().lower() in ("1", "true", "yes", "on")
            else:
                value = bool(raw)
        elif key in INT_SETTINGS:
            low, high = INT_SETTINGS[key]
            try:
                value = int(float(raw))
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number") from None
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}")
        else:
            raise ValueError(f"unknown setting {key!r}")
        changes.append((key, value))
    for key, value in changes:
        _set_path(cfg, key, value)
    cfg.save()
    def label(key: str) -> str:
        if key.startswith("accounts."):
            return key[len("accounts."):]
        if key.startswith("miner."):
            return key[len("miner."):]
        return key

    return "settings saved: " + ", ".join(
        f"{label(key)}={value}" for key, value in changes
    )


# --------------------------------------------------------------------------- accounts

def _sign_in(payload: dict[str, Any], auth: Any) -> str:
    platform = str(payload.get("platform") or "").lower()
    if platform not in ("twitch", "kick"):
        raise ValueError("sign_in needs platform twitch or kick")
    if auth is None:
        raise ValueError("sign-in is unavailable in this process")
    return auth.start(Platform(platform))


def _sign_out(store: Store, payload: dict[str, Any]) -> str:
    platform = str(payload.get("platform") or "").lower()
    if platform not in ("twitch", "kick"):
        raise ValueError("sign_out needs platform twitch or kick")
    from .auth import session_path

    target = Platform(platform)
    path = session_path(target)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    store.upsert_account(target, None, "")
    return f"signed out of {target.label}"


def run_action(store: Store, cfg: Config, payload: dict[str, Any],
               auth: Any = None) -> str:
    if not isinstance(payload, dict):
        raise ValueError("action must be an object")
    action = str(payload.get("action") or "")
    if action == "watch":
        return _watch(cfg, payload)
    if action == "unwatch":
        return _unwatch(cfg, payload)
    if action == "refresh":
        return _refresh()
    if action == "claim":
        return _claim(store, cfg, payload)
    if action == "set-platform":
        return _set_platform(cfg, payload)
    if action == "settings":
        return apply_settings(cfg, payload.get("values") or {})
    if action == "sign_in":
        return _sign_in(payload, auth)
    if action == "sign_out":
        return _sign_out(store, payload)
    raise ValueError(f"unknown action {action!r}")
