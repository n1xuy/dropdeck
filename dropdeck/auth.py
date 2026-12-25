"""Interactive login. Opens a real Chrome window, waits for you to sign in, then stores
the session (cookies + the headers/hashes Twitch's own page used) under %APPDATA%\\dropdeck.

Nothing is typed on your behalf and no password is ever captured: the browser writes the
cookies, and we only read them out afterwards.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths
from .models import Platform
from .store import Store

LOGIN_URL = {
    Platform.TWITCH: "https://www.twitch.tv/login",
    Platform.KICK: "https://kick.com/",
}

DROPS_PAGE = {
    Platform.TWITCH: "https://www.twitch.tv/drops/campaigns",
    Platform.KICK: "https://kick.com/drops/inventory",
}

TWITCH_COOKIE = "auth-token"
KICK_COOKIE_HINTS = ("session_token",)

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

# Operations we need hashes for, and the page that emits them.
TWITCH_OPS = ("Inventory", "ViewerDropsDashboard", "DropCampaignDetails")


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
    from .backup import _secure

    paths.ensure_dirs()
    path = session_path(platform)
    data = dict(data)
    data.setdefault("platform", platform.value)
    data["saved_at"] = datetime.now(timezone.utc).isoformat()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    _secure(path)
    return path


def _require_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "playwright is not installed: pip install playwright  (then reuse your installed Chrome)"
        ) from exc
    return sync_playwright


def _logged_in(platform: Platform, cookies: list[dict[str, Any]]) -> bool:
    names = {c.get("name") for c in cookies if (c.get("value") or "")}
    if platform is Platform.TWITCH:
        return TWITCH_COOKIE in names
    return bool(names & set(KICK_COOKIE_HINTS))


def context_close_quietly(context: Any) -> None:
    try:
        context.close()
    except Exception:
        pass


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


def _assert_profile_unlocked(profile: Path) -> None:
    lock = profile / "lockfile"
    if lock.exists():
        raise RuntimeError(
            f"Chrome is currently using {profile} - close all Chrome windows first, "
            "or pass a different --profile"
        )


def login_visible(platform: Platform, timeout_s: int = 1800,
                  exe: str | None = None) -> tuple[Path, dict[str, Any]]:
    """Open a normal browser window for the user to sign in — no Playwright, no automation.

    The window is Edge on a profile DropDeck owns. Edge profiles (unlike Chrome's) use plain DPAPI,
    so once the window is closed we can read the session cookies straight off disk.

    Flow: open window -> user signs in -> user closes window -> we import the cookies.
    """
    import subprocess

    from .profile_import import read_cookies, session_cookies

    paths.ensure_dirs()
    profile = paths.BROWSER_DIR / f"edge-{platform.value}"
    profile.mkdir(parents=True, exist_ok=True)

    browser = exe or _find_edge()
    if not browser:
        raise RuntimeError("Microsoft Edge not found - install Edge, or use --chrome (Playwright)")
    if (profile / "lockfile").exists():
        raise RuntimeError(f"the login profile is in use: {profile} - close that window first")

    url = LOGIN_URL[platform]
    print(f"\nOpening {browser}")
    print(f"  profile: {profile}")
    print(f"  page   : {url}")
    print("\nSign in, then CLOSE the browser window. DropDeck reads the session from that profile")
    print("the moment the window closes (it cannot read cookies while Edge holds the file).\n")

    process = subprocess.Popen([
        browser,
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-mode",
        "--disable-sync",
        url,
    ])
    started = time.time()
    cookies: list[dict[str, Any]] = []
    while time.time() - started < timeout_s:
        cookies = _retry_cookies(profile, platform, attempts=1)
        if cookies:
            break
        if process.poll() is not None:
            # window closed; give Chromium a moment to flush, then one last look
            cookies = _retry_cookies(profile, platform, attempts=6)
            break
        time.sleep(3)

    if process.poll() is None:
        process.terminate()
        raise RuntimeError("timed out waiting for the sign-in window to close")

    if not cookies:
        raise RuntimeError(
            f"no {platform.label} session cookies found in that profile - "
            "did the sign-in complete before the window was closed?"
        )

    data: dict[str, Any] = {"cookies": cookies, "imported": True,
                            "source": str(profile), "via": "edge-window"}
    if platform is Platform.TWITCH:
        data.update(_capture_twitch_hashes(cookies))

    path = save_session(platform, data)
    store = Store()
    store.upsert_account(platform, None, str(path))
    store.decide(platform, "auth_window", {"cookies": len(cookies), "profile": str(profile)})
    store.close()
    return path, {"cookies": len(cookies), "profile": str(profile)}


def _find_edge() -> str | None:
    for candidate in _edge_candidates():
        return candidate
    return None


def _retry_cookies(profile: Path, platform: Platform, attempts: int = 10) -> list[dict[str, Any]]:
    """Chromium can take a moment to flush its cookie database on exit."""
    from .profile_import import ProfileLocked, session_cookies

    for attempt in range(attempts):
        try:
            cookies = session_cookies(profile, platform)
        except ProfileLocked:
            cookies = []
        except FileNotFoundError:
            cookies = []
        if cookies:
            return cookies
        time.sleep(1.5)
    return []


def _capture_twitch_hashes(cookies: list[dict[str, Any]]) -> dict[str, Any]:
    """One invisible headless pass to collect the persisted-query hashes and page headers.

    These are not in Twitch's static JS (verified), so a page has to run once. Headless, no window.
    """
    playwright = _require_playwright()
    captured: dict[str, Any] = {"hashes": {}, "headers": {}, "templates": {}}

    def on_request(request):
        if "gql.twitch.tv" not in request.url:
            return
        try:
            headers = request.all_headers()
        except Exception:
            headers = {}
        for key in ("client-id", "client-integrity", "x-device-id", "authorization"):
            if headers.get(key):
                captured["headers"][key] = headers[key]
        body = request.post_data
        if not body:
            return
        try:
            payload = json.loads(body)
        except Exception:
            return
        for item in (payload if isinstance(payload, list) else [payload]):
            op = item.get("operationName")
            sha = ((item.get("extensions") or {}).get("persistedQuery") or {}).get("sha256Hash")
            if op and sha:
                captured["hashes"][op] = sha
                captured["templates"][op] = {"variables": item.get("variables"), "hash": sha}

    profile = paths.BROWSER_DIR / "hash-scratch"
    profile.mkdir(parents=True, exist_ok=True)
    with playwright() as pw:
        context, _strategy = _launch_browser(pw, profile, headless=True)
        clean = []
        for cookie in cookies:
            item = {k: v for k, v in cookie.items()
                    if k in ("name", "value", "domain", "path", "expires", "httpOnly", "secure")}
            clean.append(item)
        try:
            context.add_cookies(clean)
        except Exception:
            pass
        page = context.pages[0] if context.pages else context.new_page()
        page.on("request", on_request)
        for url in ("https://www.twitch.tv/drops/campaigns", "https://www.twitch.tv/drops/inventory"):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60_000)
                time.sleep(7)
                page.evaluate(
                    "() => { const s=['.accordion-header button','[role=\"heading\"][aria-level=\"3\"] button'];"
                    "const b=new Set(); for(const q of s){document.querySelectorAll(q).forEach(e=>b.add(e));}"
                    "b.forEach(e=>{try{e.click()}catch(_){}}); return b.size; }"
                )
                time.sleep(6)
            except Exception:
                continue
        context.close()
    return captured


def login(platform: Platform, timeout_s: int = 1800, profile: str | None = None,
          headless: bool = False) -> Path:
    """Open a browser, let the user sign in, persist the session. Blocking."""
    playwright = _require_playwright()
    paths.ensure_dirs()
    profile_path = resolve_profile(profile, platform)
    _assert_profile_unlocked(profile_path)

    captured: dict[str, Any] = {"hashes": {}, "headers": {}, "templates": {}}

    def on_request(request):
        if "gql.twitch.tv" not in request.url:
            return
        try:
            headers = request.all_headers()
        except Exception:
            headers = {}
        for key in ("client-id", "client-integrity", "x-device-id", "authorization"):
            if headers.get(key):
                captured["headers"][key] = headers[key]
        body = request.post_data
        if not body:
            return
        try:
            payload = json.loads(body)
        except Exception:
            return
        items = payload if isinstance(payload, list) else [payload]
        for item in items:
            op = item.get("operationName")
            sha = ((item.get("extensions") or {}).get("persistedQuery") or {}).get("sha256Hash")
            if op and sha:
                captured["hashes"][op] = sha
                captured["templates"][op] = {
                    "variables": item.get("variables"),
                    "hash": sha,
                }

    print(f"\nOpening Chrome for {platform.label}. Sign in there; this window stays open.")
    print(f"It will close itself once the session is detected (up to {timeout_s // 60} minutes).\n")

    with playwright() as pw:
        context, strategy = _launch_browser(pw, profile_path, headless=headless)
        print(f"  browser: {strategy}")
        print(f"  profile: {profile_path}")
        page = context.pages[0] if context.pages else context.new_page()
        page.on("request", on_request)
        page.goto(LOGIN_URL[platform], wait_until="domcontentloaded", timeout=60_000)
        try:
            page.bring_to_front()
        except Exception:
            pass

        print(f"  waiting for the {platform.label} sign-in cookie (Ctrl+C to abort)...", flush=True)
        deadline = time.time() + timeout_s
        waited = 0
        while time.time() < deadline:
            try:
                signed_in = _logged_in(platform, context.cookies())
            except Exception as exc:
                context_close_quietly(context)
                raise RuntimeError(
                    "the browser window was closed before sign-in was detected - "
                    f"run it again when you're ready ({type(exc).__name__})"
                ) from exc
            if signed_in:
                break
            time.sleep(2)
            waited += 2
            if waited % 30 == 0:
                remaining = int(deadline - time.time())
                print(f"  ... still waiting ({waited}s elapsed, {remaining}s left)", flush=True)
        else:
            context_close_quietly(context)
            raise RuntimeError("login timed out - nothing was saved")

        print("Signed in. Collecting hashes and headers from the drops page...")
        try:
            page.goto(DROPS_PAGE[platform], wait_until="domcontentloaded", timeout=60_000)
            time.sleep(8)
            # expand campaign accordions so DropCampaignDetails requests fire
            if platform is Platform.TWITCH:
                page.evaluate(
                    "() => { const s=['.accordion-header button','[role=\"heading\"][aria-level=\"3\"] button'];"
                    "const b=new Set(); for(const q of s){document.querySelectorAll(q).forEach(e=>b.add(e));}"
                    "b.forEach(e=>{try{e.click()}catch(_){}}); return b.size; }"
                )
                time.sleep(8)
        except Exception as exc:
            print(f"  page warm-up warning: {exc}")

        cookies = context.cookies()
        user_agent = page.evaluate("navigator.userAgent")
        context.close()

    data: dict[str, Any] = {
        "cookies": cookies,
        "user_agent": user_agent,
        "hashes": captured["hashes"],
        "headers": captured["headers"],
        "templates": captured["templates"],
    }
    path = save_session(platform, data)

    store = Store()
    store.upsert_account(platform, None, str(path))
    store.decide(platform, "auth", {"hashes": sorted(captured["hashes"]), "path": str(path)})
    store.close()

    missing = [op for op in TWITCH_OPS if platform is Platform.TWITCH and op not in captured["hashes"]]
    if missing:
        print(f"  note: hashes not seen yet (will be resolved on first refresh): {missing}")
    return path
