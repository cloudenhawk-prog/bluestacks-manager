"""Home is the hub: every task starts and ends on a clean home screen.

Where we are is read from the bottom menu only. nav/<tab> is a crop of that
tab in its *selected* state, so event icons, banners and scenery don't matter.
A popup dims the menu, and the color check then rejects it, so "home visible"
means "home and nothing on top".
"""

import time
from collections.abc import Callable

from . import vision
from .session import Session

TABS = ("home", "village", "fellows", "city", "inventory")
HOME = "nav/home"

Handler = Callable[[Session, vision.Match], None]


def tap_match(s: Session, m: vision.Match) -> None:
    s.tap(*m.center)


def tap_layout(key: str) -> Handler:
    return lambda s, m: s.tap(*s.layout(key))


# Things that can stand between us and home, and how to get past each.
# Checked top to bottom on every screenshot. Ids without templates are skipped,
# so adding a template (no code) is usually enough to teach it a new popup.
HANDLERS: list[tuple[str, Handler]] = [
    ("screens/notice", tap_layout("points.notice_close")),
    ("screens/start", tap_match),
    ("buttons/close", tap_match),
    *[(f"nav/{tab}", tap_layout("nav.home")) for tab in TABS if tab != "home"],
]


def handle(s: Session) -> bool:
    """Act on the first known obstacle in the current frame. False if none."""
    for template_id, action in HANDLERS:
        if not vision.exists(template_id):
            continue
        m = s.match(template_id)
        if m.found:
            s.log(f"Seen {template_id} ({m.confidence:.2f})")
            action(s, m)
            return True
    return False


def go_home(s: Session, timeout: float | None = None) -> None:
    """Reach a clean home screen from anywhere in the game.

    Unknown screens (loading, unrecognized popups) are waited out. If one never
    goes away, the timeout screenshot shows which template to add.
    """
    s.require(HOME)
    timeout = timeout or s.settings.timeouts["home"]
    deadline = time.monotonic() + timeout

    while True:
        s.sleep(0)
        s.capture()
        if s.match(HOME).found:
            s.log("Home")
            return
        if time.monotonic() >= deadline:
            s.fail(f"Couldn't reach home within {timeout:.0f}s")
        if handle(s):
            s.settle()
        else:
            s.sleep(s.settings.poll_interval)


def open_tab(s: Session, tab: str) -> None:
    """From the bottom menu, switch to a tab and confirm it's selected."""
    s.tap(*s.layout(f"nav.{tab}"))
    s.wait_for(f"nav/{tab}")
