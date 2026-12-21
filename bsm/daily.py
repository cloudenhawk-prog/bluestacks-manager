"""Daily Check-In: every daily flow in one run (config/daily.toml), as one instance's checklist.

Start (launch, enter game, popups) always runs. Then each ticked flow, in order, timed. A flow
that fails or runs longer than [daily] flow_minutes is marked failed and never retried in that
run: its report, the screen and the screenshots before it go to runs/<time>_<instance>/. Then
it recovers, cheapest first: back out to a clean Home; restart the game inside BlueStacks;
reboot the instance (twice). Then the next flow runs. If nothing recovers, the run stops.
Every run keeps its whole log and a summary (times, failures, recoveries) there too.
"""

import json
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .actions import load_actions
from .config import ROOT, read_toml
from .session import Cancelled, Session, StepFailed

RUNS = ROOT / "runs"
REBOOT_PAUSE = 20  # seconds between closing BlueStacks and starting it again
CHOICES_FILE = ROOT / ".bsm-daily.json"  # ticks per instance; gitignored

# Flow states, as the panel shows them.
WAITING, RUNNING, DONE, FAILED, SKIPPED, NOT_RUN = "waiting", "running", "done", "failed", "skipped", "not run"


@dataclass(frozen=True)
class Plan:
    label: str
    start: list[str]
    groups: list[tuple[str, list[str]]]
    opt_in: dict[str, str] = field(default_factory=dict)  # flow -> why it's off until ticked
    warn: dict[str, str] = field(default_factory=dict)  # flow -> what it spends
    best_effort: frozenset[str] = frozenset()  # shops: short time limit, only backed out to Home
    presets: dict[str, list[str]] = field(default_factory=dict)  # name -> the flows it ticks

    @property
    def flows(self) -> list[str]:
        return [f for _, flows in self.groups for f in flows]

    def note(self, flow: str) -> str:
        return self.opt_in.get(flow) or self.warn.get(flow, "")

    def preset_choices(self, name: str) -> dict[str, bool]:
        ticked = set(self.presets[name])
        return {f: f in ticked for f in self.flows}

    def preset_of(self, choices: dict[str, bool]) -> str:
        """The preset these ticks are, or "" (custom)."""
        return next((n for n in self.presets if self.preset_choices(n) == {f: bool(choices.get(f)) for f in self.flows}),
                    "")


def load_plan() -> Plan:
    data = read_toml("daily.toml")
    groups = [(g["name"], list(g["flows"])) for g in data.get("group", [])]
    opt_in = dict(data.get("opt_in", {}))
    every = [f for _, flows in groups for f in flows]
    presets = {name: [f for f in every if f not in opt_in] if flows == "all" else list(flows)
               for name, flows in data.get("presets", {}).items()}
    plan = Plan(data.get("label", "Daily Check-In"), list(data.get("start", [])), groups, opt_in,
                dict(data.get("warn", {})), frozenset(data.get("best_effort", [])), presets)
    known = load_actions()
    in_presets = [f for flows in presets.values() for f in flows]
    unknown = [f for f in [*plan.start, *plan.flows, *in_presets] if f not in known or
               (f in in_presets and f not in every)]
    if unknown:
        raise ValueError(f"config/daily.toml: unknown actions {unknown}")
    return plan


def flow_minutes(best_effort: bool = False) -> float:
    daily = read_toml("settings.toml").get("daily", {})
    if best_effort:
        return float(daily.get("best_effort_minutes", 3))
    return float(daily.get("flow_minutes", 10))


# -- ticks per instance -------------------------------------------------------


def load_choices(account: str, plan: Plan) -> dict[str, bool]:
    """Saved ticks for this instance. None saved yet: the first preset. A flow added to the plan
    since: on, unless it's opt-in."""
    try:
        saved = json.loads(CHOICES_FILE.read_text()).get(account)
    except (OSError, ValueError):
        saved = None
    if not saved and plan.presets:
        return plan.preset_choices(next(iter(plan.presets)))
    saved = saved or {}
    return {f: bool(saved.get(f, f not in plan.opt_in)) for f in plan.flows}


