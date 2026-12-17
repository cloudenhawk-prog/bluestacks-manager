# Goal

A tool that runs daily routines (guild donation, rewards, area dailies, reaching 100 activity) in *Isekai: Slow Life* for each test account in [config/accounts.json](../config/accounts.json), each on its own BlueStacks instance.

- One click per account (or all accounts): launch, get into the game, finish the daily tasks, close.
- Recognizes where it is from the screen and recovers from surprises (popups) instead of following fixed timings.
- Works without the terminal. A simple UI is the main way to use it.
- Easy to tune (config files) and extend without code: new screens = new images, new actions = recorded in the UI, new routines = lists of actions.
