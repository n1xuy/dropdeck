# Textual Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the hand-rolled Rich `Live` dashboard with a Textual app that shows signed-in accounts, a real command prompt, and a live `H:MM:SS` clock with per-reward claim progress.

**Architecture:** A `textual.App` composes five widgets (accounts header, watch line, campaigns table, output log, prompt input) and drives the miner with `set_interval` timers instead of a sleep loop. Commands reuse `dropdeck.ui.commands.run_command` unchanged. The existing Rich dashboard remains as `--plain` and as the automatic non-TTY fallback.

**Tech Stack:** Python 3.11+, `textual>=8.2,<9` (new), `rich>=14.2.0` (floor raised), existing `httpx`, `pyyaml`, SQLite.

**Spec:** `docs/superpowers/specs/2026-12-21-textual-dashboard.md`

## Global Constraints

- Python floor: `requires-python = ">=3.11"`. Runtime deps become `httpx>=0.27`, `rich>=14.2.0`, `pyyaml>=6.0`, `textual>=8.2,<9`; optional `playwright>=1.47` stays optional. Add no other dependency.
- The venv has **no `pip`**. Bootstrap it once with `.venv\Scripts\python.exe -m ensurepip --upgrade` before any install, then install with `.venv\Scripts\python.exe -m pip install "textual>=8.2,<9"`.
- Tests are standalone scripts `scripts/selftest_*.py`, run as `.venv\Scripts\python.exe scripts\selftest_<name>.py`, printing `ALL <NAME> TESTS PASSED` and exiting non-zero on failure. No pytest.
- Every test script starts with `sys.path.insert(0, str(Path(__file__).resolve().parent.parent))` and sets `os.environ.setdefault("DROPDECK_HOME", tempfile.mkdtemp())` **before** importing `dropdeck`, so no test touches `%APPDATA%\dropdeck`.
- No network call in any selftest.
- `D:\schpg\dropdeck` is not a git repository. Do not run `git init`. Each task ends with the verification checkpoint.
- Verification checkpoint (end of every task): every offline selftest passes —
  `.venv\Scripts\python.exe scripts\selftest_select.py && ... selftest_miner.py && ... selftest_claim.py && ... selftest_kick_discovery.py && ... selftest_profile_cookies.py && ... selftest_kick_progress.py && ... selftest_accounts.py && ... selftest_commands.py && ... selftest_live_time.py && ... selftest_shell.py`
- TUI tests run headless through `App.run_test()`; never require a real terminal.

## Review Focus

- A terminal narrower or shorter than the layout (e.g. 40x12) must scroll, not raise — the app is composed of separate widgets so each region can scroll; test at 40x12 in Task 4.
- A command handler that raises (bad query, DB error) must print the error into the output log and keep the app alive — test in Task 3.
- Running without any session file, or with an account row but no username, must render `not signed in` / the stored username, never crash or print `None` — test in Task 2.
- The watch clock must stay correct across a channel switch and past one hour (`1:02:03`), and never go negative — tested in Task 1 (format) and Task 3 (switch).
- `drops run` with piped stdout, and `drops run --once`, must not start Textual at all — test the pure `use_tui()` decision in Task 4.

---

### Task 1: Textual dependency and shared duration formatter

**Files:**
- Modify: `pyproject.toml`, `dropdeck/ui/tui.py`
- Create: `dropdeck/ui/format.py`
- Test: `scripts/selftest_live_time.py` (existing, must stay green)

**Interfaces:**
- Consumes: nothing.
- Produces: `dropdeck.ui.format.format_duration(seconds: int) -> str`; `dropdeck.ui.tui.format_duration` remains importable as an alias.

- [ ] **Step 1: Bootstrap pip and install Textual**

Run: `.venv\Scripts\python.exe -m ensurepip --upgrade` then `.venv\Scripts\python.exe -m pip install "textual>=8.2,<9" "rich>=14.2.0"`
Expected: `Successfully installed textual-8.x …` and `.venv\Scripts\python.exe -c "import textual; print(textual.__version__)"` prints an 8.x version.

- [ ] **Step 2: Record the dependency in `pyproject.toml`**

Set `dependencies` to include `"rich>=14.2.0"` and `"textual>=8.2,<9"` alongside the existing `httpx`/`pyyaml` lines.

- [ ] **Step 3: Write the failing test**

`scripts/selftest_live_time.py` already asserts `tui.format_duration(3723) == "1:02:03"`. Add one assertion block that imports the new module directly:

```python
from dropdeck.ui import format as ui_format

def test_format_module_is_the_shared_implementation():
    assert ui_format.format_duration(581) == "9:41"
    assert ui_format.format_duration(-5) == "0:00"
    assert tui.format_duration is ui_format.format_duration
```

- [ ] **Step 4: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_live_time.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'dropdeck.ui.format'`

- [ ] **Step 5: Implement `dropdeck/ui/format.py`**

Move the body of `format_duration` there verbatim. In `dropdeck/ui/tui.py`, delete the local definition and add `from .format import format_duration  # noqa: F401  (re-exported)`.

