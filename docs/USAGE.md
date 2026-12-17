# Usage: recording actions and building routines

Everything the bot does in the game is described in files. You make those files from the UI, and no code is needed.

- **Action**: a named list of steps, for example *Enter Game* or *Daily Quest A*. Stored as `config/actions/<name>.toml`.
- **Routine**: an ordered list of actions, for example *Minimal Check-in* = Launch + Enter Game + Daily Quest A + Daily Quest B. Stored as `config/routines/<name>.toml`.
- **Template**: an image the bot looks for, stored as `templates/<kind>/<name>/*.png`. The same images are used for every account.

Built-in actions (code in `bsm/steps.py`) can be used in routines like recorded ones:

| Built-in | What it does |
|----------|--------------|
| `launch` | Start the BlueStacks instance and the game. Waits for the game process |
| `go_home` | Close popups until the home screen is clean. Needs `nav/home` and `buttons/close` templates |
| `close_game` | Stop the game |

Start the UI with `python -m bsm`.

## Recording an action
1. Pick the account and press **● Record action...**. A live view of the device opens. Whatever you do in it happens in the game.
2. Get the game to where the action should start. It's usually best to start at the screen the previous action ends on.
3. Build the action from these moves:

| You do | Step recorded | Notes |
|--------|---------------|-------|
| **Click** | `tap X Y` | Taps that exact point. Hovering shows the device coordinates |
| **Drag a box** (left button) | depends on the choice in the dialog | Saves the box as a template, then: |
| ↳ *Wait for it* | `wait screens/...` | Use it to recognize a screen. Box something fixed, like a title |
| ↳ *Tap it* | `tap buttons/...` | Waits for the button, then taps its center. Better than a fixed point when the button can move |
| ↳ *Tap it if it's there* | `tap? buttons/...` | For things that are sometimes missing (an already-claimed reward) |
| ↳ *Only save the image* | nothing | For example, another variant of `buttons/close` |
| **Right-drag** | `swipe up/down/left/right X Y` | Swipes that way, **all the way**: it repeats until the screen stops moving. The direction is the way the finger moves |
| **Back** | `back` | Android back button |
| **Go home** | `home` | Closes popups until home |
| **Wait...** | `sleep S` | Pause without recognizing anything. Prefer a box + *Wait for it* |
| **Undo last** | removes the last step | The game itself is not undone |

4. Every step runs right away, and it is only recorded if it worked. A failed step shows "That step failed and wasn't recorded" (see the log), and the game state stays as it was.
5. Press **Done...** and give the action a name, for example "Daily Quest A". It's saved as `config/actions/daily_quest_a.toml`. The action gets its own button, and you can use it in routines.

**Good pattern:** *recognize, then press*. Box the screen's title (Wait for it), then click or box the button. Replaying then waits until the screen is really there instead of tapping too early.

**Template ids** are `kind/name`, lowercase, words joined with `_`:

| Kind | For | Examples |
|------|-----|----------|
| `screens/<area>` | proof that a page is open (crop its title) | `screens/guild`, `screens/notice` |
| `buttons/<area>_<what>` | something to tap | `buttons/guild_donate` |
| `buttons/close` | the close button of **any** popup, one image per popup | |
| `nav/<tab>` | a bottom-menu tab while it's selected | `nav/home` |
| `done/<area>_<what>` | the "already done" look | `done/guild_donate` |

If you pick an existing id, the box is added as another image under it. Any image matching counts.

**How to crop:** small, fixed and unique, such as a title, an icon or a button label. Leave out backgrounds, timers, numbers, glow and red dots.

## Building a routine
Press **Routine...**.
1. Type a name, or pick an existing routine to edit it.
2. Add actions from the left list.
3. Order them with Up and Down.
4. Press Save.

The routine gets a button in the Routines row.

Running a routine:
- Actions run in order.
- If one fails, a failure report is written. The bot then goes home and continues with the next action. Going home needs `nav/home`; without that template, the routine stops at the failure.
- The summary lists what was done and what failed.

`Enter Game` ends right after tapping START, while popups may still be open. Put `go_home` after it unless the next action handles those popups itself. Example:

