"""Turn platform payloads into Campaign/Reward/Channel rows in the store."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import paths
from .clients import KickClient, KickError, TwitchClient, TwitchError, parse_channel
from .config import Config
from .models import Campaign, Channel, Platform, Reward, parse_ts
from .store import Store


# --------------------------------------------------------------------------- twitch

def _twitch_dashboard_campaigns(dashboard: dict[str, Any]) -> list[dict[str, Any]]:
    """Every ACTIVE campaign Twitch lists for this account (not only account-connected ones)."""
    user = (dashboard.get("data") or {}).get("currentUser") or {}
    return [
        campaign for campaign in (user.get("dropCampaigns") or [])
        if str(campaign.get("status", "")).upper() == "ACTIVE" and campaign.get("id")
    ]


def _twitch_progress(inventory: dict[str, Any]) -> tuple[
        dict[str, dict[str, Any]], dict[str, Any], dict[tuple[str, str], str]]:
    """Parse Inventory into (in-progress drops, claimed benefits, earned statuses).

    - progress: campaignId -> dropId -> {minutes, claimed} from dropCampaignsInProgress[].self
    - claimed_benefits: benefitId -> lastAwardedAt (gameEventDropsConnection), the only
      safe way to tell an old claim from a new drop with the same benefit id
    - earned: (campaignId, dropId or itemId) -> CLAIMABLE|CLAIMED from earnedDropRewards
    """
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

    claimed_benefits: dict[str, Any] = {}
    edges = list(((inv.get("gameEventDropsConnection") or {}).get("edges")) or [])
    edges += list(inv.get("gameEventDrops") or [])
    for edge in edges:
        node = edge.get("node") if isinstance(edge, dict) and "node" in edge else edge
        if not isinstance(node, dict):
            continue
        benefit_id = node.get("id") or ((node.get("benefit") or {}).get("id"))
        when = parse_ts(node.get("lastAwardedAt"))
        if benefit_id and when:
            claimed_benefits[str(benefit_id)] = when

    earned: dict[tuple[str, str], str] = {}
    for edge in ((inv.get("earnedDropRewards") or {}).get("edges") or []):
        node = edge.get("node") or {}
        status = str(node.get("status") or "").upper()
        campaign_id = (node.get("campaign") or {}).get("id")
        if not campaign_id or not status:
            continue
        group_id = (node.get("group") or {}).get("id")
        item_id = (node.get("item") or {}).get("id")
        if group_id:
            earned[(str(campaign_id), str(group_id))] = status
        if item_id:
            earned[(str(campaign_id), str(item_id))] = status
    return progress, claimed_benefits, earned


def _load_twitch_cache() -> dict[str, Any]:
    path = paths.HOME / "twitch_details.json"
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_twitch_cache(cache: dict[str, Any]) -> None:
    paths.ensure_dirs()
    path = paths.HOME / "twitch_details.json"
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def _twitch_channels(client: TwitchClient, campaign_id: str, detail: dict[str, Any]) -> list[Channel]:
    channels: list[Channel] = []
    allowed = ((detail.get("allow") or {}).get("channels") or [])
    if allowed:
        raw: list[tuple[str, str | None]] = []
        logins: list[str] = []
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
            channels.append(Channel(
                platform=Platform.TWITCH, campaign_id=campaign_id, login=login,
                display_name=display or info.get("display_name"),
                live=bool(info.get("live")), viewers=int(info.get("viewers") or 0),
                category=info.get("category"),
            ))
    elif (detail.get("game") or {}).get("slug"):
        # No allowed-channel list = any channel in the game's category.
        for stream in client.game_live_streams(detail["game"]["slug"], limit=30):
            channels.append(Channel(
                platform=Platform.TWITCH, campaign_id=campaign_id, login=stream["login"],
                display_name=stream["display_name"], live=True,
                viewers=int(stream["viewers"]), category=stream["category"],
            ))
    return channels


def _build_twitch_campaigns(client: TwitchClient, store: Store,
                            cfg: Config | None = None) -> list[Campaign]:
    cfg = cfg or Config.load()
    inventory, dashboard = client.dashboard()
    base_campaigns = _twitch_dashboard_campaigns(dashboard)
    keep_ids = {str(c["id"]) for c in base_campaigns}

    # Campaign details rarely change: cache them and only fetch campaigns we have not seen.
    cache = {cid: detail for cid, detail in _load_twitch_cache().items()
             if cid in keep_ids and detail}
    missing = [cid for cid in keep_ids if cid not in cache]
    if missing:
        fetched = client.campaign_details(missing, batch_size=20)
        for cid, detail in fetched.items():
            if detail:
                cache[cid] = detail
    _save_twitch_cache(cache)

    progress_map, claimed_benefits, earned = _twitch_progress(inventory)
    existing = {campaign.campaign_id: campaign for campaign in store.campaigns(Platform.TWITCH)}

    out: list[Campaign] = []
    for base in base_campaigns:
        campaign_id = str(base["id"])
        detail = cache.get(campaign_id)
        if not detail:
            continue
        game = detail.get("game") or {}
        name = str(detail.get("name") or base.get("name") or campaign_id)

        rewards: list[Reward] = []
        for drop in detail.get("timeBasedDrops") or []:
            drop_id = str(drop.get("id") or "")
            required = int(drop.get("requiredMinutesWatched") or 0)
            if not drop_id or required <= 0:
                continue
            if int(drop.get("requiredSubs") or 0) > 0 or int(drop.get("requiredTurboSubs") or 0) > 0:
                continue  # sub-only drop: not watchable
            benefits = [edge.get("benefit") or {} for edge in (drop.get("benefitEdges") or [])]
            benefits = [b for b in benefits if b.get("id")]
            if not benefits:
                continue
            first = benefits[0]
            benefit_id = str(first.get("id"))
            state = progress_map.get(campaign_id, {}).get(drop_id)
            status = earned.get((campaign_id, drop_id)) or earned.get((campaign_id, benefit_id)) or ""
            minutes = int(state.get("minutes") or 0) if state else 0
            claimed = bool(state.get("claimed")) if state else False
            claimable = status == "CLAIMABLE"
            if status == "CLAIMED":
                claimed = True
            if not claimed and not claimable and state is None:
                start = parse_ts(drop.get("startAt"))
                end = parse_ts(drop.get("endAt"))
                awards = [claimed_benefits[str(b["id"])] for b in benefits
                          if str(b["id"]) in claimed_benefits]
                if awards and start is not None and end is not None and all(
                        start <= when < end for when in awards):
                    claimed = True
            if claimed or claimable:
                minutes = max(minutes, required)
            rewards.append(Reward(
                reward_id=drop_id,
                name=str(first.get("name") or drop.get("name") or "Reward"),
                minutes_required=required,
                minutes_mined=minutes,
                claimed_at="server" if claimed else None,
                image_url=first.get("imageAssetURL"),
            ))

        if not rewards:
            continue  # nothing watchable (e.g. a sub-only badge campaign)

        watched = cfg.is_watched(name, game.get("slug"), Platform.TWITCH.value)
        prior = existing.get(campaign_id)
        if watched:
            channels = _twitch_channels(client, campaign_id, detail)
        elif prior is not None:
            channels = prior.channels
        else:
            channels = []

        campaign = Campaign(
            platform=Platform.TWITCH,
            campaign_id=campaign_id,
            name=name,
            game_name=game.get("displayName") or game.get("name") or (base.get("game") or {}).get("name"),
            game_id=game.get("id"),
            slug=game.get("slug"),
            starts_at=detail.get("startAt"),
            ends_at=detail.get("endAt"),
            status="active",
            rewards=rewards,
            channels=channels,
        )
        store.upsert_campaign(campaign)
        out.append(campaign)

    store.prune_campaigns(Platform.TWITCH, {c.campaign_id for c in out})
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


def _build_kick_campaigns(client: KickClient, store: Store, check_live: bool = True,
                          cfg: Config | None = None) -> list[Campaign]:
    raw = client.campaigns()
    existing = {c.campaign_id: c for c in store.campaigns(Platform.KICK)}
    progress_meta: dict[str, dict[str, Any]] = {}
    try:
        raw_progress = client.progress()
        progress = _kick_reward_progress(raw_progress)
        entries = raw_progress.get("data") if isinstance(raw_progress, dict) else raw_progress
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and entry.get("id"):
                progress_meta[str(entry["id"])] = {
                    "connect_url": entry.get("connect_url"),
                    "app_connected": bool(entry.get("user_app_connected", True)),
                }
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

        name = str(campaign.get("name") or campaign_id)
        watched = cfg is None or cfg.is_watched(name, category.get("slug"), Platform.KICK.value)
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
        # campaign's category". Discover live channels from the category livestreams API,
        # but only for watched campaigns: 40 channels x every campaign would swamp the
        # liveness budget and starve the campaigns actually being mined.
        if not watched:
            prior = existing.get(campaign_id)
            channels = prior.channels if prior else []
        elif not channels and category.get("id") is not None:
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
                name=name,
                game_name=category.get("name"),
                game_id=str(category.get("id") or "") or None,
                slug=category.get("slug"),
                starts_at=campaign.get("starts_at"),
                ends_at=campaign.get("ends_at"),
                status="active",
                rewards=rewards,
                channels=channels,
                connect_url=(progress_meta.get(campaign_id, {}).get("connect_url")
                             or campaign.get("connect_url")),
                app_connected=progress_meta.get(campaign_id, {}).get("app_connected", True),
            )
        )

    if check_live:
        _refresh_kick_liveness(client, out, cfg=cfg)

    for campaign in out:
        store.upsert_campaign(campaign)
    store.prune_campaigns(Platform.KICK, {c.campaign_id for c in out})
    return out


def _refresh_kick_liveness(client: KickClient, campaigns: list[Campaign],
                           limit: int = 30, workers: int = 8,
                           cfg: Config | None = None) -> None:
    """Check live state for channels of the campaigns, in parallel.

    The budget is per campaign: one campaign with 60 channels must not consume the
    whole check and leave later campaigns with stale rows forever.
    """
    targets = campaigns
    if cfg is not None:
        targets = [c for c in campaigns if cfg.is_watched(c.name, c.slug, Platform.KICK.value)]

    logins: list[str] = []
    seen: set[str] = set()
    for campaign in targets:
        budget = limit
        for channel in campaign.channels:
            if channel.login in seen:
                continue
            seen.add(channel.login)
            logins.append(channel.login)
            budget -= 1
            if budget <= 0:
                break

    def check(login: str) -> tuple[str, dict[str, Any] | None, str | None]:
        try:
            return login, parse_channel(client.channel(login), login), None
        except KickError as exc:
            return login, None, str(exc)

    results: dict[str, tuple[dict[str, Any] | None, str | None]] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for login, info, error in pool.map(check, logins):
            results[login] = (info, error)

    for campaign in targets:
        for channel in campaign.channels:
            if channel.login not in results:
                continue
            info, error = results[channel.login]
            if error or info is None:
                channel.reject_reason = f"lookup failed: {error}"
                channel.eligible = False
                continue
            channel.live = info["live"]
            channel.viewers = info["viewers"]
            channel.category = (info["category_names"] or [None])[0]
            channel.display_name = info["display_name"]
            if (campaign.slug and info["categories"]
                    and campaign.slug.lower() not in [c.lower() for c in info["categories"]]):
                channel.eligible = False
                channel.reject_reason = (
                    f"category is {info['categories'][0]}, campaign wants {campaign.slug}"
                )


# --------------------------------------------------------------------------- entry

def refresh(platform: Platform | None = None) -> str:
    store = Store()
    cfg = Config.load()
    lines: list[str] = []
    targets = [platform] if platform else [Platform.TWITCH, Platform.KICK]
    try:
        for target in targets:
            try:
                if target is Platform.TWITCH:
                    client = TwitchClient(store=store)
                    campaigns = _build_twitch_campaigns(client, store, cfg)
                    store.upsert_account(Platform.TWITCH, client.whoami(), "")
                    store.decide(Platform.TWITCH, "refresh", {"campaigns": len(campaigns)})
                    lines.append(f"Twitch: {len(campaigns)} active campaigns")
                else:
                    client = KickClient(store=store)
                    campaigns = _build_kick_campaigns(client, store, cfg=cfg)
                    store.upsert_account(Platform.KICK, client.whoami(), "")
                    store.decide(Platform.KICK, "refresh", {"campaigns": len(campaigns)})
                    lines.append(f"Kick: {len(campaigns)} active campaigns")
            except (TwitchError, KickError) as exc:
                lines.append(f"{target.label}: [red]{exc}[/red]")
    finally:
        store.close()
    return "\n".join(lines)
