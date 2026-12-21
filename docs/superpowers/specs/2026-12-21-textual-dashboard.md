# Textual dashboard for `drops run` — design

Status: approved for planning (2026-12-21). Replaces the hand-rolled Rich `Live` dashboard
as the default `drops run` surface.

## Problem

The current dashboard is a Rich `Live` region that redraws a `Group` on a sleep loop, with a
daemon thread reading stdin and printing responses above it. That works, but it is fragile:
the command prompt is not a real widget (no cursor, no editing, typed text interleaves with
redraws), the layout reflows badly on narrow terminals, and there is no focus or key handling.
Every UI bug so far has come from this arrangement rather than from the mining logic.

## Requirements

- R1: The header shows each platform's signed-in username, and distinguishes "signed in" from
  "not signed in" — never a bare `?`.
- R2: A real prompt bar accepts commands, with editing, history-free but cursor-correct, and
  dispatches them through the existing `ui.commands.run_command`.
- R3: A live dashboard shows per-campaign, per-reward claim progress and elapsed watch time as
  `H:MM:SS` (seconds always visible).

## Decisions

- **Use Textual 8.2.x.** It is the Rich authors' widget toolkit, shares the existing Rich
  renderables (`ui.commands` already returns them), and replaces both the redraw loop and the
  stdin thread with an `Input` widget and `set_interval` timers. This is the one new runtime
  dependency; `rich` rises to `>=14.2.0` because Textual requires it.
- **The app composes four regions:** accounts header (`Static`), watch line (`Static`, the
  live clock), campaigns/rewards (`DataTable`), command output (`RichLog`), and the prompt
  (`Input`). Regions are separate widgets so a narrow terminal scrolls instead of collapsing.
- **Timers, not a sleep loop:** `set_interval(1, refresh_view)` for the clock,
  `set_interval(tick_s, tick_miner)` for the miner, `set_interval(refresh_s, refresh_data)`
  for the platform pull. Each timer catches its own exception and writes it to the output log.
- **The plain Rich dashboard stays**, reachable with `--plain` and chosen automatically when
  stdout is not a TTY, so scripts and `drops run --once` keep working unchanged.
- **`format_duration` moves to `dropdeck/ui/format.py`** and `ui.tui` re-exports it, so the
  existing live-time tests keep passing and the Textual app shares one implementation.
- **`accounts` owns the header text** (a pure function), so it is testable without a terminal.

## Non-goals

- Autoclaim repair (still deferred), mouse interaction, command history/arrow keys,
  tab completion, themes, or a web UI.

## Acceptance

- `drops run` opens a full-screen TUI whose header reads `twitch = …  kick = axiomten`,
  whose watch line ticks `0:00`, `0:01`, … every second, and whose prompt accepts `help`,
  `games`, `plan`, `log`, `quit`.
- Typing `quit` exits with code 0 and stops the browser engine.
- `drops run --plain` (or a piped stdout) still produces the previous dashboard.
- All existing `scripts/selftest_*.py` pass, plus new headless TUI tests.
