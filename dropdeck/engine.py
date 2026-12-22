"""Watch engines: the only parts allowed to cost real memory.

`BrowserEngine` is the proven path — one hidden Chromium, one page, lowest quality, muted.
`HttpEngine` is the experiment (phase P0): it must not be used until it has been shown to earn
minutes, and it fails loudly rather than pretending.
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Protocol

from .auth import load_session
from .models import Campaign, Channel, Platform
from . import paths

TWITCH_STREAM = "https://www.twitch.tv/{login}"
KICK_STREAM = "https://kick.com/{login}"

QUALITY_SCRIPT = {
    Platform.TWITCH: "localStorage.setItem('video-quality', '{\"default\":\"160p30\"}')",
    Platform.KICK: "sessionStorage.setItem('stream_quality', '160')",
}

HEALTH_SCRIPT = """
() => {
  const vids = Array.from(document.querySelectorAll('video'));
  if (!vids.length) return false;
  return vids.some(v => v.readyState >= 2 && !v.paused && v.currentTime > 0);
}
"""

GATE_SCRIPT = """
(() => {
  const sels = ['button[data-a-target="player-overlay-mature-accept"]',
                'button[data-a-target="content-classification-gate-overlay-start-watching-button"]',
                'button[data-testid="mature-gate-button"]'];
  let clicked = 0;
  for (const s of sels) {
    for (const b of document.querySelectorAll(s)) { try { b.click(); clicked++; } catch (e) {} }
  }
  return clicked;
})()
"""


CLOUDFLARE_COOKIES = ("cf_clearance", "__cf_bm", "__cf_ob", "_cfuvid", "cf_chl_2", "cf_chl_prog", "cf_chl_rc_ni")


def _is_cloudflare_cookie(name: str) -> bool:
    return name in CLOUDFLARE_COOKIES or name.startswith("__cf") or name.startswith("_cf")


def new_profile_dir(platform: Platform) -> Path:
    """A fresh Chrome profile per engine instance.

    Two processes sharing one profile make Chrome answer "Opening in existing browser
    session" and the second engine never starts - which looked like a dying streamer.
    """
    return paths.BROWSER_DIR / f"{platform.value}-watch-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def _watch_profile(platform: Platform) -> tuple[Path, str]:
    return new_profile_dir(platform), "chrome"


class Engine(Protocol):
    name: str

    def start(self, platform: Platform, login: str) -> None: ...
    def stop(self) -> None: ...
    def healthy(self) -> bool: ...


class BrowserEngine:
    """One hidden Chromium at 160p, muted. Created on start(), destroyed on stop()."""

    name = "browser"

    def __init__(self) -> None:
        self._profile: Path | None = None
        self._pw: Any = None
        self._context: Any = None
        self._page: Any = None
        self._platform: Platform | None = None

    def start(self, platform: Platform, login: str) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("playwright not installed - pip install playwright") from exc

        session = load_session(platform) or {}
        profile, channel = _watch_profile(platform)
        profile.mkdir(parents=True, exist_ok=True)
        self._profile = profile

        self._pw = sync_playwright().start()
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(profile),
            "channel": channel,
            # Cloudflare (Kick) challenges headless browsers; run a real window placed
            # off-screen so it stays out of the way.
            "headless": False,
            "args": [
                "--mute-audio",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=Translate",
                "--disable-blink-features=AutomationControlled",
                "--window-position=-32000,-32000",
                "--window-size=480,360",
            ],
            "no_viewport": True,
        }
        # Playwright's default headless UA contains "HeadlessChrome", which Cloudflare
        # (Kick) immediately challenges. Use the same UA the session was captured with.
        user_agent = session.get("user_agent")
        if user_agent:
            launch_kwargs["user_agent"] = user_agent
        self._context = self._pw.chromium.launch_persistent_context(**launch_kwargs)
        # Stale Cloudflare cookies (cf_clearance / __cf_bm) make Cloudflare challenge the
        # page instead of serving it. Wipe the profile's cookies and re-inject only the
        # saved session's auth cookies; let Cloudflare issue fresh ones.
        try:
            self._context.clear_cookies()
        except Exception:
            pass
        cookies = session.get("cookies") or []
        if cookies:
            clean = []
            for cookie in cookies:
                if _is_cloudflare_cookie(str(cookie.get("name") or "")):
                    continue
                item = {k: v for k, v in cookie.items()
                        if k in ("name", "value", "domain", "path", "expires", "httpOnly",
                                 "secure", "sameSite")}
                if item.get("sameSite") in (None, "", "None"):
                    item.pop("sameSite", None)
                clean.append(item)
            try:
                self._context.add_cookies(clean)
            except Exception:
                pass

        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
        url = (TWITCH_STREAM if platform is Platform.TWITCH else KICK_STREAM).format(login=login)
        self._platform = platform
        self._page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        self._apply_quality()
        try:
            self._page.evaluate(GATE_SCRIPT)
        except Exception:
            pass

    def _apply_quality(self) -> None:
        if self._page is None or self._platform is None:
            return
        try:
            self._page.evaluate(QUALITY_SCRIPT[self._platform])
            self._page.reload(wait_until="domcontentloaded", timeout=60_000)
        except Exception:
            pass

    def healthy(self) -> bool:
        """True while at least one video element is actually playing."""
        if self._page is None:
            return False
        try:
            return bool(self._page.evaluate(HEALTH_SCRIPT))
        except Exception:
            return False

    def challenged(self) -> bool:
        """True when the page is a Cloudflare/bot-verification interstitial."""
        if self._page is None:
            return False
        try:
            return bool(self._page.evaluate("""() => {
              if (document.querySelectorAll('video').length) return false;
              const t = (document.title || '').toLowerCase();
              const b = (document.body ? document.body.innerText : '').toLowerCase();
              return t.includes('just a moment') || t.includes('attention required')
                || b.includes('performing security verification')
                || b.includes('verify you are human')
                || b.includes('enable javascript and cookies');
            }"""))
        except Exception:
            return False

    def video_state(self) -> dict[str, Any]:
        if self._page is None:
            return {}
        try:
            return self._page.evaluate(
                """() => { const v = document.querySelector('video');
                  if (!v) return {found:false};
                  return {found:true, paused:v.paused, muted:v.muted, readyState:v.readyState,
                          currentTime:v.currentTime, duration:v.duration}; }"""
            )
        except Exception:
            return {}

    def stop(self) -> None:
        for closer in (getattr(self._context, "close", None),):
            if closer:
                try:
                    closer()
                except Exception:
                    pass
        self._context = None
        self._page = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None
        if self._profile is not None:
            shutil.rmtree(self._profile, ignore_errors=True)
            self._profile = None


class HttpEngine:
    """Phase P0 placeholder: refuses to pretend it is watching."""

    name = "http"

    def start(self, platform: Platform, login: str) -> None:
        raise RuntimeError(
            "http watch engine is not validated yet - run the phase P0 spike first, "
            "or set engine: browser in config"
        )

    def stop(self) -> None:
        return None

    def healthy(self) -> bool:
        return False


def make_engine(mode: str) -> Engine:
    if mode == "http":
        return HttpEngine()
    return BrowserEngine()
