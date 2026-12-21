# Architecture & conventions

How to use it (recording, routines, strictness, failure reports): [USAGE.md](USAGE.md).

## Layout
```
bsm/
  config.py      paths, Account, Settings (reads config/), TOML folder read/write helpers
  device.py      BlueStacks + ADB primitives: screenshot, tap, swipe, back. No waiting, no game logic
  vision.py      template loading, per-template match.toml, matching. Pure image work, no device
  session.py     Session = account + device + settings: see/wait/tap/swipe, loosening, logging,
                 cancel, failure reports
  nav.py         home hub: HANDLERS table, go_home
  steps.py       @step built-in actions (launch, go_home, close_game) and @tool dev helpers
  actions.py     the step interpreter; loads/saves config/actions/*.toml
  routines.py    loads/saves config/routines/*.toml; run(), run_routine()
  daily.py       Daily Check-In: plan (config/daily.toml), ticks, per-flow results, recovery ladder
  login.py       Switch Account (email login), learned in-game names, last account per instance
  secrets.py     the only reader of .env (logins); never logs them
  stats.py       Account Stats: Windows OCR (ocr.ps1) of level / gems / goblets into stats/
  recorder.py    Record action window (live mirror; pick a step mode, then click/drag → steps → action file)
  checklist.py   which images/layout keys are in use vs. captured (What's missing, id suggestions)
  ui.py          Tkinter UI. Buttons are generated from routines, actions and tools
  __main__.py    `python -m bsm` (UI) or headless (--account with --routine/--run/--daily/--login)
config/
  accounts.json         renames/additions to the BlueStacks instances (empty: BlueStacks' names)
  daily.toml            Daily Check-In order, groups, opt-ins, warnings, best-effort shops
  settings.toml         matching defaults + loosening, timing, timeouts, swipe, paths
  layout.toml           fixed positions: nav tabs, search regions
  actions/<name>.toml   one action each: label + steps
  routines/<name>.toml  one routine each: label + action names
images/<action>/<name>/*.png        reference images, id "<action>/<name>" (same for all accounts)
images/<action>/<name>/match.toml   optional strictness for that image
screenshots/            whole-screen reference shots (notice, start, loading); timestamped saves are gitignored
failures/               failure reports of single runs (.txt + .png), gitignored
runs/                   Daily Check-In runs: log, summary, failure reports, gitignored
stats/                  account stats, learned names, last account per instance, gitignored
.env                    game logins (gitignored; agents never read it: CLAUDE.md / AGENTS.md)
docs/                   GOAL, STATUS, PLAN, TASKS, USAGE, this file
```
Dependencies point downward only: ui → recorder/routines → actions → steps → nav → session → device/vision → config.

## Concepts
- **Action**: something to do, as a named list of steps. It is either recorded or hand-written (`config/actions/<name>.toml`), or built-in (`@step` in steps.py: `launch`, `go_home`, `close_game`). Recorded names may not reuse a built-in name.
- **Routine**: an ordered list of action names (`config/routines/<name>.toml`). After a failed action it goes home and carries on if `go_home/tab_home` exists; otherwise it stops.
- **Tool**: dev helper (Screenshot, What's on screen, What's missing). Buttons and `--run` only, never in routines.
- **Image** (template in the code): a folder of png variants under `images/`, matched by id `<action>/<name>`. The folder is the action that recorded it, so you can see what belongs to what. Ids used by built-ins live under `go_home/` (`nav.CLOSE`, `nav.tab_id()`). Any action may use any id.

Every file is re-read on each run and on every UI refresh, and is validated on load (unknown step words, bad ids, unknown actions in a routine).

## Where things are defined
| What | Where |
|------|-------|
| How a button/screen looks | images in `images/<action>/<name>/` |
| How strictly one image must match | `images/<action>/<name>/match.toml` (else `[matching]` defaults) |
| What to tap/wait for, in which order | `config/actions/<name>.toml` (recorded) |
| Which actions run together | `config/routines/<name>.toml` |
| Fixed positions, search regions | `config/layout.toml` |
| Defaults, loosening, timing, swipe | `config/settings.toml` |
| Getting home (popups, tabs) | `HANDLERS` in `bsm/nav.py` |

The step words are listed in USAGE.md and at the top of `bsm/actions.py`. If an action needs something the words can't express, add a new word to `WORDS` in actions.py (and, if the recorder should produce it, a control in recorder.py). Don't add a Python function per action.

## Recorder
- The window mirrors the device by taking a screenshot every `poll_interval` on a worker thread.
- The action is named first (`ui.record`), so its folder `images/<action>/` is known before any image is saved.
- The user picks a mode before acting (`MODES` in recorder.py): Play (not recorded), Recognize screen, Tap / swipe, Tap image, Save image only. Only Recognize/Tap/Tap image produce steps; after one is recorded the mode goes back to Play. Back/Go home/Wait... buttons are always recorded.
- Mouse input is turned into a step line (`tap X Y`, `swipe DIR X Y`, `wait ID [S]`, `tap ID [S]`, `tap? ID`).
- That line runs through the same `parse()` used for playback. It is only recorded if it succeeds, so a recorded action replays the way it was recorded.
- Images are cropped from the frame that was shown when the drag started. Unnamed ones get `screen_N` / `button_N` / `image_N` (`next_free`).
- We don't hook clicks inside BlueStacks: the mirror gives exact device coordinates and needs no OS-specific code.

