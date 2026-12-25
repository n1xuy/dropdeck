"""Offline self-test: the loopback HTTP dashboard.

Run: .venv\\Scripts\\python.exe scripts\\selftest_web.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())

from dropdeck.config import Config
from dropdeck.miner import Miner
from dropdeck.models import Campaign, Channel, Platform, Reward
from dropdeck.service import Service
from dropdeck.store import Store
from dropdeck.web.page import APP_JS, PAGE, STYLES_CSS
from dropdeck.web.server import make_server, serve_in_thread


class FakeEngine:
    name = "fake"

    def start(self, platform, login):
        return None

    def stop(self):
        return None

    def healthy(self):
        return True


def _fixtures():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_campaign(
        Campaign(
            platform=Platform.KICK,
            campaign_id="camp-1",
            name="Rustmas 2026",
            slug="rust",
            ends_at="2027-01-07T19:00:00Z",
            rewards=[Reward(reward_id="r1", name="Sleigh", minutes_required=60)],
            channels=[Channel(platform=Platform.KICK, campaign_id="camp-1", login="oilrats",
                              live=True)],
        )
    )
    store.upsert_account(Platform.KICK, "axiomten", "")
    cfg = Config.load()
    cfg.data["watchlist"] = ["Rustmas 2026"]
    miner = Miner(store, cfg, engine_factory=lambda mode: FakeEngine())
    service = Service(store, cfg, miner, tick_s=3600, refresh_s=3600)
    return service, store


def _start(service):
    server = make_server(service, port=0)
    thread = serve_in_thread(server)
    host, port = server.server_address[:2]
    return server, thread, f"http://{host}:{port}"


def _get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def _post(url: str, payload: bytes) -> tuple[int, str]:
    request = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def _post_headers(url: str, payload: bytes, headers: dict[str, str]) -> tuple[int, str]:
    request = urllib.request.Request(url, data=payload, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_state_endpoint_returns_the_snapshot():
    service, store = _fixtures()
    service.tick()
    server, _thread, base = _start(service)
    try:
        status, body = _get(base + "/api/state")
        assert status == 200, status
        data = json.loads(body)
        assert data["ok"] is True
        assert {"accounts", "miners", "campaigns", "decisions", "settings", "auth"} <= set(data["state"])
        assert data["state"]["campaigns"][0]["name"] == "Rustmas 2026"
    finally:
        server.shutdown()
        store.close()


def test_index_serves_the_page():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    try:
        status, html = _get(base + "/")
        assert status == 200
        assert html.lstrip().lower().startswith("<!doctype html>"), html[:40]
        assert 'id="prompt"' not in html, "the command prompt is gone; the UI is click-driven"
        assert "<textarea" not in html, "no command bar"
        for section in ("mine", "inventory", "accounts", "log", "settings"):
            assert f'data-go="{section}"' in html, section
            assert f'id="section-{section}"' in html, section
        for action in ("refresh", "save-settings", "quit"):
            assert f'data-act="{action}"' in html, action
        for action in ("watch", "unwatch", "unpin", "claim", "sign_in", "sign_out"):
            assert f'data-act="{action}"' in APP_JS, action  # rendered by the page script
        assert "/api/command" not in html and "/api/command" not in APP_JS
        for pid in ("board-kick", "board-twitch", "search-kick", "search-twitch",
                    "watched-kick", "watched-twitch", "campaigns-kick", "campaigns-twitch",
                    "mine-kick", "mine-twitch"):
            assert f'id="{pid}"' in html, pid
        assert "<select" not in html.split("section-accounts")[0], "Mine has no dropdown"
        assert 'rel="icon"' in html and "/logo.png" in html
        assert 'class="brand-logo"' in html
        req = urllib.request.Request(base + "/logo.png", headers={"Connection": "close"})
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            assert resp.read(4) == b"\x89PNG", "logo route"
        assert 'aria-current="page"' in html
        assert "text-wrap: balance" in STYLES_CSS, "headings should balance"
        assert "tabular-nums" in STYLES_CSS, "numbers should be tabular"
        assert "linear-gradient" not in STYLES_CSS, "no gradients"
        # static assets are served with proper content types
        status, css = _get(base + "/styles.css")
        assert status == 200 and css == STYLES_CSS
        status, js = _get(base + "/app.js")
        assert status == 200 and js == APP_JS
    finally:
        server.shutdown()
        store.close()


def test_page_script_parses():
    """The page script must parse: one syntax error kills every button on the page."""
    import shutil, subprocess, tempfile
    if not shutil.which("node"):
        print("node not available; skipped")
        return
    js = APP_JS
    path = tempfile.mktemp(suffix=".js")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(js)
    try:
        result = subprocess.run(["node", "--check", path], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[:300]
    finally:
        os.unlink(path)


def test_watch_buttons_carry_platform():
    for action in ('data-act="watch"', 'data-act="unwatch"'):
        idx = APP_JS.find(action)
        assert idx != -1, action
        snippet = APP_JS[idx:idx + 260]
        assert "data-platform=" in snippet, f"{action} must send its platform"


def test_claimed_campaign_shows_claimed_not_watch():
    assert "allClaimed" in APP_JS or "claimed" in APP_JS
    js = APP_JS.index("function renderCampaignBrowser")
    body = APP_JS[js:js + 1800]
    assert "claimed" in body, "campaign browser must show a claimed state"
    assert "chip ok" in body, "claimed campaign should render a claimed chip"


def test_board_platform_toggle():
    """Each board carries a Disable/Enable button that flips accounts.<platform>.enabled."""
    assert 'data-act="set-platform"' in APP_JS, "board needs a platform toggle"
    handler = APP_JS[APP_JS.index('button.dataset.act === "set-platform"'):]
    head = handler[:400]
    assert "set-platform" in head and "platform" in head, "toggle must send the platform"
    assert "enabled" not in head.split("act(")[1].split(")")[0], "toggle must not send a stale enabled flag"
    assert 'disabled' in APP_JS, "board should show a disabled state"


def test_rewards_use_live_left_seconds():
    for fn in ("function renderWatchedRewards", "function renderInventory"):
        idx = APP_JS.index(fn)
        body = APP_JS[idx:idx + 2600]
        assert "left_seconds" in body, f"{fn} must render the live countdown"
    assert "fmtCountdown" in APP_JS


def test_connect_required_inventory_shows_link_account():
    js = APP_JS.index("function renderInventory")
    body = APP_JS[js:js + 2400]
    assert "needsConnect" in body
    assert "connectButton" in body
    assert "target=\"_blank\"" in APP_JS
    assert "inventory.linkAccount" in APP_JS
    assert "Link account" in APP_JS
    assert 'startsWith("https://")' in APP_JS


def test_unlinked_campaign_has_link_button():
    helper = APP_JS[APP_JS.index("function connectUrl"):APP_JS.index("function renderWatchedChips")]
    assert 'target="_blank"' in helper and 'rel="noopener"' in helper
    assert "inventory.linkAccount" in helper
    for fn in ("function renderWatchedChips", "function renderCampaignBrowser"):
        idx = APP_JS.index(fn)
        body = APP_JS[idx:idx + 3500]
        assert "connectButton(" in body, f"{fn} needs a Link account button for unlinked campaigns"
    js = APP_JS.index("function renderWatchedRewards")
    assert 'target="_blank"' in APP_JS[js:js + 2000]


def test_diagnostics_live_in_activity_log():
    assert 'id="section-diagnose"' not in PAGE
    assert 'data-go="diagnose"' not in PAGE
    start = PAGE.index('id="section-log"')
    end = PAGE.index("</section>", start)
    log_section = PAGE[start:end]
    for element_id in ("diagnostics-list", "diagnostics-errors", "log"):
        assert f'id="{element_id}"' in log_section, f"{element_id} must move to Activity log"
    assert "diagnostics-browser" not in APP_JS


def test_inventory_filters_to_watched_and_claimed():
    js = APP_JS.index("function renderInventory")
    body = APP_JS[js:js + 1800]
    assert "c.watched" in body, "inventory must use the server-side watched flag"
    assert "r.claimed || r.ready || r.watched" in body, "inventory filter rule"


def test_command_endpoint_is_gone():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    try:
        status, _body = _post(base + "/api/command", json.dumps({"line": "help"}).encode())
        assert status == 404, status
    finally:
        server.shutdown()
        store.close()


def test_bad_json_is_a_400():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    try:
        status, _body = _post(base + "/api/action", b"{not json")
        assert status == 400, status
    finally:
        server.shutdown()
        store.close()


def test_missing_action_is_a_400():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    try:
        status, _body = _post(base + "/api/action", json.dumps({}).encode())
        assert status == 400, status
    finally:
        server.shutdown()
        store.close()


def test_unknown_path_is_404():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    try:
        status, _body = _get(base + "/nope")
        assert status == 404, status
    finally:
        server.shutdown()
        store.close()


def test_server_binds_loopback_only():
    service, store = _fixtures()
    server, _thread, _base = _start(service)
    try:
        assert server.server_address[0] == "127.0.0.1", server.server_address
    finally:
        server.shutdown()
        store.close()


def test_action_endpoint_watches_and_unwatches():
    service, store = _fixtures()
    service.tick()
    server, _thread, base = _start(service)
    result: dict = {}

    def post(payload):
        result["r"] = _post(base + "/api/action", json.dumps(payload).encode())

    try:
        thread = threading.Thread(target=post, args=({"action": "watch", "name": "Sunset Drop"},))
        thread.start()
        time.sleep(0.1)
        service.tick()
        thread.join(5)
        status, body = result["r"]
        assert status == 200, (status, body)
        assert "Sunset Drop" in service.snapshot()["watchlist"]

        thread = threading.Thread(target=post, args=({"action": "unwatch", "name": "Sunset Drop"},))
        thread.start()
        time.sleep(0.1)
        service.tick()
        thread.join(5)
        status, _body = result["r"]
        assert status == 200, status
        assert "Sunset Drop" not in service.snapshot()["watchlist"]
    finally:
        server.shutdown()
        store.close()


def test_action_endpoint_rejects_unknown_actions():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    try:
        status, body = _post(base + "/api/action", json.dumps({"action": "shutdown"}).encode())
        assert status == 400, (status, body)
    finally:
        server.shutdown()
        store.close()


def test_port_in_use_reports_the_port():
    service, store = _fixtures()
    first = make_server(service, port=0)
    port = first.server_address[1]
    try:
        try:
            make_server(service, port=port)
        except OSError as exc:
            assert str(port) in str(exc), str(exc)
        else:
            raise AssertionError("expected OSError for a taken port")
    finally:
        first.server_close()   # never served, so shutdown() would block
        store.close()


def test_launcher_parser_has_defaults():
    from dropdeck.cli import build_parser

    args = build_parser().parse_args([])
    assert args.port == 8787, args.port
    assert args.host == "127.0.0.1", args.host
    assert args.no_browser is False


def test_cli_and_console_text_is_english():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for rel in ("dropdeck/cli.py", "dropdeck/service.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert not any("\u4e00" <= ch <= "\u9fff" for ch in text), f"Chinese text left in {rel}"
    cli_text = (root / "dropdeck/cli.py").read_text(encoding="utf-8")
    assert "SharedBrowser" not in cli_text, "cli still references deleted browser engine"


def test_click_launcher_checks_python_installs_and_runs():
    root = Path(__file__).resolve().parent.parent
    bat = (root / "DropDeck.bat").read_text(encoding="utf-8")
    assert bat.isascii(), "launcher must stay plain ASCII so cmd.exe parses it"
    for phrase in (
        'cd /d "%~dp0"',
        'set "VPY=.venv\\Scripts\\python.exe"',
        'if exist "%VPY%"',
        "sys.version_info >= (3, 11)",
        "py -3",
        "-m venv .venv",
        "import dropdeck, httpx, yaml, websockets, cryptography",
        "pip install --quiet .",
        "-m dropdeck %*",
        "pause",
    ):
        assert phrase in bat, phrase
    assert bat.index('if exist "%VPY%"') < bat.index('set "PYCMD="'), \
        "an existing .venv must work before system Python is required"
    assert not (root / "启动DropDeck.cmd").exists(), "legacy launcher wrapper should be gone"


def test_quit_button_stops_polling_and_attempts_to_close_page():
    handler = APP_JS[APP_JS.index('button.dataset.act === "quit"'):]
    assert "quitApp(" in handler[:400], "quit must use the dedicated quit path"
    assert "async function quitApp" in APP_JS
    for phrase in (
        "function startPolling(",
        "function stopPolling(",
        "function showStopped(",
        "clearInterval(",
        '"action": "quit"',
        "window.close()",
        "quit.stoppedTitle",
        "quit.stoppedBody",
    ):
        assert phrase in APP_JS, phrase
    show = APP_JS[APP_JS.index("function showStopped("):]
    assert "stopPolling();" in show[:1400]
    assert "document.body.innerHTML" in show[:1400]
    for key in ("quit.stopping", "quit.stoppedTitle", "quit.stoppedBody"):
        assert APP_JS.count(f'"{key}":') == 2, f"{key} must exist in en and zh"


def test_action_endpoint_saves_settings():
    service, store = _fixtures()
    service.tick()
    server, _thread, base = _start(service)
    result: dict = {}
    payload = {"action": "settings", "values": {"miner.stall_minutes": 15}}

    def post():
        result["r"] = _post(base + "/api/action", json.dumps(payload).encode())

    try:
        thread = threading.Thread(target=post)
        thread.start()
        time.sleep(0.1)
        service.tick()
        thread.join(5)
        status, body = result["r"]
        assert status == 200, (status, body)
        assert json.loads(body)["ok"] is True
        assert service.snapshot()["settings"]["miner"]["stall_minutes"] == 15
    finally:
        server.shutdown()
        store.close()


def test_action_endpoint_blocks_cross_origin_and_non_json():
    service, store = _fixtures()
    server, _thread, base = _start(service)
    payload = json.dumps({"action": "shutdown"}).encode()
    try:
        status, _body = _post_headers(base + "/api/action", payload,
                                      {"Content-Type": "text/plain"})
        assert status == 415, status
        status, _body = _post_headers(base + "/api/action", payload,
                                      {"Content-Type": "application/json",
                                       "Origin": "https://evil.example"})
        assert status == 403, status
        status, _body = _post_headers(base + "/api/action", payload,
                                      {"Content-Type": "application/json",
                                       "Host": "evil.example"})
        assert status == 403, status
        # A same-origin request still reaches normal action validation (unknown -> 400).
        status, _body = _post_headers(base + "/api/action", payload,
                                      {"Content-Type": "application/json", "Origin": base})
        assert status == 400, status
    finally:
        server.shutdown()
        store.close()


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print("\nALL WEB TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
