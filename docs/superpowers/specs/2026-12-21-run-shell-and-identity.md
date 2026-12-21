# Run-mode shell, account identity, live watch clock — design

Status: approved for planning (2026-12-21). Implements four follow-ups raised after the
first successful live mining session.

## Problem

`drops run` shows a dashboard but gives no way to ask questions while it runs. To see
campaigns, the plan, or the log the user must Ctrl+C, run another `drops …` command, and
start again.

Three smaller issues from the same session:

- Watch time is only visible in whole minutes pulled from the server, which refreshes
  roughly every two minutes; the display looks frozen and unreliable.
- `drops status` shows `account kick | ?` because `discover.refresh()` never records the
  signed-in username for Kick (Twitch records it, Kick does not).
- Autoclaim did not fire. Explicitly deferred — out of scope for this design.

## Requirements

- R1: While `drops run` is active, the user can type commands and see their output without
  leaving the dashboard.
- R2: Watch time is displayed live at second resolution, alongside the server's minutes.
- R3: The signed-in username is shown for every platform (`twitch = ace`, `kick = axiomten`),
  in `drops status` and in the run dashboard.
- R4: Autoclaim is out of scope.

## Decisions

- **Shell command set mirrors the CLI**: `status`, `games`, `plan`, `log`, `channels`, `why`,
  `watch`, `unwatch`, `accounts`, `refresh`, `help`, `quit`. Anything not listed prints help.
- **One source of truth for rendering**: the table/text builders move out of `cli.py` into
  `dropdeck/ui/commands.py`; both `drops <cmd>` and the run shell call them. `cli.py` keeps
  only argument parsing plus a print.
- **Shell is opt-out, not opt-in**: enabled when stdin is a TTY, disabled with `--no-shell`,
  and automatically off when stdin is not a TTY (piped/backgrounded) so it can never spin.
- **Input is read on a daemon thread** with a queue; the render loop drains it once per tick.
  No new dependency; no `curses`, no async.
- **Kick username** comes from `GET https://web.kick.com/api/v1/user` →
  `data.identity.username` (verified live: returns `axiomten`). Twitch username comes from
  the existing `ViewerDropsDashboard` `currentUser.login`.
- **Live clock is elapsed watch time for the current channel**, measured with
  `Miner.clock`, not the server number. It resets on every channel switch. No new DB column.
- **Failure is quiet**: a failed username lookup leaves `?`; a failed shell command prints
  the error and the loop continues.

## Non-goals

- Autoclaim repair (R4), multi-account, history charts, command history/arrow keys,
  tab completion, or editing config beyond the watchlist.

## Acceptance

- `drops run` shows `>` prompt; typing `plan` prints the plan above the live dashboard and
  mining continues; `quit` exits cleanly.
- The watch panel shows `watching oilrats 4m 12s` and the seconds advance every tick.
- `drops status` shows `account kick | axiomten` and `account twitch | <login>`.
- All existing `scripts/selftest_*.py` still pass.
