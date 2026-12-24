<p align="center"><img src="dropdeck/web/static/logo.png" alt="DropDeck" width="180"></p>

# DropDeck

A local web dashboard for farming Twitch and Kick drop campaigns: sign in, pick the
campaigns you want, and a headless Chrome player keeps the watch time ticking.

## Install (first time)

Requirements: Windows, Python 3.11+ (tick "Add python.exe to PATH" when installing),
and Google Chrome or Microsoft Edge.

```cmd
git clone https://github.com/n1xuy/dropdeck.git
cd dropdeck
install.cmd
```

`install.cmd` creates the virtualenv, installs the dependencies and puts `drops` on
your PATH (shim in `%LOCALAPPDATA%\DropDeck\bin` — it does not touch your system
Python). Open a **new** terminal afterwards. Re-run it if you move the folder.

Manual alternative: `python -m venv .venv && .venv\Scripts\pip install .`

## Run

```cmd
.venv\Scripts\drops
```

(or `python -m dropdeck` — same thing). That starts the dashboard on
<http://127.0.0.1:8787/>, opens it in your browser, and runs the miner in the same
process. Stop it with the **Quit DropDeck** button in the page (asks for confirmation),
or Ctrl+C in the console. Either way every browser it opened is closed.

Options: `--port 8788`, `--no-browser`, `--host 127.0.0.1`.

## Using the dashboard

- **Mine** — what is being watched right now (live `H:MM:SS` clock), every campaign with
  a **Watch / Unwatch** button, and the watched rewards with progress, `claimed` and time
  left.
- **Inventory** — your claimed rewards plus the campaigns you are watching; ready
  rewards get a **Claim** button.
- **Accounts** — Twitch / Kick sign-in status with **Sign in** / **Sign out**. Sign in
  opens a normal browser window on a DropDeck-owned profile; finish the login there and
  leave the window open until the page says the session was saved. Never uses your daily
  profile or types credentials for you.
- **Log** — the miner's decision trail (channel selection, offline skips, cooldowns,
  engine restarts, refreshes).
- **Settings** — engine, platform toggles, miner tick / refresh intervals, stall
  minutes, warm-up, restart attempts, bot-check backoff and unhealthy-tick threshold.
  Saved to `%APPDATA%\dropdeck\config.yaml` and applied live.

## How it works

- **Watching** runs a pure-Python engine by default (`engine: auto`): Twitch is earned by
  polling the stream playlist and HEADing new media segments, Kick through Kick's viewer
  WebSocket watch events. No browser process is started for mining (Chrome is only used
  for sign-in and the occasional Twitch integrity token). The old headless-Chrome engine
  is still selectable as `engine: browser` in Settings.
- **Selection** only considers watched campaigns, filters out offline channels, verifies
  liveness again at pick time, scores live channels, and escalates cooldowns per channel
  (3 → 10 → 30 → 60 → 180 min). The last successful channel gets a preference bonus.
- **Engine failures** are retried twice (each with a fresh engine) before the channel is
  penalised; a bot-verification page backs off without blaming the streamer.
- **Progress** comes from the platform's own endpoint (Kick `/drops/progress`, Twitch
  `Inventory`), so server truth wins over local bookkeeping.

## State

```
%APPDATA%\dropdeck\
  config.yaml              watchlist, policies, engine, miner timings
  dropdeck.db              campaigns, rewards, channels, cooldowns, sessions, decisions, http_audit
  sessions\<platform>.json cookies + Twitch GQL hashes/headers
  browser\                 DropDeck-owned Chrome profiles
```

## Layout

```
dropdeck/
  cli.py, __main__.py    launcher (`python -m dropdeck`)
  service.py             single-threaded tick: actions, miner, refresh, snapshot cache
  actions.py             watch / unwatch / refresh / claim / settings / sign_in / sign_out
  auth_flow.py           background sign-in job for the web buttons
  state.py               plain-dict snapshot the page reads
  format.py              H:MM:SS / days duration formatting
  clients/               twitch.py (GQL), kick.py (REST)
  discover.py            platforms -> store, eligibility
  select.py              scoring, cooldowns, pins
  miner.py               state machine (IDLE/SELECTING/WATCHING)
  engine.py              BrowserEngine (headless Chrome) + HttpEngine placeholder
  live.py                liveness checks
  claim.py               consent-aware claiming
  web/server.py          loopback HTTP: GET /, /api/state, POST /api/action
  web/page.py            single HTML page (no build step)
scripts/                 offline self-tests + diagnostics
```

## Tests

```cmd
.venv\Scripts\python.exe scripts\selftest_select.py
.venv\Scripts\python.exe scripts\selftest_miner.py
.venv\Scripts\python.exe scripts\selftest_claim.py
.venv\Scripts\python.exe scripts\selftest_kick_discovery.py
.venv\Scripts\python.exe scripts\selftest_kick_progress.py
.venv\Scripts\python.exe scripts\selftest_profile_cookies.py
.venv\Scripts\python.exe scripts\selftest_accounts.py
.venv\Scripts\python.exe scripts\selftest_live_time.py
.venv\Scripts\python.exe scripts\selftest_state.py
.venv\Scripts\python.exe scripts\selftest_actions.py
.venv\Scripts\python.exe scripts\selftest_service.py
.venv\Scripts\python.exe scripts\selftest_web.py
```

Automated viewing is a grey area on both platforms. Personal use, your account, your call.
