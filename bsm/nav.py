"""Home is the hub: every task starts and ends on a clean home screen.

Where we are is read from the bottom menu only. go_home/tab_<tab> is a crop of
that tab in its *selected* state, so event icons, banners and scenery don't matter.
A popup dims the menu, and the color check then rejects it, so "home visible"
means "home and nothing on top".
"""

import time
from collections.abc import Callable

from . import vision
from .session import Session

TABS = ("home", "village", "fellow", "stage", "drakenberg", "storage")
CLOSE = "go_home/close"  # X of any popup; one image per X style
DISMISS = "go_home/dismiss"  # text buttons that only dismiss: Not now, Claim, Tap to continue
BACK = "go_home/back"  # bottom-left back arrow of a sub-menu (Ranking, Trading Post, ...)


def tab_id(tab: str) -> str:
    return f"go_home/tab_{tab}"


HOME = tab_id("home")

Handler = Callable[[Session, vision.Match], None]


def tap_match(s: Session, m: vision.Match) -> None:
    s.tap(*m.center)


def tap_layout(key: str) -> Handler:
    return lambda s, m: s.tap(*s.layout(key))


# Things that can stand between us and a tab, and how to get past each.
# Checked top to bottom on every screenshot. Ids without templates are skipped,
# so adding a template (no code) is usually enough to teach it a new popup.
# Getting into the game (Notice, START) is the recorded action enter_game.
POPUPS: list[tuple[str, Handler]] = [
    (CLOSE, tap_match),
    (DISMISS, tap_match),
    (BACK, tap_match),  # inside a sub-menu: leave it (after popups, which dim it)
]


def handlers(target: str = "home") -> list[tuple[str, Handler]]:
    """Popups first, then: on any other tab, tap the target tab."""
    return [*POPUPS, *[(tab_id(t), tap_layout(f"nav.{target}")) for t in TABS if t != target]]


HANDLERS = handlers("home")  # what go_home acts on (also listed by What's missing)


def handle(s: Session, target: str = "home") -> bool:
    """Act on the first known obstacle in the current frame. False if none."""
    for template_id, action in handlers(target):
        if not vision.exists(template_id):
            continue
        m = s.match(template_id)
        if m.found:
            s.log(f"Seen {template_id} ({m.confidence:.2f})")
            action(s, m)
            return True
    return False


def go_to(s: Session, tab: str, timeout: float | None = None) -> None:
    """Reach a bottom-menu tab with nothing on top, from anywhere in the game.

    Already there: returns at once. Popups are closed, another tab switches over.
    Unknown screens (loading, unrecognized popups, a sub-menu without the bottom
    menu) are waited out; if one never goes away, the timeout report shows it.
    """
    if tab not in TABS:
        s.fail(f"Unknown tab '{tab}'. Known: {', '.join(TABS)}")
    target = tab_id(tab)
    s.require(target)
    timeout = timeout or s.settings.timeouts["home"]
    start = last_progress = time.monotonic()
    s.waiting = (target, *(i for i, _ in handlers(tab) if vision.exists(i)))

    try:
        while True:
            s.sleep(0)
            s.loosen(time.monotonic() - last_progress, f"{tab} or a known popup")
            s.capture()
            if s.match(target).found:
                s.log(tab.capitalize())
                return
            if time.monotonic() - start >= timeout:
                s.fail(f"Couldn't reach {tab} within {timeout:.0f}s")
            if handle(s, tab):
                last_progress = time.monotonic()
                s.level = 0
                s.settle()
            else:
                s.sleep(s.settings.poll_interval)
    finally:
        s.waiting, s.level = (), 0


def go_home(s: Session, timeout: float | None = None) -> None:
    """Reach a clean home screen from anywhere in the game."""
    go_to(s, "home", timeout)


def open_tab(s: Session, tab: str) -> None:
    """From the bottom menu, switch to a tab and confirm it's selected."""
    s.tap(*s.layout(f"nav.{tab}"))
    s.wait_for(tab_id(tab))