def save_choices(account: str, choices: dict[str, bool]) -> None:
    try:
        data = json.loads(CHOICES_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    data[account] = choices
    CHOICES_FILE.write_text(json.dumps(data, indent=1))


# -- running ------------------------------------------------------------------


@dataclass
class Result:
    flow: str
    status: str = WAITING
    seconds: float = 0.0
    error: str = ""


Progress = Callable[[str, str], None]  # (flow, status)


def run_daily(s: Session, choices: dict[str, bool], progress: Progress | None = None,
              plan: Plan | None = None) -> list[Result]:
    plan = plan or load_plan()
    actions = load_actions()
    tell = progress or (lambda flow, status: None)
    folder = RUNS / f"{datetime.now():%Y%m%d-%H%M%S}_{s.account.name}"
    folder.mkdir(parents=True, exist_ok=True)
    log_file = (folder / "log.txt").open("a", encoding="utf-8")
    s.sinks.append(lambda line: (log_file.write(line + "\n"), log_file.flush()))
    s.reports = folder
    results = {f: Result(f) for f in ["start", *plan.flows]}
    for f in plan.flows:
        if not choices.get(f, f not in plan.opt_in):
            results[f].status = SKIPPED
            tell(f, SKIPPED)
    # Banquet reads the goblets on the way; only kept when Account Stats is ticked.
    s.record_stats = results["account_stats"].status != SKIPPED if "account_stats" in results else False
    s.recorded = set()

    def run_flow(name: str, steps: list[str]) -> bool:
        r = results[name]
        r.status = RUNNING
        tell(name, RUNNING)
        s.log(f"== {name if name == 'start' else actions[name].label}")
        began = time.monotonic()
        s.deadline = began + flow_minutes(name in plan.best_effort) * 60
        try:
            with s.within(f"daily check-in > {name}"):
                for step in steps:
                    actions[step].run(s)
            r.status = DONE
        except StepFailed as error:
            r.status, r.error = FAILED, str(error)
        except Cancelled:
            r.status = NOT_RUN
            raise
        except Exception as error:  # adb gone, BlueStacks closed...: same as a failed step
            report = s.write_report(f"Unexpected error: {error!r}", traceback.format_exc())
            r.status, r.error = FAILED, f"{error!r} (details: {report})"
        finally:
            s.deadline = None
            r.seconds = time.monotonic() - began
            tell(name, r.status)
        if r.status == FAILED:
            s.log(f"FAILED {name}: {r.error}")
        return r.status == DONE

    recoveries: list[str] = []

    def attempt(what: str, fn: Callable[[], None]) -> bool:
        """One recovery step, with its own time limit. Never raises except on Stop."""
        s.log(f"Recovering: {what}...")
        began = time.monotonic()
        s.deadline = began + flow_minutes() * 60
        try:
            with s.within(f"daily check-in > recover: {what}"):
                fn()
            recoveries.append(f"{what} ({time.monotonic() - began:.0f}s)")
            s.log(f"Recovered: {what}")
            return True
        except Cancelled:
            raise
        except Exception as error:  # StepFailed or anything else: try the next, heavier step
            s.log(f"  didn't work: {error}")
            return False
        finally:
            s.deadline = None

    def start_steps() -> None:
        for step in plan.start:
            actions[step].run(s)

    def restart_game() -> None:
        s.device.stop_app(s.settings.package)
        s.sleep(3)
        start_steps()

    def reboot() -> None:
        s.log(f"Rebooting {s.account.name}...")
        if s.device.stop_instance():
            s.wait_until(lambda: not s.device.is_running_instance(), "BlueStacks closed", 60)
        else:
            s.log("  BlueStacks window not found")
        s.sleep(REBOOT_PAUSE)  # restarting right away made BlueStacks fail to launch ("hiccup")
        start_steps()

    def recover(after: str, home_first: bool = True) -> bool:
        """Get back to a clean Home, cheapest first: close popups / back out to Home, restart
        the game inside BlueStacks, reboot the instance (twice). False: give up the run."""
        ladder = [("back to Home", lambda: actions["go_home"].run(s))] if home_first else []
        ladder += [("restart the game", restart_game), ("reboot BlueStacks", reboot),
                   ("reboot BlueStacks again", reboot)]
        for what, fn in ladder:
            if attempt(what, fn):
                recoveries[-1] = f"after {after}: {recoveries[-1]}"
                return True
        return False

    todo = [f for f in plan.flows if results[f].status == WAITING]
    began = time.monotonic()
    try:
        ok = run_flow("start", plan.start) or recover("start", home_first=False)
        for flow in todo:
            if not ok:
                break
            if not run_flow(flow, [flow]):
                ok = recover(actions[flow].label)  # a shop (best effort) is backed out to Home: step 1
    except Cancelled:
        s.log("Stopped")
    finally:
        for r in results.values():
            if r.status in (WAITING, RUNNING):
                r.status = NOT_RUN
                tell(r.flow, NOT_RUN)
        summary = write_summary(folder, plan, actions, list(results.values()), s.account.name,
                                time.monotonic() - began, recoveries)
        s.log(f"Daily Check-In finished. Run folder: {folder}")
        for line in summary:
            s.log(line)
        s.sinks.clear()
        s.reports = None
        log_file.close()
    return list(results.values())


MARK = {DONE: "OK  ", FAILED: "FAIL", SKIPPED: "off ", NOT_RUN: "--  "}


def minutes(seconds: float) -> str:
    return f"{seconds // 60:.0f}m{seconds % 60:02.0f}s"


def write_summary(folder: Path, plan: Plan, actions: dict, results: list[Result], account: str,
                  total: float = 0.0, recoveries: list[str] | None = None) -> list[str]:
    def name(flow: str) -> str:
        return "Start" if flow == "start" else actions[flow].label

    counts = {k: sum(r.status == k for r in results) for k in (DONE, FAILED, SKIPPED, NOT_RUN)}
    lines = [f"{plan.label} on {account}: {counts[DONE]} done, {counts[FAILED]} failed, "
             f"{counts[SKIPPED]} off, {counts[NOT_RUN]} not run, in {minutes(total)}"]
    for r in results:
        took = minutes(r.seconds) if r.seconds else ""
        lines.append(f"  {MARK.get(r.status, r.status)}  {name(r.flow):28} {took:>7}  {r.error}".rstrip())
    if recoveries:
        lines += ["Recovered:", *(f"  {r}" for r in recoveries)]
    (folder / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines
