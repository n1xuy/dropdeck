"""Command line frontend. Every command is one-shot; `drops run` is the live dashboard."""

from __future__ import annotations

import argparse
import json
import sys

from rich.console import Console
from rich.table import Table

from . import __version__, paths
from .config import Config
from .models import Platform
from .store import Store
from .ui import commands

console = Console()


# --------------------------------------------------------------------------- helpers

def _store() -> Store:
    return Store()


def _cfg() -> Config:
    return Config.load()


# --------------------------------------------------------------------------- commands

def cmd_init(args: argparse.Namespace) -> int:
    paths.ensure_dirs()
    cfg = Config.load()
    store = Store()
    store.close()
    console.print("[green]DropDeck initialised[/green]")
    console.print(f"  home   : {paths.HOME}")
    console.print(f"  config : {paths.CONFIG_PATH}")
    console.print(f"  db     : {paths.DB_PATH}")
    console.print(f"  engine : {cfg.engine}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    store = _store()
    console.print(commands.status_panel(store, _cfg()))
    store.close()
    return 0

def cmd_config(args: argparse.Namespace) -> int:
    cfg = _cfg()
    if args.set:
        key, _, value = args.set.partition("=")
        if not _:
            console.print("[red]use --set key=value[/red]")
            return 2
        parsed: object = value
        if value.lower() in ("true", "false"):
            parsed = value.lower() == "true"
        elif value.isdigit():
            parsed = int(value)
        cfg.data[key] = parsed
        cfg.save()
        console.print(f"[green]set {key} = {parsed!r}[/green]")
        return 0
    console.print(json.dumps(cfg.data, indent=2))
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    cfg = _cfg()
    watchlist = cfg.watchlist
    entry = args.entry.strip()
    if args.remove:
        if entry.lower() in [w.lower() for w in watchlist]:
            watchlist = [w for w in watchlist if w.lower() != entry.lower()]
            cfg.data["watchlist"] = watchlist
            cfg.save()
            console.print(f"[yellow]removed[/yellow] {entry}")
            return 0
        console.print(f"[red]{entry} not in watchlist[/red]")
        return 1
    if entry.lower() not in [w.lower() for w in watchlist]:
        watchlist.append(entry)
        cfg.data["watchlist"] = watchlist
        cfg.save()
    console.print(f"[green]watchlist[/green]: {', '.join(watchlist)}")
    return 0


def cmd_refresh(args: argparse.Namespace) -> int:
    from .discover import refresh  # imported lazily so the CLI works without sessions

    platform = None if args.platform in (None, "both") else Platform(args.platform)
    try:
        summary = refresh(platform)
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    console.print(summary)
    return 0


def cmd_games(args: argparse.Namespace) -> int:
    store = _store()
    console.print(commands.games_table(store, _cfg()))
    store.close()
    return 0

def cmd_channels(args: argparse.Namespace) -> int:
    store = _store()
    console.print(commands.channels_table(store, args.query))
    store.close()
    return 0

def cmd_why(args: argparse.Namespace) -> int:
    store = _store()
    console.print(commands.why_text(store, args.query))
    store.close()
    return 0

def cmd_log(args: argparse.Namespace) -> int:
    store = _store()
    console.print(commands.log_table(store, args.tail))
    store.close()
    return 0

def cmd_auth(args: argparse.Namespace) -> int:
    if args.import_profile:
        from .profile_import import ProfileLocked, import_session

        try:
            path, info = import_session(Platform(args.platform))
        except (ProfileLocked, FileNotFoundError) as exc:
            console.print(f"[red]{exc}[/red]")
            return 1
        console.print(f"[green]imported {args.platform} session[/green] from {info['source']}")
        console.print(f"  cookies: {info['cookies']} -> {path}")
        return 0

    platform = Platform(args.platform)
    if not args.chrome:
        from .login_window import LoginWindowError, open_login_window

        try:
            path, info = open_login_window(platform, timeout_s=args.timeout)
        except LoginWindowError as exc:
            console.print(f"[red]{exc}[/red]")
            return 1
        console.print(f"[green]{args.platform} session saved[/green] "
                      f"({info['cookies']} cookies, {info['hashes']} gql hashes)")
        console.print(f"  {path}")
        return 0

    from .auth import login  # lazy: needs playwright

    try:
        info = login(Platform(args.platform), timeout_s=args.timeout, profile=args.profile,
                     headless=args.headless)
    except RuntimeError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    console.print(f"[green]{args.platform} session saved[/green]: {info}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from .live import LiveChecker
    from .miner import Miner
    from .ui import tui

    cfg = _cfg()
    store = _store()
    miner = Miner(store, cfg, checker=LiveChecker(store))

    def refresh() -> None:
        if not args.no_refresh:
            from .discover import refresh as do_refresh

            do_refresh()

    try:
        from .ui.app import DropDeckApp, stop_mining_if_needed, use_tui

        if use_tui(plain=args.plain, is_tty=sys.stdout.isatty(), once=args.once):
            DropDeckApp(
                store,
                cfg,
                miner,
                tick_s=args.tick,
                refresh_s=args.refresh,
                refresh=refresh,
            ).run()
        else:
            tui.run_loop(
                store,
                cfg,
                miner,
                refresh=refresh,
                tick_s=args.tick,
                refresh_s=args.refresh,
                once=args.once,
                shell=(args.shell or sys.stdin.isatty()) and not args.no_shell,
            )
    except KeyboardInterrupt:
        miner.stop_watching("interrupted")
    finally:
        stop_mining_if_needed(miner)
        store.close()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Loopback web dashboard: the miner runs here, the browser only reads state."""
    import time
    import webbrowser

    from .live import LiveChecker
    from .miner import Miner
    from .service import Service
    from .ui.app import stop_mining_if_needed
    from .web.server import make_server, serve_in_thread

    cfg = _cfg()
    store = _store()
    miner = Miner(store, cfg, checker=LiveChecker(store))

    def refresh() -> None:
        if not args.no_refresh:
            from .discover import refresh as do_refresh

            do_refresh()

    service = Service(store, cfg, miner, refresh=refresh,
                      tick_s=args.tick, refresh_s=args.refresh)
    try:
        server = make_server(service, host=args.host, port=args.port)
    except OSError as exc:
        console.print(f"[red]{exc}[/red]")
        store.close()
        return 1

    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    serve_in_thread(server)
    console.print(f"[green]DropDeck dashboard[/green]: {url}")
    console.print("[dim]Ctrl+C to stop. The miner runs in this process.[/dim]")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    try:
        while True:
            service.step()          # 1 s: answers commands + refreshes the live clock
            time.sleep(1.0)
    except KeyboardInterrupt:
        console.print("[yellow]stopping[/yellow]")
    finally:
        service.stop()
        server.shutdown()
        server.server_close()
        stop_mining_if_needed(miner)
        store.close()
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    store = _store()
    console.print(commands.plan_table(store, _cfg()))
    store.close()
    return 0

def cmd_claim(args: argparse.Namespace) -> int:
    from . import claim as claim_mod
    from .auth import load_session

    cfg = _cfg()
    store = _store()

    clients: dict[Platform, object] = {}
    if load_session(Platform.TWITCH):
        from .clients import TwitchClient

        try:
            clients[Platform.TWITCH] = TwitchClient(store=store)
        except Exception as exc:
            console.print(f"[yellow]twitch unavailable: {exc}[/yellow]")
    if load_session(Platform.KICK):
        from .clients import KickClient

        try:
            clients[Platform.KICK] = KickClient(store=store)
        except Exception as exc:
            console.print(f"[yellow]kick unavailable: {exc}[/yellow]")

    results = claim_mod.execute(
        store, cfg, clients,
        only_campaign=args.query,
        only_reward=args.reward,
        approve_ask=args.yes,
    )
    if not results:
        console.print("[dim]nothing to claim[/dim]")
        store.close()
        return 0

    table = Table(title="claim results")
    table.add_column("outcome", width=11)
    table.add_column("platform", width=7)
    table.add_column("campaign", width=26, overflow="fold")
    table.add_column("reward", width=22, overflow="fold")
    table.add_column("detail", overflow="fold")
    for result in results:
        action = result["action"]
        colour = {"claimed": "green", "pending": "yellow", "failed": "red",
                  "skipped": "dim", "unavailable": "yellow"}.get(result["outcome"], "")
        table.add_row(f"[{colour}]{result['outcome']}[/{colour}]", action.platform.label,
                      action.campaign_name, action.reward_name, result["detail"])
    console.print(table)
    store.close()
    return 0


def _pending(phase: str):
    def handler(args: argparse.Namespace) -> int:
        console.print(f"[yellow]not built yet[/yellow] - scheduled for {phase}")
        return 3

    return handler


# --------------------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="drops", description="DropDeck - Twitch/Kick drops, transparently")
    parser.add_argument("--version", action="version", version=f"dropdeck {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create config + database").set_defaults(func=cmd_init)
    sub.add_parser("status", help="accounts, config and database summary").set_defaults(func=cmd_status)

    p_config = sub.add_parser("config", help="show or change config")
    p_config.add_argument("--set", metavar="key=value")
    p_config.set_defaults(func=cmd_config)

    p_watch = sub.add_parser("watch", help="add a campaign/game to the watchlist")
    p_watch.add_argument("entry")
    p_watch.add_argument("--remove", "-r", action="store_true")
    p_watch.set_defaults(func=cmd_watch)

    p_refresh = sub.add_parser("refresh", help="fetch campaigns + channels from the platforms")
    p_refresh.add_argument("--platform", choices=["twitch", "kick", "both"])
    p_refresh.set_defaults(func=cmd_refresh)

    sub.add_parser("games", help="list campaigns with progress").set_defaults(func=cmd_games)

    p_channels = sub.add_parser("channels", help="eligible channels for a campaign")
    p_channels.add_argument("query")
    p_channels.set_defaults(func=cmd_channels)

    p_why = sub.add_parser("why", help="explain the state of a campaign")
    p_why.add_argument("query")
    p_why.set_defaults(func=cmd_why)

    p_log = sub.add_parser("log", help="decision audit trail")
    p_log.add_argument("--tail", type=int, default=20)
    p_log.set_defaults(func=cmd_log)

    p_auth = sub.add_parser("auth", help="log in and store a session")
    p_auth.add_argument("platform", choices=["twitch", "kick"])
    p_auth.add_argument("--timeout", type=int, default=1800, help="seconds to wait for sign-in")
    p_auth.add_argument("--profile", metavar="PATH",
                        help="'default' to reuse your real Chrome profile, or a user-data-dir path")
    p_auth.add_argument("--headless", action="store_true",
                        help="no window (only useful when the profile is already signed in)")
    p_auth.add_argument("--import-profile", "--import", dest="import_profile", action="store_true",
                        help="read an existing WebView2/Chromium profile instead of signing in")
    p_auth.add_argument("--chrome", action="store_true",
                        help="use Playwright's Chrome window instead of a normal Edge window")
    p_auth.set_defaults(func=cmd_auth)

    p_run = sub.add_parser("run", help="live dashboard + miner")
    p_run.add_argument("--once", action="store_true", help="draw one frame and exit")
    p_run.add_argument("--no-shell", action="store_true",
                       help="do not read commands from stdin")
    p_run.add_argument("--shell", action="store_true",
                       help="force the command prompt on (even without a TTY)")
    p_run.add_argument("--plain", action="store_true",
                       help="use the simple dashboard instead of the TUI")
    p_run.add_argument("--tick", type=float, default=20.0, help="seconds between miner ticks")
    p_run.add_argument("--refresh", type=float, default=120.0, help="seconds between campaign pulls")
    p_run.add_argument("--no-refresh", action="store_true", help="never touch the network")
    p_run.set_defaults(func=cmd_run)
    p_serve = sub.add_parser("serve", help="web dashboard on localhost")
    p_serve.add_argument("--port", type=int, default=8787)
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--no-browser", action="store_true", help="do not open a browser")
    p_serve.add_argument("--no-refresh", action="store_true", help="never touch the network")
    p_serve.add_argument("--tick", type=float, default=20.0, help="seconds between miner ticks")
    p_serve.add_argument("--refresh", type=float, default=120.0,
                         help="seconds between campaign pulls")
    p_serve.set_defaults(func=cmd_serve)

    p_plan = sub.add_parser("plan", help="dry run: what would happen next")
    p_plan.set_defaults(func=cmd_plan)
    p_claim = sub.add_parser("claim", help="claim ready rewards")
    p_claim.add_argument("query", nargs="?")
    p_claim.add_argument("--reward")
    p_claim.add_argument("--ready", action="store_true")
    p_claim.add_argument("--yes", action="store_true", help="approve claims whose policy is 'ask'")
    p_claim.set_defaults(func=cmd_claim)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        console.print("[yellow]interrupted[/yellow]")
        return 130


if __name__ == "__main__":
    sys.exit(main())
