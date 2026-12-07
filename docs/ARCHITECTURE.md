# Architecture & conventions

## Layout
```
bsm/
  config.py      paths, Account, Settings (reads config/)
  device.py      BlueStacks + ADB primitives: screenshot, tap, swipe, back. No waiting, no game logic
  vision.py      template loading and matching. Pure image work, no device
  session.py     Session = account + device + settings; see/wait/tap, layout lookup, logging, cancel
  nav.py         home hub: HANDLERS table, go_home, open_tab
  steps.py       @step (launch, enter_game, go_home, close_game) and @tool (dev helpers)
  tasks.py       loads config/tasks.toml and runs task steps (the step interpreter)
  checklist.py   what's in use vs. captured (templates and layout keys); feeds What's missing and the capture dialog
  routines.py    loads routines.toml; run(), run_task() (home → task → home), run_routine()
  ui.py          Tkinter UI. Buttons are generated from routines, steps, tasks and tools
  __main__.py    `python -m bsm` (UI) or headless (--account/--routine/--run)
config/
  accounts.json  accounts → instance + device
  settings.toml  how the bot behaves: thresholds, timing, timeouts, paths
  layout.toml    where things are: tap points, nav tab positions, search regions
  routines.toml  what to run: routines = ordered task lists
  tasks.toml     how to do each task: steps (tap, wait, repeat, ...)
templates/<kind>/<name>/*.png   reference images
screenshots/<account>/          debug output (manual, failures)
docs/                           GOAL, STATUS, STEPS, this file
```
Dependencies point downward only: ui → routines → tasks/steps → nav → session → device/vision → config.

## Concepts
- **Step**: getting in or out of the game. Verifies where it ended up.
- **Task**: one thing to do in the game, written as steps in config/tasks.toml. The runner starts and ends it on home, so tasks are independent. A failure is logged, the runner goes home, and the next task runs. A task with no steps is skipped.
- **Routine**: entry + an ordered task list, from config. It just runs its tasks; what they achieve (e.g. 100 activity) is decided by which tasks we list.
- **Tool**: dev helper (Screenshot, What's on screen).

## Where things are defined
| What | Where |
|------|-------|
| How a button/screen looks | images in `templates/<kind>/<name>/` |
| Fixed tap positions, tab positions, search areas | `config/layout.toml` |
| What to tap/wait for, in which order (per task) | `config/tasks.toml` |
| Which tasks a routine runs | `config/routines.toml` |
| Thresholds, timing | `config/settings.toml` |
| Entering the game and getting home (popups, Notice, START) | `HANDLERS` in `bsm/nav.py` |

The step words in tasks.toml are listed at the top of that file. If a task needs something the words can't say, add a new word to `bsm/tasks.py`, not a Python function per task.

## Recognizing screens and buttons

**Template = folder, variants = images.** `templates/nav/home/` can hold many images. The id `nav/home` matches if any of them does. Same images for all accounts.

**Anchor on fixed UI, not scenery.** Crop small, static elements (tab, title, button). Leave out backgrounds and animations. The tight "TAP TO START" crop scores 0.999. A wider crop with background scored 0.91.

**Kinds**
- `nav/<tab>`: bottom-menu tab in its selected state. This is how we know which area we're in, and home in particular.
- `screens/…`: full-screen states outside the hub (Notice, START).
- `buttons/…`: things to tap. The match gives a center, and `s.tap_on(id)` taps it. `buttons/close` holds every popup-close variant.
- Add more kinds (e.g. `badges/` for red dots) when you need them.

**Ids:** lowercase `kind/name` (letters, digits and `_`; at least two parts). Naming table: STEPS.md → Capturing. Capture template... saves each crop as `<timestamp>.png` in that folder.

**Search regions:** `[regions]` in layout.toml limits where an id is searched, keyed by id or prefix (`nav` covers all `nav/*`). It's faster and gives fewer false positives.

**Order matters:** `s.find(a, b)` and `s.wait_for(a, b)` return the first id that's visible, in the order given. `HANDLERS` is also checked top to bottom.

**Matching**
1. A grayscale `TM_CCOEFF_NORMED` match gives a shape confidence (0–1) and a location.
2. The average color of the match is compared with the template's. This rejects lookalikes such as home dimmed behind a popup.

Found = `confidence ≥ threshold` **and** `color_diff ≤ color_tolerance`.

**Tuning:** run *What's on screen* to see confidence and color diff for every template. Adjust in settings.toml, globally or per id under `[matching.thresholds]`.

**Screen:** fixed 1080×1920 portrait on every instance. Templates are cropped at native resolution.

## Conventions
- **Docs are the source of truth.** Facts, decisions and status live here, not in chat history. Update STATUS.md and STEPS.md when something lands or something new is learned about the game. Keep GOAL.md stable.
- **Steps and tasks verify.** End by waiting for the expected screen. If it doesn't come, `s.fail()` saves a screenshot.
- **Re-runnable.** Running something already done must pass (e.g. `tap?` for a donate button that's gone once used up).
- **Wait on screens, not on time.** Use `wait` and `gone` steps. Every tap already waits briefly for animations (`settle`). Use `sleep` only when there's nothing to wait for.
- **Tap matches where possible.** Fixed positions go in layout.toml (or inline `tap X Y` for one-offs), never in code.
- **Missing data fails clearly.** A missing template or layout key stops with a message naming it. Typos in tasks.toml are caught when it's loaded.
- **Unknown popups are waited out, not guessed at.** No blind back-presses. The timeout screenshot shows which template to add.
- **New task:** add `[tasks.name]` with steps to tasks.toml, then add it to a routine in routines.toml. It shows up as a button and a CLI option.
- **Tunables go in config/**, not in code.

## Running & testing
- BlueStacks runs on **Windows**. That's where the tool runs for real. Paths are in settings.toml.
- Failures save `screenshots/<account>/<timestamp>-failed.png`. Screenshot saves `<timestamp>-manual.png`.
- The UI runs one action at a time. Stop takes effect at the next wait or poll.
- **Offline testing** (no device, any OS): use OpenCV only, without the UI.
  - Check templates by running `vision.match()` on saved screenshots.
  - Test flows by replacing `session.Device` with a fake whose `screenshot()` returns saved or synthetic images and whose `tap()` moves to the next image.
  - Point `vision.TEMPLATES` at a temp folder for synthetic templates.
