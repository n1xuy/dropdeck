# DropDeck

A transparent Twitch/Kick drops controller: HTTP-first, scriptable, with a CLI dashboard.
Built from scratch — it owes nothing to the C# StreamDropCollector except knowledge of the protocol.

## Quick start

```cmd
cd D:\schpg\dropdeck
.venv\Scripts\python.exe -m dropdeck.cli init
.venv\Scripts\python.exe -m dropdeck.cli auth twitch      :: opens Chrome; sign in; it attaches via devtools
.venv\Scripts\python.exe -m dropdeck.cli auth kick
.venv\Scripts\python.exe -m dropdeck.cli refresh          :: pull campaigns + channels
.venv\Scripts\python.exe -m dropdeck.cli games            :: what's on offer
.venv\Scripts\python.exe -m dropdeck.cli watch "Rustmas 2026"
.venv\Scripts\python.exe -m dropdeck.cli plan             :: dry run: channel, reward, calls
.venv\Scripts\python.exe -m dropdeck.cli run              :: live dashboard + miner
```

`auth` opens a normal Chrome window on a profile DropDeck owns, then attaches over the devtools port
to read cookies and capture GQL hashes — Playwright never launches or drives that window. Alternatives:
`--import` (adopt a WebView2 profile's cookies) and `--chrome` (Playwright-owned window).

## Commands

| Command | Purpose |
|---|---|
| `init` | create config + database under `%APPDATA%\dropdeck` |
| `status` | accounts, engine, watchlist, row counts, recent decisions |
| `config [--set key=value]` | show/edit the YAML config |
| `watch <name> [--remove]` | add/remove a campaign (or game) from the watchlist |
| `refresh` | fetch campaigns, rewards, channels, eligibility from the platforms |
| `games` | campaign table: reward, progress bar, minutes left, hours remaining |
| `channels <query>` | every known channel with live state, viewers, category, rejection reason |
| `why <query>` | rule-by-rule explanation of a campaign's state |
| `plan` | dry run: chosen channel + score breakdown + claims + the exact HTTP call |
| `claim [query] [--reward ID] [--yes]` | claim under policy (auto / ask / never) |
| `log --tail N` | decision audit trail |
| `run [--once] [--tick N] [--refresh N]` | TUI dashboard + miner loop |

## How it decides

- Only campaigns on the watchlist are touched. Everything else is listed, never acted on.
- A channel is eligible if it is live, in the campaign's category, and not in cooldown.
- Cooldowns escalate per channel: 3 → 10 → 30 → 60 → 180 minutes. A flapping streamer cannot
  eat the cycle.
- Claims obey the policy: `auto` sends, `ask` records a pending row, `never` refuses.
- The platform's own progress endpoint always wins over local bookkeeping.

## Engines

`config.yaml → engine: auto | http | browser`

- **browser** — one hidden Chromium at 160p, muted, killed on idle. The proven path.
- **http** — no browser at all. Not validated yet: `scripts/spike_p0.py` must show that minutes
  accrue without a decoded video before this is trusted.
- **auto** — try http, fall back to browser, log which fired.

## State

```
%APPDATA%\dropdeck\
  config.yaml              watchlist, per-campaign policy, engine, miner timings
  dropdeck.db              campaigns, rewards, channels, cooldowns, sessions, decisions, http_audit
  sessions\<platform>.json cookies + GQL hashes/headers captured at login
  browser\<platform>\      our own Chrome profile (never your daily one)
  logs\
```

The old C# collector's folders are never read or written.

## Layout

```
dropdeck/
  paths.py      filesystem layout
  models.py     Campaign / Reward / Channel
  store.py      SQLite schema + queries
  config.py     YAML config + policy lookup
  auth.py       login, browser resolution, hash/header capture
  clients/      twitch.py (GQL), kick.py (REST)
  discover.py   platforms -> store, eligibility
  select.py     scoring, cooldowns, pins
  miner.py      state machine (IDLE/SELECTING/WATCHING)
  engine.py     BrowserEngine / HttpEngine
  live.py       liveness (offline vs unknown)
  progress.py   server reconciliation
  claim.py      consent-aware claiming
  ui/tui.py     Rich dashboard
scripts/        self-tests, demos, phase-0 probe, diagnostics
```

## Testing without a login

```cmd
.venv\Scripts\python.exe scripts\selftest_select.py
.venv\Scripts\python.exe scripts\selftest_miner.py
.venv\Scripts\python.exe scripts\selftest_claim.py
.venv\Scripts\python.exe scripts\demo_dashboard.py
.venv\Scripts\python.exe scripts\demo_plan.py
```

## Status

Built and verified offline: discovery clients, selection/cooldown engine, miner state machine,
progress reconciliation, claim consent, dashboard, dry-run planner, phase-0 probe.

Blocked on one thing only: a browser sign-in per platform.

```cmd
.venv\Scripts\python.exe -m dropdeck.cli auth twitch
.venv\Scripts\python.exe -m dropdeck.cli auth kick
```

Then: `refresh` → `games` → `channels <q>` → `plan` → `run`, and finally
`scripts\spike_p0.py observe --campaign "<name>" --minutes 12` for the watch-credit answer.

Note: reusing your everyday Chrome profile is not possible — Chrome refuses to launch on its live
profile directory, and App-Bound Encryption makes copied cookies undecryptable (both verified).

Automated viewing is a grey area on both platforms. Personal use, your account, your call.
