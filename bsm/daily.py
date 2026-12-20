"""Daily Check-In: every daily flow in one run (config/daily.toml), as one instance's checklist.

Start (launch, enter game, popups) always runs. Then each ticked flow, in order. A flow that
fails or runs longer than [daily] flow_minutes is marked failed and never retried in that run:
its report, the screen and the screenshots before it go to runs/<time>_<instance>/, the instance
is rebooted (Start again) and the next flow runs. Every run keeps its whole log there too.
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

    @property
    def flows(self) -> list[str]:
        return [f for _, flows in self.groups for f in flows]

    def note(self, flow: str) -> str:
        return self.opt_in.get(flow) or self.warn.get(flow, "")


def load_plan() -> Plan:
    data = read_toml("daily.toml")
    groups = [(g["name"], list(g["flows"])) for g in data.get("group", [])]
    plan = Plan(data.get("label", "Daily Check-In"), list(data.get("start", [])), groups,
                dict(data.get("opt_in", {})), dict(data.get("warn", {})))
    known = load_actions()
    unknown = [f for f in [*plan.start, *plan.flows] if f not in known]
    if unknown:
        raise ValueError(f"config/daily.toml: unknown actions {unknown}")
    return plan


def flow_minutes() -> float:
    return float(read_toml("settings.toml").get("daily", {}).get("flow_minutes", 10))


# -- ticks per instance -------------------------------------------------------


def load_choices(account: str, plan: Plan) -> dict[str, bool]:
    """Saved ticks for this instance; flows without one are on, opt-in ones off."""
    try:
        saved = json.loads(CHOICES_FILE.read_text()).get(account, {})
    except (OSError, ValueError):
        saved = {}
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

    def run_flow(name: str, steps: list[str]) -> bool:
        r = results[name]
        r.status = RUNNING
        tell(name, RUNNING)
        s.log(f"== {name if name == 'start' else actions[name].label}")
        began = time.monotonic()
        s.deadline = began + flow_minutes() * 60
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

    def restart() -> bool:
        """Reboot the instance and get back to Home. Tried twice."""
        for attempt in (1, 2):
            s.log(f"Rebooting {s.account.name} ({attempt}/2)...")
            try:
                if s.device.stop_instance():
                    s.wait_until(lambda: not s.device.is_running_instance(), "BlueStacks closed", 60)
                    s.sleep(5)
                else:
                    s.log("  BlueStacks window not found: restarting the game only")
                    s.device.stop_app(s.settings.package)
                    s.sleep(3)
            except StepFailed as error:
                s.log(f"  {error}")
            if run_flow("start", plan.start):
                return True
        return False

    todo = [f for f in plan.flows if results[f].status == WAITING]
    try:
        ok = run_flow("start", plan.start) or restart()
        for i, flow in enumerate(todo):
            if not ok:
                break
            if not run_flow(flow, [flow]):
                ok = restart()
    except Cancelled:
        s.log("Stopped")
    finally:
        for r in results.values():
            if r.status in (WAITING, RUNNING):
                r.status = NOT_RUN
                tell(r.flow, NOT_RUN)
        summary = write_summary(folder, plan, actions, list(results.values()), s.account.name)
        s.log(f"Daily Check-In finished. Run folder: {folder}")
        for line in summary:
            s.log(line)
        s.sinks.clear()
        s.reports = None
        log_file.close()
    return list(results.values())


MARK = {DONE: "OK  ", FAILED: "FAIL", SKIPPED: "off ", NOT_RUN: "--  "}


def write_summary(folder: Path, plan: Plan, actions: dict, results: list[Result], account: str) -> list[str]:
    def name(flow: str) -> str:
        return "Start" if flow == "start" else actions[flow].label

    counts = {k: sum(r.status == k for r in results) for k in (DONE, FAILED, SKIPPED, NOT_RUN)}
    lines = [f"{plan.label} on {account}: {counts[DONE]} done, {counts[FAILED]} failed, "
             f"{counts[SKIPPED]} off, {counts[NOT_RUN]} not run"]
    for r in results:
        took = f"{r.seconds / 60:.0f}m{r.seconds % 60:02.0f}s" if r.seconds else ""
        lines.append(f"  {MARK.get(r.status, r.status)}  {name(r.flow):28} {took:>7}  {r.error}".rstrip())
    (folder / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines
