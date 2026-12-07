# Status

Compare against [GOAL.md](GOAL.md). Plan and open questions: [STEPS.md](STEPS.md). How it's built: [ARCHITECTURE.md](ARCHITECTURE.md).

## Built
- `bsm` package in layers: device (ADB), vision (templates), session (see/wait/tap), nav (home hub), steps, tasks, routines, ui.
- **Home-hub model**: `go_home` gets from anywhere to a clean home using a handler table. `enter_game` is the same loop with a longer timeout.
- **Tasks** defined as steps in `config/tasks.toml`, run by a small interpreter (tap, tap?, wait, gone, back, swipe, sleep, repeat, while). The 7 tasks (guild, rewards, farmland, apothecary, school, familiar, museum) have no steps yet.
- **Routines** in `config/routines.toml`: `daily` (all tasks) and `activity` (the tasks that give activity). Failed tasks are skipped and listed in the summary.
- Config files:
  - `settings.toml`: thresholds, timing, timeouts.
  - `layout.toml`: tap points, nav tab positions, search regions.
  - `routines.toml`: routines (task lists).
  - `tasks.toml`: steps per task.
  - All are re-read on every run.
- Matching = grayscale shape + average-color check (rejects dimmed screens under a popup).
- UI: account picker, one button per routine, step/task/tool buttons, Stop, live log.
- Capture: *Capture template...* (live screenshot → crop → id from the checklist), *Template from file...*, and *What's missing* (live checklist built from the code and tasks.toml).
- CLI: `--routine`, `--run <step|task|tool>`, `--account all`.

## Verified
- Notice and START templates against real screenshots.
- Offline simulation with synthetic screens and a fake device:
  - Notice → START → 2 popups → home.
  - Dimmed home under a popup is not counted as home.
  - Tab switching works.
  - A failed task recovers to home.
  - The task interpreter (taps, waits, `repeat`, `tap?`, `while`) and typo checks in tasks.toml.
  - Missing templates or layout keys give clear messages.
  - Stop works.
- **Not yet:** anything in the real game after START, and the UI on Windows.

## Known gaps
- No `nav/*` or `buttons/close` templates and no `[nav]` positions yet. Until they exist, `enter_game` stops with "No template yet for nav/home".
- No task has steps yet.

## Next
1. Capture Part 1 of the checklist in STEPS.md ("Capturing").
2. Run `enter_game` in the real game and tune the thresholds.
3. Write the steps for the first real task (`guild_donate`) in tasks.toml.

## Run
- UI: `python -m bsm`
- Headless: `python -m bsm --account Slime` (or `all`). Add `--routine activity`, or `--run go_home` for a single action.
