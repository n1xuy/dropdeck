"""Open a plain Chrome window for sign-in and read it only through the DevTools protocol.

No Playwright: Twitch answers "browser is not supported" to a Playwright-driven browser
(TwitchDropsMiner's plain_chrome.py documents this). We launch chrome.exe ourselves and talk
CDP directly over a websocket: Storage.getCookies for the session, Network events for the GQL
headers and persisted-query hashes. Nothing injects JS into the page.
"""

from __future__ import annotations

import json
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from . import paths
from .auth import _chrome_candidates, save_session
from .cdp import CDP
from .models import Platform
from .store import Store

LOGIN_URL = {
    Platform.TWITCH: "https://www.twitch.tv/login",
    Platform.KICK: "https://kick.com/",
}
DROPS_PAGES = {
    Platform.TWITCH: ["https://www.twitch.tv/drops/campaigns",
                      "https://www.twitch.tv/drops/inventory"],
    Platform.KICK: [],
}
MARKERS = {
    Platform.TWITCH: ("auth-token",),
    Platform.KICK: ("session_token",),
}
HEADER_KEYS = ("client-id", "client-integrity", "x-device-id", "authorization")


class LoginWindowError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_cdp(endpoint: str, timeout_s: float = 40.0) -> str:
    """Wait for Chrome's devtools endpoint and return its browser websocket URL."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            response = httpx.get(f"{endpoint}/json/version", timeout=2.0)
            if response.status_code == 200:
                ws = response.json().get("webSocketDebuggerUrl")
                if ws:
                    return ws
        except Exception:
            pass
        time.sleep(0.5)
    raise LoginWindowError("the browser window did not expose a devtools endpoint")


def _has_session(cookies: list[dict[str, Any]], platform: Platform) -> bool:
    names = {c.get("name") for c in cookies if c.get("value")}
    return any(marker in names for marker in MARKERS[platform])


def _cookie_from_cdp(cookie: dict[str, Any]) -> dict[str, Any]:
    expires = cookie.get("expires")
    if cookie.get("session") or not isinstance(expires, (int, float)):
        expires = -1
    return {
        "name": cookie.get("name"),
        "value": cookie.get("value"),
        "domain": cookie.get("domain") or "",
        "path": cookie.get("path") or "/",
        "expires": expires,
        "httpOnly": bool(cookie.get("httpOnly")),
        "secure": bool(cookie.get("secure")),
        "sameSite": cookie.get("sameSite") or "Lax",
    }


def capture_gql_request(request: dict[str, Any], sink: dict[str, Any]) -> None:
    """Record a gql.twitch.tv request's headers and persisted-query hash into sink."""
    url = str(request.get("url") or "")
    if "gql.twitch.tv" not in url:
        return
    headers = {str(k).lower(): str(v) for k, v in (request.get("headers") or {}).items()}
    for key in HEADER_KEYS:
        if headers.get(key):
            sink["headers"][key] = headers[key]
    body = request.get("postData")
    if not body:
        return
    try:
        payload = json.loads(body)
    except Exception:
        return
    for item in payload if isinstance(payload, list) else [payload]:
        if not isinstance(item, dict):
            continue
        operation = item.get("operationName")
        sha = ((item.get("extensions") or {}).get("persistedQuery") or {}).get("sha256Hash")
        if operation and sha:
            sink["hashes"][operation] = sha
            sink["templates"][operation] = {"variables": item.get("variables"), "hash": sha}


def _capture_extra_headers(headers: dict[str, Any], sink: dict[str, Any]) -> None:
    for key, value in headers.items():
        low = str(key).lower()
        if low in HEADER_KEYS and value:
            sink["headers"][low] = str(value)


def _process_events(events: list[dict[str, Any]], sink: dict[str, Any]) -> None:
    for event in events:
        method = event.get("method")
        params = event.get("params") or {}
        if method == "Network.requestWillBeSent":
            capture_gql_request(params.get("request") or {}, sink)
        elif method == "Network.requestWillBeSentExtraInfo":
            _capture_extra_headers(params.get("headers") or {}, sink)


def _relevant(cookies: list[dict[str, Any]], platform: Platform) -> list[dict[str, Any]]:
    out = []
    for cookie in cookies:
        domain = str(cookie.get("domain") or "")
        if platform is Platform.TWITCH and "twitch.tv" not in domain:
            continue
        if platform is Platform.KICK and "kick.com" not in domain:
            continue
        out.append(cookie)
    return out


