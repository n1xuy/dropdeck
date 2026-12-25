"""Watch engines: the only parts allowed to cost real memory.

`BrowserEngine` launches Chrome headless (no window) and drives it over CDP directly — no
Playwright, so several engines can run at once (Kick and Twitch simultaneously). Each run
gets its own throwaway profile and re-injects the saved session's auth cookies (never stale
Cloudflare cookies, which trigger challenges).
`HttpEngine` is the experiment (phase P0): it must not be used until it has been shown to earn
minutes, and it fails loudly rather than pretending.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Protocol

from .auth import _chrome_candidates, load_session
from .cdp import CDP, free_port, wait_for_cdp
from .models import Platform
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

CHALLENGE_SCRIPT = """
() => {
  if (document.querySelectorAll('video').length) return false;
  const t = (document.title || '').toLowerCase();
  const b = (document.body ? document.body.innerText : '').toLowerCase();
  return t.includes('just a moment') || t.includes('attention required')
    || b.includes('performing security verification')
    || b.includes('verify you are human')
    || b.includes('enable javascript and cookies');
}
"""

VIDEO_STATE_SCRIPT = """
() => { const v = document.querySelector('video');
  if (!v) return {found:false};
  return {found:true, paused:v.paused, muted:v.muted, readyState:v.readyState,
          currentTime:v.currentTime, duration:v.duration}; }
