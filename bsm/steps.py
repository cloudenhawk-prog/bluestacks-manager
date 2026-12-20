"""Built-in steps and tools: the few things a recording can't express.

- @step: built-in actions (launch, go_home, close_game). They can be used in
  routines next to recorded actions, and show up as buttons and --run choices.
- @tool: development helpers (buttons only).

Everything else is a recorded action in config/actions/ (bsm/actions.py).
"""

from collections.abc import Callable

from . import nav, vision
from .session import Session

Step = Callable[[Session], None]

STEPS: dict[str, Step] = {}
TOOLS: dict[str, Step] = {}


def step(fn: Step) -> Step:
    STEPS[fn.__name__] = fn
    return fn


def tool(fn: Step) -> Step:
    TOOLS[fn.__name__] = fn
    return fn


def label(name: str) -> str:
    return name.replace("_", " ").capitalize()


# -- tools ---------------------------------------------------------------


@tool
def screenshot(s: Session) -> None:
    s.connect()
    s.capture()
    s.log(f"Saved {s.save_frame('manual')}")


@tool
def whats_on_screen(s: Session) -> None:
    """Score every template against the current screen. Use to tune strictness."""
    s.connect()
    s.capture()
    for m in sorted((s.match(i) for i in vision.all_ids()), key=lambda m: -m.confidence):
        s.log(s.describe(m.id))


@tool
def whats_missing(s: Session) -> None:
    """Checklist of templates and layout positions in use, and which still need capturing."""
    from .checklist import report  # here, not at the top: checklist reads actions, which imports this module

    report(s)


# -- steps ---------------------------------------------------------------


@step
def launch(s: Session) -> None:
    """Start the instance and the game process. Safe if either already runs."""
    s.log(f"Starting BlueStacks instance {s.account.instance}...")
    s.device.start_instance()
    s.connect()
    # BlueStacks drops TCP ADB connections while it boots: reconnect on every poll.
    s.wait_until(
        lambda: s.device.is_connected() and s.device.is_booted(), "Android boot", s.settings.timeouts["boot"]
    )
    s.log("Launching game...")
    s.device.launch_app(s.settings.package)
    s.wait_until(lambda: s.device.is_running(s.settings.package), "game process")
    # Right after boot BlueStacks may open its App Center on top of the game: launch again
    # until the game is the app in front.
    def in_front() -> bool:
        if s.device.foreground_package() == s.settings.package:
            return True
        s.device.launch_app(s.settings.package)
        s.sleep(3)
        return s.device.foreground_package() == s.settings.package

    s.wait_until(in_front, "game in front")


@step
def go_home(s: Session) -> None:
    """Close popups until the home screen is clean."""
    nav.go_home(s)


@step
def close_game(s: Session) -> None:
    s.connect()
    s.device.stop_app(s.settings.package)
    s.log("Game closed")
