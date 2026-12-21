# Run Shell, Account Identity, Live Watch Clock — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give `drops run` a typed-command shell, show second-resolution watch time, and record the signed-in username per platform.

**Architecture:** Rendering for every report moves out of `cli.py` into `dropdeck/ui/commands.py` so the CLI and the new run-shell share one implementation. A daemon thread reads stdin into a queue that the existing Rich render loop drains once per tick. Usernames are resolved by each client (`whoami()`) during `refresh` and stored in the existing `accounts.display_name` column.

**Tech Stack:** Python 3.11+, `rich` (Live, Table, Panel), `httpx`, SQLite. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-21-run-shell-and-identity.md`

## Global Constraints

- Python floor: `requires-python = ">=3.11"`; runtime deps stay `httpx>=0.27`, `rich>=13.7`, `pyyaml>=6.0`; optional `playwright>=1.47`. Add no new dependency.
- Tests are standalone scripts under `scripts/`, named `selftest_*.py`, run as `.venv\Scripts\python.exe scripts\selftest_<name>.py`, exiting non-zero on failure and printing `ALL <NAME> TESTS PASSED` on success. Do not introduce a pytest suite.
- Every script starts with `sys.path.insert(0, str(Path(__file__).resolve().parent.parent))` like the existing selftests.
- `D:\schpg\dropdeck` is **not a git repository**. Do not run `git init`. Each task ends with the verification checkpoint instead of a commit.
- Verification checkpoint (end of every task): run every offline selftest and require all to pass —
  `.venv\Scripts\python.exe scripts\selftest_select.py && .venv\Scripts\python.exe scripts\selftest_miner.py && .venv\Scripts\python.exe scripts\selftest_claim.py && .venv\Scripts\python.exe scripts\selftest_kick_discovery.py && .venv\Scripts\python.exe scripts\selftest_profile_cookies.py && .venv\Scripts\python.exe scripts\selftest_kick_progress.py`
- Never write to `%APPDATA%\dropdeck` from a test: use `Store(Path(tempfile.mkdtemp()) / "test.db")` or a temp `DROPDECK_HOME`.
- No network call in any selftest.

## Review Focus

- Typing a command with surrounding whitespace or different case (`  Games  `) must work — `parse_command` lowercases the verb and strips the line; test in Task 2.
- `channels`, `why`, `watch` typed with no argument, or with a query matching nothing, must print a usage/miss message and keep running — never a traceback; test in Task 2.
- stdin that is closed, empty, or not a TTY must not raise and must not busy-loop — the reader returns `None` forever once the stream ends; test in Task 4.
- A username lookup that fails (expired session, HTTP 403, offline) must leave that account showing `?` and must not fail `refresh`; test in Task 1.
- Elapsed time must stay sane for very long sessions and clock skew — never negative, hours included past 60 minutes; test in Task 3.

---

### Task 1: Account identity

**Files:**
- Create: `dropdeck/accounts.py`
- Create: `scripts/selftest_accounts.py`
- Modify: `dropdeck/clients/kick.py`, `dropdeck/clients/twitch.py`, `dropdeck/discover.py`, `dropdeck/cli.py`

**Interfaces:**
- Consumes: `Store.upsert_account(platform: Platform, display_name: str | None, session_path: str) -> None`, `Store.accounts() -> list[sqlite3.Row]`, `KickClient._get(url: str) -> Any`, `TwitchClient.dashboard() -> tuple[dict, dict]`.
- Produces:
  - `accounts.kick_username(payload: dict[str, Any]) -> str | None`
  - `accounts.twitch_username(user: dict[str, Any]) -> str | None`
  - `accounts.account_rows(store: Store) -> list[tuple[str, str]]` — `(platform label, username or "?")`
  - `KickClient.whoami(self) -> str | None`
  - `TwitchClient.whoami(self) -> str | None`

- [ ] **Step 1: Write the failing test**

```python
def test_kick_username_reads_identity():
    assert accounts.kick_username({"data": {"identity": {"username": "axiomten"}}}) == "axiomten"

def test_kick_username_missing_is_none():
    assert accounts.kick_username({"data": {"unavailable": []}}) is None
    assert accounts.kick_username({}) is None

