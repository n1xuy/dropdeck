"""Twitch HTTP client: GQL persisted queries + the pieces we need for drops.

Protocol lifted from observed behaviour of twitch.tv itself:
  - POST https://gql.twitch.tv/gql with a JSON array of {operationName, variables, extensions}
  - headers: Client-Id, Authorization: OAuth <auth-token>, X-Device-Id, optional Client-Integrity
  - Inventory            {fetchRewardCampaigns: true}   -> progress + earned rewards
  - ViewerDropsDashboard {fetchRewardCampaigns: true}   -> available campaigns
  - DropCampaignDetails  {dropID, channelLogin}         -> eligible channels per campaign
  - DropsPage_ClaimDropRewards {input:{dropInstanceID: "<userId>#<campaignId>#<rewardId>"}}
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from .. import paths
from ..auth import load_session, save_session
from ..twitch_integrity import decode_integrity_expiry, mint_integrity_token, RENEW_MARGIN_S
from ..models import Platform
from ..store import Store

GQL_URL = "https://gql.twitch.tv/gql"
DEFAULT_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
CLAIM_HASH = "a455deea71bdc9015b78eb49f4acfbce8baa7ccbedd28e549bb025bd0f751930"
STREAM_INFO_HASH = "198492e0857f6aedead9665c81c5a06d67b25b58034649687124083ff288597d"
DIRECTORY_HASH = "cb5dc816e139dcb8a118f14b4b677d59abc224a4b016c4bc2bb00a47fe0ddec4"
# Fallbacks verified against TwitchDropsMiner (src/config/operations.py); captured hashes win.
DEFAULT_HASHES = {
    "Inventory": "d86775d0ef16a63a33ad52e80eaff963b2d5b72fada7c991504a57496e1d8e4b",
    "ViewerDropsDashboard": "d9cae7761dafab85908c85e6683cb4201b449e66ac3bb5e894f15ff12aeafaa7",
    "DropCampaignDetails": "039277bf98f3130929262cc7c6efd9c141ca3749cb6dca442fc8ead9a53f77c1",
    "DropsPage_ClaimDropRewards": CLAIM_HASH,
    "VideoPlayerStreamInfoOverlayChannel": STREAM_INFO_HASH,
    "DirectoryPage_Game": DIRECTORY_HASH,
    "PlaybackAccessToken": "ed230aa1e33e07eebb8928504583da78a5173989fadfb1ac94be06a04f3cdbe9",
}
GAME_URL = "https://www.twitch.tv/directory/category/"


class TwitchError(RuntimeError):
    pass


class TwitchClient:
    def __init__(self, session: dict[str, Any] | None = None, store: Store | None = None) -> None:
        session = session or load_session(Platform.TWITCH)
        if not session:
            raise TwitchError("not signed in - use Sign in on the Accounts page")
        self.session = session
        self.store = store
        self.hashes: dict[str, str] = dict(session.get("hashes") or {})
        self.templates: dict[str, Any] = dict(session.get("templates") or {})
        self.headers: dict[str, str] = dict(session.get("headers") or {})
        self.user_id: str | None = None
        self.login: str | None = None

        cookies = {c["name"]: c["value"] for c in session.get("cookies", [])
                   if "twitch.tv" in (c.get("domain") or "")}
        auth_token = cookies.get("auth-token")
        if not auth_token:
            raise TwitchError("Twitch session expired - sign in again on the Accounts page")
        self._auth_token = auth_token
        self._device_id = self.headers.get("x-device-id") or ""
        self._client_id = self.headers.get("client-id") or DEFAULT_CLIENT_ID
        expires = session.get("integrity_expires")
        if not isinstance(expires, (int, float)):
            token = self.headers.get("client-integrity") or ""
            expires = decode_integrity_expiry(token) if token else None
        self._integrity_expires: float | None = float(expires) if expires else None

        self._client = httpx.Client(
            timeout=30.0,
            cookies=cookies,
            headers=self._build_headers(auth_token),
        )

    def _build_headers(self, auth_token: str) -> dict[str, str]:
        headers = {
            "Client-Id": self.headers.get("client-id") or DEFAULT_CLIENT_ID,
            "Authorization": f"OAuth {auth_token}",
            "Content-Type": "application/json",
            "User-Agent": self.session.get("user_agent")
            or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
            "Origin": "https://www.twitch.tv",
            "Referer": "https://www.twitch.tv/",
        }
        if self.headers.get("x-device-id"):
            headers["X-Device-Id"] = self.headers["x-device-id"]
        if self.headers.get("client-integrity"):
            headers["Client-Integrity"] = self.headers["client-integrity"]
        return headers

    # ---------- plumbing ----------

    def _audit(self, op: str, status: int | None, ms: int, note: str = "") -> None:
        if self.store:
            self.store.audit(Platform.TWITCH, "POST", f"{GQL_URL} #{op}", status, ms, note)

    def _hash(self, operation: str) -> str:
        sha = self.hashes.get(operation) or DEFAULT_HASHES.get(operation)
        if not sha:
            raise TwitchError(
                f"no cached hash for {operation} - sign in to Twitch again from the dashboard"
            )
        return sha

    def _ensure_integrity(self, force: bool = False) -> None:
        """Keep Client-Integrity fresh. A missing/expired token is minted in plain Chrome."""
        token = self.headers.get("client-integrity")
        if not force and token:
            expires = self._integrity_expires
            if expires is None:
                expires = decode_integrity_expiry(token)
            if expires is None or time.time() < expires - RENEW_MARGIN_S:
                return
        result = mint_integrity_token(self._auth_token, self._device_id, self._client_id)
        if not result:
            return
        new_token, expires_at = result
        self.headers["client-integrity"] = new_token
        self._integrity_expires = expires_at
        self._client.headers["Client-Integrity"] = new_token
        self.session.setdefault("headers", {})["client-integrity"] = new_token
        self.session["integrity_expires"] = expires_at
        try:
            save_session(Platform.TWITCH, self.session)
        except Exception:
            pass

    def gql(self, calls: list[dict[str, Any]]) -> Any:
        payload = []
        for call in calls:
            payload.append(
                {
                    "operationName": call["operation"],
                    "variables": call.get("variables") or {},
                    "extensions": {
                        "persistedQuery": {"version": 1, "sha256Hash": self._hash(call["operation"])}
                    },
                }
            )
        names = ",".join(call["operation"] for call in calls)
        self._ensure_integrity()
        try:
            return self._post_gql(payload, names)
        except TwitchError as exc:
            if "IntegrityCheckFailed" not in str(exc):
                raise
            self._ensure_integrity(force=True)
            return self._post_gql(payload, names)

    def _post_gql(self, payload: list[dict[str, Any]], names: str) -> Any:
        started = time.time()
        response = self._client.post(GQL_URL, content=json.dumps(payload))
        ms = int((time.time() - started) * 1000)
        self._audit(names, response.status_code, ms)
        text = response.text
        if response.status_code != 200:
            raise TwitchError(f"gql {names} -> HTTP {response.status_code}: {text[:300]}")
        data = json.loads(text)
        if isinstance(data, dict) and data.get("errors"):
            raise TwitchError(f"gql {names} -> errors: {json.dumps(data['errors'])[:400]}")
        for block in (data if isinstance(data, list) else [data]):
            if isinstance(block, dict) and block.get("errors"):
                raise TwitchError(f"gql {names} -> errors: {json.dumps(block['errors'])[:400]}")
        return data

    # ---------- drops ----------

    def dashboard(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Returns (inventory, viewer_drops_dashboard)."""
        data = self.gql(
            [
                {"operation": "Inventory", "variables": {"fetchRewardCampaigns": True}},
                {"operation": "ViewerDropsDashboard", "variables": {"fetchRewardCampaigns": True}},
            ]
        )
        if not isinstance(data, list) or len(data) < 2:
            raise TwitchError(f"unexpected dashboard response shape: {str(data)[:200]}")
        inventory, dashboard = data[0], data[1]
        current_user = (dashboard.get("data") or {}).get("currentUser") or {}
        if current_user.get("id"):
            self.user_id = current_user["id"]
            self.login = current_user.get("login")
        return inventory, dashboard

    def campaign_details(self, campaign_ids: list[str], batch_size: int = 8) -> dict[str, Any]:
        """Maps campaignId -> its DropCampaignDetails data block."""
        if not self.user_id:
            self.dashboard()
        out: dict[str, Any] = {}
        for start in range(0, len(campaign_ids), batch_size):
            batch = campaign_ids[start : start + batch_size]
            calls = [
                {
                    "operation": "DropCampaignDetails",
                    "variables": {"dropID": cid, "channelLogin": self.user_id},
                }
                for cid in batch
            ]
            data = self.gql(calls)
            blocks = data if isinstance(data, list) else [data]
            for campaign_id, block in zip(batch, blocks):
                data = (block or {}).get("data") or {}
                # DropCampaignDetails nests the campaign under data.user.dropCampaign.
                out[campaign_id] = ((data.get("user") or {}).get("dropCampaign")
                                    or data.get("dropCampaign") or {})
            time.sleep(0.4)
        return out

    def claim(self, campaign_id: str, reward_id: str) -> bool:
        if not self.user_id:
            self.dashboard()
        instance = f"{self.user_id}#{campaign_id}#{reward_id}"
        data = self.gql(
            [
                {
                    "operation": "DropsPage_ClaimDropRewards",
                    "variables": {"input": {"dropInstanceID": instance}},
                }
            ]
        )
        block = data[0] if isinstance(data, list) else data
        result = ((block or {}).get("data") or {}).get("claimDropRewards") or {}
        status = str(result.get("status", "")).upper()
        # Twitch answers a successful claim with ELIGIBLE_FOR_ALL (and repeats with
        # DROP_INSTANCE_ALREADY_CLAIMED); anything else is a real refusal.
        return status in ("ELIGIBLE_FOR_ALL", "DROP_INSTANCE_ALREADY_CLAIMED",
                          "SUCCESS", "CLAIMED", "ALREADY_CLAIMED")

    def whoami(self) -> str | None:
        """The signed-in username, or None when it cannot be read."""
        try:
            if not self.login:
                self.dashboard()
        except Exception:
            return None
        return self.login

    def stream_info(self, login: str) -> dict[str, Any] | None:
        """data.user for a channel (with .stream when live), or None on failure."""
        try:
            data = self.gql([{"operation": "VideoPlayerStreamInfoOverlayChannel",
                              "variables": {"channel": login}}])
        except TwitchError:
            return None
        block = data[0] if isinstance(data, list) else data
        return ((block or {}).get("data") or {}).get("user")

    def channels_live(self, logins: list[str], batch_size: int = 20) -> dict[str, dict[str, Any]]:
        """Liveness for explicit drop channels: login -> {live, viewers, category}."""
        out: dict[str, dict[str, Any]] = {}
        unique = list(dict.fromkeys(str(login).lower() for login in logins if login))
        for start in range(0, len(unique), batch_size):
            batch = unique[start:start + batch_size]
            calls = [{"operation": "VideoPlayerStreamInfoOverlayChannel",
                      "variables": {"channel": login}} for login in batch]
            try:
                data = self.gql(calls)
            except TwitchError:
                continue
            blocks = data if isinstance(data, list) else [data]
            for login, block in zip(batch, blocks):
                user = ((block or {}).get("data") or {}).get("user") or {}
                stream = user.get("stream")
                if stream:
                    out[login] = {
                        "live": True,
                        "viewers": int(stream.get("viewersCount") or 0),
                        "category": ((stream.get("game") or {}).get("slug")),
                        "display_name": user.get("displayName"),
                    }
                else:
                    out[login] = {
                        "live": False,
                        "viewers": 0,
                        "category": None,
                        "display_name": user.get("displayName"),
                    }
        return out

    def game_live_streams(self, slug: str, limit: int = 30) -> list[dict[str, Any]]:
        """Live channels in a game category (for campaigns with no allowed-channel list)."""
        try:
            data = self.gql([{"operation": "DirectoryPage_Game", "variables": {
                "limit": limit,
                "slug": slug,
                "imageWidth": 50,
                "includeCostreaming": False,
                "options": {
                    "broadcasterLanguages": [],
                    "freeformTags": None,
                    "includeRestricted": ["SUB_ONLY_LIVE"],
                    "recommendationsContext": {"platform": "web"},
                    "sort": "RELEVANCE",
                    "systemFilters": ["DROPS_ENABLED"],
                    "tags": [],
                    "requestID": "JIRA-VXP-2397",
                },
                "sortTypeIsRecency": False,
            }}])
        except TwitchError:
            return []
        block = data[0] if isinstance(data, list) else data
        game = ((block or {}).get("data") or {}).get("game") or {}
        edges = ((game.get("streams") or {}).get("edges")) or []
        out: list[dict[str, Any]] = []
        for edge in edges:
            node = (edge or {}).get("node") or {}
            broadcaster = node.get("broadcaster") or {}
            login = broadcaster.get("login")
            if not login:
                continue
            out.append({
                "login": str(login).lower(),
                "display_name": broadcaster.get("displayName") or login,
                "viewers": int(node.get("viewersCount") or 0),
                "category": ((node.get("game") or {}).get("slug")) or slug,
            })
        return out


def deck_for_twitch() -> TwitchClient:
    return TwitchClient(store=Store())


def _debug_env() -> None:  # pragma: no cover
    print(paths.HOME)
