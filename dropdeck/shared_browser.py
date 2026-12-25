"""One headless Chrome with two tabs: Twitch and Kick at the same time, one browser tree.

Chrome shares its browser, GPU and network processes across tabs. Running both platforms as
separate targets of a single Chrome (instead of two independent Chrome processes) keeps true
simultaneous playback while avoiding a second full set of helper processes.

Each platform's tab has its own CDP flattened session, so health checks, bot-check detection,
reloads and restarts are independent: a bad Twitch tab never stops Kick, and closing a tab
does not kill the browser while the other platform is still watching.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .auth import _chrome_candidates, domain_matches, load_session
from .cdp import CDP, free_port, wait_for_cdp
from .engine import (
    BrowserEngine,
    CHALLENGE_SCRIPT,
    GATE_SCRIPT,
    HEALTH_SCRIPT,
    QUALITY_SCRIPT,
    VIDEO_STATE_SCRIPT,
    _is_cloudflare_cookie,
    assign_to_kill_job,
    close_job,
)
from .models import Platform
from . import paths

STREAM_URL = {
    Platform.TWITCH: "https://www.twitch.tv/{login}",
    Platform.KICK: "https://kick.com/{login}",
}

# Hiding chat and recommendations cuts DOM/layout work on long watch sessions.
# Drops progress is credited by the platform's own endpoints, not by visible chat.
LITE_PAGE_SCRIPT = """
(() => {
  const css = `
    [data-a-target="chat-stream"], [data-testid="chat"], .chat-container,
    .chat-room, aside[aria-label*="Chat"], .twitch-player-overlay,
    #chat, .recommended-channels, .sidebar-recommendations { display: none !important; }
  `;
  const add = () => {
    if (document.getElementById("dropdeck-lite")) return;
    const style = document.createElement("style");
    style.id = "dropdeck-lite";
    style.textContent = css;
    (document.head || document.documentElement).appendChild(style);
  };
  if (document.head || document.documentElement) add();
  else document.addEventListener("DOMContentLoaded", add, {once: true});
})()
"""

_INSTANCE: "SharedBrowser | None" = None
_INSTANCE_LOCK = threading.Lock()


def _working_set_mib(pid: int) -> int:
    """Working set of one Windows process, in MiB (0 when unavailable)."""
    if os.name != "nt":  # pragma: no cover - platform specific
        return 0

    class _PMC(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    handle = ctypes.windll.kernel32.OpenProcess(0x0410, False, pid)
    if not handle:
        return 0
    try:
        counters = _PMC()
        counters.cb = ctypes.sizeof(_PMC)
        if not ctypes.windll.psapi.GetProcessMemoryInfo(
            handle, ctypes.byref(counters), counters.cb
        ):
            return 0
        return int(counters.WorkingSetSize / (1024 * 1024))
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def _combined_cookies() -> tuple[list[dict[str, Any]], str | None]:
    """Auth cookies for both platforms plus the saved user agent, if any."""
    cookies: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    user_agent: str | None = None
    for platform in (Platform.TWITCH, Platform.KICK):
        session = load_session(platform) or {}
        if user_agent is None and session.get("user_agent"):
            user_agent = str(session["user_agent"])
        for cookie in (session.get("cookies") or []):
            name = str(cookie.get("name") or "")
            if not BrowserEngine._cookie_usable(cookie) or _is_cloudflare_cookie(name):
                continue
            if not domain_matches(platform, str(cookie.get("domain") or "")):
                continue
            key = (str(cookie.get("domain") or ""), name, str(cookie.get("path") or "/"))
            if key in seen:
                continue
            seen.add(key)
            cookies.append(BrowserEngine._cdp_cookie(cookie))
    return cookies, user_agent


class SharedBrowser:
    """Process-wide Chrome shared by both platform tabs."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._job = None
        self._cdp: CDP | None = None
        self._profile: Path | None = None
        self._sessions: dict[Platform, str] = {}
        self._targets: dict[Platform, str] = {}

    @classmethod
    def instance(cls) -> "SharedBrowser":
        global _INSTANCE
        with _INSTANCE_LOCK:
            if _INSTANCE is None:
                _INSTANCE = cls()
            return _INSTANCE

    @classmethod
    def reset_instance(cls) -> None:
        """Close and forget the singleton (used by tests and clean shutdown)."""
        global _INSTANCE
        with _INSTANCE_LOCK:
            browser, _INSTANCE = _INSTANCE, None
        if browser is not None:
            browser.shutdown()

    # ---------------------------------------------------------------- browser lifecycle

    def _ensure_browser(self) -> CDP:
        if self._cdp is not None and self._proc is not None and self._proc.poll() is None:
            return self._cdp
        chrome = next(iter(_chrome_candidates()), None)
        if not chrome:
            raise RuntimeError("Chrome not found - install Chrome")
        profile = paths.BROWSER_DIR / f"shared-watch-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        profile.mkdir(parents=True, exist_ok=True)
        self._profile = profile

        port = free_port()
        cookies, user_agent = _combined_cookies()
        args = [
            chrome,
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            f"--remote-allow-origins=http://127.0.0.1:{port}",
            "--headless=new",
            "--mute-audio",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,SitePerProcess,IsolateOrigins,ChromeWhatsNewUI",
            "--disable-blink-features=AutomationControlled",
            "--window-size=480,360",
            "--disable-gpu",
            "--disable-extensions",
            "--disable-crash-reporter",
            "--disable-breakpad",
            "--disable-component-update",
            "--disable-background-networking",
            "--disable-sync",
            "--no-pings",
            "--renderer-process-limit=2",
            "--disable-site-isolation-trials",
            "--js-flags=--max-old-space-size=256",
            "--disk-cache-size=33554432",
            "--media-cache-size=33554432",
        ]
        if user_agent:
            args.append(f"--user-agent={user_agent}")
        args.append("about:blank")

        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._job = assign_to_kill_job(self._proc.pid)
        try:
            ws_url = wait_for_cdp(f"http://127.0.0.1:{port}")
            cdp = CDP(ws_url)
            self._cdp = cdp
            if cookies:
                # Storage.setCookies is the real CDP method; a failure must be loud so we
                # never spend an hour "watching" while both tabs are signed out.
                cdp.call("Storage.setCookies", {"cookies": cookies})
                present = {c.get("name") for c in cdp.call("Storage.getCookies", {}).get("cookies", [])}
                missing = [c["name"] for c in cookies if c["name"] not in present]
                if missing:
                    raise RuntimeError(
                        "登录 Cookie 未注入浏览器（缺失 " + ", ".join(missing[:5]) +
                        "），请重新登录 Twitch / Kick"
                    )
            return cdp
        except Exception:
            self.shutdown()
            raise

    def _call(self, method: str, params: dict[str, Any] | None = None,
              session_id: str | None = None, timeout: float = 15.0) -> dict[str, Any]:
        cdp = self._ensure_browser()
        return cdp.call(method, params, session_id=session_id, timeout=timeout)

    def _eval(self, platform: Platform, expression: str, timeout: float = 10.0) -> Any:
        session = self._sessions.get(platform)
        if session is None:
            raise RuntimeError("tab is not running")
        reply = self._call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": False},
            session_id=session, timeout=timeout,
        )
        result = reply.get("result") or {}
        if result.get("subtype") == "error":
            raise RuntimeError(result.get("description") or "page script error")
        return result.get("value")

    def _eval_fn(self, platform: Platform, fn_js: str, timeout: float = 10.0) -> Any:
        return self._eval(platform, f"({fn_js})()", timeout=timeout)

    def _wait_ready(self, platform: Platform, timeout: float = 60.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self._eval(platform, "document.readyState", timeout=5.0) in ("interactive", "complete"):
                    return
            except Exception:
                pass
            time.sleep(0.4)
        raise RuntimeError("page did not finish loading")

    def _apply_quality(self, platform: Platform) -> None:
        try:
            self._eval(platform, QUALITY_SCRIPT[platform])
            session = self._sessions.get(platform)
            if session:
                self._call("Page.reload", {}, session_id=session, timeout=30.0)
            self._wait_ready(platform)
        except Exception:
            pass

    # -------------------------------------------------------------------- tab lifecycle

    def open_tab(self, platform: Platform, login: str, url: str | None = None) -> None:
        """Create (or replace) one platform's tab inside the shared Chrome."""
        if platform in self._targets:
            self.close_tab(platform)
        self._ensure_browser()
        try:
            target_id = str(self._call("Target.createTarget", {"url": "about:blank"}).get("targetId") or "")
            if not target_id:
                raise RuntimeError("browser opened no tab")
            session = str(self._call(
                "Target.attachToTarget", {"targetId": target_id, "flatten": True}
            ).get("sessionId") or "")
            if not session:
                raise RuntimeError("could not attach to the browser tab")
            self._targets[platform] = target_id
            self._sessions[platform] = session
            self._call("Page.enable", session_id=session)
            self._call("Runtime.enable", session_id=session)
            self._call("Network.enable", session_id=session)
            try:
                self._call("Page.addScriptToEvaluateOnNewDocument",
                           {"source": LITE_PAGE_SCRIPT}, session_id=session)
            except Exception:
                pass
            target_url = url or STREAM_URL[platform].format(login=login)
            self._call("Page.navigate", {"url": target_url}, session_id=session, timeout=30.0)
            self._wait_ready(platform)
            self._eval(platform, LITE_PAGE_SCRIPT)
            self._apply_quality(platform)
            self._eval(platform, GATE_SCRIPT)
        except Exception:
            self.close_tab(platform)
            raise

    def close_tab(self, platform: Platform) -> None:
        target = self._targets.pop(platform, None)
        self._sessions.pop(platform, None)
        if target and self._cdp is not None:
            try:
                self._cdp.call("Target.closeTarget", {"targetId": target}, timeout=5.0)
            except Exception:
                pass
        if not self._targets:
            self.shutdown()

    def has_tab(self, platform: Platform) -> bool:
        return platform in self._sessions

    def reload_tab(self, platform: Platform) -> None:
        """Refresh one tab to keep long sessions lean, without closing the browser."""
        session = self._sessions.get(platform)
        if session is None:
            raise RuntimeError("tab is not running")
        self._call("Page.reload", {}, session_id=session, timeout=30.0)
        self._wait_ready(platform)
        self._eval(platform, LITE_PAGE_SCRIPT)
        self._apply_quality(platform)
        self._eval(platform, GATE_SCRIPT)

    # -------------------------------------------------------------------------- health

    def healthy(self, platform: Platform) -> bool:
        if platform not in self._sessions:
            return False
        try:
            return bool(self._eval_fn(platform, HEALTH_SCRIPT))
        except Exception:
            return False

    def challenged(self, platform: Platform) -> bool:
        if platform not in self._sessions:
            return False
        try:
            return bool(self._eval_fn(platform, CHALLENGE_SCRIPT))
        except Exception:
            return False

    def video_state(self, platform: Platform) -> dict[str, Any]:
        if platform not in self._sessions:
            return {}
        try:
            return self._eval_fn(platform, VIDEO_STATE_SCRIPT) or {}
        except Exception:
            return {}

    def stats(self) -> dict[str, Any]:
        """Chrome process count and working set in MiB, for the memory panel."""
        if self._cdp is None:
            return {"tabs": len(self._targets), "processes": 0, "mib": 0}
        try:
            info = self._cdp.call("SystemInfo.getProcessInfo", timeout=5.0).get("processInfo", [])
            pids = {int(proc["id"]) for proc in info if proc.get("id")}
            total = sum(_working_set_mib(pid) for pid in pids)
            return {
                "tabs": len(self._targets),
                "processes": len(pids),
                "mib": total,
            }
        except Exception:
            return {"tabs": len(self._targets), "processes": 0, "mib": 0}

    def shutdown(self) -> None:
        cdp, self._cdp = self._cdp, None
        self._sessions.clear()
        self._targets.clear()
        if cdp is not None:
            try:
                cdp.call("Browser.close", timeout=5.0)
            except Exception:
                pass
            cdp.close()
        process, self._proc = self._proc, None
        if process is not None:
            try:
                process.wait(timeout=5)
            except Exception:
                try:
                    process.terminate()
                except Exception:
                    pass
        job, self._job = self._job, None
        close_job(job)
        if self._profile is not None:
            shutil.rmtree(self._profile, ignore_errors=True)
            self._profile = None


class SharedTabEngine:
    """Engine adapter for one platform's tab in SharedBrowser."""

    name = "shared-browser"

    def __init__(self) -> None:
        self.platform: Platform | None = None
        self.login: str = ""

    def start(self, platform: Platform, login: str, url: str | None = None) -> None:
        SharedBrowser.instance().open_tab(platform, login, url=url)
        self.platform = platform
        self.login = login

    def stop(self) -> None:
        if self.platform is not None:
            try:
                SharedBrowser.instance().close_tab(self.platform)
            except Exception:
                pass
            self.platform = None

    def healthy(self) -> bool:
        return self.platform is not None and SharedBrowser.instance().healthy(self.platform)

    def challenged(self) -> bool:
        return self.platform is not None and SharedBrowser.instance().challenged(self.platform)

    def video_state(self) -> dict[str, Any]:
        if self.platform is None:
            return {}
        return SharedBrowser.instance().video_state(self.platform)

    def reload(self) -> None:
        if self.platform is not None:
            SharedBrowser.instance().reload_tab(self.platform)