def test_twitch_username():
    assert accounts.twitch_username({"login": "ace"}) == "ace"
    assert accounts.twitch_username({}) is None

def test_account_rows_use_question_mark_when_unknown():
    store = Store(Path(tempfile.mkdtemp()) / "t.db")
    store.upsert_account(Platform.KICK, None, "")
    assert accounts.account_rows(store) == [("Kick", "?")]

def test_whoami_swallows_lookup_failure():
    client = KickClient.__new__(KickClient)          # skip __init__ (no session needed)
    client._get = lambda url: (_ for _ in ()).throw(RuntimeError("403"))
    assert client.whoami() is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_accounts.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'dropdeck.accounts'`

- [ ] **Step 3: Implement `dropdeck/accounts.py`**

`kick_username` reads `payload["data"]["identity"]["username"]`; `twitch_username` reads `user["login"]`; each returns `None` for a missing/ blank path. `account_rows` iterates `store.accounts()` and returns `(Platform(row["platform"]).label, row["display_name"] or "?")`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_accounts.py`
Expected: PASS, prints `ALL ACCOUNTS TESTS PASSED`

- [ ] **Step 5: Add `whoami()` to both clients**

`KickClient.whoami` GETs `https://web.kick.com/api/v1/user` through `self._get` inside `try/except Exception: return None`, then returns `accounts.kick_username(payload)`. `TwitchClient.whoami` applies the same `try/except Exception: return None` around `dashboard()`.
`TwitchClient.whoami` calls `self.dashboard()` when `self.login` is `None`, then returns `self.login`.

- [ ] **Step 6: Record the username during refresh**

In `dropdeck/discover.py` `refresh()`, the Kick branch calls `store.upsert_account(Platform.KICK, client.whoami(), "")`; the Twitch branch passes `client.whoami()` instead of `client.login`. Both wrapped so a `None` username still updates the row.

- [ ] **Step 7: Show it in `drops status`**

In `dropdeck/cli.py` `cmd_status`, replace the per-account loop with `for label, name in accounts.account_rows(store): state = "enabled" if cfg.platform_enabled(label.lower()) else "disabled"; table.add_row(f"account {label.lower()}", f"{name}  [{state}]")`. This keeps the existing enabled/disabled marker without a wider tuple.

- [ ] **Step 8: Run test + verification checkpoint**

Run: `.venv\Scripts\python.exe scripts\selftest_accounts.py` → PASS, then the Global Constraints checkpoint → all pass.

### Task 2: Shared command renderers

**Files:**
- Create: `dropdeck/ui/commands.py`
- Create: `scripts/selftest_commands.py`
- Modify: `dropdeck/cli.py`

**Interfaces:**
- Consumes: `accounts.account_rows`, `Store.campaigns()`, `Store.decisions(limit)`, `Store.cooldown_until(platform, login)`, `Config.is_watched/watchlist/policy_for/engine`, `select.choose/rank/last_mined`, `claim.pending_actions`, `discover.refresh()`
- Produces:
  - `parse_command(line: str) -> tuple[str, list[str]]`
  - `run_command(store: Store, cfg: Config, line: str) -> tuple[bool, Renderable | str]` — `(keep_running, output)`
  - `HELP_TEXT: str`
  - `status_panel(store, cfg) -> Renderable` (the status Table plus the recent-decisions Table, as a `Group`), `games_table(store, cfg) -> Table`, `plan_table(store, cfg) -> Renderable`, `log_table(store, limit: int = 20) -> Table`, `channels_table(store, query: str) -> Renderable`, `why_text(store, query: str) -> Renderable`, `accounts_panel(store) -> Table`

- [ ] **Step 1: Write the failing test**

