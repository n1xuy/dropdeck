"""DropDeck launcher.

`drops` (or `python -m dropdeck`) starts the local web dashboard, opens the browser and
runs the Twitch/Kick miner in the same process. There are no subcommands: everything is in
the page.
"""

from __future__ import annotations

import argparse
import sys
import time
import webbrowser

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="drops", description="DropDeck - Twitch/Kick drops dashboard"
    )
    parser.add_argument("--version", action="version", version=f"dropdeck {__version__}")
    parser.add_argument("--port", type=int, default=8787, help="dashboard port (default 8787)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (loopback only)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    return parser


def cmd_serve(args: argparse.Namespace) -> int:
    from .live import LiveChecker
    from .miner import Miner, stop_mining_if_needed
    from .models import Platform
    from .service import Service
    from .web.server import make_server, serve_in_thread

    cfg, store = _load()
    checker = LiveChecker(store)
    miners = {
        platform: Miner(store, cfg, checker=checker, platform_filter=platform)
        for platform in (Platform.KICK, Platform.TWITCH)
    }

    def refresh() -> None:
        from .discover import refresh as do_refresh

        do_refresh()

    def auto_claim() -> None:
        from .actions import auto_claim as run_auto_claim

        run_auto_claim(store, cfg)

    service = Service(store, cfg, miners, refresh=refresh, claim=auto_claim)
    try:
        server = make_server(service, host=args.host, port=args.port)
    except OSError as exc:
        print(exc, file=sys.stderr)
        store.close()
        return 1

    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    serve_in_thread(server)
    print(f"DropDeck dashboard: {url}")
    print("Press Ctrl+C to stop. The miner runs in this process.")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    try:
        while True:
            service.step()          # 1 s: answers actions + refreshes the live clock
            if not service.running:  # the Quit button sets the shutdown flag
                break
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("stopping")
    finally:
        service.stop()
        server.shutdown()
        server.server_close()
        for miner in miners.values():
            stop_mining_if_needed(miner)
        store.close()
    return 0


def _load():
    from .config import Config
    from .store import Store

    return Config.load(), Store()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(cmd_serve(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
