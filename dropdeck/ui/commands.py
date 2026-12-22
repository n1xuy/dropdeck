"""Report renderers shared by the one-shot CLI (`drops games`) and the run shell.

Every function returns a Rich renderable or a plain string; nothing here prints.
"""

from __future__ import annotations

from rich.console import Group
from rich.table import Table
from rich.text import Text

from .. import __version__
from .. import claim as claim_mod
from .. import select as select_mod
from ..accounts import account_rows
from ..config import Config
from ..models import Campaign, Platform
from ..store import Store, counts

HELP_TEXT = """\
status              accounts, engine, watchlist, row counts, recent decisions
games               campaigns: reward, progress, minutes left, hours remaining
plan                dry run: chosen channel, score breakdown, pending claims
channels <query>    every known channel with live state and rejection reason
why <query>         rule-by-rule explanation of a campaign's state
log [n]             decision audit trail (default 20)
watch <name>        add a campaign or game to the watchlist
unwatch <name>      remove it from the watchlist
accounts            signed-in username per platform
claim [name]        claim ready rewards under policy (asks are approved here)
refresh             pull campaigns + channels from the platforms
help                this list
quit                stop mining and leave"""


# --------------------------------------------------------------------------- helpers

def _bar(pct: float, width: int = 10) -> str:
    filled = int(round(width * max(0.0, min(100.0, pct)) / 100.0))
    return "#" * filled + "-" * (width - filled)


def _fmt_hours(hours: float | None) -> str:
    if hours is None:
        return "-"
    if hours <= 0:
        return "expired"
    if hours < 24:
        return f"{hours:.1f}h"
    return f"{hours / 24:.1f}d"


def _find_campaigns(store: Store, query: str) -> list[Campaign]:
    q = query.strip().lower()
    out = []
    for campaign in store.campaigns():
        haystack = " ".join(
            filter(None, [campaign.name, campaign.slug, campaign.game_name, campaign.campaign_id])
        ).lower()
        if q in haystack:
            out.append(campaign)
    return out


# --------------------------------------------------------------------------- renderers

def status_panel(store: Store, cfg: Config) -> Group:
    table = Table(title="DropDeck status", show_lines=False)
    table.add_column("item")
    table.add_column("value")
    table.add_row("version", __version__)
    table.add_row("engine", cfg.engine)
    table.add_row("watchlist", ", ".join(cfg.watchlist) or "(empty - nothing will be mined)")
    for label, name in account_rows(store):
        state = "enabled" if cfg.platform_enabled(label.lower()) else "disabled"
        table.add_row(f"account {label.lower()}", f"{name}  [{state}]")
    for name, value in counts(store).items():
        table.add_row(f"db.{name}", str(value))

    parts: list = [table]
    recent = store.decisions(8)
    if recent:
        log = Table(title="recent decisions")
        log.add_column("ts", width=19)
        log.add_column("platform")
        log.add_column("kind")
        log.add_column("detail", overflow="fold")
        for row in recent:
            log.add_row(row["ts"][:19], row["platform"], row["kind"], str(row["detail"])[:120])
        parts.append(log)
    return Group(*parts)


def accounts_panel(store: Store) -> Table:
    table = Table(title="accounts", show_lines=False)
    table.add_column("platform")
    table.add_column("username")
    for label, name in account_rows(store):
        table.add_row(label, name)
    if not table.rows:
        table.add_row("-", "no accounts yet - run: drops auth twitch")
    return table


