"""Low-memory, low-bandwidth Twitch watch engine (HEAD segments + Spade telemetry).

Twitch credits watch time from real HLS segment traffic, not from downloading the
media bodies. This engine follows the same protocol as TwitchDropsMiner's current
watch loop: fetch the lowest-quality variant playlist, HEAD every new segment URL,
and POST a `minute-watched` Spade event once a minute. No Chrome, no video frames,
no audio: roughly 1-2 KB per poll instead of a multi-hundred-kilobyte stream.

It is Twitch-only. Kick credits watch time only from real video playback, so Kick
stays on the shared Chrome browser engine. If Twitch's private protocol ever stops
crediting minutes, DropDeck's official progress check falls back to real playback.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode, urljoin

from .clients.twitch import TwitchClient, TwitchError
from .models import Platform

WATCH_INTERVAL = 59.0        # seconds between Spade telemetry events
POLL_INTERVAL = 10.0         # seconds between playlist polls (stream segments ~2-6 s)
STALE_AFTER = 45.0           # no successful poll in this long -> unhealthy
STREAM_INFO_INTERVAL = 60.0  # refresh broadcast id / game at most once a minute
STREAM_URL_INTERVAL = 600.0  # refresh the signed playback URL every 10 minutes
SEGMENT_LIMIT = 256          # bound the seen-segment set
REQUEST_TIMEOUT = 8.0

PLAYBACK_OPERATION = {
    "operation": "PlaybackAccessToken",
    "variables": {
        "isLive": True, "isVod": False, "login": "",
        "platform": "web", "playerType": "site", "vodID": "",
    },
}
SPADE_PATTERN = re.compile(r'"beacon_?url"\s*:\s*"(https://[^"]+)"', re.I)
SETTINGS_PATTERN = re.compile(r'src="(https://[\w.]+/config/settings\.[0-9a-f]{32}\.js)"', re.I)


def playlist_urls(playlist: str, base: str, *, master: bool = False) -> list[str]:
    """Resolve URI lines following the expected HLS tag; [] on anything unexpected.

    Signed URLs are never logged. Relative URIs are resolved against `base`.
    """
    lines = [line.strip() for line in str(playlist or "").splitlines()]
    if not lines or not lines[0].startswith("#EXTM3U"):
        return []
    tag = "#EXT-X-STREAM-INF:" if master else "#EXTINF:"
    out: list[str] = []
    pending = False
    for line in lines[1:]:
        if not line:
            continue
        if line.startswith("#"):
            pending = line.startswith(tag)
            continue
        if not pending:
            return []
        try:
            url = urljoin(base, line)
        except ValueError:
            return []
        if not url.startswith(("http://", "https://")) or "@" in url.split("/", 3)[2]:
            return []
        if master and not url.split("?", 1)[0].endswith(".m3u8"):
            return []
        out.append(url)
        pending = False
    return [] if pending else out


def spade_data(
    *, broadcast_id: str, channel_id: str, login: str, game: str,
    game_id: str, user_id: str, client_time: str | None = None,
) -> dict[str, str]:
    """Base64-encoded `minute-watched` event, as Twitch's beacon expects (form `data`)."""
    now = client_time or datetime.now(timezone.utc).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")
    try:
        uid: Any = int(user_id)
    except (TypeError, ValueError):
        uid = 0
    payload = [{
        "event": "minute-watched",
        "properties": {
            "broadcast_id": str(broadcast_id),
            "channel_id": str(channel_id),
            "channel": str(login),
            "client_time": now,
            "game": str(game or ""),
            "game_id": str(game_id or ""),
            "hidden": False,
            "is_live": True,
            "live": True,
            "location": "channel",
            "logged_in": True,
            "minutes_logged": 1,
            "muted": False,
            "player": "site",
            "user_id": uid,
        },
    }]
    raw = json.dumps(payload, separators=(",", ":")).encode("utf8")
    return {"data": base64.b64encode(raw).decode("ascii")}


