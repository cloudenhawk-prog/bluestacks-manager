"""Actions: named lists of steps, one file each in config/actions/<name>.toml.

Made with Record action in the UI, or written by hand:

    label = "Enter game"
    steps = [
      "wait enter_game/notice 180",
      "tap 540 1800",
    ]

The built-in steps launch, go_home and close_game (bsm/steps.py) are actions
too, so routines can mix them with recorded ones. Every file is checked when
loaded, so typos show up before a run.

Steps (ID = image id <action>/<name>, e.g. enter_game/start; a number at the end of
wait/tap/home = how long to wait before giving up, in seconds):
  wait ID [ID ...] [SECONDS]      wait until any of them is visible
  tap ID [ID...] [SECONDS]         wait for ID (or whichever of several shows first) and tap its center
  tap X Y [X Y ...]               tap a fixed point (or a layout.toml key like nav.city); several: quick taps in a row
  tap? ID [ID...] [S] [else X Y]  tap ID (or whichever of several) if visible, looking up to S seconds; otherwise tap X Y, or skip
  gone ID [SECONDS]               wait until ID is no longer visible
  swipe up|down|left|right [X Y]  drag that way from X Y (default: center) until the list ends
  drag up|down|left|right [PX [X Y]]  one drag, PX long (default: swipe distance), from X Y (default: center)
  back                            Android back button
  home [SECONDS]                  close popups until the home screen is clean
  tab NAME [SECONDS]              be on that bottom-menu tab (home, village, fellow, stage,
                                  drakenberg, storage): closes popups, switches tab if needed
  sleep SECONDS                   (prefer wait; use only when there is nothing to wait for)
  repeat N: STEP                  do STEP N times
  while ID: STEP                  do STEP as long as ID is visible
  until ID [ID...]: STEP          do STEP until (any) ID is visible (checked before every round)
  if ID: STEP                     do STEP once if ID is visible, otherwise skip it
  unless ID: STEP                 do STEP once if ID is NOT visible, otherwise skip it
  (a loop body can be several steps: `while ID: tap A; wait B; tap C`)
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import nav, vision
from .config import ACTIONS_DIR, NAME_PATTERN, read_folder, write_list_file
from .session import DIRECTIONS, Session
from .steps import STEPS, label

Step = Callable[[Session], None]

WHILE_LIMIT = 50  # safety stop for `while`


@dataclass(frozen=True)
class Action:
    name: str
    label: str
    run: Step
    lines: tuple[str, ...] = ()  # steps as written; empty for built-ins
    builtin: bool = False


def load_actions() -> dict[str, Action]:
    """Built-in steps first, then config/actions/*.toml by name."""
    found = {name: Action(name, label(name), fn, builtin=True) for name, fn in STEPS.items()}
    for name, data in read_folder(ACTIONS_DIR).items():
        where = f"config/actions/{name}.toml"
        if name in found:
            raise ValueError(f"{where}: '{name}' is a built-in step. Rename the file")
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"{where}: use lowercase letters, digits and _ in the file name")
        lines = tuple(data.get("steps", []))
        steps = []
        for line in lines:
            try:
                steps.append((line, parse(line)))
            except ValueError as error:
                raise ValueError(f"{where} '{line}': {error}") from None
        found[name] = Action(name, data.get("label", label(name)), run_steps(name, steps), lines)
    return found


def run_steps(name: str, steps: list[tuple[str, Step]]) -> Step:
    def run(s: Session) -> None:
        with s.within(f"action {name}"):
            for i, (line, step) in enumerate(steps, start=1):
                s.log(f"  {line}")
                with s.within(f"step {i} '{line}'"):
                    step(s)

    return run


def save_action(name: str, title: str, lines: list[str]) -> Path:
    for line in lines:
        parse(line)  # never write a file that won't load
    path = ACTIONS_DIR / f"{name}.toml"
    write_list_file(path, title, "steps", lines)
    return path


# -- parsing ---------------------------------------------------------------


def parse(line: str) -> Step:
    verb, _, rest = line.strip().partition(" ")
    if verb in LOOPS:
        head, colon, body = rest.partition(":")
        if not colon or not body.strip():
            raise ValueError(f"use '{verb} ...: STEP'")
        return LOOPS[verb](head.split(), parse_body(body))
    if verb not in WORDS:
        raise ValueError(f"unknown step '{verb}'. Known: {', '.join([*WORDS, *LOOPS])}")
    return WORDS[verb](rest.split())


def parse_body(body: str) -> Step:
    """A loop's body: one step, or several joined with ';' (a nested loop's own body then
    ends at the next ';')."""
    parts = [part.strip() for part in body.split(";")]
    if not all(parts):
        raise ValueError("empty step between ';'")
    steps = [parse(part) for part in parts]
    if len(steps) == 1:
        return steps[0]

    def run_all(s: Session) -> None:
        for step in steps:
            step(s)

    return run_all


def template_ids(args: list[str], count: int | None = 1) -> list[str]:
    if not args or (count and len(args) != count):
        raise ValueError("expects " + ("a template id" if count == 1 else "template ids"))
    for template_id in args:
        vision.check_id(template_id)
    return args


def numbers(args: list[str], count: int, kind: type = int) -> list:
    try:
        values = [kind(a) for a in args]
    except ValueError:
        values = []
    if len(values) != count:
        raise ValueError(f"expects {count} number{'s' if count > 1 else ''}")
    return values


def split_timeout(args: list[str]) -> tuple[list[str], float | None]:
    """A trailing number is a timeout in seconds."""
    if args:
        try:
            return args[:-1], float(args[-1])
        except ValueError:
            pass
    return args, None


def tap(args: list[str]) -> Step:
    if args and "/" in args[0]:
        rest, timeout = split_timeout(args)
        ids = template_ids(rest, count=None)

        def step(s: Session) -> None:
            if len(ids) == 1:
                s.tap_on(ids[0], timeout)
            else:  # whichever shows first
                s.tap(*s.wait_for(*ids, timeout=timeout).center)
            s.settle()
    elif len(args) == 1 and "." in args[0]:
        key = args[0]

        def step(s: Session) -> None:
            s.tap(*s.layout(key))
            s.settle()
    elif len(args) >= 2 and len(args) % 2 == 0:
        points = numbers(args, len(args))

        def step(s: Session) -> None:
            for i in range(0, len(points), 2):  # several points: quick taps in a row
                s.tap(points[i], points[i + 1])
            s.settle()
    else:
        raise ValueError("expects a template id, a layout key or X Y [X Y ...]")
    return step


def tap_if_visible(args: list[str]) -> Step:
    fallback = None
    if "else" in args:
        i = args.index("else")
        args, fallback = args[:i], tuple(numbers(args[i + 1:], 2))
    args, look = split_timeout(args)
    ids = template_ids(args, count=None)

    def step(s: Session) -> None:
        s.require(*ids)
        m = s.find(*ids)
        deadline = time.monotonic() + (look or 0)
        while not m and time.monotonic() < deadline:  # flickering marker: keep looking
            s.sleep(0.5)
            m = s.find(*ids)
        if m:
            s.log(f"Found {m.id} ({m.confidence:.2f})")
            s.tap(*m.center)
            s.settle()
        elif fallback:
            s.tap(*fallback)
            s.settle()
        else:
            s.log(f"  ({' / '.join(ids)} not visible, skipped)")

    return step


def wait(args: list[str]) -> Step:
    args, timeout = split_timeout(args)
    ids = template_ids(args, count=None)
    return lambda s: s.wait_for(*ids, timeout=timeout)


def gone(args: list[str]) -> Step:
    args, timeout = split_timeout(args)
    (template_id,) = template_ids(args)
    return lambda s: s.wait_gone(template_id, timeout)


def back(args: list[str]) -> Step:
    if args:
        raise ValueError("takes no arguments")

    def step(s: Session) -> None:
        s.touched()
        s.device.back()
        s.settle()

    return step


def record(args: list[str]) -> Step:
    """record NAME X Y W H [badge]: read the number in that screen area (OCR) into the account's
    stats file. Only when the session records stats (Daily Check-In: the Account Stats tick)."""
    if len(args) not in (5, 6) or (len(args) == 6 and args[5] != "badge"):
        raise ValueError("expects a name and an area: NAME X Y W H [badge]")
    name = args[0]
    x, y, w, h = numbers(args[1:5], 4)
    badge = len(args) == 6  # orange digits on a badge: read by colour (stats.read_badge)

    def step(s: Session) -> None:
        recorded = s.__dict__.setdefault("recorded", set())
        if not getattr(s, "record_stats", True) or name in recorded:
            return  # off, or already read in this run (a repeated dialog)
        recorded.add(name)
        from bsm import stats
        area = s.capture()[y:y + h, x:x + w]
        lines = stats.read_badge(area) if badge else stats.ocr(area)
        text = " ".join(lines)
        value = stats.number(text)
        if value is None:
            s.log(f"  ({name}: no number read from {text!r})")
            return
        stats.save(s.account.name, name, value, text)
        s.log(f"  {name} = {value}  (read {text!r})")

    return step


def swipe(args: list[str]) -> Step:
    if not args or args[0] not in DIRECTIONS:
        raise ValueError(f"expects a direction ({', '.join(DIRECTIONS)}), optionally followed by X Y")
    direction = args[0]
    start = tuple(numbers(args[1:], 2)) if len(args) > 1 else None
    return lambda s: s.swipe_to_end(direction, start)


def drag(args: list[str]) -> Step:
    if not args or args[0] not in DIRECTIONS or len(args) not in (1, 2, 4):
        raise ValueError(
            f"expects a direction ({', '.join(DIRECTIONS)}), optionally a distance in px and a start X Y"
        )
    direction = args[0]
    distance = numbers(args[1:2], 1)[0] if len(args) > 1 else None
    start = tuple(numbers(args[2:], 2)) if len(args) == 4 else None
    return lambda s: s.drag(direction, distance, start)


def home(args: list[str]) -> Step:
    if len(args) > 1:
        raise ValueError("takes at most a timeout in seconds")
    timeout = numbers(args, 1, float)[0] if args else None
    return lambda s: nav.go_home(s, timeout)


def tab(args: list[str]) -> Step:
    args, timeout = split_timeout(args)
    if len(args) != 1 or args[0] not in nav.TABS:
        raise ValueError(f"expects a tab name ({', '.join(nav.TABS)}), optionally followed by seconds")
    name = args[0]
    return lambda s: nav.go_to(s, name, timeout)


def sleep(args: list[str]) -> Step:
    (seconds,) = numbers(args, 1, float)
    return lambda s: s.pause(seconds)


def repeat(args: list[str], body: Step) -> Step:
    (times,) = numbers(args, 1)

    def step(s: Session) -> None:
        for _ in range(times):
            body(s)

    return step


def while_visible(args: list[str], body: Step) -> Step:
    (template_id,) = template_ids(args)

    def step(s: Session) -> None:
        s.require(template_id)
        for _ in range(WHILE_LIMIT):
            if not s.find(template_id):
                return
            body(s)
        s.fail(f"{template_id} still visible after {WHILE_LIMIT} rounds")

    return step


def if_visible(args: list[str], body: Step) -> Step:
    (template_id,) = template_ids(args)

    def step(s: Session) -> None:
        s.require(template_id)
        if s.find(template_id):
            body(s)
        else:
            s.log(f"  ({template_id} not visible, skipped)")

    return step


def unless_visible(args: list[str], body: Step) -> Step:
    (template_id,) = template_ids(args)

    def step(s: Session) -> None:
        s.require(template_id)
        if s.find(template_id):
            s.log(f"  ({template_id} visible, skipped)")
        else:
            body(s)

    return step


def until_visible(args: list[str], body: Step) -> Step:
    """until ID [ID...] [ROUNDS]: run the body until one shows; at most ROUNDS rounds (50)."""
    limit = int(args.pop()) if args and args[-1].isdigit() else WHILE_LIMIT
    ids = template_ids(args, count=None)

    def step(s: Session) -> None:
        for template_id in ids:
            s.require(template_id)
        for _ in range(limit):
            if any(s.find(template_id) for template_id in ids):
                return
            body(s)
        s.fail(f"{' / '.join(ids)} still not visible after {limit} rounds")

    return step


WORDS: dict[str, Callable[[list[str]], Step]] = {
    "wait": wait,
    "tap": tap,
    "tap?": tap_if_visible,
    "gone": gone,
    "swipe": swipe,
    "drag": drag,
    "back": back,
    "home": home,
    "tab": tab,
    "sleep": sleep,
    "record": record,
}
LOOPS: dict[str, Callable[[list[str], Step], Step]] = {
    "repeat": repeat,
    "while": while_visible,
    "until": until_visible,
    "if": if_visible,
    "unless": unless_visible,
}
