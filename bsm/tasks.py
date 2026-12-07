"""Tasks from config/tasks.toml: a list of steps each, run by a small interpreter.

The runner starts and ends every task on a clean home screen (routines.run_task),
so tasks never depend on each other. A task without steps isn't built yet and
is skipped. The whole file is checked when loaded, so typos show up before a run.

Steps (TARGET = template id like buttons/x, layout key like nav.city, or X Y):
  tap TARGET        wait for a template and tap it, or tap a fixed point
  tap? ID           tap ID if it's visible now, otherwise go on
  wait ID [ID ...]  wait until any of them is visible
  gone ID           wait until ID is no longer visible
  back              Android back button
  swipe X1 Y1 X2 Y2
  sleep SECONDS
  repeat N: STEP    do STEP N times
  while ID: STEP    do STEP as long as ID is visible
"""

from collections.abc import Callable
from dataclasses import dataclass

from . import vision
from .config import read_toml
from .session import Session
from .steps import label

Step = Callable[[Session], None]

WHILE_LIMIT = 50  # safety stop for `while`


@dataclass(frozen=True)
class Task:
    name: str
    label: str
    steps: list[tuple[str, Step]]  # (line as written, parsed step)


def load_tasks() -> dict[str, Task]:
    tasks = {}
    for name, t in read_toml("tasks.toml").get("tasks", {}).items():
        steps = []
        for line in t.get("steps", []):
            try:
                steps.append((line, parse(line)))
            except ValueError as error:
                raise ValueError(f"tasks.toml [{name}] '{line}': {error}") from None
        tasks[name] = Task(name, t.get("label", label(name)), steps)
    return tasks


def run_steps(s: Session, task: Task) -> None:
    if not task.steps:
        raise NotImplementedError
    for line, step in task.steps:
        s.log(f"  {line}")
        step(s)


# -- parsing ---------------------------------------------------------------


def parse(line: str) -> Step:
    verb, _, rest = line.strip().partition(" ")
    if verb in LOOPS:
        head, colon, body = rest.partition(":")
        if not colon or not body.strip():
            raise ValueError(f"use '{verb} ...: STEP'")
        return LOOPS[verb](head.split(), parse(body))
    if verb not in ACTIONS:
        raise ValueError(f"unknown step '{verb}'. Known: {', '.join([*ACTIONS, *LOOPS])}")
    return ACTIONS[verb](rest.split())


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


def tap(args: list[str]) -> Step:
    if len(args) == 1 and "/" in args[0]:
        (template_id,) = template_ids(args)

        def step(s: Session) -> None:
            s.tap_on(template_id)
            s.settle()
    elif len(args) == 1 and "." in args[0]:
        key = args[0]

        def step(s: Session) -> None:
            s.tap(*s.layout(key))
            s.settle()
    elif len(args) == 2:
        x, y = numbers(args, 2)

        def step(s: Session) -> None:
            s.tap(x, y)
            s.settle()
    else:
        raise ValueError("expects a template id, a layout key or X Y")
    return step


def tap_if_visible(args: list[str]) -> Step:
    (template_id,) = template_ids(args)

    def step(s: Session) -> None:
        s.require(template_id)
        m = s.find(template_id)
        if m:
            s.tap(*m.center)
            s.settle()
        else:
            s.log(f"  ({template_id} not visible, skipped)")

    return step


def wait(args: list[str]) -> Step:
    ids = template_ids(args, count=None)
    return lambda s: s.wait_for(*ids)


def gone(args: list[str]) -> Step:
    (template_id,) = template_ids(args)
    return lambda s: s.wait_gone(template_id)


def back(args: list[str]) -> Step:
    if args:
        raise ValueError("takes no arguments")

    def step(s: Session) -> None:
        s.device.back()
        s.settle()

    return step


def swipe(args: list[str]) -> Step:
    x1, y1, x2, y2 = numbers(args, 4)

    def step(s: Session) -> None:
        s.device.swipe(x1, y1, x2, y2)
        s.settle()

    return step


def sleep(args: list[str]) -> Step:
    (seconds,) = numbers(args, 1, float)
    return lambda s: s.sleep(seconds)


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


ACTIONS: dict[str, Callable[[list[str]], Step]] = {
    "tap": tap,
    "tap?": tap_if_visible,
    "wait": wait,
    "gone": gone,
    "back": back,
    "swipe": swipe,
    "sleep": sleep,
}
LOOPS: dict[str, Callable[[list[str], Step], Step]] = {
    "repeat": repeat,
    "while": while_visible,
}
