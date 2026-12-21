# Usage: recording actions and building routines

Everything the bot does in the game is described in files. You make those files from the UI, and no code is needed.

- **Action**: a named list of steps, for example *Enter Game* or *Claim Museum Earnings*. It can go through several screens. Stored as `config/actions/<name>.toml`.
- **Routine**: an ordered list of actions, for example *Minimal Check-in* = Launch + Enter Game + Daily Quest A + Daily Quest B. Stored as `config/routines/<name>.toml`.
- **Image**: a crop the bot looks for, stored in a folder named after the action that uses it: `images/<action>/<name>/*.png`, id `<action>/<name>` (e.g. `enter_game/start`). The same images are used for every account.
- **Screenshot**: a whole screen, saved by the *Screenshot* tool to `screenshots/`. The bot never looks for those; they're only for reference.

Built-in actions (code in `bsm/steps.py`) can be used in routines like recorded ones:

| Built-in | What it does |
|----------|--------------|
| `launch` | Start the BlueStacks instance and the game. Waits for the game process |
| `go_home` | Close popups until the home screen is clean. Needs the `go_home/tab_home` and `go_home/close` images |
| `close_game` | Stop the game |

Start the UI with `python -m bsm`.

## Recording an action
1. Pick the account, press **● Record action...** and name the action, e.g. "Claim Museum Earnings". Its images go to `images/claim_museum_earnings/`. A live view of the device opens.
2. In **Play** mode (the default), clicks and drags go to the game but are **not recorded**. Use it to get the game to where the action should start. Home is usually best.
3. For each step, **first pick what it is** under *Next step* (or press 1-5), then do it on the live view:

| Next step | You do | Step recorded |
|-----------|--------|---------------|
| **1 Play** | click / drag | nothing (just plays) |
| **2 Recognize screen** | drag a box around something fixed, like the title | `wait claim_museum_earnings/screen_1 [SECONDS]` |
| **3 Tap / swipe** | click | `tap X Y` (that exact point; hover shows the coordinates) |
| | drag | `swipe up/down/left/right X Y`: swipes **all the way**, repeating until the screen stops moving. The direction is the way the finger moves |
| **4 Tap image** | drag a box around a button | `tap .../button_1 [SECONDS]`: waits for it, then taps its center. Better than a fixed point when the button can move. Or `tap? ...` if *Skip if it's not there* is ticked |
| **5 Save image only** | drag a box | nothing. For example another close button for `go_home/close` |

   The box modes open a small dialog:
   - **Name** (optional): defaults to `screen_1`, `button_1`, ... in this action's folder. Type a better name if you like (`museum_title`). Pick an existing id from the list, e.g. `go_home/close`, to add another image to it.
   - **How closely it must match** (0-1): empty = the default (0.85) or the image's own value.
   - **Give up after (seconds)**: how long to wait for it. Empty = 30 s. Raise it when a loading screen comes before it.
   - **Skip if it's not there** (Tap image only): for things that are sometimes missing, like an already-claimed reward.

   After each recorded step it goes back to **Play**, so nothing is recorded by accident.
4. The buttons are always recorded: **Back** (`back`), **Go home** (`home`), **Wait...** (`sleep S`, a fixed pause; prefer Recognize screen). **Undo last** removes the last step (the game itself is not undone).
5. Every step runs right away, and it is only recorded if it worked. A failed step shows "That step failed and wasn't recorded" (see the log), and the game state stays as it was.
6. Press **Done (save)**. It's saved as `config/actions/claim_museum_earnings.toml`, gets its own button, and you can use it in routines.

**Good pattern:** *recognize, then press*. Recognize screen (box the title), then Tap image or Tap. Replaying then waits until the screen is really there instead of tapping too early, so loading times don't matter.

Example: *Claim Museum Earnings*
```toml
label = "Claim Museum Earnings"
steps = [
  "tap 700 1850",                              # 3 Tap: City tab
  "wait claim_museum_earnings/city_title",       # 2 Recognize screen
  "tap claim_museum_earnings/museum",            # 4 Tap image
  "wait claim_museum_earnings/museum_title 60",  # 2 Recognize screen, give up after 60 s (loading)
  "tap? claim_museum_earnings/claim",            # 4 Tap image, skip if it's not there
  "home",                                        # Go home button
]
```

### Where images go
```
images/
  enter_game/          images used by the Enter Game action
    notice/1.png
    start/1.png
  go_home/             images the built-in Go home needs
    close/*.png        close button of any popup, one image per popup
    dismiss/*.png      text buttons (Not now, Claim, Tap to continue, Continue)
    back/*.png         back arrows of sub-menus
    tab_home/*.png     the selected glow of each bottom-menu tab: tab_home, tab_village,
                       tab_fellow, tab_stage, tab_drakenberg, tab_storage
  claim_museum_earnings/
    museum_title/*.png
    ...
```
Each folder under an action is one image id. More `.png` files in it are variants: any of them matching counts. Images can be shared: an action may use `go_home/close` or another action's image.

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
- If one fails, a failure report is written. The bot then goes home and continues with the next action. Going home needs `go_home/tab_home`; without that image, the routine stops at the failure.
- The summary lists what was done and what failed.

`Enter Game` ends right after tapping START, while popups may still be open. Put `go_home` after it unless the next action handles those popups itself. Example:

```toml
label = "Minimal Check-in"
actions = ["launch", "enter_game", "go_home", "daily_quest_a", "daily_quest_b"]
```

