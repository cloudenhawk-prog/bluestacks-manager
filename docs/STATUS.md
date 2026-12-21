# Status

Goal: [GOAL.md](GOAL.md). Next: [PLAN.md](PLAN.md). The daily flows: [TASKS.md](TASKS.md). How to use
it: [USAGE.md](USAGE.md). How it's built: [ARCHITECTURE.md](ARCHITECTURE.md).

## Instances
Names come from BlueStacks (Multi-Instance Manager); `config/accounts.json` can rename or add, and is
empty now.

| Instance | BlueStacks | ADB | Use |
|----------|------------|-----|-----|
| **Alpha** | Pie64_3 | 127.0.0.1:5585 | test account |
| **Beta** | Pie64_1 | 127.0.0.1:5565 | test account (was "Fire"; all live testing so far) |
| **Gamma** | Pie64_2 | 127.0.0.1:5575 | test account |
| Recoil | Pie64 | 127.0.0.1:5555 | the user's high-level account: not for testing |
| Kitai | Pie64_4 | 127.0.0.1:5595 | unused |

## Works
- **Panel** (`python -m bsm`): a card per instance (online, account, stats, check-in progress,
  Check-In / Abort), Check-In on all idle, Abort all. For the picked instance: Log in (account
  from `.env`), the Quick / Full preset or own ticks, the queue with live status, its own log,
  Run one. Instances run in parallel. Details: [PLAN.md](PLAN.md).
- **Daily Check-In** (`--daily`, panel): every daily flow in a fixed order ([config/daily.toml](../config/daily.toml)),
  ticks per instance, opt-ins and warnings, best-effort shops. A failed flow is reported in
  `runs/<time>_<instance>/` and recovered from: back to Home, then a game restart, then a reboot.
  Every flow is timed (`summary.txt`).
- **All daily flows** in [TASKS.md](TASKS.md) ran live on Beta. A clean test account reaches the
  last quest chest (30 points) with the flows in the Quick preset (see PLAN.md).
- **Account switch** (`--login NAME`): Profile > Settings > Switch Account > email login, from
  `.env` (git-ignored, format in [.env.example](../.env.example)). It learns each account's
  in-game name (`stats/game_names.json`) and which account is on which instance
  (`stats/instances.json`). Proven live on Beta. Agents never read `.env` ([CLAUDE.md](../CLAUDE.md)).
- **Account Stats**: level, gems and goblets read with Windows OCR into `stats/<instance>.json`.
- **Speed**: [human] speed 0.6, settle 1 s, poll 0.5 s. Screenshots are raw (0.6 s instead of 1.2 s)
  and reused for 0.4 s while nothing is tapped. A full check-in took ~50 min with failures; clean
  it should be ~35–40 min, the Quick preset ~20–25 min.
- **Tick boxes** (Auto, Quick, x100, Min earnings) use strict box-only images and are tapped until
  they show ticked.
- **Mini Games cards** are found by their title, so a new event card in front doesn't break them.

## Known gaps
- The Inn serves by hand while Auto Serve is locked (until 200 customers): slower, but works.
- Campaign finishes in seconds: not yet confirmed that its daily quest counts.
- Union Hall: a match by another player can pop up any time; its quest isn't reliable.
- Comeback letter ("30 days return gift", `screenshots/popups/return_gift_30days.png`) isn't handled.
- Stats are kept per instance, not yet per game account.

## Run
- Panel: `.venv\Scripts\python.exe -m bsm` (shown instances: `[panel] instances` in settings.toml)
- One flow: `... -m bsm --account Beta --run inn`
- Check-in: `... -m bsm --account Beta --daily`
- Switch account: `... -m bsm --account Beta --login LABEL` (LABEL = a NAME in `.env`)
- Tests: `.venv\Scripts\python.exe -m pytest -q` (~35 min; offline replays of `screenshots/`)