```toml
label = "Minimal Check-in"
actions = ["launch", "enter_game", "go_home", "daily_quest_a", "daily_quest_b"]
```

## How strict matching is
Each template is matched by shape (confidence 0–1, higher means more similar) and by average color (difference 0–255).

- **Defaults** come from `config/settings.toml` `[matching]`: `threshold = 0.85` and `color_tolerance = 20`.
- **Per template:** **Match strictness...** in the UI. You can also set a threshold in the box dialog while recording. Either way it's saved as `templates/<id>/match.toml`:
  ```toml
  threshold = 0.8          # missing = default
  color_tolerance = 30     # missing = default
  ```
  Leave a field empty to go back to the default.
- **Finding the right value:** open the screen in the game and run **What's on screen**. It lists every template's confidence and color difference and says why something does or doesn't match. Set the threshold a little below the confidence the template gets when it is really there, and above what it gets elsewhere.

### Loosening when stuck
While a `wait` (or `tap ID`, or `home`) sees nothing, matching gets more lenient over time. The settings are in `[matching.relax]` in settings.toml:

```toml
after = 5        # every 5 s with nothing found...
threshold = 0.03 # ...lower the threshold by this
color = 5        # ...and allow this much more color difference
steps = 3        # at most 3 times (-0.09 / +15 with these numbers)
```

The log shows each loosening step. If something is only found after loosening, the log says which value would make it match at once, for example `set threshold = 0.80 for it (Match strictness...)`. `gone`, `tap?` and `while` never loosen, because they check what's on screen right now.

## When something fails
A failed step writes a report to `failures/<time>.txt`, with the screenshot next to it as `failures/<time>.png`. The log line ends with `(details: failures/...)`.

| Section | Tells you |
|---------|-----------|
| first line | what failed, e.g. `Timed out after 20s waiting for screens/guild` |
| Account | the account, instance and device |
| Where | routine > action > step, e.g. `routine minimal_checkin > action daily_quest_a > step 3 'tap buttons/guild'` |
| Matching | the defaults, and how far matching was loosened at the end |
| Screen | the saved screenshot, so you can see what the game showed |
| Waiting for | the templates that were expected, their confidence and color diff against what they need, and why they didn't match (shape or color) |
| All templates | every template scored on that screen, best first. If an unexpected popup was open, its close button (if captured) shows up here |
| Last log lines | what happened just before |
| Traceback | only for unexpected program errors |

Typical fixes:
- **Shape close but just below the threshold:** lower the template's threshold, or capture another image of it.
- **Color too different:** the screen was dimmed, probably by a popup on top. Add that popup's close button, or add `home`/`tap? buttons/close` before the step.
- **The expected screen isn't on the screenshot at all:** a step before it went wrong, or the game took longer. Add a `wait` with a longer timeout.

## Editing the files by hand
Actions are plain TOML and can be edited in any editor. Typos are caught when the files load, and the UI shows the error in red.

```toml
label = "Enter Game"
steps = [
  "wait screens/notice 180",   # the game is loaded once the Notice is up
  "tap 540 1800",              # close the Notice
  "wait screens/start",
  "tap screens/start",
]
```

Step words (ID = template id; a number at the end of `wait`/`home` = timeout in seconds):

| Step | Does |
|------|------|
| `wait ID [ID ...] [SECONDS]` | wait until any of them is visible |
| `tap ID` | wait for ID, then tap its center |
| `tap X Y` / `tap nav.city` | tap a fixed point, or a point from layout.toml |
| `tap? ID` | tap ID if it's visible now, otherwise go on |
| `gone ID` | wait until ID is no longer visible |
| `swipe up\|down\|left\|right [X Y]` | swipe all the way that way, from X Y (default: the center) |
| `back` | Android back |
| `home [SECONDS]` | close popups until home |
| `sleep SECONDS` | fixed pause |
| `repeat N: STEP` | do STEP N times |
| `while ID: STEP` | do STEP as long as ID is visible (at most 50 times) |

## Command line
- `python -m bsm --account Slime --routine minimal_checkin` runs a routine for one account. Use `--account all` for every account.
- `python -m bsm --account Slime --run enter_game` runs a single action or tool.
- Exit code 0 means everything passed.
