"""Open a normal Chrome window for the user to sign in, then read the session over devtools.

Playwright does not launch or drive this window. We start chrome.exe ourselves — the same shape as
the old collector opening its own embedded browser — and only *attach* afterwards to read cookies and
capture the GraphQL hashes. Cookies arrive as plain text, so no DPAPI/App-Bound games are involved.

Why not simply read the profile off disk: Edge wraps cookie values twice now (a binary header plus a
nested {"iv":…} blob), and Chrome uses App-Bound Encryption. Devtools is the clean, supported channel.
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
from .models import Platform
from .store import Store

LOGIN_URL = {
    Platform.TWITCH: "https://www.twitch.tv/login",
    Platform.KICK: "https://kick.com/",
}
DROPS_PAGES = {
    Platform.TWITCH: ["https://www.twitch.tv/drops/campaigns",
                      "https://www.twitch.tv/drops/inventory"],
    Platform.KICK: ["https://kick.com/drops/inventory"],
}
MARKERS = {
    Platform.TWITCH: ("auth-token",),
    Platform.KICK: ("session_token",),
}


class LoginWindowError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_cdp(endpoint: str, timeout_s: float = 40.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(f"{endpoint}/json/version", timeout=2.0).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise LoginWindowError("the browser window did not expose a devtools endpoint")


def _has_session(cookies: list[dict[str, Any]], platform: Platform) -> bool:
    names = {c["name"] for c in cookies if c.get("value")}
    return any(marker in names for marker in MARKERS[platform])


def _capture_gql(page, sink: dict[str, Any]) -> None:
    def on_request(request):
        if "gql.twitch.tv" not in request.url:
            return
        try:
            headers = request.all_headers()
        except Exception:
            headers = {}
        for key in ("client-id", "client-integrity", "x-device-id", "authorization"):
            if headers.get(key):
                sink["headers"][key] = headers[key]
        body = request.post_data
        if not body:
            return
        try:
            payload = json.loads(body)
        except Exception:
            return
        for item in (payload if isinstance(payload, list) else [payload]):
            operation = item.get("operationName")
            sha = ((item.get("extensions") or {}).get("persistedQuery") or {}).get("sha256Hash")
            if operation and sha:
                sink["hashes"][operation] = sha
                sink["templates"][operation] = {"variables": item.get("variables"), "hash": sha}

    page.on("request", on_request)


def open_login_window(platform: Platform, timeout_s: int = 1800,
                      profile: Path | None = None) -> tuple[Path, dict[str, Any]]:
    """Blocking: opens the window, waits for sign-in, harvests, saves the session."""
    from playwright.sync_api import sync_playwright

    paths.ensure_dirs()
    chrome = next(iter(_chrome_candidates()), None)
    if not chrome:
        raise LoginWindowError("Chrome not found - install Chrome, or use --import")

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
    print("\nSign in normally; DropDeck detects the session automatically and carries on.")
    print("Leave the window open - it doubles as the mining browser. Ctrl+C to abort.\n")

    process = subprocess.Popen(executable, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_for_cdp(endpoint)
        captured: dict[str, Any] = {"hashes": {}, "headers": {}, "templates": {}}
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(endpoint)
            if not browser.contexts:
                raise LoginWindowError("attached, but the browser had no contexts")
            context = browser.contexts[0]
            page = context.pages[0] if context.pages else context.new_page()
            _capture_gql(page, captured)

            deadline = time.time() + timeout_s
            waited = 0
            while time.time() < deadline:
                cookies = context.cookies()
                if _has_session(cookies, platform):
                    break
                if process.poll() is not None:
                    raise LoginWindowError("the sign-in window was closed before the session appeared")
                time.sleep(2)
                waited += 2
                if waited % 30 == 0:
                    print(f"  waiting for the {platform.label} session cookie "
                          f"({waited}s elapsed)...", flush=True)
            else:
                raise LoginWindowError("timed out waiting for sign-in")

            print(f"session detected. reading cookies and warming the drops page...")
            time.sleep(2)
            if platform is Platform.TWITCH:
                for url in DROPS_PAGES[platform]:
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                        time.sleep(5)
                        page.evaluate(
                            "() => { const s=['.accordion-header button',"
                            "'[role=\"heading\"][aria-level=\"3\"] button'];"
                            "const b=new Set(); for(const q of s){"
                            "document.querySelectorAll(q).forEach(e=>b.add(e));}"
                            "b.forEach(e=>{try{e.click()}catch(_){}}); return b.size; }"
                        )
                        time.sleep(4)
                    except Exception:
                        continue

            cookies = context.cookies()
            user_agent = page.evaluate("navigator.userAgent")
            browser.close()  # closes the window we started

        relevant = [c for c in cookies if platform.value.split(":")[0] in c["domain"] or
                    (platform is Platform.TWITCH and "twitch.tv" in c["domain"]) or
                    (platform is Platform.KICK and "kick.com" in c["domain"])]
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
    except Exception:
        if process.poll() is None:
            try:
                process.terminate()
            except Exception:
                pass
        raise