def games_table(store: Store, cfg: Config) -> object:
    campaigns = store.campaigns()
    if not campaigns:
        return "[yellow]No campaigns in the database yet - run: drops refresh[/yellow]"
    table = Table(title="Campaigns")
    table.add_column("platform", width=8)
    table.add_column("campaign", min_width=24, overflow="fold")
    table.add_column("game", min_width=12, overflow="fold")
    table.add_column("watch", width=5)
    table.add_column("reward", width=22, overflow="fold")
    table.add_column("progress", width=14)
    table.add_column("left", width=7, justify="right")
    table.add_column("ends", width=7, justify="right")
    for campaign in campaigns:
        watched = "yes" if cfg.is_watched(campaign.name, campaign.slug) else ""
        reward = campaign.active_reward
        reward_label = "-"
        if campaign.ready_rewards:
            reward_label = f"READY x{len(campaign.ready_rewards)}"
        elif reward:
            reward_label = f"{reward.name[:18]} ({reward.minutes_left}m)"
        table.add_row(
            campaign.platform.label,
            campaign.name,
            campaign.game_name or "-",
            watched,
            reward_label,
            f"{_bar(campaign.pct)} {campaign.pct:3.0f}%",
            str(campaign.minutes_left) + "m",
            _fmt_hours(campaign.ends_in_hours()),
        )
    return table


def log_table(store: Store, limit: int = 20) -> Table:
    table = Table(title=f"last {limit} decisions")
    table.add_column("ts", width=19)
    table.add_column("platform", width=7)
    table.add_column("campaign", overflow="fold")
    table.add_column("kind", width=14)
    table.add_column("detail", overflow="fold")
    for row in store.decisions(limit):
        table.add_row(
            row["ts"][:19], row["platform"], (row["campaign_id"] or "")[:24], row["kind"],
            str(row["detail"])[:160],
        )
    return table


def channels_table(store: Store, query: str) -> object:
    matches = _find_campaigns(store, query)
    if not matches:
        return f"[red]no campaign matching {query!r}[/red]"
    parts = []
    for campaign in matches:
        table = Table(title=f"{campaign.platform.label} / {campaign.name}")
        table.add_column("channel")
        table.add_column("live", width=5)
        table.add_column("viewers", width=8, justify="right")
        table.add_column("category", overflow="fold")
        table.add_column("eligible", width=8)
        table.add_column("reason / cooldown", overflow="fold")
        for channel in campaign.channels:
            until = store.cooldown_until(campaign.platform, channel.login)
            note = channel.reject_reason or ""
            if until:
                note = (note + " ").strip() + f" [cooldown until {until:%H:%M}]"
            table.add_row(
                channel.login,
                "yes" if channel.live else "no",
                f"{channel.viewers:,}",
                channel.category or "-",
                "yes" if channel.eligible else "no",
                note,
            )
        parts.append(table)
    return parts[0] if len(parts) == 1 else Group(*parts)


def why_text(store: Store, query: str) -> str:
    matches = _find_campaigns(store, query)
    if not matches:
        return f"[red]no campaign matching {query!r}[/red]"
    lines: list[str] = []
    for campaign in matches:
        lines.append(f"\n[bold]{campaign.platform.label} / {campaign.name}[/bold]")
        lines.append(f"  ends in      : {_fmt_hours(campaign.ends_in_hours())}")
        for reward in campaign.rewards:
            state = ("claimed" if reward.is_claimed else
                     ("READY" if reward.is_ready
                      else f"{reward.minutes_mined}/{reward.minutes_required}m"))
            lines.append(f"  reward       : {reward.name} - {state}")
        live_channels = [c for c in campaign.channels if c.live and c.eligible]
        lines.append(f"  channels     : {len(campaign.channels)} known, "
                     f"{len(live_channels)} live+eligible")
        for channel in campaign.channels[:10]:
            mark = "OK " if channel.eligible else "NO "
            lines.append(f"    {mark}{channel.login:<24} {channel.category or '-':<20} "
                         f"{channel.reject_reason or ''}")
    return "\n".join(lines)


