# Daily tasks

What the bot does each day, grouped by the bottom-menu tab they live in. One action per task, named after the place (`config/actions/<name>.toml`). Daily Check-In ([config/daily.toml](../config/daily.toml)) runs them in this order; quest points and the Quick/Full presets: [PLAN.md](PLAN.md).

Every task **starts by checking it's on its own tab** (`tab drakenberg`: closes popups and switches tab if needed) **and ends there**, not on Home. Inside the tab it first goes to a stable starting view, e.g. Drakenberg dragged all the way left or right, so the places are always at the same spot.

Re-runnable: a task looks for the "done" state (e.g. Ranking's *Respected*) instead of tapping a fixed number of times, so an already-claimed task passes straight through and a tap the game didn't register just costs one more round (`until ID: STEP`).

**Testing:** once-a-day steps can't be re-run on the same account. Each one runs live once while the task is built (saving a reference screenshot of every screen), the rest is offline replays of those screenshots, and the full pass is done later on a fresh account. Navigation (tabs, dragging, opening/closing menus) can be re-run any time.

Status: ✅ ran live in a Daily Check-In on Beta · 🧪 built, steps seen live once · ⬜ todo

Game notes: after START come loading (10–40 s), then popups for a while (Play Games "Create a profile" → Not now, Offline Earnings, reward screens, event banners with an X). The top of Home is event shortcuts: never tapped. The daily reset is 00:00 UTC (01:00 Danish time); it can reorder cards (Mini Games).

## Drakenberg
The city view drags left/right. Everything is reachable from the leftmost or the rightmost view (reference: `screenshots/drakenberg/`).

| Task | What | Status |
|------|------|--------|
| Ranking | Cross Server and Server: Respect 4× each (each gives gems and jumps to the next category) | ✅ |
| Trading Post | claim the counter gold, tick Quick Negotiate, Negotiate once (closes Battle Results) | ✅ |
| Hall of Fame | fairy (some days) → Congratulate; then Celebrate (greyed once done); taps through speeches | ✅ |
| Roaming | tick Quick Roaming, Go once if stamina (spends all), close results + encounters (SKIP, Tap to continue; several in a row); contract letter: story, cut scene, New Family, tap under the banquet invitation (never Go) | ✅ |
| Guild | Basic Donation (1000 gold) 4×, never the gem rows; closes the optional entry notice. Not in a guild: different page, not handled yet | ✅ |
| Golemore Mine | Auto through all attempts (Quick Clear needs 15 clears), then 5 Guild Assistance attacks (fellow 5th→1st, greyed skipped). Not in a guild: untested | ✅ |
| Archdemon Temple Challenge | every open portrait once (locked "starts after" ones skipped): Challenge, fill an empty team with the first 6 of the recommended type, Deploy, Skip; then Tasks > Weekly: turn in every green gift | ✅ |
| Banquet | attend up to 4 banquets (the default free seats; some accounts have 5 or 7, 4 is enough): top-left of the list, Quick Seat with Gift Money (top row only); once used up the paid "Choose A Gift" is closed with its X | ✅ |

## Stage
| Task | What | Status |
|------|------|--------|
| Campaign (Go) | press Go once: OK notice, question (top answer), Assign (Quick Assign), building unlocked (Cancel) are cleared; a boss (Challenge > Negotiate) is fought first and doesn't count | ✅ |

## Village
| Task | What | Status |
|------|------|--------|
| Magic Farm | Quick Harvest, handle farm incidents, Quick Plant, Deliver All on **Trade Orders only** (never standard orders) | ⬜ |
| Inn | Mini Games > Inn: New Guests Arrived (Continue/OK), New Customer notices, the "!" gift (letter → Claim), then Auto Serve on and Serve. While Auto Serve is locked (until 200 customers) it serves by hand until "Use Item" (closed, never Use; no tickets). Special guest: talk, all dishes, cut scene, SKIP, gift (never Activate) | ✅ |
| Apothecary | Details > Quick Idle only while "Free" (Claim only with "First daily attempt is free"), OK; Restock > OK | ✅ |
| School | one drag from the leftmost Village view; Quick Name, Educate with Auto Educate on the free EP (Restore EP popup closed, never Focus Candy), Graduate ready pupils one by one with green OK (never Unite or Go). TODO: test Quick Graduate on a level 25+ account (`school`) | ✅ |
| Union Hall | next to the School; each green Union (topmost; list scrolled): Set Minimum Earnings on, Cross-Server Request, Post. Never Union on other players' graduates. NOTE: a match by another player pops up out of the blue and is not handled yet: run this last in the daily routine (`union_hall`) | ✅ |
| Field Trip | wagon next to Union Hall (overlaps it: 3 s settle after the drag, tap the label itself, one retry); Auto on, one Field Trip press (10 trips), OK (`field_trip`) | ✅ |
| Familiar | Mini Games > Familiar: Dispatch Confirm (back, never Cancel), Tower Earnings Claim, Explore Full-Auto Start (runs on its own), daily "Explore 5 times" quest when it shows the green check (`familiar`) | 🧪 |
| Treasure Hunt | Quick Auto Sweep as often as possible (usually 1–2), use all bombs first, claim daily reward | ⬜ |
| Museum | claim daily earnings | ⬜ |
| Farmstead | tap the farmstead (on its blue scarecrow, leftmost view) twice: the daily quest | ✅ |
| Building upgrade | Inn (leftmost view): Quick x1, Hire 6× (5 needed, 1 spare), back arrow | ✅ |
| Fish | Village > Mini Games > Fish > Cast: switch to the Net, tick x100, press Net until it opens "Source" (no bait left); OK on Congratulations and on Fishing Level Upgraded (a level-up cuts the bulk short). Built on Recoil. Idle bait on the dock not claimed yet (`fish`) | 🧪 |

## Home
| Task | What | Status |
|------|------|--------|
| Dates | leftmost Home view > Family: Auto Date ticked, Auto Date (all DP at once), tap the results away, red OK on every Adopt Child (never Go Educate); with 0 DP the Use Item (Succubus Tonic) is closed, never Use (`dates`) | ✅ |
| Tasks | Home sidebar > Tasks, Daily tab (title "Daily Task"): one green Claim turns in all, then tap the first activity chest not opened yet (opens every unlocked one; a locked one only shows a preview). Orange Go and the Achievement tab are not touched (`tasks`) | ✅ |
| Account Stats | Last in Daily Check-In (tickable): Level (Profile badge row) and Gems (Home, top right) read with Windows OCR; Banquet reads the goblets (Premium / Deluxe n/1) from its gift dialog on the way. Newest values in `stats/<account>.json`, shown in the panel header | ✅ |
| Family Gift & Skill | Family > top-left member (strongest): one Gift (never Batch Gift), red X; Skills: keep the selected skill if it shows Fathom, else tap a skill without a MAX tag (drag on a batch if none), one gold Fathom (never Advanced) (`family_gift`) | ✅ |
| Artifacts | leftmost Home view > Artifacts > first artifact: tap the first Effect node (next ones if it shows no Reforge), one gold Reforge; never Advanced, Auto Reforge or the New check (`artifacts`) | ✅ |
| Mails | Home sidebar > Mails: Claim All on Daily, then on System, tapping each reward popup away; never Delete Read (`mails`) | ✅ |
| Profile | Home avatar (top left) > Player Info: tap the Rank Reward chest if it is closed (gems), tap the popup away; open chest = already claimed (`profile`) | ✅ |

## Other
| Task | What | Status |
|------|------|--------|
| Shop Bundles | Home sidebar > Shop > Bundles (switched to if it opens on Item Shop): every tab along the top (first 5, 2 drags of 2, last 5), green Free in the top pack claimed; gem prices never pressed, a Bundles buy dialog is cancelled (`shop_bundles`) | ✅ |
| Item Shops | Drakenberg > Trading Post > Shop, Switch Shop between shops; one action per shop so one problem only skips that shop: Trading Post ores for 75 (`item_shop_trading_post`); Drakenberg ores for 2000 (top, by name) then 4500 (`item_shop_drakenberg`); Banquet Fame Card + Stamina Potion (`item_shop_banquet`). MAX + Buy, X if it can't be bought. Best effort in Daily Check-In | ✅ |
| Fishing Pearl | same shop, Fishing Shop: the Pearl for 200 gems only (never the 1000 one); its own action so an account can skip it (`fishing_pearl`) | 🧪 |

## To consider (not planned)
Ideas we decided to leave out for now; revisit only if they turn out to serve a goal of the tool.

| Task | Why it's parked |
|------|-----------------|
| Banquet: start our own banquet (My Banquet, unlocked by contracts) | not useful for what the tool is meant to do |
