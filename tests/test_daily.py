"""Daily Check-In runner: order, opt-ins, a failed or stuck flow -> report, reboot, next flow."""

from types import SimpleNamespace

import numpy as np
import pytest

from bsm import daily
from bsm.daily import DONE, FAILED, NOT_RUN, SKIPPED, Plan, run_daily
from tests.conftest import FakeDevice


class Instance(FakeDevice):
    """A FakeDevice that can also be rebooted."""

    def __init__(self):
        super().__init__(np.zeros((1920, 1080, 3), np.uint8))
        self.reboots = 0
        self.up = True

    def stop_instance(self) -> bool:
        self.reboots += 1
        self.up = False
        return True

    def is_running_instance(self) -> bool:
        return self.up

    def stop_app(self, package: str) -> None:
        pass


@pytest.fixture
def setup(sandbox, monkeypatch, make_session):
    monkeypatch.setattr(daily, "RUNS", sandbox / "runs")
    monkeypatch.setattr(daily, "flow_minutes", lambda best_effort=False: 10)
    monkeypatch.setattr(daily, "REBOOT_PAUSE", 0)
    ran: list[str] = []
    behaviour: dict = {}  # flow -> callable(session) run instead of just "done"

    def action(name):
        def run(s):
            ran.append(name)
            if name == "launch":
                s.device.up = True
            if name in behaviour:
                behaviour[name](s)
        return SimpleNamespace(name=name, label=name.title(), run=run)

    names = ["launch", "enter_game", "go_home", "a", "b", "c", "pearl"]
    monkeypatch.setattr(daily, "load_actions", lambda: {n: action(n) for n in names})
    plan = Plan("Daily Check-In", ["launch", "enter_game", "go_home"], [("G1", ["a", "b"]), ("G2", ["c", "pearl"])],
                opt_in={"pearl": "Spends gems"})
    device = Instance()
    s = make_session(device)
    return SimpleNamespace(s=s, plan=plan, ran=ran, behaviour=behaviour, device=device, runs=sandbox / "runs")


def statuses(results):
    return {r.flow: r.status for r in results}


def test_runs_ticked_flows_in_order_and_skips_opt_in(setup):
    choices = daily.load_choices("nobody", setup.plan)
    assert choices == {"a": True, "b": True, "c": True, "pearl": False}
    results = run_daily(setup.s, choices, plan=setup.plan)
    assert setup.ran == ["launch", "enter_game", "go_home", "a", "b", "c"]
    assert statuses(results) == {"start": DONE, "a": DONE, "b": DONE, "c": DONE, "pearl": SKIPPED}
    run = next(setup.runs.iterdir())
    assert "== A" in (run / "log.txt").read_text(encoding="utf-8")
    assert "4 done, 0 failed, 1 off" in (run / "summary.txt").read_text(encoding="utf-8")


def test_failed_flow_is_reported_and_not_retried_then_back_to_home(setup):
    setup.behaviour["a"] = lambda s: s.fail("Timed out after 30s waiting for x")
    progress = []
    results = run_daily(setup.s, {"a": True, "b": True, "c": False, "pearl": False}, plan=setup.plan,
                        progress=lambda f, st: progress.append((f, st)))
    assert statuses(results)["a"] == FAILED and statuses(results)["b"] == DONE
    assert setup.ran == ["launch", "enter_game", "go_home", "a", "go_home", "b"], "cheapest first: back to Home"
    assert setup.device.reboots == 0
    run = next(setup.runs.iterdir())
    assert len(list(run.glob("*.txt"))) == 3, "failure report + log + summary"
    assert "after A: back to Home" in (run / "summary.txt").read_text(encoding="utf-8")
    assert ("a", FAILED) in progress and ("c", SKIPPED) in progress


def test_restarts_the_game_when_home_cant_be_reached(setup):
    homes = []

    def go_home(s):
        homes.append(1)
        if len(homes) == 2:  # the "back to Home" after the failure
            s.fail("still a popup")

    setup.behaviour["go_home"] = go_home
    setup.behaviour["a"] = lambda s: s.fail("stuck")
    results = run_daily(setup.s, {"a": True, "b": True, "c": False}, plan=setup.plan)
    assert setup.ran == ["launch", "enter_game", "go_home", "a", "go_home", "launch", "enter_game", "go_home", "b"]
    assert setup.device.reboots == 0 and statuses(results)["b"] == DONE