## Recognizing screens and buttons
- **Image = folder, variants = pngs.** `images/go_home/close/` can hold many images. The id matches if any of them does.
- **Anchor on fixed UI, not scenery.** Crop small, static elements (tab, title, button). The tight "TAP TO START" crop scores 0.999. A wider crop with background scored 0.91.
- **Search regions:** `[regions]` in layout.toml limits where an id is searched, keyed by id or prefix (`go_home` covers all `go_home/*`).
- **Order matters:** `wait a b` returns the first id that's visible, in the order given. `HANDLERS` is checked top to bottom.

### Matching
1. A grayscale `TM_CCOEFF_NORMED` match gives a shape confidence (0–1) and a location.
2. The average color of the match is compared with the template's. This rejects lookalikes, such as home dimmed behind a popup.

Found = `confidence ≥ threshold` **and** `color_diff ≤ color_tolerance`. Both come from the template's `match.toml`, or else the `[matching]` defaults.

### Loosening
`Session.wait_until(..., relax=True)` raises `Session.level` the longer nothing is found: one level every `relax.after` seconds, up to `relax.steps`. Each level lowers the threshold by `relax.threshold` and raises the color tolerance by `relax.color`. `Session.limits()` applies it.

| Where | Does it loosen? |
|-------|-----------------|
| `wait_for` (the `wait` and `tap ID` steps) | yes |
| `nav.go_home` | yes; "stuck" = time since the last handler action |
| `gone`, `tap?`, `while` | no. Looser matching would make "not visible" harder to reach, or tap the wrong thing |

When something is found only at a loosened level, the log suggests a `match.toml` value.

### Failure reports
`Session.fail()` → `write_report()` → `failures/<ts>.txt` + `.png`, then raises `StepFailed` with the path. The report contains:
- the message, account, and where it happened (the `Session.within()` stack: routine > action > step);
- the matching defaults and the loosening level;
- the templates being waited for (`Session.waiting`), each with its scores and the reason it didn't match;
- every template scored on the screen;
- the last 80 log lines.

`routines.run()` also writes a report, with a traceback, for unexpected exceptions.

## Conventions
- **Docs are the source of truth.** Update STATUS.md, TASKS.md and PLAN.md when something lands or something new is learned about the game. Keep GOAL.md stable.
- **Nothing per account.** All accounts look the same: one set of images, actions and routines. Only ticks, stats and logins differ.
- **Wait on screens, not on time.** Recognize, then press. Use `sleep` only when there's nothing to wait for.
- **Re-runnable.** Running something already done must pass (`tap?` for things that disappear once used).
- **Missing data fails clearly.** A missing template or layout key stops with a message naming it.
- **Unknown popups are waited out, not guessed at.** The failure report shows what was on screen.
- **Tunables go in config/ or match.toml**, not in code.

## Running & testing
- BlueStacks runs on **Windows**, and that's where the tool runs for real. Paths are in settings.toml.
- The panel runs one job at a time for now (several instances at once: PLAN.md). Stop takes effect at the next wait or poll.
- **Tests** (no device, no BlueStacks): `python -m pytest -q` (`uv sync --group dev`). About 35 min, most of it `test_flows.py` replaying every daily flow on its reference screenshots.
  - `test_config_files.py` checks the **real** config: settings, accounts, every action/routine file loads, every template an action uses exists, every layout key it uses is set. Run it after recording or editing files.
  - `test_vision.py`: the Notice/START templates against the reference screenshots, the color check, regions, variants and match.toml.
  - `test_steps.py`: every step word, both parsing (good and bad lines) and what it does on a fake device.
  - `test_files.py`: saving/loading actions and routines, and clear errors for broken files.
  - `test_session.py`: loosening, failure report contents, cancelling.
  - `test_flows.py`: Enter Game on the reference screenshots, go_home with popups and tabs, routine recovery, `run()`.
  - `test_daily.py`, `test_stats.py`, `test_login.py`, `test_secrets.py`: Daily Check-In, OCR, account switch, .env reading.
  - `test_cli.py`: `python -m bsm` arguments. The UI import check is skipped where there's no Tk.
  - Everything runs in a sandbox (`tests/conftest.py`). Images, actions and routines are temp copies, and reports go to a temp folder, so the real files are never changed.
  - `FakeDevice` plays a list of screens, and its `on_tap` can switch screens like the game would. `screen()`/`noise()` build synthetic screens, and `dim()` imitates a popup overlay.
