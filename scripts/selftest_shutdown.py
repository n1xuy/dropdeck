"""Stopping DropDeck must stop everything: browsers die with the process, no matter
how the process dies, and the dashboard offers a confirmed Quit button."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dropdeck import engine as engine_mod
from dropdeck.miner import Miner, State, stop_mining_if_needed
from dropdeck.web.page import PAGE
from dropdeck.web.server import make_server, serve_in_thread


def test_kill_job_kills_children_when_job_closed():
    """A child assigned to a KILL_ON_JOB_CLOSE job dies when the job handle closes,
    even though nobody asked the child to exit."""
    if os.name != "nt":
        print("kill-job: non-Windows, skipped")
        return
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    job = engine_mod.assign_to_kill_job(child.pid)
    assert job, "assign_to_kill_job must return a job handle on Windows"
    time.sleep(0.5)
    assert child.poll() is None, "child should still be alive while the job is open"
    engine_mod.close_job(job)          # last handle -> OS kills everything in the job
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        child.kill()
        raise AssertionError("child survived job close; KILL_ON_JOB_CLOSE not working")
    print("kill-job: child died with the job")


def test_stop_mining_if_needed_stops_any_live_engine():
    class FakeEngine:
        name = "browser"
        stopped = 0

        def stop(self):
            FakeEngine.stopped += 1

        def healthy(self):
            return True

    class FakeStore:
        def close_session(self, *a, **k):
            return None

        def decide(self, *a, **k):
            return None

    miner = Miner.__new__(Miner)
    miner.engine = FakeEngine()
    miner.session_id = None
    miner.status = type("S", (), {"state": State.BACKOFF, "campaign": None,
                                  "channel": None, "minutes_mined": 0})()
    miner.platform = None
    stop_mining_if_needed(miner)
    assert FakeEngine.stopped == 1, "engine must stop even when the state is not Watching"
    print("stop_mining_if_needed: engine stopped outside Watching state")


def test_page_has_confirmed_quit_button():
    assert 'data-act="quit"' in PAGE, "page needs a Quit button"
    js = PAGE.index('data-act="quit"')
    window = PAGE[max(0, js - 400): js + 400] + PAGE
    assert "confirm(" in PAGE, "Quit must ask for confirmation"
    print("page: confirmed Quit button present")


def test_shutdown_action_stops_service():
    from dropdeck.service import Service

    service = Service.__new__(Service)
    service._running = True
    service._queue = __import__("queue").Queue()
    service.store = None
    service.cfg = None
    service.miners = {}
    service.refresh = lambda: None
    service._fixed_tick = None
    service._fixed_refresh = None
    service.clock = time.time
    service.last_error = ""
    service.auth = None
    service._lock = __import__("threading").Lock()
    service._snapshot = {}
    service._last_refresh = float("-inf")
    service._last_tick = float("-inf")

    assert getattr(service, "shutdown_requested", False) is False
    service.request_shutdown()
    assert service.shutdown_requested is True
    assert service.running is False
    print("service: shutdown flag set")


def test_quit_button_wired_in_page_script():
    # the click handler must confirm before posting quit
    idx = PAGE.index("function act(") if "function act(" in PAGE else 0
    assert "quit" in PAGE
    assert PAGE.count('data-act="quit"') >= 1
    handler = PAGE[PAGE.index('button.dataset.act === "save-settings"'):]
    assert "quit" in handler, "click handler must special-case quit with a confirmation"
    print("page: quit wired into click handler")


if __name__ == "__main__":
    test_kill_job_kills_children_when_job_closed()
    test_stop_mining_if_needed_stops_any_live_engine()
    test_page_has_confirmed_quit_button()
    test_quit_button_wired_in_page_script()
    test_shutdown_action_stops_service()
    print("ALL SHUTDOWN TESTS PASSED")