## How strict matching is
Each template is matched by shape (confidence 0–1, higher means more similar) and by average color (difference 0–255).

- **Defaults** come from `config/settings.toml` `[matching]`: `threshold = 0.85` and `color_tolerance = 20`.
- **Per template:** **Match strictness...** in the UI. You can also set a threshold in the box dialog while recording. Either way it's saved as `images/<id>/match.toml`:
  ```toml
  threshold = 0.8          # missing = default
  color_tolerance = 30     # missing = default
  topmost = 1              # several spots match: use the highest one (e.g. the top answer)
  tap_dy = 200             # tap this far below the image (text that ignores taps on itself)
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
A failed step writes a report to `failures/<time>.txt` (in a Daily Check-In: `runs/<time>_<instance>/`), with the screenshot next to it as `<time>.png` and the screens just before it as jpgs. The log line ends with `(details: failures/...)`.

| Section | Tells you |
|---------|-----------|
| first line | what failed, e.g. `Timed out after 20s waiting for claim_museum_earnings/museum_title` |
| Account | the account, instance and device |
| Where | routine > action > step, e.g. `routine minimal_checkin > action claim_museum_earnings > step 3 'tap claim_museum_earnings/museum'` |
| Matching | the defaults, and how far matching was loosened at the end |
| Screen | the saved screenshot, so you can see what the game showed |
| Waiting for | the templates that were expected, their confidence and color diff against what they need, and why they didn't match (shape or color) |
| Templates | the images of the running action, the awaited ones and the popup buttons, scored on that screen, best first (the *What's on screen* tool scores all of them) |
| Last log lines | what happened just before |
| Traceback | only for unexpected program errors |

Typical fixes:
- **Shape close but just below the threshold:** lower the template's threshold, or capture another image of it.
- **Color too different:** the screen was dimmed, probably by a popup on top. Add that popup's close button, or add `home`/`tap? go_home/close` before the step.
- **The expected screen isn't on the screenshot at all:** a step before it went wrong, or the game took longer. Give the `wait` a longer timeout (`wait ID 60`).

## Editing the files by hand
Actions are plain TOML and can be edited in any editor. Typos are caught when the files load, and the UI shows the error in red.

```toml
label = "Enter Game"
steps = [
  "wait enter_game/notice 180",   # the game is loaded once the Notice is up
  "tap 540 1800",                 # close the Notice
  "wait enter_game/start",
  "tap enter_game/start",
]
```

Step words (ID = image id `<action>/<name>`; a number at the end of `wait`/`tap ID`/`home` = give up after that many seconds, default 30 from `[timeouts] screen`):

| Step | Does |
|------|------|
| `wait ID [ID ...] [SECONDS]` | wait until any of them is visible |
| `tap ID [ID...] [SECONDS]` | wait for ID, then tap its center. With several IDs: whichever shows first |
| `tap X Y` / `tap nav.city` | tap a fixed point, or a point from layout.toml. Several points (`tap X Y X Y X Y`): quick taps in a row, e.g. every dish of a guess |
| `tap? ID [ID...] [S] [else X Y]` | tap ID (or whichever of several shows) if visible; with S, keep looking up to S seconds (a marker that blinks or gets covered). Otherwise tap X Y if given, else go on. For scenes that advance on any tap but sometimes show a button |
| `gone ID [SECONDS]` | wait until ID is no longer visible |
| `swipe up\|down\|left\|right [X Y]` | swipe all the way that way, from X Y (default: the center) |
| `drag up\|down\|left\|right [PX [X Y]]` | one drag, PX long (default: the swipe distance), from X Y (default: the center); `until ID: drag left 400` scrolls just until something shows |
| `back` | Android back |
| `home [SECONDS]` | close popups until home |
| `tab NAME [SECONDS]` | be on that bottom-menu tab (home, village, fellow, stage, drakenberg, storage): closes popups, switches tab if needed. Start every task with it |
| `sleep SECONDS` | fixed pause |
| `repeat N: STEP` | do STEP N times |
| `while ID: STEP` | do STEP as long as ID is visible (at most 50 times) |
| `until ID [ID...] [ROUNDS]: STEP` | do STEP until ID (or any of several) is visible, checking before every round (at most ROUNDS times, default 50). For "claim until done": nothing if already done, an extra round if a tap was missed |
| `record NAME X Y W H [badge]` | read a number in that box with Windows OCR into the account's stats (`badge`: orange digits on a badge). Only when Account Stats is ticked |
| `if ID: STEP` | do STEP once if ID is visible, otherwise skip it (e.g. press Go only with stamina left) |
| `unless ID: STEP` | do STEP once if ID is NOT visible, otherwise skip it (e.g. attack only when a fellow stands in) |
| `LOOP ...: STEP; STEP; ...` | a loop's body can be several steps joined with `;`; a nested loop's own body ends at the next `;` |

## Command line
`--account` is an instance name (Alpha, Beta, ...) or `all`.
- `python -m bsm --account Beta --daily` runs Daily Check-In with the ticks saved in the panel.
- `python -m bsm --account Beta --run inn` runs a single action or tool.
- `python -m bsm --account Beta --routine start_game` runs a routine.
- `python -m bsm --account Beta --login LABEL` switches the instance to the account with that NAME
  in `.env` (copy `.env.example`; up to any number of slots: NAME = your label, USER = login email,
  PASSWORD). The email and password are never logged.
- Exit code 0 means everything passed.
