"""Running things: single actions, tasks, and routines from config/routines.toml."""

import threading
from collections.abc import Callable
from dataclasses import dataclass

from . import nav
from .config import Account, read_toml
from .session import Cancelled, Session, StepFailed
from .steps import close_game, enter_game, label, launch
from .tasks import Task, load_tasks, run_steps


@dataclass(frozen=True)
class Routine:
    name: str
    label: str
    tasks: list[str]
    close_game: bool = False


def load_routines() -> dict[str, Routine]:
    known = load_tasks()
    routines = {}
    for name, r in read_toml("routines.toml")["routines"].items():
        unknown = [t for t in r["tasks"] if t not in known]
        if unknown:
            raise ValueError(f"routines.toml [{name}]: unknown tasks {unknown}")
        routines[name] = Routine(
            name=name,
            label=r.get("label", label(name)),
            tasks=r["tasks"],
            close_game=r.get("close_game", False),
        )
    return routines


def run(account: Account, action: Callable[[Session], object], cancel: threading.Event | None = None) -> bool:
    """Run anything on a fresh Session. Logs the outcome instead of raising."""
    s = Session(account, cancel)
    try:
        ok = action(s) is not False
        s.log("Done" if ok else "Finished with problems")
        return ok
    except Cancelled:
        s.log("Stopped")
    except StepFailed as error:
        s.log(f"FAILED: {error}")
    except Exception as error:
        s.log(f"ERROR: {error!r}")
    return False


def run_task(s: Session, task: Task) -> bool:
    """Home -> task -> home. A failed task is logged and recovered from;
    only failing to get back home stops the caller."""
    s.log(f"-- {task.label}")
    try:
        nav.go_home(s)
        run_steps(s, task)
    except NotImplementedError:
        s.log("Skipped: not built yet")
        return False
    except StepFailed as error:
        s.log(f"Task failed: {error}")
        nav.go_home(s)
        return False
    nav.go_home(s)
    return True


def run_routine(s: Session, routine: Routine) -> bool:
    s.log(f"== {routine.label}")
    tasks = load_tasks()
    for fn in (launch, enter_game):
        s.log(f"-- {label(fn.__name__)}")
        fn(s)

    done, problems = [], []
    for name in routine.tasks:
        (done if run_task(s, tasks[name]) else problems).append(name)

    if routine.close_game:
        close_game(s)

    s.log(f"Done: {', '.join(done) or '-'}")
    s.log(f"Failed/skipped: {', '.join(problems) or '-'}")
    return not problems
