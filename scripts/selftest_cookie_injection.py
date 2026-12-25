"""Offline self-test: saved login cookies really reach the watch browser.

Regression for a silent bug where CDP's nonexistent Network.setCookies was swallowed
and both Twitch/Kick tabs watched while signed out, so drop progress never moved.

Run: .venv\\Scripts\\python.exe scripts\\selftest_cookie_injection.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DROPDECK_HOME"] = tempfile.mkdtemp()

from dropdeck import engine, shared_browser
from dropdeck.auth import save_session
from dropdeck.models import Platform
from dropdeck.shared_browser import SharedBrowser, _combined_cookies

FUTURE = time.time() + 86400
PAST = time.time() - 86400


class FakeCDP:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.cookies: list[dict] = []

    def call(self, method: str, params: dict | None = None, **kwargs):
        self.calls.append((method, params or {}))
        if method == "Storage.setCookies":
            self.cookies = list((params or {}).get("cookies", []))
        if method == "Storage.getCookies":
            return {"cookies": self.cookies}
        return {}

    def close(self) -> None:
        pass


def main() -> int:
    save_session(Platform.TWITCH, {
        "user_agent": "TestAgent/1.0",
        "cookies": [
            {"name": "auth-token", "value": "twitch-auth", "domain": ".twitch.tv",
             "path": "/", "expires": FUTURE, "secure": True},
            {"name": "old", "value": "expired", "domain": ".twitch.tv", "expires": PAST},
        ],
    })
    save_session(Platform.KICK, {
        "cookies": [
            {"name": "session_token", "value": "kick-auth", "domain": ".kick.com",
             "path": "/", "expires": FUTURE, "secure": True},
            {"name": "cf_clearance", "value": "cf", "domain": ".kick.com", "expires": FUTURE},
        ],
    })

    cookies, ua = _combined_cookies()
    names = {c["name"] for c in cookies}
    assert "auth-token" in names and "session_token" in names, names
    assert "old" not in names, "expired cookies must be skipped"
    assert "cf_clearance" not in names, "stale Cloudflare cookies must be skipped"
    assert ua == "TestAgent/1.0"

    fake = FakeCDP()
    orig = (shared_browser._chrome_candidates, shared_browser.free_port,
            shared_browser.wait_for_cdp, shared_browser.CDP,
            shared_browser.assign_to_kill_job, shared_browser.subprocess.Popen)
    try:
        shared_browser._chrome_candidates = lambda: ["chrome.exe"]
        shared_browser.free_port = lambda: 9333
        shared_browser.wait_for_cdp = lambda endpoint: "ws://127.0.0.1:9333"
        shared_browser.CDP = lambda ws_url: fake
        shared_browser.assign_to_kill_job = lambda pid: None
        shared_browser.subprocess.Popen = lambda *a, **kw: type(
            "P", (), {"pid": 4242, "poll": lambda self: None,
                      "wait": lambda self, timeout=None: 0,
                      "terminate": lambda self: None})()
        browser = SharedBrowser.instance()
        browser._ensure_browser()
        set_calls = [p for m, p in fake.calls if m == "Storage.setCookies"]
        assert len(set_calls) == 1, fake.calls
        injected = {c["name"] for c in set_calls[0]["cookies"]}
        assert injected == {"auth-token", "session_token"}, injected
        assert not any(m.startswith("Network.setCookie") for m, _ in fake.calls)
    finally:
        (shared_browser._chrome_candidates, shared_browser.free_port,
         shared_browser.wait_for_cdp, shared_browser.CDP,
         shared_browser.assign_to_kill_job, shared_browser.subprocess.Popen) = orig
        SharedBrowser.reset_instance()

    class BrokenCDP(FakeCDP):
        def call(self, method: str, params: dict | None = None, **kwargs):
            if method == "Storage.getCookies":
                return {"cookies": []}
            return super().call(method, params, **kwargs)

    broken = BrokenCDP()
    try:
        shared_browser._chrome_candidates = lambda: ["chrome.exe"]
        shared_browser.free_port = lambda: 9334
        shared_browser.wait_for_cdp = lambda endpoint: "ws://127.0.0.1:9334"
        shared_browser.CDP = lambda ws_url: broken
        shared_browser.assign_to_kill_job = lambda pid: None
        shared_browser.subprocess.Popen = lambda *a, **kw: type(
            "P", (), {"pid": 4243, "poll": lambda self: None,
                      "wait": lambda self, timeout=None: 0,
                      "terminate": lambda self: None})()
        try:
            SharedBrowser.instance()._ensure_browser()
        except RuntimeError as exc:
            assert "Cookie" in str(exc), str(exc)
        else:
            raise AssertionError("missing cookies must not be silently ignored")
    finally:
        (shared_browser._chrome_candidates, shared_browser.free_port,
         shared_browser.wait_for_cdp, shared_browser.CDP,
         shared_browser.assign_to_kill_job, shared_browser.subprocess.Popen) = orig
        SharedBrowser.reset_instance()

    engine_src = Path(engine.__file__).read_text(encoding="utf-8")
    assert "Storage.setCookies" in engine_src
    assert 'call("Network.setCookies"' not in engine_src
    print("COOKIE INJECTION OK: expired filtered, Storage.setCookies used once")
    print("\nALL COOKIE INJECTION TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
