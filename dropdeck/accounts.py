"""Account identity: turn a platform payload into the username shown in the UI.

Kick exposes it at GET https://web.kick.com/api/v1/user -> data.identity.username
Twitch exposes it at ViewerDropsDashboard -> currentUser.login
"""

from __future__ import annotations

from typing import Any

from .config import Config
from .models import Platform
from .store import Store


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def kick_username(payload: dict[str, Any]) -> str | None:
    data = payload.get("data") if isinstance(payload, dict) else None
    identity = data.get("identity") if isinstance(data, dict) else None
    if not isinstance(identity, dict):
        return None
    return _clean(identity.get("username"))


def twitch_username(user: dict[str, Any]) -> str | None:
    if not isinstance(user, dict):
        return None
    return _clean(user.get("login"))


def account_rows(store: Store) -> list[tuple[str, str]]:
    """(platform label, username) for every stored account; '?' when unknown."""
    return [
        (Platform(row["platform"]).label, row["display_name"] or "?")
        for row in store.accounts()
    ]


def session_present(platform: Platform) -> bool:
    """True when a saved session file exists for the platform."""
    from .auth import session_path  # local import: auth imports store, avoid a cycle

    try:
        return session_path(platform).exists()
    except Exception:
        return False


def header_line(store: Store, cfg: Config) -> str:
    """The TUI header: `twitch = …  kick = …`, fixed order, never '?' or None."""
    stored = {Platform(row["platform"]): (row["display_name"] or None)
              for row in store.accounts()}
    parts: list[str] = []
    for platform in (Platform.TWITCH, Platform.KICK):
        name = stored.get(platform)
        if not session_present(platform) or not name:
            value = "not signed in"
        else:
            value = name
        label = platform.label.lower()
        if not cfg.platform_enabled(label):
            value = f"{value} (disabled)"
        parts.append(f"{label} = {value}")
    return "   ".join(parts)
