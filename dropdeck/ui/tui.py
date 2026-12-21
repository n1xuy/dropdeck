"""Rich live dashboard: campaign progress, what is being mined, and the event feed."""

from __future__ import annotations

import sys
import time
from typing import Callable

from rich.console import Group
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..config import Config
from ..miner import Miner, State
from ..models import Campaign
from ..store import Store
from .format import format_duration  # noqa: F401  (re-exported)
from .shell import LineReader


PROMPT_HINT = "> type a command (help) - mining keeps running"


def _bar(pct: float, width: int = 12) -> str:
    filled = int(round(width * max(0.0, min(100.0, pct)) / 100.0))
    return "#" * filled + "-" * (width - filled)


def _campaign_table(store: Store, cfg: Config) -> Table:
    table = Table(title="campaigns", expand=True, title_justify="left")
    table.add_column("platform", width=7)
    table.add_column("campaign", min_width=22, overflow="fold")
    table.add_column("watch", width=5)
    table.add_column("reward", width=22, overflow="fold")
    table.add_column("progress", width=20)
    table.add_column("left", width=6, justify="right")
    table.add_column("ends", width=6, justify="right")
    for campaign in store.campaigns():
        watched = "yes" if cfg.is_watched(campaign.name, campaign.slug) else ""
        reward = campaign.active_reward
        label = "-"
        if campaign.ready_rewards:
            label = f"READY x{len(campaign.ready_rewards)}"
        elif reward:
            label = f"{reward.name[:22]}"
        table.add_row(
            campaign.platform.label,
            campaign.name,
            watched,
            label,
            f"{_bar(campaign.pct)} {campaign.pct:3.0f}%",
            f"{campaign.minutes_left}m",
            _ends(campaign),
        )
    return table


def _ends(campaign: Campaign) -> str:
    hours = campaign.ends_in_hours()
    if hours is None:
        return "-"
    if hours <= 0:
        return "gone"
    return f"{hours:.0f}h" if hours < 48 else f"{hours / 24:.0f}d"


def _watching_panel(miner: Miner) -> Panel:
    status = miner.status
    if status.state is State.WATCHING:
        text = Text()
        text.append("watching  ", style="bold green")
        text.append(f"{status.channel}", style="bold")
        text.append(f"   {status.campaign}")
        text.append(f"   {format_duration(miner.watched_seconds() or 0)} this channel",
                    style="bold cyan")
        text.append(f"   {status.minutes_mined}m total   ", style="dim")
        text.append(status.detail, style="dim")
        return Panel(text, title="now", title_align="left", border_style="green")
    style = "yellow" if status.state is State.SELECTING else "dim"
    detail = status.detail or "waiting for a campaign that needs minutes"
    return Panel(Text(f"{status.state.value.lower()} - {detail}"), title="now",
                 title_align="left", border_style=style)


def _feed(store: Store, limit: int = 8) -> Panel:
    lines = []
    for row in store.decisions(limit):
        stamp = row["ts"][11:19]
        lines.append(f"{stamp}  {row['kind']:<15} {str(row['detail'])[:90]}")
    body = Text("\n".join(lines) if lines else "no events yet")
    return Panel(body, title="event feed", title_align="left", border_style="dim")


def render(store: Store, cfg: Config, miner: Miner, hint: str | None = None) -> Group:
    parts = [_watching_panel(miner), _campaign_table(store, cfg), _feed(store)]
    if hint:
        parts.append(Text(hint, style="dim"))
    return Group(*parts)


def run_loop(
    store: Store,
    cfg: Config,
    miner: Miner,
    refresh: Callable[[], None] | None = None,
    tick_s: float = 20.0,
    refresh_s: float = 120.0,
    once: bool = False,
    shell: bool = False,
    reader: "LineReader | None" = None,
) -> None:
    """Renders continuously; `once` draws a single frame and returns (used by tests)."""
    if once:
        Console().print(render(store, cfg, miner, hint=PROMPT_HINT if shell else None))
        return

    from .commands import run_command

    owned_reader = reader
    if shell and owned_reader is None:
        owned_reader = LineReader(sys.stdin)
    if owned_reader is not None:
        owned_reader.start()
    hint = PROMPT_HINT if owned_reader is not None else None

    last_refresh = 0.0
    try:
        with Live(render(store, cfg, miner, hint=hint), refresh_per_second=1, screen=False) as live:
            if hint:
                live.console.print(f"[bold green]{hint}[/bold green]")
            try:
                while True:
                    now = time.time()
                    if refresh is not None and now - last_refresh >= refresh_s:
                        last_refresh = now
                        try:
                            refresh()
                        except Exception:
                            pass

                    if owned_reader is not None:
                        for _ in range(10):  # bounded: never starve the miner
                            line = owned_reader.poll()
                            if line is None:
                                break
                            keep_running, output = run_command(store, cfg, line)
                            if output not in (None, ""):
                                live.console.print(output)
                            if not keep_running:
                                miner.stop_watching("quit")
                                return

                    try:
                        miner.tick()
                    except Exception as exc:  # keep the dashboard alive on a bad tick
                        store.decide(miner.platform or _any_platform(),
                                     "tick_error", {"error": str(exc)})
                    live.update(render(store, cfg, miner, hint=hint))
                    time.sleep(tick_s)
            except KeyboardInterrupt:
                live.update(render(store, cfg, miner, hint=hint))
                raise
    finally:
        if owned_reader is not None:
            owned_reader.stop()


def _any_platform():
    from ..models import Platform

    return Platform.TWITCH