def open_login_window(platform: Platform, timeout_s: int = 1800,
                      profile: Path | None = None) -> tuple[Path, dict[str, Any]]:
    """Blocking: opens a plain Chrome window, waits for sign-in, harvests, saves the session."""
    paths.ensure_dirs()
    chrome = next(iter(_chrome_candidates()), None)
    if not chrome:
        raise LoginWindowError("Chrome not found - install Chrome")

    profile = profile or (paths.BROWSER_DIR / f"window-{platform.value}")
    profile.mkdir(parents=True, exist_ok=True)
    if (profile / "lockfile").exists():
        raise LoginWindowError(f"that profile is already open: {profile}")

    port = _free_port()
    endpoint = f"http://127.0.0.1:{port}"
    executable = [
        chrome,
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
        LOGIN_URL[platform],
    ]
    print(f"\nOpening Chrome for {platform.label} sign-in")
    print(f"  window : {profile}")
    print(f"  page   : {LOGIN_URL[platform]}")
    print("\nSign in normally; DropDeck detects the session automatically and closes the window.\n")

    process = subprocess.Popen(executable, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cdp: CDP | None = None
    try:
        ws_url = _wait_for_cdp(endpoint)
        cdp = CDP(ws_url)
        captured: dict[str, Any] = {"hashes": {}, "headers": {}, "templates": {}}

        session: str | None = None
        try:
            targets = cdp.call("Target.getTargets").get("targetInfos", [])
            page = next((t for t in targets if t.get("type") == "page"), None)
            if page:
                session = cdp.call("Target.attachToTarget",
                                   {"targetId": page["targetId"], "flatten": True}).get("sessionId")
            if session:
                cdp.call("Network.enable", session_id=session)
                cdp.call("Page.enable", session_id=session)
        except Exception:
            session = None

        deadline = time.time() + timeout_s
        waited = 0
        cookies: list[dict[str, Any]] = []
        while time.time() < deadline:
            cookies = cdp.call("Storage.getCookies").get("cookies", [])
            _process_events(cdp.drain_events(), captured)
            if _has_session(cookies, platform):
                break
            if process.poll() is not None:
                raise LoginWindowError("the sign-in window was closed before the session appeared")
            time.sleep(1.5)
            waited += 1.5
            if int(waited) % 30 == 0 and waited >= 30:
                print(f"  waiting for the {platform.label} session cookie "
                      f"({int(waited)}s elapsed)...", flush=True)
                waited = 0
        else:
            raise LoginWindowError("timed out waiting for sign-in")

        print("session detected. reading cookies and warming the drops page...", flush=True)
        if session and DROPS_PAGES[platform]:
            for url in DROPS_PAGES[platform]:
                try:
                    cdp.call("Page.navigate", {"url": url}, session_id=session)
                except Exception:
                    continue
                until = time.time() + 8
                while time.time() < until:
                    time.sleep(0.5)
                    try:
                        cdp.call("Storage.getCookies")   # also drains Network events
                    except Exception:
                        break
                    _process_events(cdp.drain_events(), captured)

        cookies = cdp.call("Storage.getCookies").get("cookies", [])
        _process_events(cdp.drain_events(), captured)
        try:
            user_agent = cdp.call("Browser.getVersion").get("userAgent")
        except Exception:
            user_agent = None
        try:
            cdp.call("Browser.close")
        except Exception:
            pass
    except Exception:
        if process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass
        raise
    finally:
        if cdp is not None:
            cdp.close()
        try:
            process.wait(timeout=5)
        except Exception:
            if process.poll() is None:
                process.terminate()

    relevant = _relevant([_cookie_from_cdp(c) for c in cookies], platform)
    data: dict[str, Any] = {
        "cookies": relevant,
        "user_agent": user_agent,
        "via": "login-window",
        **captured,
    }
    path = save_session(platform, data)
    store = Store()
    store.upsert_account(platform, None, str(path))
    store.decide(platform, "auth_window",
                 {"cookies": len(relevant), "hashes": len(captured["hashes"])})
    store.close()
    return path, {"cookies": len(relevant), "hashes": len(captured["hashes"]),
                  "profile": str(profile)}