def plan_table(store: Store, cfg: Config) -> object:
    parts: list = [Text(f"engine: {cfg.engine}   watchlist: {', '.join(cfg.watchlist) or '(empty)'}")]
    table = Table(title="mining plan", expand=False)
    table.add_column("campaign", min_width=22, overflow="fold")
    table.add_column("reward", min_width=14, overflow="fold")
    table.add_column("progress", width=13, justify="right")
    table.add_column("channel", width=14)
    table.add_column("policy", width=11, overflow="fold")

    targets = []
    for campaign in store.campaigns():
        if campaign.is_expired or not campaign.has_progress_to_make:
            continue
        if not cfg.is_watched(campaign.name, campaign.slug):
            continue
        policy = cfg.policy_for(campaign.name, campaign.slug)
        if policy.mode == "never":
            continue
        prefer = select_mod.last_mined(store, campaign.platform, campaign.campaign_id)
        channel, accepted, rejected = select_mod.choose(campaign, store, policy, prefer)
        targets.append((campaign, policy, channel, accepted, rejected))
        reward = campaign.active_reward
        table.add_row(
            f"{campaign.platform.label[:2]}: {campaign.name}",
            reward.name if reward else "-",
            f"{campaign.pct:3.0f}% {campaign.minutes_left}m",
            channel.login if channel else "[red]none[/red]",
            f"{policy.mode}/{policy.claims}",
        )
    parts.append(table if targets else Text("nothing watched needs minutes right now"))

    for campaign, policy, channel, accepted, rejected in targets:
        if not channel:
            lines = [f"\n[red]{campaign.name}[/red]: every channel was rejected"]
            for verdict in rejected:
                lines.append(f"   {verdict.channel.login}: {verdict.reasons[-1]}")
            parts.append(Text.from_markup("\n".join(lines)))
            continue
        lines = [f"\n[bold]{campaign.name}[/bold] -> {channel.login} "
                 f"({channel.viewers:,} viewers)"]
        for verdict in accepted[:5]:
            lines.append(f"   {verdict.channel.login:<18} {verdict.score:6.1f}   "
                         f"{', '.join(verdict.reasons)}")
        parts.append(Text.from_markup("\n".join(lines)))

    actions = claim_mod.pending_actions(store, cfg)
    if actions:
        claims = Table(title="claims the policy permits", expand=False)
        claims.add_column("campaign", min_width=22, overflow="fold")
        claims.add_column("reward", min_width=14, overflow="fold")
        claims.add_column("policy", width=7)
        claims.add_column("call", min_width=30, overflow="fold")
        for action in actions:
            claims.add_row(action.campaign_name, action.reward_name,
                           action.mode, action.endpoint)
        parts.append(claims)
    else:
        parts.append(Text("no reward is ready to claim", style="dim"))
    return parts[0] if len(parts) == 1 else Group(*parts)


# --------------------------------------------------------------------------- dispatch

def _verb_status(store: Store, cfg: Config, arg: str):
    return status_panel(store, cfg)


def _verb_accounts(store: Store, cfg: Config, arg: str):
    return accounts_panel(store)


def _verb_games(store: Store, cfg: Config, arg: str):
    return games_table(store, cfg)


def _verb_plan(store: Store, cfg: Config, arg: str):
    return plan_table(store, cfg)


def _verb_log(store: Store, cfg: Config, arg: str):
    limit = int(arg) if arg.isdigit() else 20
    return log_table(store, limit)


def _verb_channels(store: Store, cfg: Config, arg: str):
    if not arg:
        return "usage: channels <query>"
    return channels_table(store, arg)


def _verb_why(store: Store, cfg: Config, arg: str):
    if not arg:
        return "usage: why <query>"
    return why_text(store, arg)


def _verb_help(store: Store, cfg: Config, arg: str):
    return HELP_TEXT


def _clean_arg(arg: str) -> str:
    return arg.strip().strip('"').strip("'").strip()


