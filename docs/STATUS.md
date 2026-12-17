# Status

Compare against [GOAL.md](GOAL.md). Plan and open questions: [STEPS.md](STEPS.md). How to use it: [USAGE.md](USAGE.md). How it's built: [ARCHITECTURE.md](ARCHITECTURE.md).

## Built
- `bsm` package in layers: device (ADB), vision (templates), session (see/wait/tap), nav (home hub), steps (built-ins), actions (interpreter), routines, recorder, ui.
- **Actions as files** (`config/actions/*.toml`), made by recording or by hand. Built-ins: `launch`, `go_home`, `close_game`.
- **Recorder** (*● Record action...*): live mirror with hover coordinates.
  - Click → tap.
  - Box → template + wait/tap/tap?.
  - Right-drag → swipe to the end.
  - Back, Go home, Wait..., Undo.
  - Every step is executed while recording and only kept if it worked. Done → name → file.
- **Routines as files** (`config/routines/*.toml`), edited with *Routine...*. After a failure a routine goes home and continues (needs `nav/home`).
- **Enter Game** is the action `config/actions/enter_game.toml`: wait for Notice, tap (540, 1800), wait for START, tap it. Routine `start_game` = launch + enter_game.
- **Matching:**
  - grayscale shape + average-color check;
  - per-template strictness in `templates/<id>/match.toml` (UI: *Match strictness...*), defaults in settings.toml;
  - loosening while stuck (`[matching.relax]`), with a tuning tip in the log.
- **Failure reports** in `failures/`: where it happened, what was expected, every template's score and why it failed, the last log lines, and the screenshot.
- **Swipe** goes all the way in a direction (repeats until the screen stops moving).
- No per-account data: screenshots, templates, actions and routines are shared.
- CLI: `--routine NAME`, `--run ACTION|TOOL`, `--account NAME|all`.

## Verified (offline, fake device replaying screenshots/)
- `enter_game`: loading → Notice → tap → START → tap.
- Loosening finds a degraded Notice (0.84 < 0.85) at level 1 and logs the threshold tip. A `match.toml` threshold makes it match at once. Clearing it removes the file.
- A timeout writes a report with Where, Waiting for, scores, loosening level, log tail and screenshot.
- Swipe repeats until the screen is still.
- Action/routine save → load round trip. A routine stops cleanly without `nav/home`.
- Bad step lines are rejected with clear messages.
- **Not yet:** the Tk UI and recorder (no Tk on the dev box), and anything in the real game after START.

## Known gaps
- No `nav/*` or `buttons/close` templates yet, so `go_home`, and recovery inside routines, can't work yet.
- No daily actions recorded yet.

## Next
1. On Windows: run *Start game*, then record the home templates (STEPS.md, Part 1).
2. Record the first daily action and build a routine from it.
3. Tune strictness with What's on screen and the loosening tips in the log.

## Run
- UI: `python -m bsm`
- Headless: `python -m bsm --account Slime --routine start_game` (or `--account all`, or `--run go_home`).
