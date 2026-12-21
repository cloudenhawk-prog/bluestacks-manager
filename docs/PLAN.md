# Plan

## Next: the panel runs everything, on several instances at once
Build it very user friendly. Instances in use: **Alpha, Beta, Gamma** (see [STATUS.md](STATUS.md)).

1. **One row per instance**, all visible at once: online or not (BlueStacks running, ADB, game),
   the account on it (`stats/instances.json`: `.env` label and in-game name), its last stats, and
   what it's doing right now.
2. **Switch account from the row**: pick an account from the `.env` list (labels) and press Log in.
   Runs the same switch as `--login`. Never shows the email or password.
3. **Daily Check-In from the row**, with two presets that only differ in which boxes are ticked.
   You can still tick any box yourself, per instance.
   - **Quick Check-In** (default for most days, ~20–25 min, ~35 quest points): Start, Hall of Fame,
     Ranking, Trading Post, Roaming, Guild, Banquet, Banquet Shop, Campaign, Farmstead, Building
     upgrade, Inn, Apothecary, School, Dates, Profile, Family Gift & Skill, Artifacts, Tasks,
     Account Stats. No Union Hall (the most likely to go wrong).
   - **Full Check-In**: every flow (adds Golemore Mine, Archdemon Temple, the Trading Post and
     Drakenberg shops, Field Trip, Mails, Shop Bundles, Union Hall, and the opt-ins you tick:
     Familiar, Fish, Fishing Pearl). Mails can also be ticked on a Quick day to empty the mail.
4. **Queue and progress per instance**: the ticked flows in run order, each marked done, failed
   (with its reason), running (with its time) or waiting. Updated after every flow.
5. **Several instances at the same time**, no fixed limit (2–4 in practice, CPU). Each instance
   runs in its own worker with its own log; Stop per instance and for all.

Quest points behind the Quick preset (the last chest needs 30): Login 2, Campaign 2, Farmstead 2,
Building 2, Family Gift 3 + Skill 2, Guild 3, Dates 2, Roaming 2, Artifacts 2, Ranking 2, Hall of
Fame 2, Inn 2, School 2, Banquet 3, Trading Post 3 (when it works). Not counted on: Union Hall,
Level a Fellow (no flow).

## Later
- Tasks reads the quest points and reports them (e.g. "Quests 33/30").
- Stats per game account instead of per instance.
- Confirm Campaign's quest counts (Tasks screen after a run).
- Comeback-letter popup.
- Museum, Magic Farm, Treasure Hunt.
- Long `until … swipe` loops can take ~5 min when the target never shows: give them a round limit.
