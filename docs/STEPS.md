# Routine plan

How a run works, what each task does, and what is still unknown.
Status: ✅ works · 🧪 built, untested in game · ⬜ todo · ❓ needs info.

## Phases
```
launch ──► enter_game ──► HOME ──► task ──► HOME ──► task ──► HOME ──► (close_game)
           (loading, Notice,       every task starts and ends on home
            START, popups)
```
1. **Launch**: start the instance and the game process.
2. **Enter game**: loop until home. Wait out loading, tap the Notice, tap START, close every popup.
3. **Tasks**: each one runs home → do → home. A failed or unbuilt task is skipped and the routine goes on.
4. **Close** (optional, per routine).

## Home
- **Home is the hub.** All tasks start there, and returning there is how we recover.
- **Detected by the bottom menu only.** `nav/<tab>` is a crop of that tab when it's *selected*. Event icons and scenery are ignored.
- A popup dims the menu, and the color check rejects that. So home means home with nothing on top.
- Bottom tabs: Home, Village, Fellows, City, Inventory. Positions go in [config/layout.toml](../config/layout.toml) under `[nav]`.

## Getting home: the handler table
`go_home` looks at each screenshot and acts on the first thing it recognizes (table `HANDLERS` in [bsm/nav.py](../bsm/nav.py)):

| Seen | Action |
|------|--------|
| `nav/home` | done |
| `screens/notice` | tap `points.notice_close` |
| `screens/start` | tap it |
| `buttons/close` (any variant) | tap it |
| `nav/<other tab>` | tap `nav.home` |
| nothing known | wait. Fail with a screenshot after the timeout |

To teach it a new popup, add a variant to `buttons/close`, or add a row if the popup needs something other than a tap.

## Steps
| Step | Status |
|------|--------|
| `launch` | 🧪 (now waits for the game process instead of a screen) |
| `enter_game` | 🧪 Notice + START verified on screenshots. Popups and home need templates |
| `go_home` | 🧪 needs `nav/home` and `[nav]` positions |
| `close_game` | 🧪 |

## Tasks
Written as steps in [config/tasks.toml](../config/tasks.toml). The step words are listed at the top of that file. A task with no steps is skipped.

| Task | What | Status |
|------|------|--------|
| `guild_donate` | donate 4× (daily max) | ⬜ ❓ path, button, done state |
| `claim_rewards` | rewards from several places | ⬜ ❓ which places; likely split into one task per place |
| `farmland` | daily Farmland | ⬜ ❓ |
| `apothecary` | daily Apothecary | ⬜ ❓ |
| `school` | daily School | ⬜ ❓ |
| `familiar` | daily Familiar | ⬜ ❓ |
| `museum` | daily Museum | ⬜ ❓ |

Every task needs the same three things: the path from home, the actions, and a way to see that it's done.

**Building a task (at the BlueStacks PC):** see [Capturing](#capturing-at-the-bluestacks-pc), part 2.

## Routines
Defined in [config/routines.toml](../config/routines.toml). Each one is an ordered task list. No code needed.
- `daily`: all tasks.
- `activity`: the tasks that together give 100+ activity points. No counting; we decide by which tasks are listed.

## Known game behavior
- The Notice popup **always** appears once the game has loaded. If it isn't visible yet, the game is still loading.
- Notice and START screens look the same for every account, so one shared template each.
- Tapping (540, 1800) closes the Notice and shows the START screen ("TAP TO START").
- After START comes a series of popups (events, deals) that varies, then home.
- Home: bottom menu with Home, Village, Fellows, City, Inventory. The selected tab looks different. Many event icons at the top.

## Capturing (at the BlueStacks PC)

### Tools (UI → "Capture & tools")
| Button | What it does |
|--------|--------------|
| **Capture template...** | Takes a screenshot of the selected account. Drag a box and press Enter. Then pick an id from the list (missing ones first) or type a new one. The crop goes to `templates/<id>/`, the full screenshot to `screenshots/<account>/`, and the log shows the box and its center. Cancel the id to only read coordinates. |
| **Template from file...** | Same, from a saved screenshot. |
| **What's missing** | Live checklist of every template and layout position the code and tasks.toml use, with [x] or [ ]. |
| **What's on screen** | Scores every template on the current screen. Use it to check that a new template says MATCH, and that nothing else matches by accident. |
| **Screenshot** | Just saves the screen (for later, or to read coordinates in an image viewer). |

### How to crop
- **Small, fixed, unique:** a title, an icon, a button label.
- **Leave out:** background, numbers and timers that change, animated glow, red dots.
- Keep the box just inside the element.
- If a button looks different sometimes, save another image under the same id. Any image matching counts.

### Names
Lowercase, `kind/name`, words joined with `_`.

| Kind | For | Examples |
|------|-----|----------|
| `nav/<tab>` | a bottom-menu tab while it's selected | `nav/home`, `nav/city` |
| `screens/<area>` | proof that a page is open: crop its title | `screens/guild`, `screens/farmland` |
| `buttons/<area>` | the way into an area (icon on home, city, ...) | `buttons/guild`, `buttons/museum` |
| `buttons/<area>_<what>` | something to tap inside an area | `buttons/guild_donate`, `buttons/farmland_harvest` |
| `buttons/close` | the close button of **any** popup (one image per popup) | |
| `done/<area>_<what>` | the "already done" look, if a task must check it | `done/guild_donate` (e.g. 4/4) |

Positions go in [config/layout.toml](../config/layout.toml) as `[x, y]`. Use the center from the log.

### Part 1: entering the game and home (needed before anything else)
- [x] `screens/notice`
- [x] `screens/start`
- [ ] Get to home with nothing open. Capture the **selected** Home tab → `nav/home`. Copy the logged line `home = [x, y]` into layout.toml `[nav]`.
- [ ] Tap each other tab and do the same → `nav/village`, `nav/fellows`, `nav/city`, `nav/inventory`, plus their `[nav]` lines.
- [ ] Optional: capture a box around the whole bottom menu, cancel the id, and copy the box into layout.toml `[regions]` as `nav = [x, y, w, h]`. It makes tab matching faster and safer.
- [ ] Restart the game. For **every** popup after START, capture its close button → `buttons/close`.
- [ ] With a popup open, run What's on screen. `nav/home` must **not** say MATCH. If it does, note the color diff (`color_tolerance` in settings.toml is 20).
- [ ] What's missing shows Part 1 all [x].
- [ ] Run *Enter game*, then *Go home* from another tab. Both should end with "Home".

### Part 2: per task
For each task: walk it by hand from home, and capture as you go:
1. The button you tap to get in → `buttons/<area>`.
2. The page title once it opens → `screens/<area>`.
3. Each button you tap inside → `buttons/<area>_<what>`.
4. What it looks like when done for today (greyed button, 4/4, "Claimed") → `done/<area>_<what>`, or note it if `tap?` is enough.

Then write the steps in [config/tasks.toml](../config/tasks.toml), run What's missing (any ids you used but haven't captured show [ ]), and run the task's button. The log shows each step, and a failure saves a screenshot.

- [ ] `guild_donate`: path to the guild, guild screen, donate button, look at 4/4.
- [ ] `claim_rewards`: first list the reward places (open question). Probably one task per place.
- [ ] `farmland`
- [ ] `apothecary`
- [ ] `school`
- [ ] `familiar`
- [ ] `museum`

## Open questions (❓)
- Which reward places, and where is each one?
- Guild donation: which option? Where is it reached from?
- Which tasks together give 100 activity?
- Does any popup need something other than a close button (e.g. tap anywhere)?