- [ ] **Step 6: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_live_time.py`
Expected: PASS, `ALL LIVE TIME TESTS PASSED`

- [ ] **Step 7: Verification checkpoint**

Run the Global Constraints checkpoint → all pass.

### Task 2: Account header text

**Files:**
- Modify: `dropdeck/accounts.py`
- Create: `scripts/selftest_account_header.py`

**Interfaces:**
- Consumes: `accounts.account_rows(store: Store) -> list[tuple[str, str]]`, `auth.session_path(platform: Platform) -> Path`, `Config.platform_enabled(platform: str) -> bool`
- Produces:
  - `accounts.session_present(platform: Platform) -> bool`
  - `accounts.header_line(store: Store, cfg: Config) -> str`

- [ ] **Step 1: Write the failing test**

```python
def test_header_names_the_signed_in_account():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, "axiomten", "")
    path = auth.session_path(Platform.KICK)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    line = accounts.header_line(store, Config.load())
    assert "kick = axiomten" in line
    assert "twitch = not signed in" in line

def test_header_without_session_says_not_signed_in():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, "axiomten", "")
    auth.session_path(Platform.KICK).unlink(missing_ok=True)
    line = accounts.header_line(store, Config.load())
    assert "kick = not signed in" in line

def test_header_never_prints_none():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.TWITCH, None, "")
    line = accounts.header_line(store, Config.load())
    assert "None" not in line and "?" not in line
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_account_header.py`
Expected: FAIL — `AttributeError: module 'dropdeck.accounts' has no attribute 'session_present'`

- [ ] **Step 3: Implement**

`session_present` returns `auth.session_path(platform).exists()` (import `from .auth import session_path` inside the function to avoid an import cycle from `auth` → `store`). `header_line` builds `twitch = …  kick = …` in the fixed order `Platform.TWITCH, Platform.KICK`, using `"not signed in"` when `session_present` is false, otherwise `row["display_name"] or "not signed in"`, and appending `" (disabled)"` when `cfg.platform_enabled(label.lower())` is false.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_account_header.py`
Expected: PASS, `ALL ACCOUNT HEADER TESTS PASSED`

- [ ] **Step 5: Verification checkpoint**

Run the Global Constraints checkpoint → all pass.

### Task 3: Textual app with prompt, header, clock and progress

**Files:**
- Create: `dropdeck/ui/app.py`
- Create: `scripts/selftest_tui.py`

**Interfaces:**
- Consumes: `accounts.header_line(store, cfg) -> str`, `commands.run_command(store, cfg, line) -> tuple[bool, Renderable | str]`, `format.format_duration(seconds: int) -> str`, `Miner.tick()`, `Miner.watched_seconds() -> int | None`, `Miner.status`, `Store.campaigns()`, `Campaign.rewards`, `Campaign.ready_rewards`
- Produces:
  - `dropdeck.ui.app.DropDeckApp(App[None])` with
    `__init__(self, store: Store, cfg: Config, miner: Miner, *, tick_s: float = 20.0, refresh_s: float = 120.0, refresh: Callable[[], None] | None = None) -> None`
  - widget ids: `#accounts`, `#watch`, `#campaigns`, `#output`, `#prompt`
  - `DropDeckApp.refresh_view(self) -> None`, `DropDeckApp.tick_miner(self) -> None`

- [ ] **Step 1: Write the failing test**

One async scenario per test, each driven by `asyncio.run` — Textual's `run_test()` must own the event loop for the whole scenario, so a single `App` must never cross loops.

```python
import asyncio
from textual.widgets import DataTable, Input, RichLog, Static

from dropdeck.ui.app import DropDeckApp


def _fixtures(now):
    """Temp store with one KICK campaign (1 reward, 1 live channel), a Config, and a fake-clock Miner."""
    ...
    return store, cfg, miner, campaign, channel


def _output_text(app) -> str:
    return "".join(line.text for line in app.query_one("#output", RichLog).lines)


def test_prompt_runs_a_command_into_the_output_log():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "help"
            await pilot.press("enter")
            await pilot.pause()
            assert "watch <name>" in _output_text(app)
        store.close()
    asyncio.run(scenario())


def test_header_shows_the_account_line():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert "kick = " in str(app.query_one("#accounts", Static).renderable)
        store.close()
    asyncio.run(scenario())


def test_watch_line_shows_seconds_while_watching():
    async def scenario():
        now = [1000.0]
        store, cfg, miner, campaign, channel = _fixtures(now)
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            miner.start_watching(campaign, channel)
            app.refresh_view()
            assert "0:00 this channel" in str(app.query_one("#watch", Static).renderable)
        store.close()
    asyncio.run(scenario())


def test_watch_clock_resets_on_channel_switch():
    async def scenario():
        now = [1000.0]
        store, cfg, miner, campaign, channel = _fixtures(now)
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            miner.start_watching(campaign, channel)
            now[0] = 1100.0
            app.refresh_view()
            assert "1:40 this channel" in str(app.query_one("#watch", Static).renderable)
            miner.stop_watching("switch")
            miner.start_watching(campaign, channel)
            app.refresh_view()
            assert "0:00 this channel" in str(app.query_one("#watch", Static).renderable)
        store.close()
    asyncio.run(scenario())


def test_campaigns_table_lists_rewards():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            assert app.query_one("#campaigns", DataTable).row_count >= 1
        store.close()
    asyncio.run(scenario())


def test_usage_error_goes_to_the_log_not_the_crash():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "channels"
            await pilot.press("enter")
            await pilot.pause()
            assert "usage" in _output_text(app).lower()
        store.close()
    asyncio.run(scenario())


def test_quit_stops_the_app():
    async def scenario():
        store, cfg, miner, _c, _ch = _fixtures([1000.0])
        app = DropDeckApp(store, cfg, miner, tick_s=3600, refresh_s=3600)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.query_one("#prompt", Input).value = "quit"
            await pilot.press("enter")
            await pilot.pause()
        assert not app.is_running
        assert miner.status.state.value == "Idle"
        store.close()
    asyncio.run(scenario())
```