```python
def test_parse_command_normalises():
    assert commands.parse_command("  Games  ") == ("games", [])
    assert commands.parse_command("channels rust") == ("channels", ["rust"])
    assert commands.parse_command("") == ("", [])

def test_quit_stops_the_loop():
    keep, _out = commands.run_command(store, cfg, "quit")
    assert keep is False

def test_unknown_command_keeps_running():
    keep, out = commands.run_command(store, cfg, "nonsense")
    assert keep is True and "unknown" in str(out).lower()

def test_missing_argument_is_a_usage_message():
    keep, out = commands.run_command(store, cfg, "channels")
    assert keep is True and "usage" in str(out).lower()

def test_watch_adds_to_watchlist():
    commands.run_command(store, cfg, "watch Rustmas 2026")
    assert cfg.is_watched("Rustmas 2026")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_commands.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'dropdeck.ui.commands'`

- [ ] **Step 3: Implement `dropdeck/ui/commands.py`**

Move the table/text bodies from `dropdeck/cli.py` (`cmd_status`, `cmd_games`, `cmd_plan`, `cmd_log`, `cmd_channels`, `cmd_why`) into the renderers listed above, unchanged in content. `parse_command` returns `("", [])` for a blank line, lowercases the verb, and keeps the rest as a single joined argument for multi-word campaign names. `run_command` dispatches through a `dict[str, Callable]`; `quit`/`exit`/`q` return `(False, "bye")`; an empty line returns `(True, "")`; an unknown verb returns `(True, "unknown command …")`; `channels`/`why`/`watch`/`unwatch` with no argument return a `"usage: …"` string; `watch`/`unwatch` mutate `cfg.data["watchlist"]` and call `cfg.save()`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_commands.py`
Expected: PASS, prints `ALL COMMANDS TESTS PASSED`

- [ ] **Step 5: Make `cli.py` delegate**

Each `cmd_*` becomes: build `store`/`cfg`, `console.print(<renderer>(...))`, `store.close()`, `return 0`. Keep `cmd_config`, `cmd_watch`, `cmd_run`, `cmd_auth`, `cmd_init`, `cmd_refresh` behaviour as-is.

- [ ] **Step 6: Verify the CLI still renders**

Run: `.venv\Scripts\python.exe -m dropdeck.cli status && .venv\Scripts\python.exe -m dropdeck.cli games && .venv\Scripts\python.exe -m dropdeck.cli plan`
Expected: the same three tables as before the refactor, with the account row now showing the username.

- [ ] **Step 7: Verification checkpoint**

Run the Global Constraints checkpoint → all pass.

### Task 3: Live watch clock

**Files:**
- Modify: `dropdeck/miner.py`, `dropdeck/ui/tui.py`
- Create: `scripts/selftest_live_time.py`

**Interfaces:**
- Consumes: `Miner.clock: Callable[[], float]`, `Miner.status: Status`, `Miner.start_watching(campaign, channel)`
- Produces:
  - `Status.watching_since: float | None = None`
  - `Miner.watched_seconds(self) -> int | None`
  - `dropdeck.ui.tui.format_duration(seconds: int) -> str`

- [ ] **Step 1: Write the failing test**

```python
def test_watched_seconds_tracks_clock():
    miner.start_watching(campaign, channel)          # clock() == 1000.0
    now[0] = 1252.0
    assert miner.watched_seconds() == 252

def test_watched_seconds_is_none_when_idle():
    assert Miner(store, cfg, clock=lambda: 5.0).watched_seconds() is None

def test_watched_seconds_never_negative():
    miner.start_watching(campaign, channel)
    now[0] = 900.0                                   # clock moved backwards
    assert miner.watched_seconds() == 0

def test_format_duration():
    assert tui.format_duration(7) == "0:07"
    assert tui.format_duration(581) == "9:41"
    assert tui.format_duration(3723) == "1:02:03"
```

`now` is a one-element list the test mutates; the miner is built with `clock=lambda: now[0]` and `engine_factory=lambda mode: FakeEngine()` (`FakeEngine` with `name="fake"`, no-op `start/stop`, `healthy()` returning `True`). Seed `campaign`/`channel` and the temp `store` exactly as `scripts/selftest_miner.py` already does.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_live_time.py`
Expected: FAIL — `TypeError`/`AttributeError` on `watched_seconds` / `format_duration`

- [ ] **Step 3: Implement**

