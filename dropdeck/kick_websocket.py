"""Low-memory Kick watch engine: kick's viewer WebSocket, no video playback at all.

Kick credits drop watch time from events sent over its viewer WebSocket
(websockets.kick.com). This engine reproduces the protocol used by
darkmatterdavson/kickdropsminer's ViewerWatcher:

  1. GET https://kick.com/api/v2/channels/<slug>       -> channel id, livestream id
  2. GET https://kick.com/api/internal/settings/global -> watch event interval (default 120 s)
  3. GET https://websockets.kick.com/viewer/v1/token   -> one-time WS token
  4. WSS websockets.kick.com/viewer/v1/connect?token=...
       channel_handshake every 15 s
       ping every 30 s
       user_event tracking.user.watch.livestream every interval

No Chrome, no video bytes. If Kick ever stops crediting minutes, DropDeck's
official progress poll detects the stall and falls back to real playback.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable
from urllib.parse import unquote

import httpx

from .auth import load_session
from .models import Platform

KICK_API = "https://kick.com/api"
CHANNEL_URL = KICK_API + "/v2/channels/"
SETTINGS_URL = KICK_API + "/internal/settings/global"
VIEWER_TOKEN_URL = "https://websockets.kick.com/viewer/v1/token"
WS_BASE = "wss://websockets.kick.com/viewer/v1/connect?token="
# Public client token used by Kick's own web client (from kickdropsminer/lurkloot).
KICK_CLIENT_TOKEN = "e1393935a959b4020a4491574f6490129f678acdaa92760471263db43487f823"
DEFAULT_INTERVAL = 120
MIN_INTERVAL = 30
MAX_INTERVAL = 300
REQUEST_TIMEOUT = 15.0


class KickWebSocketError(RuntimeError):
    pass


class KickWebSocketEngine:
    """Engine implementing the same interface as BrowserEngine / SharedTabEngine."""

    name = "kick_websocket"

    def __init__(
        self,
        http_client: httpx.Client | None = None,
        ws_connect: Callable[..., Any] | None = None,
        clock: Callable[[], float] = time.time,
        watch_interval: float | None = None,
        handshake_every: float = 15.0,
        ping_every: float = 30.0,
        reconnect_backoff: float = 5.0,
        max_backoff: float = 120.0,
        channel_recheck: float = 60.0,
        recv_timeout: float = 1.0,
    ) -> None:
        self._http = http_client
        self._owns_http = http_client is None
        self._ws_connect = ws_connect
        self.clock = clock
        self._watch_interval = watch_interval
        self.handshake_every = max(0.01, float(handshake_every))
        self.ping_every = max(0.01, float(ping_every))
        self.reconnect_backoff = max(0.01, float(reconnect_backoff))
        self.max_backoff = max(self.reconnect_backoff, float(max_backoff))
        self.channel_recheck = max(0.05, float(channel_recheck))
        self.recv_timeout = max(0.01, float(recv_timeout))
        self._user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._login = ""
        self._channel_id: Any = None
        self._livestream_id: Any = None
        self._connected = False
        self._events_sent = 0
        self._last_event_at = 0.0
        self._started_at = 0.0
        self._last_error = ""
        self._interval_value = float(watch_interval or DEFAULT_INTERVAL)

    # ------------------------------------------------------------------ Engine API

    def start(self, platform: Platform, login: str) -> None:
        if platform is not Platform.KICK:
            raise KickWebSocketError("Kick WebSocket engine only supports Kick")
        self._login = str(login or "").strip().lower()
        if not self._login:
            raise KickWebSocketError("Kick WebSocket: empty channel login")
        if self._http is None:
            self._http = self._build_http()
        if self._ws_connect is None:
            from websockets.sync.client import connect

            self._ws_connect = connect
        self._stop.clear()
        self._connected = False
        self._events_sent = 0
        self._last_event_at = 0.0
        self._last_error = ""
        self._started_at = self.clock()
        self._refresh_channel()
        self._thread = threading.Thread(
            target=self._run, name="dropdeck-kick-websocket", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3.0)
        self._connected = False
        if self._owns_http and self._http is not None:
            try:
                self._http.close()
            except Exception:
                pass

    def healthy(self) -> bool:
        if self._stop.is_set():
            return False
        if self._last_error and not self._connected:
            return False
        if self._last_event_at > 0:
            return self.clock() - self._last_event_at < max(90.0, self._interval_value * 2 + 30)
        return self.clock() - self._started_at < 90.0

    def challenged(self) -> bool:
        return False

    def detail(self) -> str:
        if self._connected:
            return "kick_websocket: WebSocket 观看事件正常，未播放视频"
        if self._last_error:
            return f"kick_websocket: {self._last_error[:160]}"
        return "kick_websocket: 连接中…"

    # ------------------------------------------------------------------ plumbing

    def _build_http(self) -> httpx.Client:
        session = load_session(Platform.KICK) or {}
        if not session:
            raise KickWebSocketError("no Kick session - sign in to Kick from the dashboard")
        cookies = {
            c["name"]: c["value"] for c in session.get("cookies", [])
            if "kick.com" in (c.get("domain") or "")
        }
        token = unquote(cookies.get("session_token", ""))
        headers = {
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
            "Origin": "https://kick.com",
            "Referer": "https://kick.com/",
            "User-Agent": session.get("user_agent") or self._user_agent,
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
            headers["X-Client-Token"] = KICK_CLIENT_TOKEN
        self._user_agent = headers["User-Agent"]
        return httpx.Client(timeout=REQUEST_TIMEOUT, cookies=cookies, headers=headers)

    def _get_json(self, url: str, auth: bool = True) -> Any:
        assert self._http is not None
        response = self._http.get(url, timeout=REQUEST_TIMEOUT)
        if response.status_code >= 400:
            raise KickWebSocketError(f"GET {url.split('?')[0]} -> HTTP {response.status_code}")
        return response.json() if response.text.strip() else {}

    def _refresh_channel(self) -> None:
        payload = self._get_json(CHANNEL_URL + self._login, auth=False)
        livestream = payload.get("livestream") if isinstance(payload, dict) else None
        channel_id = payload.get("id") if isinstance(payload, dict) else None
        livestream_id = (livestream or {}).get("id") if isinstance(livestream, dict) else None
        if livestream is not None and isinstance(livestream, dict) and livestream.get("is_live") is False:
            livestream_id = None
        if not channel_id or not livestream_id:
            raise KickWebSocketError(f"Kick 频道 {self._login} 未开播或不存在")
        self._channel_id = channel_id
        self._livestream_id = livestream_id

    def _fetch_interval(self) -> float:
        if self._watch_interval is not None:
            return float(self._watch_interval)
        try:
            data = self._get_json(SETTINGS_URL, auth=False)
            raw = (((data.get("events") or {}).get("tracking.user.watch.livestream") or {})
                   .get("interval"))
            value = float(raw)
            value = max(MIN_INTERVAL, min(MAX_INTERVAL, value))
        except Exception:  # noqa: BLE001 - fall back to the documented default
            value = float(DEFAULT_INTERVAL)
        self._interval_value = value
        return value

    def _viewer_token(self) -> str:
        data = self._get_json(VIEWER_TOKEN_URL)
        token = ((data.get("data") or {}).get("token")) if isinstance(data, dict) else None
        if not token:
            raise KickWebSocketError("Kick 返回空 WebSocket 令牌，请重新登录 Kick")
        return str(token)

    def messages(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """The three messages sent on the viewer WebSocket (exposed for tests)."""
        handshake = {"type": "channel_handshake",
                     "data": {"message": {"channelId": self._channel_id}}}
        ping = {"type": "ping"}
        watch = {"type": "user_event", "data": {"message": {
            "name": "tracking.user.watch.livestream",
            "channel_id": self._channel_id,
            "livestream_id": self._livestream_id,
        }}}
        return handshake, ping, watch

    # ------------------------------------------------------------------ watch loop

    def _run(self) -> None:
        backoff = self.reconnect_backoff
        while not self._stop.is_set():
            try:
                self._connect_once()
                backoff = self.reconnect_backoff
            except Exception as exc:  # noqa: BLE001 - reconnect until stopped or healthy again
                self._connected = False
                self._last_error = f"{type(exc).__name__}: {exc}"[:160]
                self._stop.wait(backoff)
                backoff = min(backoff * 2, self.max_backoff)

    def _connect_once(self) -> None:
        interval = self._fetch_interval()
        token = self._viewer_token()
        url = WS_BASE + token
        handshake, ping, watch = self.messages()
        headers = {"Origin": "https://kick.com", "User-Agent": self._user_agent}
        with self._ws_connect(
            url,
            additional_headers=headers,
            ping_interval=None,
            open_timeout=20,
            close_timeout=5,
        ) as ws:
            self._connected = True
            self._last_error = ""
            now = time.monotonic()
            t_hs = t_ping = t_watch = t_channel = now
            # Same opening sequence as kickdropsminer's ViewerWatcher.
            ws.send(json.dumps(handshake))
            ws.send(json.dumps(ping))
            ws.send(json.dumps(watch))
            self._events_sent += 1
            self._last_event_at = self.clock()
            while not self._stop.is_set():
                try:
                    ws.recv(timeout=self.recv_timeout)
                except TimeoutError:
                    pass
                now = time.monotonic()
                if now - t_hs >= self.handshake_every:
                    ws.send(json.dumps(handshake))
                    t_hs = now
                if now - t_ping >= self.ping_every:
                    ws.send(json.dumps(ping))
                    t_ping = now
                if now - t_watch >= interval:
                    ws.send(json.dumps(watch))
                    t_watch = now
                    self._events_sent += 1
                    self._last_event_at = self.clock()
                if now - t_channel >= self.channel_recheck:
                    t_channel = now
                    self._refresh_channel()
        self._connected = False
