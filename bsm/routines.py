"""Routines: an ordered list of actions, one file each in config/routines/<name>.toml.

    label = "Minimal check-in"
    actions = ["launch", "enter_game", "daily_quest_a"]
    order = 3   # optional: position among the UI's routine buttons

Made with Routine... in the UI, or written by hand. Action names are
built-in steps or files in config/actions/.
"""

import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import nav, vision
from .actions import load_actions
from .config import NAME_PATTERN, ROUTINES_DIR, Account, read_folder, write_list_file
from .session import Cancelled, Session, StepFailed
from .steps import label


@dataclass(frozen=True)
class Routine:
    name: str
    label: str
    actions: list[str]


def load_routines() -> dict[str, Routine]:
    known = load_actions()
    routines = {}
    for name, r in read_folder(ROUTINES_DIR).items():
        where = f"config/routines/{name}.toml"
        if not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"{where}: use lowercase letters, digits and _ in the file name")
        unknown = [a for a in r.get("actions", []) if a not in known]
        if unknown:
            raise ValueError(f"{where}: unknown actions {unknown}")
        routines[name] = Routine(name, r.get("label", label(name)), r.get("actions", []))
    # Optional `order = N` puts flows in sequence in the UI; the rest follow by name.
    files = read_folder(ROUTINES_DIR)
    return dict(sorted(routines.items(), key=lambda kv: (files[kv[0]].get("order", 999), kv[0])))


def save_routine(name: str, title: str, actions: list[str]) -> Path:
    path = ROUTINES_DIR / f"{name}.toml"
    order = read_folder(ROUTINES_DIR).get(name, {}).get("order")
    write_list_file(path, title, "actions", actions)
    if order is not None:  # keep the UI position when re-saving
        path.write_text(path.read_text(encoding="utf-8") + f"order = {int(order)}\n", encoding="utf-8")
    return path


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
        report = s.write_report(f"Unexpected error: {error!r}", traceback.format_exc())
        s.log(f"ERROR: {error!r} (details: {report})")
    return False


def run_routine(s: Session, routine: Routine) -> bool:
    """Run the actions in order. After a failure, go home and carry on
    (needs the go_home/tab_home image); without it, the routine stops there."""
    s.log(f"== {routine.label}")
    actions = load_actions()
    done, failed = [], []
    for i, name in enumerate(routine.actions):
        action = actions[name]
        s.log(f"-- {action.label}")
        try:
            with s.within(f"routine {routine.name}"):
                action.run(s)
            done.append(name)
            continue
        except StepFailed as error:
            s.log(f"Action failed: {error}")
            failed.append(name)
        if not vision.exists(nav.HOME):
            s.log(f"Can't recover without a {nav.HOME} image. Not run: {', '.join(routine.actions[i + 1:]) or '-'}")
            break
        nav.go_home(s)

    s.log(f"Done: {', '.join(done) or '-'}")
    s.log(f"Failed: {', '.join(failed) or '-'}")
    return not failed and len(done) == len(routine.actions)
