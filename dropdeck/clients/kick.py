"""Kick HTTP client.

Endpoints observed from kick.com's own web app:
  GET  https://kick.com/api/v2/channels/<slug>        live state, category slugs (public)
  GET  https://web.kick.com/api/v1/drops/campaigns    campaign catalogue
  GET  https://web.kick.com/api/v1/drops/progress     authoritative minutes
  POST https://web.kick.com/api/v1/drops/claim        {campaign_id, reward_id}
  GET  https://web.kick.com/api/v1/livestreams        live channels in a category
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import unquote

import httpx

from ..accounts import kick_username
from ..auth import load_session
from ..models import Platform
from ..store import Store

CAMPAIGNS_URL = "https://web.kick.com/api/v1/drops/campaigns"
PROGRESS_URL = "https://web.kick.com/api/v1/drops/progress"
CLAIM_URL = "https://web.kick.com/api/v1/drops/claim"
CHANNEL_URL = "https://kick.com/api/v2/channels/"
LIVESTREAMS_URL = "https://web.kick.com/api/v1/livestreams"


class KickError(RuntimeError):
    pass


class KickClient:
    def __init__(self, session: dict[str, Any] | None = None, store: Store | None = None) -> None:
        session = session or load_session(Platform.KICK)
        if not session:
            raise KickError("not signed in - use Sign in on the Accounts page")
        self.session = session
        self.store = store

        cookies = {c["name"]: c["value"] for c in session.get("cookies", [])
                   if "kick.com" in (c.get("domain") or "")}
        if not cookies:
            raise KickError("Kick session expired - sign in again on the Accounts page")

        headers = {
            "Accept": "application/json",
            "Origin": "https://kick.com",
            "Referer": "https://kick.com/",
            "x-app-platform": "web",
            "User-Agent": session.get("user_agent") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        }
        session_token = cookies.get("session_token")
        if session_token:
            headers["Authorization"] = f"Bearer {session_token}"
        xsrf = cookies.get("XSRF-TOKEN")
        if xsrf:
            headers["X-XSRF-TOKEN"] = unquote(xsrf)
        extra = (session.get("headers") or {}).get("kick")
        if extra:
            headers.update(extra)

        self._client = httpx.Client(timeout=30.0, cookies=cookies, headers=headers,
                                    follow_redirects=True)

    def _audit(self, method: str, url: str, status: int | None, ms: int, note: str = "") -> None:
        if self.store:
            self.store.audit(Platform.KICK, method, url, status, ms, note)

    def _get(self, url: str) -> Any:
        started = time.time()
        response = self._client.get(url)
        ms = int((time.time() - started) * 1000)
        self._audit("GET", url, response.status_code, ms)
        if response.status_code != 200:
            raise KickError(f"GET {url} -> HTTP {response.status_code}: {response.text[:200]}")
        try:
            return response.json()
        except json.JSONDecodeError as exc:
            raise KickError(f"GET {url} -> non-JSON body: {response.text[:200]}") from exc

    # ---------- drops ----------

    def campaigns(self) -> list[dict[str, Any]]:
        payload = self._get(CAMPAIGNS_URL)
        data = payload.get("data") if isinstance(payload, dict) else payload
        return list(data or [])

    def progress(self) -> Any:
        return self._get(PROGRESS_URL)

    def claim(self, campaign_id: str, reward_id: str) -> bool:
        started = time.time()
        response = self._client.post(
            CLAIM_URL,
            content=json.dumps({"campaign_id": campaign_id, "reward_id": reward_id}),
            headers={"Content-Type": "application/json"},
        )
        ms = int((time.time() - started) * 1000)
        self._audit("POST", CLAIM_URL, response.status_code, ms, campaign_id)
        if response.status_code != 200:
            message = f"claim -> HTTP {response.status_code}: {response.text[:200]}"
            try:
                data = (response.json() or {}).get("data") or {}
                if data.get("details"):
                    message = str(data["details"])
                    if data.get("connect_url"):
                        message += f" - link your account at {data['connect_url']}"
            except Exception:
                pass
            raise KickError(message)
        try:
            body = response.json()
        except json.JSONDecodeError:
            return True
        return bool(body.get("success", True)) if isinstance(body, dict) else True

    def channel(self, slug: str) -> dict[str, Any]:
        return self._get(CHANNEL_URL + slug)

    def whoami(self) -> str | None:
        """The signed-in username, or None when it cannot be read."""
        try:
            return kick_username(self._get("https://web.kick.com/api/v1/user"))
        except Exception:
            return None

    def category_livestreams(self, category_id: int | str, limit: int = 40) -> list[dict[str, Any]]:
        """Live channels currently streaming in a category (used when a campaign lists none)."""
        payload = self._get(
            f"{LIVESTREAMS_URL}?category_id={category_id}&limit={limit}&sort=featured"
        )
        data = payload.get("data") if isinstance(payload, dict) else payload
        return list((data or {}).get("livestreams") or [])


def parse_channel(payload: dict[str, Any], slug: str) -> dict[str, Any]:
    """Normalises /api/v2/channels/<slug> into live/viewers/categories."""
    livestream = payload.get("livestream") or {}
    categories = []
    for category in (livestream.get("categories") or []):
        if isinstance(category, dict) and category.get("slug"):
            categories.append(str(category["slug"]).lower())
    user = payload.get("user") or {}
    return {
        "slug": str(payload.get("slug") or slug).lower(),
        "display_name": user.get("username") or payload.get("slug") or slug,
        "live": bool(livestream.get("is_live")),
        "viewers": int(livestream.get("viewer_count") or 0),
        "categories": categories,
        "category_names": [str(c.get("name")) for c in (livestream.get("categories") or []) if c.get("name")],
    }