"""

CLOUDFLARE_COOKIES = ("cf_clearance", "__cf_bm", "__cf_ob", "_cfuvid", "cf_chl_2", "cf_chl_prog", "cf_chl_rc_ni")


def _is_cloudflare_cookie(name: str) -> bool:
    return name in CLOUDFLARE_COOKIES or name.startswith("__cf") or name.startswith("_cf")


def new_profile_dir(platform: Platform) -> Path:
    """A fresh Chrome profile per engine instance (several engines run at once)."""
    return paths.BROWSER_DIR / f"{platform.value}-watch-{os.getpid()}-{uuid.uuid4().hex[:6]}"


# ---------------------------------------------------------------- Windows job object
# A process assigned to a job with KILL_ON_JOB_CLOSE dies when the last job handle
# closes - including when this Python process is killed or its console is closed,
# which is exactly when Chrome would otherwise be orphaned.

_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000


if os.name == "nt":  # pragma: no cover - platform specific

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [("x", ctypes.c_ulonglong) for _ in range(6)]

    class _BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.POINTER(ctypes.c_ulonglong)),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _EXT_LIMIT(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BASIC_LIMIT),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


def assign_to_kill_job(pid: int):
    """Put `pid` (and its children) in a job that kills them when the handle closes.

    Returns the job handle (an int on Windows) or None where jobs are unavailable.
    """
    if os.name != "nt":  # pragma: no cover - platform specific
        return None
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _EXT_LIMIT()  # type: ignore[name-defined]
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(
        job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(info), ctypes.sizeof(info),
    ):
        kernel32.CloseHandle(job)
        return None
    # PROCESS_SET_QUOTA | PROCESS_TERMINATE
    proc = kernel32.OpenProcess(0x0101, False, pid)
    if proc:
        kernel32.AssignProcessToJobObject(job, proc)
        kernel32.CloseHandle(proc)
    return job


def close_job(job) -> None:
    if job and os.name == "nt":  # pragma: no cover - platform specific
        ctypes.windll.kernel32.CloseHandle(job)  # type: ignore[attr-defined]


class Engine(Protocol):
    name: str

    def start(self, platform: Platform, login: str) -> None: ...
    def stop(self) -> None: ...
    def healthy(self) -> bool: ...


class BrowserEngine:
    """One hidden headless Chrome at 160p, muted. Created on start(), destroyed on stop()."""

    name = "browser"

    def __init__(self) -> None:
        self._profile: Path | None = None
        self._proc: subprocess.Popen | None = None
        self._job = None
        self._cdp: CDP | None = None
        self._session: str | None = None
        self._platform: Platform | None = None

    # ------------------------------------------------------------------ launch

    @staticmethod
    def _cookie_usable(cookie: dict[str, Any]) -> bool:
        """Skip nameless, valueless or already expired saved cookies."""
        if not cookie.get("name") or cookie.get("value") is None:
            return False
        expires = cookie.get("expires")
        return not (isinstance(expires, (int, float)) and 0 < expires < time.time())

    @staticmethod
    def _cdp_cookie(cookie: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": cookie["name"],
            "value": cookie["value"],
            "domain": cookie.get("domain") or "",
            "path": cookie.get("path") or "/",
        }
        if cookie.get("secure"):
            out["secure"] = True
        if cookie.get("httpOnly"):
            out["httpOnly"] = True
        expires = cookie.get("expires")
        if isinstance(expires, (int, float)) and expires > 0:
            if expires < time.time():
                raise ValueError(f"cookie {cookie['name']} has expired")
            out["expires"] = expires
        same_site = cookie.get("sameSite")
        if same_site in ("Strict", "Lax", "None"):
            out["sameSite"] = same_site
        return out

    def start(self, platform: Platform, login: str) -> None:
        session = load_session(platform) or {}
        chrome = next(iter(_chrome_candidates()), None)
        if not chrome:
            raise RuntimeError("Chrome not found - install Chrome")
        profile = new_profile_dir(platform)
        profile.mkdir(parents=True, exist_ok=True)
        self._profile = profile

        port = free_port()
        args = [
            chrome,
            f"--user-data-dir={profile}",
            f"--remote-debugging-port={port}",
            f"--remote-allow-origins=http://127.0.0.1:{port}",
            "--headless=new",
            "--mute-audio",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate",
            "--disable-blink-features=AutomationControlled",
            "--window-size=480,360",
            "--disable-gpu",
            "--disable-crash-reporter",
            "--disable-breakpad",
            "--disable-component-update",
            "--disable-background-networking",
            "--disable-sync",
            "--no-pings",
            "--renderer-process-limit=2",
            "--disable-site-isolation-trials",
            "--disable-features=SitePerProcess,IsolateOrigins",
        ]
        user_agent = session.get("user_agent")
        if user_agent:
            args.append(f"--user-agent={user_agent}")
        args.append("about:blank")

        self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._job = assign_to_kill_job(self._proc.pid)
        try:
            ws_url = wait_for_cdp(f"http://127.0.0.1:{port}")
            self._cdp = CDP(ws_url)
            targets = self._cdp.call("Target.getTargets").get("targetInfos", [])
            page = next((t for t in targets if t.get("type") == "page"), None)
            if not page:
                raise RuntimeError("browser opened no page")
            self._session = self._cdp.call(
                "Target.attachToTarget", {"targetId": page["targetId"], "flatten": True}
            ).get("sessionId")
            if not self._session:
                raise RuntimeError("could not attach to the browser page")
            self._cdp.call("Page.enable", session_id=self._session)
            self._cdp.call("Network.enable", session_id=self._session)

            cookies = [
                self._cdp_cookie(cookie)
                for cookie in (session.get("cookies") or [])
                if self._cookie_usable(cookie)
                and not _is_cloudflare_cookie(str(cookie.get("name")))
            ]
            if cookies:
                # CDP's method is Storage.setCookies (browser-wide); Network.setCookies
                # does not exist and used to be swallowed silently, leaving tabs logged out.
                self._cdp.call("Storage.setCookies", {"cookies": cookies})

            self._platform = platform
            url = (TWITCH_STREAM if platform is Platform.TWITCH else KICK_STREAM).format(login=login)
            self._navigate(url)
            self._apply_quality()
            self._eval(GATE_SCRIPT)
        except Exception:
            self.stop()
            raise

    # ------------------------------------------------------------------ page

    def _eval(self, expression: str, timeout: float = 10.0) -> Any:
        if self._cdp is None or self._session is None:
            raise RuntimeError("engine is not running")
        reply = self._cdp.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": False},
            session_id=self._session, timeout=timeout,
        )
        result = reply.get("result") or {}
        if result.get("subtype") == "error":
            raise RuntimeError(result.get("description") or "page script error")
        return result.get("value")

    def _eval_fn(self, fn_js: str, timeout: float = 10.0) -> Any:
        return self._eval(f"({fn_js})()", timeout=timeout)

    def _wait_ready(self, timeout: float = 60.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                state = self._eval("document.readyState", timeout=5.0)
                if state in ("interactive", "complete"):
                    return
            except Exception:
                pass
            time.sleep(0.4)
        raise RuntimeError("page did not finish loading")

    def _navigate(self, url: str) -> None:
        if self._cdp is None or self._session is None:
            raise RuntimeError("engine is not running")
        self._cdp.call("Page.navigate", {"url": url}, session_id=self._session, timeout=30.0)
        self._wait_ready()

    def _apply_quality(self) -> None:
        if self._platform is None or self._cdp is None or self._session is None:
            return
        try:
            self._eval(QUALITY_SCRIPT[self._platform])
            self._cdp.call("Page.reload", {}, session_id=self._session, timeout=30.0)
            self._wait_ready()
        except Exception:
            pass

    def healthy(self) -> bool:
        """True while at least one video element is actually playing."""
        if self._cdp is None:
            return False
        try:
            return bool(self._eval_fn(HEALTH_SCRIPT))
        except Exception:
            return False

    def challenged(self) -> bool:
        """True when the page is a Cloudflare/bot-verification interstitial."""
        if self._cdp is None:
            return False
        try:
            return bool(self._eval_fn(CHALLENGE_SCRIPT))
        except Exception:
            return False

    def video_state(self) -> dict[str, Any]:
        if self._cdp is None:
            return {}
        try:
            return self._eval_fn(VIDEO_STATE_SCRIPT) or {}
        except Exception:
            return {}

    def stop(self) -> None:
        if self._cdp is not None:
            try:
                self._cdp.call("Browser.close", timeout=5.0)
            except Exception:
                pass
            self._cdp.close()
            self._cdp = None
        self._session = None
        self._platform = None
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
        close_job(job)  # anything Chrome left behind dies with the job
        if self._profile is not None:
            shutil.rmtree(self._profile, ignore_errors=True)
            self._profile = None


async def _http_runner(platform: Platform, login: str, stop: threading.Event,
                       on_cycle: Any) -> None:
    """Run the platform's pure-Python watch loop until stop is set."""
    from .http_watch import kick_watch_loop, twitch_watch_loop

    event = asyncio.Event()

    async def bridge() -> None:
        while not stop.is_set():
            await asyncio.sleep(0.1)
        event.set()

    watcher = asyncio.create_task(bridge())
    try:
        if platform is Platform.KICK:
            from .clients import KickClient

            client = KickClient()
            await kick_watch_loop(client, login, event, on_cycle)
        else:
            from .clients import TwitchClient

            client = TwitchClient()
            await twitch_watch_loop(client, login, event, on_cycle)
    finally:
        watcher.cancel()