class TwitchHeartbeatEngine:
    """Engine interface compatible with BrowserEngine / SharedTabEngine.

    `poll()` performs one playlist + segment check; a daemon thread calls it every
    POLL_INTERVAL seconds so the dashboard's 1-second loop is never blocked by HTTP.
    """

    name = "twitch_heartbeat"

    def __init__(
        self,
        client: TwitchClient | None = None,
        clock: Callable[[], float] = time.time,
        poll_interval: float = POLL_INTERVAL,
        watch_interval: float = WATCH_INTERVAL,
        stale_after: float = STALE_AFTER,
    ) -> None:
        self.client = client
        self.clock = clock
        self.poll_interval = max(1.0, float(poll_interval))
        self.watch_interval = max(1.0, float(watch_interval))
        self.stale_after = max(5.0, float(stale_after))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._owns_client = client is None
        self._login = ""
        self._broadcast_id = ""
        self._channel_id = ""
        self._game = ""
        self._game_id = ""
        self._stream_url: str | None = None
        self._stream_url_at = 0.0
        self._stream_info_at = 0.0
        self._spade_url: str | None = None
        self._seen: dict[str, None] = {}
        self._last_spade = 0.0
        self._last_ok_at = 0.0
        self._last_error = ""
        self._started_at = 0.0

    # ------------------------------------------------------------------ Engine API

    def start(self, platform: Platform, login: str) -> None:
        if platform is not Platform.TWITCH:
            raise RuntimeError("Twitch heartbeat engine only supports Twitch")
        if self.client is None:
            self.client = TwitchClient()
        self._login = str(login or "").strip().lower()
        if not self._login:
            raise RuntimeError("Twitch heartbeat: empty channel login")
        self._stop.clear()
        self._started_at = self.clock()
        self._last_ok_at = 0.0
        self._last_error = ""
        self._stream_url = None
        self._seen.clear()
        self._refresh_stream_info(force=True)
        self._thread = threading.Thread(
            target=self._run, name="dropdeck-twitch-heartbeat", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3.0)
        if self._owns_client and self.client is not None:
            try:
                self.client._client.close()
            except Exception:
                pass

    def healthy(self) -> bool:
        if self._stop.is_set():
            return False
        if self._last_ok_at <= 0:
            return self.clock() - self._started_at < self.stale_after
        return self.clock() - self._last_ok_at < self.stale_after

    def challenged(self) -> bool:
        return False

    def detail(self) -> str:
        if self._last_error:
            return f"twitch_heartbeat: {self._last_error}"
        return "twitch_heartbeat: HLS 片段检查正常，未下载视频"

    # ------------------------------------------------------------------ watch loop

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:  # noqa: BLE001 - poll() already catches; never kill the thread
                pass
            self._stop.wait(self.poll_interval)

    def _refresh_stream_info(self, force: bool = False) -> None:
        assert self.client is not None
        now = self.clock()
        if not force and now - self._stream_info_at < STREAM_INFO_INTERVAL:
            return
        info = self.client.stream_info(self._login)
        stream = (info or {}).get("stream") or {}
        settings = (info or {}).get("broadcastSettings") or {}
        broadcast_id = str(stream.get("id") or "")
        if not broadcast_id:
            raise TwitchError(f"Twitch 频道 {self._login} 未开播，心跳无法启动")
        game = settings.get("game") or {}
        self._stream_info_at = now
        if broadcast_id != self._broadcast_id:
            self._broadcast_id = broadcast_id
            self._seen.clear()
            self._last_spade = 0.0
            self._stream_url = None
        self._channel_id = str((info or {}).get("id") or "")
        self._game = str(game.get("displayName") or game.get("name") or "")
        self._game_id = str(game.get("id") or "")

    def _get_stream_url(self) -> str:
        assert self.client is not None
        now = self.clock()
        if self._stream_url and now - self._stream_url_at < STREAM_URL_INTERVAL:
            return self._stream_url
        call = dict(PLAYBACK_OPERATION)
        call["variables"] = dict(PLAYBACK_OPERATION["variables"], login=self._login)
        data = self.client.gql([call])
        block = data[0] if isinstance(data, list) else data
        token = ((block or {}).get("data") or {}).get("streamPlaybackAccessToken") or {}
        value, signature = token.get("value"), token.get("signature")
        if not isinstance(value, str) or not isinstance(signature, str) or not value or not signature:
            raise TwitchError("Twitch 播放令牌获取失败")
        master_url = (
            f"https://usher.ttvnw.net/api/channel/hls/{self._login}.m3u8?"
            + urlencode({"sig": signature, "token": value})
        )
        response = self.client._client.get(master_url, timeout=REQUEST_TIMEOUT)
        if response.status_code != 200:
            raise TwitchError(f"Twitch 播放清单 HTTP {response.status_code}")
        qualities = playlist_urls(response.text, master_url, master=True)
        if not qualities:
            raise TwitchError("Twitch 播放清单为空")
        # Last variant is audio-only / lowest bandwidth.
        self._stream_url = qualities[-1]
        self._stream_url_at = now
        return self._stream_url

    def _resolve_spade_url(self) -> str:
        assert self.client is not None
        page = self.client._client.get(
            f"https://www.twitch.tv/{self._login}", timeout=REQUEST_TIMEOUT
        )
        if page.status_code != 200:
            raise TwitchError(f"Twitch 频道页 HTTP {page.status_code}")
        match = SPADE_PATTERN.search(page.text)
        if not match:
            settings = SETTINGS_PATTERN.search(page.text)
            if not settings:
                raise TwitchError("Twitch 上报地址解析失败（步骤 1）")
            js = self.client._client.get(settings.group(1), timeout=REQUEST_TIMEOUT)
            if js.status_code != 200:
                raise TwitchError(f"Twitch 配置脚本 HTTP {js.status_code}")
            match = SPADE_PATTERN.search(js.text)
            if not match:
                raise TwitchError("Twitch 上报地址解析失败（步骤 2）")
        return match.group(1)

    def _post_spade(self) -> bool:
        assert self.client is not None
        if not self.client.user_id:
            try:
                self.client.dashboard()
            except Exception:  # noqa: BLE001 - telemetry only
                pass
        if self._spade_url is None:
            self._spade_url = self._resolve_spade_url()
        form = spade_data(
            broadcast_id=self._broadcast_id,
            channel_id=self._channel_id,
            login=self._login,
            game=self._game,
            game_id=self._game_id,
            user_id=str(self.client.user_id or "0"),
        )
        response = self.client._client.post(
            self._spade_url, data=form, timeout=REQUEST_TIMEOUT
        )
        return 200 <= response.status_code < 300

    def _watch_playlist(self) -> bool:
        """GET the variant playlist, HEAD new segments; never download media bodies."""
        assert self.client is not None
        url = self._get_stream_url()
        response = self.client._client.get(
            url, headers={"Connection": "close"}, timeout=REQUEST_TIMEOUT
        )
        if response.status_code != 200:
            if response.status_code in (401, 403, 404):
                self._stream_url = None
            raise TwitchError(f"Twitch 片段清单 HTTP {response.status_code}")
        segments = playlist_urls(response.text, url, master=False)
        if not segments:
            raise TwitchError("Twitch 片段清单为空")
        ok = True
        for segment in segments:
            if segment in self._seen:
                continue
            head = self.client._client.head(segment, timeout=3.0)
            if head.status_code == 200:
                self._seen[segment] = None
                if len(self._seen) > SEGMENT_LIMIT:
                    self._seen.pop(next(iter(self._seen)))
            else:
                ok = False
                if head.status_code in (401, 403, 404):
                    self._stream_url = None
        return ok

    def poll(self) -> bool:
        """One heartbeat cycle. Returns True when segment traffic succeeded."""
        if self._stop.is_set():
            return False
        try:
            self._refresh_stream_info()
            ok = self._watch_playlist()
            if not ok:
                # One failed poll is tolerated; repeated failures make healthy() false
                # so the miner can fall back to real browser playback.
                self._last_error = "HLS segment check failed"
                return False
            now = self.clock()
            # Spade telemetry is auxiliary: Twitch credits from segment traffic.
            if not self._last_spade or now - self._last_spade >= self.watch_interval:
                self._last_spade = now
                try:
                    self._post_spade()
                except Exception:  # noqa: BLE001 - never fail watching over telemetry
                    pass
            self._last_ok_at = now
            self._last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001 - report and let the guard decide
            self._last_error = f"{type(exc).__name__}: {exc}"[:160]
            return False