def _verb_watch(store: Store, cfg: Config, arg: str):
    arg = _clean_arg(arg)
    if not arg:
        return "usage: watch <campaign or game>"
    watchlist = cfg.watchlist
    if arg.lower() not in [w.lower() for w in watchlist]:
        watchlist.append(arg)
        cfg.data["watchlist"] = watchlist
        cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist)}"


def _verb_unwatch(store: Store, cfg: Config, arg: str):
    arg = _clean_arg(arg)
    if not arg:
        return "usage: unwatch <campaign or game>"
    watchlist = cfg.watchlist
    if arg.lower() not in [w.lower() for w in watchlist]:
        return f"{arg} not in watchlist"
    cfg.data["watchlist"] = [w for w in watchlist if w.lower() != arg.lower()]
    cfg.save()
    return f"watchlist: {', '.join(cfg.watchlist) or '(empty)'}"


def _claim_clients(store: Store) -> dict:
    from ..auth import load_session
    from ..clients import KickClient, TwitchClient

    clients: dict = {}
    for platform, cls in ((Platform.TWITCH, TwitchClient), (Platform.KICK, KickClient)):
        if not load_session(platform):
            continue
        try:
            clients[platform] = cls(store=store)
        except Exception:
            continue
    return clients


def _verb_claim(store: Store, cfg: Config, arg: str):
    """arg is '<campaign query>' or '<campaign query>::<reward_id>'."""
    campaign, _, reward_id = arg.partition("::")
    results = claim_mod.execute(
        store, cfg, _claim_clients(store),
        only_campaign=campaign.strip() or None,
        only_reward=reward_id.strip() or None,
        approve_ask=True,
    )
    if not results:
        return "nothing to claim"
    return "\n".join(
        f"{result['outcome']}: {result['action'].campaign_name} / "
        f"{result['action'].reward_name} - {result['detail']}"
        for result in results
    )


def _verb_refresh(store: Store, cfg: Config, arg: str):
    from ..discover import refresh as do_refresh

    try:
        return do_refresh()
    except Exception as exc:  # noqa: BLE001 - the shell must survive a bad refresh
        return f"[red]refresh failed: {exc}[/red]"


VERBS = {
    "status": _verb_status,
    "accounts": _verb_accounts,
    "games": _verb_games,
    "plan": _verb_plan,
    "log": _verb_log,
    "channels": _verb_channels,
    "why": _verb_why,
    "watch": _verb_watch,
    "unwatch": _verb_unwatch,
    "refresh": _verb_refresh,
    "claim": _verb_claim,
    "help": _verb_help,
    "?": _verb_help,
}

QUIT = {"quit", "exit", "q"}


def parse_command(line: str) -> tuple[str, list[str]]:
    text = line.strip()
    if not text:
        return "", []
    verb, _, rest = text.partition(" ")
    rest = rest.strip()
    return verb.lower(), ([rest] if rest else [])


def run_command(store: Store, cfg: Config, line: str):
    """Return (keep_running, output). Output is '' when there is nothing to say."""
    verb, argv = parse_command(line)
    if not verb:
        return True, ""
    if verb in QUIT:
        return False, "bye"
    handler = VERBS.get(verb)
    if handler is None:
        return True, f"unknown command {verb!r} - type help"
    return True, handler(store, cfg, argv[0] if argv else "")


ACTIONS = {"watch", "unwatch", "refresh", "claim"}


def run_action(store: Store, cfg: Config, payload: dict):
    """Structured action for the web buttons; mirrors the terminal verbs."""
    action = str(payload.get("action") or "")
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    if action == "watch":
        return _verb_watch(store, cfg, str(payload.get("name") or ""))
    if action == "unwatch":
        return _verb_unwatch(store, cfg, str(payload.get("name") or ""))
    if action == "refresh":
        return _verb_refresh(store, cfg, "")
    campaign = str(payload.get("campaign") or "")
    reward_id = str(payload.get("reward_id") or "")
    return _verb_claim(store, cfg, f"{campaign}::{reward_id}" if reward_id else campaign)