class HttpEngine:
    """Pure-Python watch engine: no browser, one background thread per instance."""

    name = "http"

    def __init__(self, stale_after_s: float = 90.0) -> None:
        self.stale_after_s = stale_after_s
        self._stop: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._last_ok: float | None = None
        self._lock = threading.Lock()

    def _mark(self, ok: bool) -> None:
        if ok:
            with self._lock:
                self._last_ok = time.monotonic()

    def start(self, platform: Platform, login: str) -> None:
        self.stop()
        stop = threading.Event()
        with self._lock:
            self._last_ok = None
        self._stop = stop

        def target() -> None:
            try:
                asyncio.run(_http_runner(platform, login, stop, self._mark))
            except Exception:  # noqa: BLE001 - unhealthy is the answer, never crash the loop
                pass

        thread = threading.Thread(target=target, daemon=True,
                                  name=f"http-watch-{platform.value}")
        self._thread = thread
        thread.start()

    def stop(self) -> None:
        stop, self._stop = self._stop, None
        if stop is not None:
            stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def healthy(self) -> bool:
        thread = self._thread
        if thread is None or not thread.is_alive():
            return False
        with self._lock:
            last = self._last_ok
        return last is not None and time.monotonic() - last <= self.stale_after_s

    def challenged(self) -> bool:
        return False


def make_engine(mode: str) -> Engine:
    if mode == "browser":
        return BrowserEngine()
    if mode == "twitch_heartbeat":
        from .twitch_heartbeat import TwitchHeartbeatEngine

        return TwitchHeartbeatEngine()
    if mode == "kick_websocket":
        from .kick_websocket import KickWebSocketEngine

        return KickWebSocketEngine()
    # "auto" and "http" both use the pure-Python HttpEngine: it is main's low-memory default.
    return HttpEngine()
