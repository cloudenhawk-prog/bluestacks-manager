"""Steps and tools: single actions on a Session.

- @step: getting in and out of the game (launch, enter, home, close).
  Each step verifies where it ended up, or calls s.fail.
- @tool: development helpers.

Both show up as buttons in the UI and as --run choices in the CLI.
Tasks (things to do from home) are defined in config/tasks.toml (bsm/tasks.py).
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
    """Score every template against the current screen. Use to tune thresholds."""
    s.connect()
    s.capture()
    matches = sorted((s.match(i) for i in vision.all_ids()), key=lambda m: -m.confidence)
    for m in matches:
        mark = "MATCH" if m.found else "     "
        s.log(f"{mark} {m.confidence:.3f}  color {m.color_diff:5.1f}  {m.id}")


@tool
def whats_missing(s: Session) -> None:
    """Checklist of templates and layout positions in use, and which still need capturing."""
    from .checklist import report  # here, not at the top: checklist reads tasks, which imports this module

    report(s)


# -- steps ---------------------------------------------------------------


@step
def launch(s: Session) -> None:
    """Start the instance and the game process. Safe if either already runs."""
    s.log(f"Starting BlueStacks instance {s.account.instance}...")
    s.device.start_instance()
    s.connect()
    s.wait_until(s.device.is_booted, "Android boot", s.settings.timeouts["boot"])
    s.log("Launching game...")
    s.device.launch_app(s.settings.package)
    s.wait_until(lambda: s.device.is_running(s.settings.package), "game process")


@step
def enter_game(s: Session) -> None:
    """Loading, Notice, START and entry popups -> clean home."""
    nav.go_home(s, timeout=s.settings.timeouts["game_load"])


@step
def go_home(s: Session) -> None:
    nav.go_home(s)


@step
def close_game(s: Session) -> None:
    s.connect()
    s.device.stop_app(s.settings.package)
    s.log("Game closed")
