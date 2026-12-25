"""Interactive login. Opens a real Chrome window, waits for you to sign in, then stores
the session (cookies + the headers/hashes Twitch's own page used) under %APPDATA%\\dropdeck.

Nothing is typed on your behalf and no password is ever captured: the browser writes the
cookies, and we only read them out afterwards.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths
from .models import Platform

# Only cookies on these domains (or their subdomains) may ever be loaded into a watch
# browser or saved to a platform's session file. This keeps cookies isolated per platform
# and prevents a stray third-party cookie from being replayed into DropDeck's Chrome.
ALLOWED_DOMAINS = {
    Platform.TWITCH: ("twitch.tv",),
    Platform.KICK: ("kick.com",),
}


def domain_matches(platform: Platform, domain: str | None) -> bool:
    host = str(domain or "").strip().lower().lstrip(".")
    return any(host == root or host.endswith("." + root)
               for root in ALLOWED_DOMAINS.get(platform, ()))


def session_path(platform: Platform) -> Path:
    return paths.SESSION_DIR / f"{platform.value}.json"


def load_session(platform: Platform) -> dict[str, Any] | None:
    path = session_path(platform)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_session(platform: Platform, data: dict[str, Any]) -> Path:
    """Persist a session atomically with user-only permissions (it holds live cookies)."""
    paths.ensure_dirs()
    path = session_path(platform)
    data = dict(data)
    data.setdefault("platform", platform.value)
    data["saved_at"] = datetime.now(timezone.utc).isoformat()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    paths.secure_file(path)
    return path


# --------------------------------------------------------------------------- browser resolution

def _chrome_candidates() -> list[str]:
    import os

    roots = [
        os.environ.get("PROGRAMFILES", r"C:\Program Files"),
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    out = []
    for root in roots:
        if not root:
            continue
        if root.lower().endswith("localappdata") or "Local" in root:
            out.append(str(Path(root) / "Google/Chrome/Application/chrome.exe"))
        else:
            out.append(str(Path(root) / "Google/Chrome/Application/chrome.exe"))
    out.append(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    out.append(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe")
    return [p for p in dict.fromkeys(out) if Path(p).exists()]


def _edge_candidates() -> list[str]:
    import os

    paths = [
        os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        + r"\Microsoft\Edge\Application\msedge.exe",
        os.environ.get("PROGRAMFILES", r"C:\Program Files")
        + r"\Microsoft\Edge\Application\msedge.exe",
    ]
    return [p for p in dict.fromkeys(paths) if Path(p).exists()]


def find_browser() -> str | None:
    """First installed Chrome, otherwise Edge (the app supports both)."""
    return next(iter(_chrome_candidates() or _edge_candidates()), None)


def resolve_profile(profile: str | None, platform: Platform) -> Path:
    """`default` means the user's real Chrome profile; anything else is a path."""
    if not profile:
        path = paths.BROWSER_DIR / platform.value
    elif profile.strip().lower() == "default":
        local = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        path = local / "Google" / "Chrome" / "User Data"
    else:
        path = Path(profile).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _launch_browser(pw: Any, profile: Path, headless: bool) -> tuple[Any, str]:
    """Tries every plausible browser, in order, and reports which one answered."""
    args = ["--mute-audio", "--no-first-run", "--no-default-browser-check",
            "--disable-features=Translate,ChromeWhatsNewUI"]
    if not headless:
        args.append("--start-maximized")
    common = {
        "user_data_dir": str(profile),
        "headless": headless,
        "timeout": 25_000,
        "args": args,
        "no_viewport": True,
    }
    strategies: list[tuple[str, dict[str, Any]]] = [("channel=chrome", {"channel": "chrome"})]
    for exe in _chrome_candidates():
        strategies.append((f"chrome.exe ({exe})", {"executable_path": exe}))
    strategies.append(("channel=msedge", {"channel": "msedge"}))
    for exe in _edge_candidates():
        strategies.append((f"msedge.exe ({exe})", {"executable_path": exe}))

    tried: list[str] = []
    for label, extra in strategies:
        try:
            context = pw.chromium.launch_persistent_context(**common, **extra)
            return context, label
        except Exception as exc:  # noqa: BLE001
            tried.append(f"{label}: {str(exc).splitlines()[0][:120]}")
    hint = ""
    if any("existing browser session" in line for line in tried):
        hint = ("\nThat profile is open in another Chrome window. Quit Chrome completely "
                "(including the tray icon), then try again.")
    raise RuntimeError(
        "no usable browser found. Tried:\n  " + "\n  ".join(tried) + hint
        + "\nOr run: .venv\\Scripts\\python.exe -m playwright install chromium"
    )
