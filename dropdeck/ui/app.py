"""The Textual dashboard behind `drops run`.

Five regions, each its own widget so a narrow terminal scrolls instead of collapsing:
accounts header, watch line (live H:MM:SS), campaigns/rewards table, command output, prompt.
Timers replace the old sleep loop.
"""

from __future__ import annotations

from typing import Callable

from textual.app import App, ComposeResult
from textual.widgets import DataTable, Input, RichLog, Static

from ..config import Config
from ..miner import Miner, State
from ..models import Campaign, Platform
from ..store import Store
from . import commands
from .format import format_duration, format_span


def use_tui(plain: bool, is_tty: bool, once: bool = False) -> bool:
    """The Textual app needs a real terminal and is never used for a one-shot frame."""
    return is_tty and not plain and not once


def stop_mining_if_needed(miner: Miner) -> None:
    """Close an open watch session (and its browser) when the UI exits, however it exits.

    Textual swallows Ctrl+C into a clean shutdown, so `KeyboardInterrupt` never reaches
    `cmd_run`; without this the engine and the sessions row would be orphaned.
    """
    if miner.status.state is not State.WATCHING:
        return
    try:
        miner.stop_watching("interrupted")
    except Exception:
        pass


class DropDeckApp(App[None]):
    """Full-screen dashboard: mining keeps running while you type commands."""

    CSS = """
    Screen { layout: vertical; }
    #accounts { height: 1; padding: 0 1; background: $boost; }
    #watch { height: 1; padding: 0 1; }
    #campaigns { height: 1fr; min-height: 5; }
    #output { height: 12; border-top: solid $panel; }
    #prompt { dock: bottom; height: 5; }
    """

    def __init__(
        self,
        store: Store,
        cfg: Config,
        miner: Miner,
        *,
        tick_s: float = 20.0,
        refresh_s: float = 120.0,
        refresh: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.store = store
        self.cfg = cfg
        self.miner = miner
        self.tick_s = max(0.01, float(tick_s))
        self.refresh_s = max(0.01, float(refresh_s))
        # NOT `self.refresh`: that is Textual's own Widget.refresh(repaint=...) and
        # shadowing it breaks focus/blur handling with a TypeError.
        self.data_refresh = refresh
        self._last_decision_id = 0

    # ------------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        yield Static("", id="accounts")
        yield Static("", id="watch")
        yield DataTable(id="campaigns")
        yield RichLog(id="output", markup=True, wrap=True)
        yield Input(placeholder="command (help)", id="prompt")

    def on_mount(self) -> None:
        table = self.query_one("#campaigns", DataTable)
        table.cursor_type = "none"
        if not table.columns:
            table.add_columns("platform", "campaign", "reward", "progress", "claimed", "left")
        self.query_one("#prompt", Input).focus()
        self._last_decision_id = self._newest_decision_id()
        self._log_startup()
        self.refresh_view()
        self.set_interval(1.0, self.refresh_view)
        self.set_interval(self.tick_s, self.tick_miner)
        if self.data_refresh is not None:
            self.set_interval(self.refresh_s, self.refresh_data)

    # ------------------------------------------------------------------ input

    def on_input_submitted(self, event: Input.Submitted) -> None:
        line = event.value
        event.input.value = ""
        try:
            keep_running, output = commands.run_command(self.store, self.cfg, line)
        except Exception as exc:  # noqa: BLE001 - a bad command must not kill the UI
            self.log_output(f"[red]command failed: {type(exc).__name__}: {exc}[/red]")
            return
        if output not in (None, ""):
            self.log_output(output)
        if not keep_running:
            self.stop_mining()

    def stop_mining(self) -> None:
        try:
            self.miner.stop_watching("quit")
        except Exception:
            pass
        self.exit()

    def log_output(self, output: object) -> None:
        self.query_one("#output", RichLog).write(output)

    # ------------------------------------------------------------------ timers

    def tick_miner(self) -> None:
        try:
            self.miner.tick()
        except Exception as exc:  # noqa: BLE001 - keep the dashboard alive
            self.log_output(f"[red]miner error: {type(exc).__name__}: {exc}[/red]")
        self.refresh_view()

    def refresh_data(self) -> None:
        if self.data_refresh is None:
            return
        from ..store import counts

        try:
            self.data_refresh()
        except Exception as exc:  # noqa: BLE001
            self.log_output(f"[red]refresh failed: {type(exc).__name__}: {exc}[/red]")
            return
        totals = counts(self.store)
        self.log_output(f"[cyan]refresh[/cyan] {totals['campaigns']} campaigns, "
                        f"{totals['channels']} channels, {totals['rewards']} rewards")
        self.refresh_view()

    # ------------------------------------------------------------------ rendering

    def refresh_view(self) -> None:
        from ..accounts import header_line

        self.query_one("#accounts", Static).update(header_line(self.store, self.cfg))
        self.query_one("#watch", Static).update(self._watch_line())
        self._fill_campaigns()
        self._log_new_decisions()

    def _newest_decision_id(self) -> int:
        row = self.store.conn.execute(
            "SELECT COALESCE(MAX(id), 0) AS n FROM decisions"
        ).fetchone()
        return int(row["n"])

    def _log_startup(self) -> None:
        from ..accounts import header_line

        watchlist = ", ".join(self.cfg.watchlist) or "(empty - nothing will be mined)"
        self.log_output(f"[bold]dropdeck[/bold] engine={self.cfg.engine}")
        self.log_output(f"watchlist: {watchlist}")
        self.log_output(header_line(self.store, self.cfg))
        self.log_output("[dim]type help for commands[/dim]")

    def _log_new_decisions(self) -> None:
        rows = self.store.conn.execute(
            "SELECT * FROM decisions WHERE id > ? ORDER BY id", (self._last_decision_id,)
        ).fetchall()
        for row in rows:
            stamp = str(row["ts"])[11:19]
            self.log_output(f"[dim]{stamp}[/dim] [bold]{row['kind']}[/bold] "
                            f"{str(row['detail'])[:110]}")
            self._last_decision_id = int(row["id"])

    def _watch_line(self) -> str:
        status = self.miner.status
        if status.state is State.WATCHING:
            elapsed = format_duration(self.miner.watched_seconds() or 0)
            return (f"[bold green]watching[/bold green] [bold]{status.channel}[/bold]"
                    f"  {status.campaign}  [bold cyan]{elapsed} this channel[/bold cyan]"
                    f"  [dim]{format_span(status.minutes_mined)} total[/dim]")
        detail = status.detail or "waiting for a campaign that needs minutes"
        return f"[yellow]{status.state.value.lower()}[/yellow] - {detail}"

    def _fill_campaigns(self) -> None:
        table = self.query_one("#campaigns", DataTable)
        table.clear()
        for campaign in self.store.campaigns():
            for row in self._reward_rows(campaign):
                table.add_row(*row)

    def _reward_rows(self, campaign: Campaign) -> list[tuple[str, ...]]:
        watched = "*" if self.cfg.is_watched(campaign.name, campaign.slug) else ""
        rows: list[tuple[str, ...]] = []
        for reward in campaign.rewards:
            pct = f"{reward.pct:3.0f}%"
            state = "claimed" if reward.is_claimed else ("READY" if reward.is_ready else "")
            rows.append((
                f"{campaign.platform.label}{watched}",
                campaign.name,
                reward.name,
                pct,
                state,
                format_span(reward.minutes_left),
            ))
        if not rows:
            rows.append((f"{campaign.platform.label}{watched}", campaign.name, "-", "-", "-", "-"))
        return rows
