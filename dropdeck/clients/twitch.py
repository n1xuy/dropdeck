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
from ..auth import load_session
from ..models import Platform
from ..store import Store

GQL_URL = "https://gql.twitch.tv/gql"
DEFAULT_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
CLAIM_HASH = "a455deea71bdc9015b78eb49f4acfbce8baa7ccbedd28e549bb025bd0f751930"
# Fallbacks verified against TwitchDropsMiner (src/config/operations.py); captured hashes win.
DEFAULT_HASHES = {
    "Inventory": "d86775d0ef16a63a33ad52e80eaff963b2d5b72fada7c991504a57496e1d8e4b",
    "ViewerDropsDashboard": "d9cae7761dafab85908c85e6683cb4201b449e66ac3bb5e894f15ff12aeafaa7",
    "DropCampaignDetails": "039277bf98f3130929262cc7c6efd9c141ca3749cb6dca442fc8ead9a53f77c1",
    "DropsPage_ClaimDropRewards": CLAIM_HASH,
}
GAME_URL = "https://www.twitch.tv/directory/category/"


class TwitchError(RuntimeError):
    pass


class TwitchClient:
    def __init__(self, session: dict[str, Any] | None = None, store: Store | None = None) -> None:
        session = session or load_session(Platform.TWITCH)
        if not session:
            raise TwitchError("no Twitch session - run: drops auth twitch")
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
            raise TwitchError("session has no auth-token - run: drops auth twitch")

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
        started = time.time()
        response = self._client.post(GQL_URL, content=json.dumps(payload))
        ms = int((time.time() - started) * 1000)
        names = ",".join(call["operation"] for call in calls)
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
                out[campaign_id] = ((block or {}).get("data") or {}).get("dropCampaign") or {}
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
        status = str(result.get("status", ""))
        return status.upper() in ("ELIGIBLE", "SUCCESS", "CLAIMED", "ALREADY_CLAIMED")

    def whoami(self) -> str | None:
        """The signed-in username, or None when it cannot be read."""
        try:
            if not self.login:
                self.dashboard()
        except Exception:
            return None
        return self.login

    def stream_info(self, login: str) -> dict[str, Any] | None:
        """Best-effort live metadata via the page's own operation template."""
        template = self.templates.get("UseLive") or {}
        variables = template.get("variables")
        if not isinstance(variables, dict):
            return None
        variables = dict(variables)
        for key in ("channelLogin", "login", "channel"):
            if key in variables:
                variables[key] = login
        try:
            data = self.gql([{"operation": "UseLive", "variables": variables}])
        except TwitchError:
            return None
        block = data[0] if isinstance(data, list) else data
        return ((block or {}).get("data") or {}).get("user")


def deck_for_twitch() -> TwitchClient:
    return TwitchClient(store=Store())


def _debug_env() -> None:  # pragma: no cover
    print(paths.HOME)