def test_stuck_flow_counts_as_failed(setup, monkeypatch):
    monkeypatch.setattr(daily, "flow_minutes", lambda best_effort=False: 0.2 / 60)

    def stuck(s):
        while True:
            s.sleep(0.05)

    setup.behaviour["b"] = stuck
    results = run_daily(setup.s, {"a": True, "b": True, "c": True}, plan=setup.plan)
    assert statuses(results)["b"] == FAILED and "Took too long" in results[2].error
    assert statuses(results)["c"] == DONE


def test_start_that_never_works_stops_the_run_after_two_reboots(setup):
    setup.behaviour["enter_game"] = lambda s: s.fail("no START")
    results = run_daily(setup.s, {"a": True, "b": True, "c": True}, plan=setup.plan)
    assert statuses(results) == {"start": FAILED, "a": NOT_RUN, "b": NOT_RUN, "c": NOT_RUN, "pearl": SKIPPED}
    assert setup.device.reboots == 2
    assert setup.ran.count("go_home") == 0, "no 'back to Home' when Start itself failed"


def test_reboot_recovers_when_the_game_restart_fails(setup):
    tries = []

    def enter(s):
        tries.append(1)
        if len(tries) == 2:  # the game restart after the failure
            s.fail("no START")

    setup.behaviour["enter_game"] = enter
    setup.behaviour["go_home"] = lambda s: s.fail("popup") if len(tries) == 1 and setup.ran.count("go_home") == 2 else None
    setup.behaviour["a"] = lambda s: s.fail("stuck")
    results = run_daily(setup.s, {"a": True, "b": True, "c": False}, plan=setup.plan)
    assert setup.device.reboots == 1 and statuses(results)["b"] == DONE


def test_stop_by_user_marks_the_rest_not_run(setup):
    setup.behaviour["b"] = lambda s: setup.s.cancel.set() or s.sleep(1)
    results = run_daily(setup.s, {"a": True, "b": True, "c": True}, plan=setup.plan)
    assert statuses(results) == {"start": DONE, "a": DONE, "b": NOT_RUN, "c": NOT_RUN, "pearl": SKIPPED}
    assert setup.device.reboots == 0


def test_the_real_plan_loads_and_lists_every_daily_flow():
    plan = daily.load_plan()
    assert plan.flows[-3:] == ["union_hall", "tasks", "account_stats"], \
        "Union Hall right before Tasks; then only the stats are read"
    assert set(plan.opt_in) == {"fishing_pearl", "fish"}
    assert plan.flows.index("banquet") < plan.flows.index("item_shop_banquet"), "banquet coins first"
    assert {"item_shop_trading_post", "item_shop_drakenberg", "item_shop_banquet", "shop_bundles"} <= plan.best_effort
    assert plan.flows[0] == "hall_of_fame" and plan.flows[1] == "ranking", "Hall of Fame boost before Ranking"


def test_a_stuck_shop_gives_up_sooner_and_only_backs_out_to_home(setup, monkeypatch):
    monkeypatch.setattr(daily, "flow_minutes", lambda best_effort=False: (0.2 if best_effort else 60) / 60)
    plan = Plan("Daily Check-In", ["launch", "enter_game", "go_home"], [("G", ["a", "b", "c"])],
                best_effort=frozenset({"b"}))

    def stuck(s):
        while True:
            s.sleep(0.05)

    setup.behaviour["b"] = stuck
    results = run_daily(setup.s, {"a": True, "b": True, "c": True}, plan=plan)
    assert statuses(results) == {"start": DONE, "a": DONE, "b": FAILED, "c": DONE}
    assert results[2].seconds < 5, "a shop gives up after its own short limit"
    assert setup.device.reboots == 0 and setup.ran[-2:] == ["go_home", "c"]