`Status` gains `watching_since: float | None = None`, set in `start_watching` to `self.clock()` via the `Status(...)` constructor. `Miner.watched_seconds` returns `None` unless `state is State.WATCHING` and `watching_since is not None`, else `max(0, int(self.clock() - watching_since))`. `tui.format_duration` returns `f"{m}:{s:02d}"` below an hour and `f"{h}:{m:02d}:{s:02d}"` at or above it.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_live_time.py`
Expected: PASS, prints `ALL LIVE TIME TESTS PASSED`

- [ ] **Step 5: Show it in the watch panel**

In `dropdeck/ui/tui.py` `_watching_panel`, when `miner.status.state is State.WATCHING`, append `f"{format_duration(seconds)} this channel"` where `seconds = miner.watched_seconds() or 0`, keeping the existing campaign and total-minutes text.

- [ ] **Step 6: Verify one frame**

Run: `.venv\Scripts\python.exe -m dropdeck.cli run --once`
Expected: the "now" panel renders without error (it may read `idle - …` when nothing is selected).

- [ ] **Step 7: Verification checkpoint**

Run the Global Constraints checkpoint → all pass.

### Task 4: Interactive shell in the run loop

**Files:**
- Create: `dropdeck/ui/shell.py`
- Create: `scripts/selftest_shell.py`
- Modify: `dropdeck/ui/tui.py`, `dropdeck/cli.py`

**Interfaces:**
- Consumes: `commands.run_command(store, cfg, line) -> tuple[bool, Renderable | str]`, `commands.HELP_TEXT`, `tui.run_loop(store, cfg, miner, refresh, tick_s, refresh_s, once)`
- Produces:
  - `shell.LineReader(stream: TextIO)` with `start() -> None`, `poll() -> str | None`, `stop() -> None`
  - `tui.run_loop(..., shell: bool = False, reader: shell.LineReader | None = None)`

- [ ] **Step 1: Write the failing test**

```python
def test_reader_yields_lines_then_none():
    reader = shell.LineReader(io.StringIO("games\nquit\n"))
    reader.start()
    time.sleep(0.05)
    assert reader.poll() == "games"
    assert reader.poll() == "quit"
    assert reader.poll() is None
    reader.stop()

def test_reader_on_empty_stream_never_raises():
    reader = shell.LineReader(io.StringIO(""))
    reader.start()
    time.sleep(0.05)
    assert reader.poll() is None
    reader.stop()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe scripts\selftest_shell.py`
Expected: FAIL — `ModuleNotFoundError: No module named 'dropdeck.ui.shell'`

- [ ] **Step 3: Implement `dropdeck/ui/shell.py`**

A daemon `threading.Thread` loops `self._stream.readline()`, pushing each non-empty stripped line into a `queue.Queue`, and exits on empty string (EOF). `poll()` returns `self._queue.get_nowait()` or `None` on `queue.Empty`. `stop()` sets the stop flag and closes the stream, ignoring errors.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe scripts\selftest_shell.py`
Expected: PASS, prints `ALL SHELL TESTS PASSED`

- [ ] **Step 5: Wire the shell into `run_loop`**

`run_loop` gains `shell: bool = False, reader=None`; when `shell` is true it creates/`start()`s a reader before the `while True`. Each iteration, before `miner.tick()`, drain `reader.poll()` in a `while` loop (bounded to 10 commands per tick): `keep, output = commands.run_command(store, cfg, line)`; print non-empty `output` with `live.console.print(output)`; when `keep` is false, call `miner.stop_watching("quit")` and `return`. In the `finally`/`except KeyboardInterrupt` path call `reader.stop()`.

- [ ] **Step 6: Add the `--no-shell` flag**

In `dropdeck/cli.py` `cmd_run`, add `p_run.add_argument("--no-shell", action="store_true")` where `p_run` is defined in `build_parser`, and pass `shell=not args.no_shell and sys.stdin.isatty()` into `tui.run_loop`.

- [ ] **Step 7: Verify interactively**

Run: `.venv\Scripts\python.exe -m dropdeck.cli run`, type `help`, `plan`, `games`, then `quit`.
Expected: each command's output appears above the dashboard, mining continues between commands, `quit` returns to the prompt.

- [ ] **Step 8: Verification checkpoint**

Run the Global Constraints checkpoint → all pass.