`_fixtures(now)` seeds a temp `Store` with one KICK campaign `Rustmas 2026` (one reward, one live channel), a `Config`, and `Miner(store, cfg, engine_factory=lambda mode: FakeEngine(), clock=lambda: now[0])`; it returns `(store, cfg, miner, campaign, channel)` and the caller keeps the same `now` list to advance the clock.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_tui.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'dropdeck.ui.app'`

- [ ] **Step 3: Implement `dropdeck/ui/app.py`**

`DropDeckApp(App[None])` composes, in order: `Static(id="accounts")`, `Static(id="watch")`, `DataTable(id="campaigns")` with columns `platform, campaign, reward, progress, claimed, left`, `RichLog(id="output", markup=True)`, and `Input(placeholder="command (help)", id="prompt")`. `on_mount` adds the DataTable columns and calls `refresh_view()`, then starts the three intervals. `on_input_submitted` clears the input, calls `commands.run_command`, writes the returned renderable/string to `#output`, and on `keep_running is False` calls `self.exit()` after `miner.stop_watching("quit")`. `refresh_view` sets `#accounts` to `accounts.header_line(...)`, `#watch` to `watching <channel>  <H:MM:SS> this channel` (or `idle - <detail>`), and rewrites the DataTable rows from `store.campaigns()` with one row per reward. `tick_miner` wraps `miner.tick()` in `try/except` and logs the error. Every timer callback ends with `refresh_view()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_tui.py`
Expected: PASS, `ALL TUI TESTS PASSED`

- [ ] **Step 5: Verification checkpoint**

Run the Global Constraints checkpoint → all pass.

### Task 4: Launch the TUI from `drops run`

**Files:**
- Modify: `dropdeck/cli.py`, `dropdeck/ui/app.py`
- Create: `scripts/selftest_tui_launch.py`

**Interfaces:**
- Consumes: `DropDeckApp(store, cfg, miner, tick_s=…, refresh_s=…, refresh=…)`, `tui.run_loop(...)`
- Produces: `dropdeck.ui.app.use_tui(plain: bool, is_tty: bool) -> bool`

- [ ] **Step 1: Write the failing test**

```python
def test_use_tui_requires_a_terminal_and_no_plain_flag():
    assert use_tui(plain=False, is_tty=True) is True
    assert use_tui(plain=True, is_tty=True) is False
    assert use_tui(plain=False, is_tty=False) is False
    assert use_tui(plain=True, is_tty=False) is False

def test_use_tui_is_never_used_for_once():
    assert use_tui(plain=False, is_tty=True, once=True) is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_tui_launch.py`
Expected: FAIL — `ImportError: cannot import name 'use_tui'`

- [ ] **Step 3: Implement `use_tui(plain: bool, is_tty: bool, once: bool = False) -> bool`**

Returns `is_tty and not plain and not once`. In `cmd_run`, when `use_tui(args.plain, sys.stdout.isatty(), args.once)` is true, run `DropDeckApp(...).run()`; otherwise call the existing `tui.run_loop(...)` exactly as today. Add `--plain` to the `run` parser with help text `"use the simple dashboard instead of the TUI"`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_tui_launch.py`
Expected: PASS, `ALL TUI LAUNCH TESTS PASSED`

- [ ] **Step 5: Verify the fallback still works**

Run: `.venv\Scripts\python.exe -m dropdeck.cli run --once` (prints one plain frame) and `printf "status\nquit\n" | .venv\Scripts\python.exe -m dropdeck.cli run --shell` (plain dashboard, exits 0).
Expected: both exit 0; no Textual screen is started when stdout is not a TTY.

- [ ] **Step 6: Verify the TUI at a small size**

Add to `scripts/selftest_tui.py`: `async with app.run_test(size=(40, 12)) as pilot: await pilot.pause(); assert app.query_one("#prompt")`. Run it.
Expected: PASS — no exception at 40x12.

- [ ] **Step 7: Verification checkpoint**

Run the Global Constraints checkpoint → all pass, then smoke-test the real app:
`.venv\Scripts\python.exe -m dropdeck.cli run` → header shows `kick = …`, clock ticks, `help` and `games` print, `quit` exits 0.
