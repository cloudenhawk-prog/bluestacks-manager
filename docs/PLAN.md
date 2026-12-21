# Plan

## Done: the panel runs everything, on several instances at once (2026-12-21)
One card per instance ([panel] instances in settings.toml: Alpha, Beta, Gamma) with online state,
account and stats, check-in progress, Check-In and Abort. The picked instance shows its account
switch (labels from `.env`), the check-in checklist (Quick / Full preset or own ticks; the queue
with live status and times) and its own log. Any number of instances run at once; Abort stops
one instance's flow at its next wait or tap and leaves BlueStacks and the game open.
Not yet run live: a check-in or login started from the panel, and two instances at once.

Quest points behind the Quick preset (the last chest needs 30): Login 2, Campaign 2, Farmstead 2,
Building 2, Family Gift 3 + Skill 2, Guild 3, Dates 2, Roaming 2, Artifacts 2, Ranking 2, Hall of
Fame 2, Inn 2, School 2, Banquet 3, Trading Post 3 (when it works). Not counted on: Union Hall,
Level a Fellow (no flow).

## Later
- Live test: Check-In on Alpha + Beta (+ Gamma) at once from the panel; watch CPU and timing.
- Optionally log in to the picked account before a check-in (one click for both).
- Tasks reads the quest points and reports them (e.g. "Quests 33/30").
- Stats per game account instead of per instance.
- Confirm Campaign's quest counts (Tasks screen after a run).
- Comeback-letter popup.
- Museum, Magic Farm, Treasure Hunt.
- Long `until … swipe` loops can take ~5 min when the target never shows: give them a round limit.
