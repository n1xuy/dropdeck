"""Turn platform payloads into Campaign/Reward/Channel rows in the store."""

from __future__ import annotations

import time
from typing import Any

from .clients import KickClient, KickError, TwitchClient, TwitchError, parse_channel
from .models import Campaign, Channel, Platform, Reward
from .store import Store


# --------------------------------------------------------------------------- twitch

def _twitch_dashboard_campaigns(dashboard: dict[str, Any]) -> list[dict[str, Any]]:
    user = (dashboard.get("data") or {}).get("currentUser") or {}
    campaigns = user.get("dropCampaigns") or []
    keep = []
    for campaign in campaigns:
        if str(campaign.get("status", "")).upper() != "ACTIVE":
            continue
        self_block = campaign.get("self") or {}
        if not self_block.get("isAccountConnected", False):
            continue
        keep.append(campaign)
    return keep


def _twitch_progress(inventory: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Returns ({campaignId: {dropId: {minutes, claimed}}}, {claimed benefit ids})."""
    user = (inventory.get("data") or {}).get("currentUser") or {}
    inv = user.get("inventory") or {}
    progress: dict[str, dict[str, Any]] = {}
    for campaign in inv.get("dropCampaignsInProgress") or []:
        campaign_id = campaign.get("id")
        if not campaign_id:
            continue
        drops: dict[str, Any] = {}
        for drop in campaign.get("timeBasedDrops") or []:
            drop_id = drop.get("id")
            if not drop_id:
                continue
            self_block = drop.get("self") or {}
            drops[drop_id] = {
                "minutes": int(self_block.get("currentMinutesWatched") or 0),
                "claimed": bool(self_block.get("isClaimed")),
            }
        progress[campaign_id] = drops

    claimed_benefits: set[str] = set()
    for edge in ((inv.get("earnedDropRewards") or {}).get("edges") or []):
        node = edge.get("node") or {}
        if str(node.get("status", "")).upper() == "CLAIMED":
            item_id = (node.get("item") or {}).get("id")
            if item_id:
                claimed_benefits.add(str(item_id))
    return progress, claimed_benefits


def _build_twitch_campaigns(client: TwitchClient, store: Store) -> list[Campaign]:
    inventory, dashboard = client.dashboard()
    base_campaigns = _twitch_dashboard_campaigns(dashboard)
    if not base_campaigns:
        return []
    progress_map, claimed_benefits = _twitch_progress(inventory)

    ids = [c["id"] for c in base_campaigns if c.get("id")]
    details = client.campaign_details(ids)

    out: list[Campaign] = []
    for base in base_campaigns:
        campaign_id = base.get("id")
        detail = details.get(campaign_id) or {}
        game = detail.get("game") or {}
        rewards: list[Reward] = []
        channels: list[Channel] = []

        for drop in detail.get("timeBasedDrops") or []:
            drop_id = str(drop.get("id") or "")
            required = int(drop.get("requiredMinutesWatched") or 0)
            if not drop_id or required <= 0:
                continue
            for edge in drop.get("benefitEdges") or []:
                benefit = edge.get("benefit") or {}
                benefit_id = str(benefit.get("id") or "")
                if not benefit_id:
                    continue
                state = progress_map.get(campaign_id, {}).get(drop_id, {})
                claimed = bool(state.get("claimed")) or benefit_id in claimed_benefits
                rewards.append(
                    Reward(
                        reward_id=drop_id,
                        name=str(benefit.get("name") or drop.get("name") or "Reward"),
                        minutes_required=required,
                        minutes_mined=int(state.get("minutes") or 0),
                        claimed_at="server" if claimed else None,
                        image_url=benefit.get("imageAssetURL"),
                    )
                )

        allowed = ((detail.get("allow") or {}).get("channels") or [])
        if allowed:
            logins = []
            raw = []
            for chan in allowed:
                login = chan.get("name") or chan.get("login")
                if not login:
                    continue
                login = str(login).lower()
                raw.append((login, chan.get("displayName")))
                logins.append(login)
            live = client.channels_live(logins[:60]) if logins else {}
            for login, display in raw:
                info = live.get(login) or {}
                channels.append(
                    Channel(
                        platform=Platform.TWITCH,
                        campaign_id=campaign_id,
                        login=login,
                        display_name=display or info.get("display_name"),
                        live=bool(info.get("live")),
                        viewers=int(info.get("viewers") or 0),
                        category=info.get("category"),
                    )
                )
        elif game.get("slug"):
            # No allowed-channel list = any channel in the game's category.
            for stream in client.game_live_streams(game["slug"], limit=30):
                channels.append(
                    Channel(
                        platform=Platform.TWITCH,
                        campaign_id=campaign_id,
                        login=stream["login"],
                        display_name=stream["display_name"],
                        live=True,
                        viewers=int(stream["viewers"]),
                        category=stream["category"],
                    )
                )

        out.append(
            Campaign(
                platform=Platform.TWITCH,
                campaign_id=campaign_id,
                name=str(detail.get("name") or base.get("name") or campaign_id),
                game_name=game.get("displayName") or (base.get("game") or {}).get("name"),
                game_id=game.get("id"),
                slug=game.get("slug"),
                starts_at=detail.get("startAt"),
                ends_at=detail.get("endAt"),
                status="active",
                rewards=rewards,
                channels=channels,
            )
        )
        store.upsert_campaign(out[-1])
    return out


# --------------------------------------------------------------------------- kick

def _kick_reward_progress(progress_payload: Any) -> dict[str, dict[str, Any]]:
    """Parse /drops/progress: reward id -> {units earned, claimed}.

    Real shape: {"data": [campaign, ...]} where each campaign has "rewards":
    [{"id": reward_id, "required_units": N, "progress": 0..1, "claimed": bool}].
    """
    out: dict[str, dict[str, Any]] = {}
    data = progress_payload.get("data") if isinstance(progress_payload, dict) else progress_payload
    if isinstance(data, list):
        for campaign in data:
            if not isinstance(campaign, dict):
                continue
            for reward in campaign.get("rewards") or []:
                if not isinstance(reward, dict):
                    continue
                reward_id = reward.get("id") or reward.get("reward_id")
                required = int(reward.get("required_units") or 0)
                fraction = reward.get("progress")
                if not reward_id or not isinstance(fraction, (int, float)):
                    continue
                if 0.0 <= fraction <= 1.0 and required > 0:
                    units = int(round(fraction * required))
                else:
                    units = int(fraction)
                out[str(reward_id)] = {
                    "units": units,
                    "claimed": bool(reward.get("claimed")),
                }
        if out:
            return out

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            drop_id = node.get("drop_id") or node.get("reward_id") or node.get("id")
            units = node.get("units") or node.get("earned_units") or node.get("progress")
            if isinstance(drop_id, str) and isinstance(units, (int, float)):
                out[drop_id] = {"units": int(units), "claimed": bool(node.get("claimed"))}
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(progress_payload)
    return out


def _build_kick_campaigns(client: KickClient, store: Store, check_live: bool = True) -> list[Campaign]:
    raw = client.campaigns()
    try:
        progress = _kick_reward_progress(client.progress())
    except KickError as exc:
        progress = {}
        store.decide(Platform.KICK, "progress_unavailable", {"error": str(exc)})

    out: list[Campaign] = []
    for campaign in raw:
        if str(campaign.get("status", "")).lower() != "active":
            continue
        category = campaign.get("category") or {}
        campaign_id = str(campaign.get("id") or "")
        rewards: list[Reward] = []
        for reward in campaign.get("rewards") or []:
            reward_id = str(reward.get("id") or "")
            required = int(reward.get("required_units") or 0)
            if not reward_id or required <= 0:
                continue
            state = progress.get(reward_id, {})
            rewards.append(
                Reward(
                    reward_id=reward_id,
                    name=str(reward.get("name") or "Reward"),
                    minutes_required=required,
                    minutes_mined=int(state.get("units") or 0),
                    claimed_at="server" if state.get("claimed") else None,
                    image_url="https://ext.cdn.kick.com/" + str(reward.get("image_url") or ""),
                )
            )
        if not rewards:
            continue

        channels: list[Channel] = []
        for channel in campaign.get("channels") or []:
            login = channel.get("slug") or ((channel.get("user") or {}).get("username"))
            if not login:
                continue
            channels.append(
                Channel(
                    platform=Platform.KICK,
                    campaign_id=campaign_id,
                    login=str(login).lower(),
                )
            )

        # Kick campaigns with an empty channel list mean "watch any channel in the
        # campaign's category". Discover live channels from the category livestreams API.
        if not channels and category.get("id") is not None:
            try:
                live_streams = client.category_livestreams(category["id"])
            except KickError:
                live_streams = []
            for stream in live_streams:
                chan = stream.get("channel") or {}
                login = chan.get("slug") or chan.get("username")
                if not login:
                    continue
                stream_category = stream.get("category") or {}
                channels.append(
                    Channel(
                        platform=Platform.KICK,
                        campaign_id=campaign_id,
                        login=str(login).lower(),
                        display_name=chan.get("username"),
                        live=True,
                        viewers=int(stream.get("viewer_count") or 0),
                        category=stream_category.get("slug") or category.get("slug"),
                    )
                )

        out.append(
            Campaign(
                platform=Platform.KICK,
                campaign_id=campaign_id,
                name=str(campaign.get("name") or campaign_id),
                game_name=category.get("name"),
                game_id=str(category.get("id") or "") or None,
                slug=category.get("slug"),
                starts_at=campaign.get("starts_at"),
                ends_at=campaign.get("ends_at"),
                status="active",
                rewards=rewards,
                channels=channels,
            )
        )

    if check_live:
        _refresh_kick_liveness(client, out)

    for campaign in out:
        store.upsert_campaign(campaign)
    return out


def _refresh_kick_liveness(client: KickClient, campaigns: list[Campaign], limit: int = 30) -> None:
    seen: set[str] = set()
    checked = 0
    for campaign in campaigns:
        for channel in campaign.channels:
            if channel.login in seen or checked >= limit:
                continue
            seen.add(channel.login)
            checked += 1
            try:
                info = parse_channel(client.channel(channel.login), channel.login)
            except KickError as exc:
                channel.reject_reason = f"lookup failed: {exc}"
                channel.eligible = False
                continue
            channel.live = info["live"]
            channel.viewers = info["viewers"]
            channel.category = (info["category_names"] or [None])[0]
            channel.display_name = info["display_name"]
            if campaign.slug and info["categories"] and campaign.slug.lower() not in info["categories"]:
                channel.eligible = False
                channel.reject_reason = f"category is {info['categories'][0]}, campaign wants {campaign.slug}"
            time.sleep(0.15)


# --------------------------------------------------------------------------- entry

def refresh(platform: Platform | None = None) -> str:
    store = Store()
    lines: list[str] = []
    targets = [platform] if platform else [Platform.TWITCH, Platform.KICK]
    try:
        for target in targets:
            try:
                if target is Platform.TWITCH:
                    client = TwitchClient(store=store)
                    campaigns = _build_twitch_campaigns(client, store)
                    store.upsert_account(Platform.TWITCH, client.whoami(), "")
                    store.decide(Platform.TWITCH, "refresh", {"campaigns": len(campaigns)})
                    lines.append(f"Twitch: {len(campaigns)} active campaigns")
                else:
                    client = KickClient(store=store)
                    campaigns = _build_kick_campaigns(client, store)
                    store.upsert_account(Platform.KICK, client.whoami(), "")
                    store.decide(Platform.KICK, "refresh", {"campaigns": len(campaigns)})
                    lines.append(f"Kick: {len(campaigns)} active campaigns")
            except (TwitchError, KickError) as exc:
                lines.append(f"{target.label}: [red]{exc}[/red]")
    finally:
        store.close()
    return "\n".join(lines)
