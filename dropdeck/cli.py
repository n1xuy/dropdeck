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


def _already_running(host: str, port: int) -> bool:
    """True when a DropDeck dashboard already answers on this port.

    Double-clicking the desktop shortcut again must only open the existing page: starting a
    second miner on the same database would send duplicate heartbeats and actions.
    """
    import json
    import urllib.request

    probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with urllib.request.urlopen(f"http://{probe_host}:{port}/api/state", timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("ok") and isinstance(data.get("state"), dict))
    except Exception:  # noqa: BLE001 - connection refused, timeout, foreign service, bad JSON
        return False


def cmd_serve(args: argparse.Namespace) -> int:
    if _already_running(args.host, args.port):
        url = f"http://{args.host}:{args.port}/"
        print(f"DropDeck 已经在运行：{url}")
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass
        return 0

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

    from .shared_browser import SharedBrowser

    def browser_stats():
        return SharedBrowser.instance().stats()

    def reload_active_tabs():
        browser = SharedBrowser.instance()
        for platform, miner in miners.items():
            if miner.status.state.value == "Watching" and browser.has_tab(platform):
                browser.reload_tab(platform)

    service = Service(store, cfg, miners, refresh=refresh, claim=auto_claim,
                      browser_stats=browser_stats, reload_tabs=reload_active_tabs)
    try:
        server = make_server(service, host=args.host, port=args.port)
    except OSError as exc:
        print(exc, file=sys.stderr)
        store.close()
        return 1

    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    serve_in_thread(server)
    print("DropDeck 已启动（默认 Twitch / Kick 双平台免播放心跳，异常自动回退真播）")
    print(f"管理页面：{url}")
    print("按 Ctrl+C 或在页面点击「退出」即可停止。")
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
        SharedBrowser.reset_instance()
        store.close()
    return 0


def _load():
    from .config import Config
    from .store import Store

    return Config.load(), Store()


def main(argv: list[str] | None = None) -> int:
    # Chinese console lines must not crash on Western Windows code pages (cp1252).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(cmd_serve(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
