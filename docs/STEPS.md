# Routine plan

How a run works, what each action does, and what is still unknown.
Status: ✅ works · 🧪 built, untested in game · ⬜ todo · ❓ needs info.

## Phases
```
launch ──► enter_game ──► go_home ──► action ──► action ──► ... ──► (close_game)
           (Notice, START)  (popups)
```
1. **Launch**: start the instance and the game process.
2. **Enter Game** (recorded action): wait for Notice, tap it away, wait for START, tap it.
3. **Go home**: close every popup until home.
4. **Actions**: in the routine's order. After a failure the routine goes home and continues.
5. **Close** (optional).

## Home
- Inside a sub-menu (Ranking, Trading Post, ...) the bottom menu is replaced by a back arrow in the bottom-left: `go_home/back`, tapped by `tab`/`home` to climb out.
- **Home is the hub for recovery** (a routine goes home after a failed action). Tasks themselves start with `tab <their tab>` and end on that tab.
- **Detected by the bottom menu only.** `go_home/tab_<tab>` is a crop of that tab while it's *selected*.
- A popup dims the menu, and the color check rejects that. So home means home with nothing on top.
- Bottom tabs: Home, Village, Fellow, Stage, Drakenberg, Storage. Positions are in [config/layout.toml](../config/layout.toml) under `[nav]`.
- The selected tab has a golden glow behind it. `go_home/tab_<tab>` is a crop of that glow on the tab's left edge, searched only in that tab's slot (`[regions]`), threshold 0.95. The icons look the same selected or not, so a crop of the icon can't tell them apart.
- The top of Home is full of event shortcuts: never tap there.

## Getting home: the handler table
`go_home` looks at each screenshot and acts on the first thing it recognizes (`HANDLERS` in [bsm/nav.py](../bsm/nav.py)):

| Seen | Action |
|------|--------|
| `go_home/tab_home` | done |
| `go_home/close` (any X style: round X with ring, X on teal circle) | tap it |
| `go_home/dismiss` (Not now, Claim, Tap to continue) | tap it |
| `go_home/tab_<other tab>` | tap `nav.home` |
| nothing known | wait, loosening matching as time passes; fail with a report after the timeout |

To teach it a new popup, add its close button as another `go_home/close` image, or a text button as `go_home/dismiss` (recorder: *5 Save image only*, box it, pick the id from the list). Crop only the X itself, not the background around it: the same X then matches on every popup. Never add buy buttons.

## Actions
| Action | Status |
|--------|--------|
| `launch` (built-in) | ✅ on Fire |
| `enter_game` (hand-written file) | ✅ on Fire, incl. privacy popup |
| `go_home` (built-in) = Flow 2 | 🧪 every image checked on Fire; full run from the panel pending |
| `close_game` (built-in) | 🧪 |

### To record
Each needs a path from home, the presses, and a way to see that it's done.

| Action | What | Status |
|--------|------|--------|
| guild donate | donate 4× (daily max) | ⬜ ❓ path, button, done state |
| claim rewards | rewards from several places | ⬜ ❓ which places; probably one action per place |
| farmland | daily Farmland | ⬜ ❓ |
| apothecary | daily Apothecary | ⬜ ❓ |
| school | daily School | ⬜ ❓ |
| familiar | daily Familiar | ⬜ ❓ |
| museum | daily Museum | ⬜ ❓ |

## Routines
- `start_game` (Flow 1): launch + enter_game.
- `dismiss_popups` (Flow 2): go_home.
- Keep flows separate so each can be tested on its own. In-game flows start and end on Home.
- To build: e.g. *Minimal Check-in* = launch, enter_game, go_home, then the dailies. Use *Routine...* in the UI.

## Known game behavior
- Rarely, before the Notice: a privacy popup ("Your privacy is important to us!"). Settings → Save + Exit keeps everything off.
- The Notice popup **always** appears once the game has loaded. If it isn't visible yet, the game is still loading.
- Notice and START look the same for every account, so there is one shared image each.
- Tapping (540, 1800) closes the Notice and shows START ("TAP TO START").
- After START: loading (10–40 s, longer with an update download), sometimes a Play Games "Create a profile" sheet (Not now), Offline Earnings (Claim), reward screens (Tap to continue), then event/offer popups in varying order, each with an X in its top right. Reference shots: `screenshots/popups/`.
- Home: an elven village; bottom menu Home, Village, Fellow, Stage, Drakenberg, Storage (`screenshots/tabs/`).

## Capturing (at the BlueStacks PC)
How to record, crop and name things: [USAGE.md](USAGE.md).

| Tool button | What it does |
|-------------|--------------|
| **● Record action...** | Name the action, then a live view. Pick a step type (1-5), then click/drag. Done saves the action |
| **Match strictness...** | Threshold and color tolerance per image |
| **What's missing** | Every image and layout position in use, with [x] or [ ] |
| **What's on screen** | Scores every image on the current screen |
| **Screenshot** | Saves the whole screen to `screenshots/` (reference only) |

### Part 1: home (needed before anything else)
- [x] `enter_game/notice`, `enter_game/start` (used by `enter_game`)
- [ ] Run *Start game*. Open the recorder (any name, e.g. "Setup"), close the popups in Play mode, and for each one: *5 Save image only*, box the close button, pick `go_home/close`.
- [ ] On home with nothing open: *5 Save image only*, box the **selected** Home tab, pick `go_home/tab_home`. Hover over the tab and copy the coordinates into layout.toml `[nav]` as `home = [x, y]`.
- [ ] Same for the other tabs → `go_home/tab_village`, `go_home/tab_fellows`, `go_home/tab_city`, `go_home/tab_inventory`, plus their `[nav]` lines.
- [ ] With a popup open, run What's on screen. `go_home/tab_home` must **not** match.
- [ ] Cancel the recorder (images stay, nothing else is saved) and run *Go home* from another tab. It should end with "Home".

### Part 2: per action
Start at home, press Record, name it (e.g. "Claim Museum Earnings"), and do the task: *2 Recognize screen* + box the title, then *4 Tap image* + box the button (or *3 Tap*), and so on. Done saves it. Add it to a routine and run it.

## Open questions (❓)
- Which reward places, and where is each one?
- Guild donation: which option? Where is it reached from?
- Which actions together give 100 activity?
- Does any popup need something other than a close button (e.g. tap anywhere)?
