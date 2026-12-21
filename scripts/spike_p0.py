"""Phase 0 probe — does watch time accrue, and which requests carry it?

Two arms, run separately, never automatically:

  observe  (default)  Plays one channel through the real browser engine for N minutes, records every
                      request the page makes (classified: video segment / gql / telemetry), and reads
                      server progress before and after. This proves the account can accrue minutes and
                      produces the candidate list of "minute reporting" calls.

  replay              (written only after `observe` has shown us the candidates) Re-sends the
                      non-video candidate calls over plain httpx, with no page playing, for the same
                      duration, and compares server progress again.

Nothing is claimed, no campaign is selected, nothing is written outside .spike/.

Run: .venv\\Scripts\\python.exe scripts\\spike_p0.py observe --platform kick --campaign "Rustmas 2026" --minutes 12
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck.clients import KickClient, KickError, TwitchClient, TwitchError
from dropdeck import progress as progress_mod
from dropdeck.engine import BrowserEngine
from dropdeck.models import Campaign, Platform
from dropdeck.store import Store

SPIKE_DIR = Path(__file__).resolve().parent.parent / ".spike"

VIDEO_HINTS = ("m3u8", ".ts", ".mp4", "segment", "playlist", "videoweaver", "usher", "ext.cdn.kick.com")


def classify(url: str) -> str:
    lowered = url.lower()
    if any(hint in lowered for hint in VIDEO_HINTS):
        return "video"
    if "gql.twitch.tv" in lowered:
        return "gql"
    if "kick.com" in lowered:
        return "kick-api"
    return "other"


def server_minutes(store: Store, platform: Platform, campaign_id: str) -> int:
    """Authoritative minutes for the campaign's active reward, straight from the platform."""
    if platform is Platform.TWITCH:
        client = TwitchClient(store=store)
    else:
        client = KickClient(store=store)
    progress_mod.verify(store, twitch=client if platform is Platform.TWITCH else None,
                        kick=client if platform is Platform.KICK else None)
    campaign = store.campaign(platform, campaign_id)
    reward = campaign.active_reward if campaign else None
    return reward.minutes_mined if reward else -1


def find_campaign(store: Store, query: str) -> Campaign:
    for campaign in store.campaigns():
        haystack = " ".join(filter(None, [campaign.name, campaign.slug, campaign.campaign_id])).lower()
        if query.lower() in haystack:
            if not campaign.channels:
                raise SystemExit(f"{campaign.name} has no eligible channels recorded - run drops refresh")
            return campaign
    raise SystemExit(f"no campaign matching {query!r} - run drops refresh first")


def observe(args: argparse.Namespace) -> int:
    store = Store()
    campaign = find_campaign(store, args.campaign)
    channel = args.on or campaign.channels[0].login
    platform = campaign.platform

    SPIKE_DIR.mkdir(exist_ok=True)
    log_path = SPIKE_DIR / f"observe-{platform.value}-{int(time.time())}.jsonl"

    before = server_minutes(store, platform, campaign.campaign_id)
    print(f"campaign : {campaign.name} ({platform.label})")
    print(f"channel  : {channel}")
    print(f"minutes before: {before}")
    print(f"running for {args.minutes} min - levels are recorded to {log_path.name}")

    counts: Counter[str] = Counter()
    per_minute: Counter[str] = Counter()
    started = time.time()
    bucket = 0

    engine = BrowserEngine()
    engine.start(platform, channel)
    page = getattr(engine, "_page", None)

    def on_request(request):
        kind = classify(request.url)
        counts[kind] += 1
        label = f"{request.method} {kind}"
        if kind in ("gql", "kick-api", "other"):
            body = request.post_data or ""
            match = re.search(r'"operationName"\s*:\s*"([A-Za-z0-9_]+)"', body)
            if match:
                label += f" {match.group(1)}"
            else:
                label += " " + re.sub(r"\?.*$", "", request.url)[:90]
        per_minute[label] += 1
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "t": round(time.time() - started, 1),
                "minute": bucket,
                "method": request.method,
                "kind": kind,
                "url": request.url[:300],
                "op": label,
            }) + "\n")

    if page is not None:
        page.on("request", on_request)

    try:
        while time.time() - started < args.minutes * 60:
            time.sleep(30)
            bucket = int((time.time() - started) // 60)
            state = engine.video_state()
            print(f"  t+{bucket:>2}m  video={state.get('found')} paused={state.get('paused')} "
                  f"t={state.get('currentTime', 0):.0f}s  requests={sum(counts.values())}")
    finally:
        engine.stop()

    after = server_minutes(store, platform, campaign.campaign_id)
    gained = after - before
    print(f"\nminutes after : {after}   gained: {gained:+d}")
    print(f"request mix   : {dict(counts)}")

    print("\ncandidates that fired at least once per minute (likely minute-reporting):")
    for label, count in per_minute.most_common():
        kind = label.split()[1] if len(label.split()) > 1 else "?"
        if kind == "video":
            continue
        if count >= max(1, args.minutes - 1):
            print(f"  {count:>3}x  {label}")

    verdict = ("PROGRESS ACCRUED - the account can earn minutes here"
               if gained > 0 else
               "NO PROGRESS - check the stream/campaign before trusting any replay result")
    print(f"\nVERDICT: {verdict}")
    store.close()
    return 0 if gained > 0 else 2


def replay(args: argparse.Namespace) -> int:
    raise SystemExit(
        "replay arm not implemented yet: run `observe` first, then we build the replays from the "
        "candidate list it prints (this is deliberate - no guessing at the protocol)"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0 watch-credit probe")
    sub = parser.add_subparsers(dest="arm", required=True)
    obs = sub.add_parser("observe", help="play a channel and measure server minutes")
    obs.add_argument("--campaign", required=True)
    obs.add_argument("--on", help="channel login (default: first known channel)")
    obs.add_argument("--minutes", type=int, default=12)
    obs.set_defaults(func=observe)

    rep = sub.add_parser("replay", help="re-send candidate calls without a page (later)")
    rep.add_argument("--campaign", required=True)
    rep.set_defaults(func=replay)

    args = parser.parse_args()
    try:
        return int(args.func(args) or 0)
    except (TwitchError, KickError) as exc:
        print(f"error: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
