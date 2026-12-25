"""Actions the web dashboard can trigger. Every action returns plain text.

watch / unwatch / refresh / claim / settings / sign_in / sign_out. All database and network
work happens on the service thread (see service.py); sign_in only *starts* a background login.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import claim as claim_mod
from .config import Config, MINER_SETTING_KEYS, _norm, parse_watch_name, scoped_watch_name
from .models import Platform
from .store import Store

ACTIONS = {"watch", "unwatch", "unpin", "priority", "refresh", "claim", "settings", "sign_in", "sign_out",
           "set-platform", "backup", "restore", "test-notify"}

INT_SETTINGS: dict[str, tuple[int, int]] = {
    "miner.health_tick_s": (5, 600),
    "miner.progress_verify_s": (30, 3600),
    "miner.stall_minutes": (1, 120),
    "miner.warmup_s": (0, 600),
    "miner.restart_attempts": (0, 5),
    "miner.challenge_backoff_s": (10, 3600),
    "miner.unhealthy_ticks": (1, 10),
    "miner.heartbeat_grace_minutes": (0, 30),
    "miner.heartbeat_fallback_minutes": (2, 30),
    "guard.daily_minutes_limit": (0, 1440),
    "guard.tab_reload_minutes": (0, 360),
    "guard.memory_limit_mib": (0, 8192),
}
BOOL_SETTINGS = (
    "accounts.twitch.enabled", "accounts.kick.enabled",
    "guard.enabled", "guard.stop_when_all_claimed", "guard.notifications",
    "miner.twitch_heartbeat", "miner.kick_websocket",
)
TIME_SETTINGS = ("guard.quiet_start", "guard.quiet_end")
CHOICE_SETTINGS = {
    "guard.language": ("zh", "en"),
    "policies.default.claims": ("auto", "ask", "never"),
    "policies.default.mode": ("auto", "ask", "never"),
    "watch_mode": ("manual", "connected", "all"),
    "ui.theme": ("macos", "classic"),
}
ENGINE_SETTINGS = ("auto", "browser", "http")


def _clean(arg: Any) -> str:
    return str(arg or "").strip().strip('"').strip("'").strip()


def _watch(cfg: Config, payload: dict[str, Any]) -> str:
    name = _clean(payload.get("name"))
    platform = str(payload.get("platform") or "").strip().lower()
    if not name:
        return "usage: watch <campaign>"
    prefix, plain = parse_watch_name(name)
    if platform not in ("twitch", "kick"):
        platform = prefix
    if platform:
        cfg.watch(platform, plain)
    else:
        # a plain name watches both platforms
        cfg.watch("twitch", plain)
        cfg.watch("kick", plain)
    # Watching again lifts an explicit exclusion so the campaign can return.
    excluded = cfg.excluded
    kept = [w for w in excluded
            if not (parse_watch_name(w)[0] in (None, platform or None)
                    and _norm(parse_watch_name(w)[1]) == _norm(plain))]
    if len(kept) != len(excluded):
        cfg.data["excluded"] = kept
        cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist) or '(empty)'}"


def _remove_from_watchlist(cfg: Config, payload: dict[str, Any]) -> tuple[bool, str, str]:
    """Take a campaign out of the fixed per-platform watchlists and any legacy flat
    entries, without touching the exclude list."""
    name = _clean(payload.get("name"))
    platform = str(payload.get("platform") or "").strip().lower()
    if not name:
        return False, "", ""
    prefix, plain = parse_watch_name(name)
    if platform not in ("twitch", "kick"):
        platform = prefix
    changed = False
    targets = [platform] if platform in ("twitch", "kick") else ["twitch", "kick"]
    for target in targets:
        changed = cfg.unwatch(target, plain) or changed
    legacy = cfg.data.get("watchlist")
    if isinstance(legacy, list) and legacy:
        other = {"twitch": "kick", "kick": "twitch"}.get(platform)
        kept: list[str] = []
        for entry in legacy:
            entry_platform, entry_plain = parse_watch_name(str(entry))
            if _norm(entry_plain) != _norm(plain):
                kept.append(str(entry))
                continue
            if platform and entry_platform is not None and entry_platform != platform:
                kept.append(str(entry))
                continue
            # Splitting a shared legacy entry keeps the other platform watched.
            if platform and other and entry_platform is None:
                cfg.watch(other, str(entry_plain))
            changed = True
        if len(kept) != len(legacy):
            cfg.data["watchlist"] = kept
    return changed, platform, plain


def _unwatch(cfg: Config, payload: dict[str, Any]) -> str:
    name = _clean(payload.get("name"))
    if not name:
        return "usage: unwatch <campaign>"
    changed, key, plain = _remove_from_watchlist(cfg, payload)
    # Dashboard "unwatch" in automatic modes means "exclude": the campaign would otherwise
    # still be picked up by the mode, so the explicit exclusion is what makes it stick.
    excluded = cfg.excluded
    entry = scoped_watch_name(key, plain)
    if entry not in excluded and cfg.watch_mode != "manual":
        excluded.append(entry)
        cfg.data["excluded"] = excluded
        changed = True
    if not changed:
        return f"{plain} is not in the watchlist"
    cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist) or '(empty)'}"


def _unpin(cfg: Config, payload: dict[str, Any]) -> str:
    """Remove a fixed watchlist entry only; automatic modes keep checking the campaign."""
    name = _clean(payload.get("name"))
    if not name:
        return "usage: unpin <campaign>"
    changed, _key, plain = _remove_from_watchlist(cfg, payload)
    if not changed:
        return f"{plain} is not in the watchlist"
    cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist) or '(empty)'}"



def _priority(cfg: Config, payload: dict[str, Any]) -> str:
    """Reorder the user-chosen game priority list (top = runs first within watched games)."""
    name = _clean(payload.get("name"))
    if not name:
        return "usage: priority <game> [op=add|up|down|bottom|remove]"
    prefix, name = parse_watch_name(name)
    key = str(payload.get("platform") or "").strip().lower()
    if key not in ("twitch", "kick"):
        key = prefix or ""
    op = str(payload.get("op") or "add").strip().lower()
    if op not in ("add", "up", "down", "bottom", "remove"):
        raise ValueError("unknown priority op")
    entry = scoped_watch_name(key, name)
    entries = cfg.game_priority

    def matches(item: str) -> bool:
        item_platform, plain = parse_watch_name(item)
        return (item_platform in (None, key) and _norm(plain) == _norm(name))

    index = next((i for i, item in enumerate(entries) if matches(item)), None)
    if op == "remove":
        if index is None:
            return "priority: " + ", ".join(entries) or "(empty)"
        entries = [item for item in entries if not matches(item)]
    elif op == "add":
        entries = [item for item in entries if not matches(item)]
        entries.insert(0, entry)
        entries = entries[:50]
    elif op == "bottom":
        if index is None:
            entries.append(entry)
        else:
            item = entries.pop(index)
            entries.append(item)
    elif op == "up":
        if index is None:
            entries.insert(0, entry)
        elif index > 0:
            entries[index - 1], entries[index] = entries[index], entries[index - 1]
    elif op == "down":
        if index is not None and index < len(entries) - 1:
            entries[index], entries[index + 1] = entries[index + 1], entries[index]
    cfg.data["game_priority"] = entries
    cfg.save()
    return "priority: " + (", ".join(entries) or "(empty)")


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
    # Single reward claims and "claim all ready rewards" share one audited path;
    # only "never" policies are skipped by the batch button.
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


def _backup(payload: dict[str, Any]) -> str:
    from . import backup

    path = backup.create(str(payload.get("name") or "") or None)
    return f"backup saved: {path.name}"


def _restore(store: Store, cfg: Config, payload: dict[str, Any]) -> str:
    from . import backup

    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("restore needs a backup name")
    target = backup._backup_home() / Path(name).name
    store.close()
    try:
        message = backup.restore(target)
    except Exception:
        store.reopen()
        raise
    store.reopen()
    cfg.data.clear()
    cfg.data.update(Config.load().data)
    return message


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
                text = raw.strip().lower()
                if text in ("1", "true", "yes", "on"):
                    value = True
                elif text in ("0", "false", "no", "off"):
                    value = False
                else:
                    raise ValueError(f"{key} must be true or false")
            elif isinstance(raw, int) and raw in (0, 1):
                value = bool(raw)
            elif isinstance(raw, bool):
                value = raw
            else:
                raise ValueError(f"{key} must be true or false")
        elif key in INT_SETTINGS:
            low, high = INT_SETTINGS[key]
            try:
                value = int(float(raw))
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number") from None
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}")
        elif key in TIME_SETTINGS:
            value = str(raw or "").strip()
            if value:
                try:
                    hour, minute = value.split(":", 1)
                    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                        raise ValueError
                    value = f"{int(hour):02d}:{int(minute):02d}"
                except (ValueError, TypeError):
                    raise ValueError(f"{key} must be HH:MM or blank") from None
        elif key in CHOICE_SETTINGS:
            value = str(raw).strip().lower()
            if value not in CHOICE_SETTINGS[key]:
                raise ValueError(f"{key} must be one of {', '.join(CHOICE_SETTINGS[key])}")
        elif key == "game_priority":
            if not isinstance(raw, list) or len(raw) > 50:
                raise ValueError("game_priority must be a list of at most 50 names")
            value = []
            for item in raw:
                text = _clean(item)
                if not text:
                    continue
                prefix, plain = parse_watch_name(text)
                scoped = scoped_watch_name(prefix, plain)
                if scoped not in value:
                    value.append(scoped)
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
    if action == "unpin":
        return _unpin(cfg, payload)
    if action == "priority":
        return _priority(cfg, payload)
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
    if action == "backup":
        return _backup(payload)
    if action == "restore":
        return _restore(store, cfg, payload)
    if action == "test-notify":
        from .notify import send

        return "notification sent" if send("DropDeck", "通知测试成功，提醒功能正常") else "notification unavailable"
    raise ValueError(f"unknown action {action!r}")
