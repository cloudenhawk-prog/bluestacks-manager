"""Whole flows on a fake device: Enter Game, going home, routines, and run()."""

import pytest
from conftest import ACCOUNT, FakeDevice, add_template, dim, noise, reports, screen

from bsm import nav
from bsm.actions import load_actions, parse, save_action
from bsm.routines import Routine, run, run_routine
from bsm.session import Cancelled, StepFailed

# -- Enter Game (the real action file, on the real reference screenshots) ----


def test_enter_game(make_session, shots):
    """loading -> Notice -> tap (540, 1800) -> START -> tap it."""

    def on_tap(device, x, y):
        if device.current is shots["notice"]:
            device.show(shots["start"])
        elif device.current is shots["start"]:
            device.show(shots["loading"])

    d = FakeDevice(shots["loading"], shots["loading"], shots["notice"], on_tap=on_tap)
    load_actions()["enter_game"].run(make_session(d))
    assert d.taps[0] == (540, 1800)
    assert len(d.taps) == 2
    x, y = d.taps[1]
    assert abs(x - 540) < 30 and 1650 < y < 1850, "START should be tapped on the button"


def test_enter_game_fails_with_a_report_if_start_never_comes(make_session, shots, sandbox):
    d = FakeDevice(shots["notice"])  # tapping the Notice does nothing
    with pytest.raises(StepFailed, match="enter_game/start"):
        load_actions()["enter_game"].run(make_session(d))
    text = reports(sandbox)[0].read_text()
    assert "Where:    action enter_game > step 3 'wait enter_game/start'" in text


# -- go_home (synthetic home screen) ------------------------------------------

HOME_TAB = noise(200, 120, seed=31)
CITY_TAB = noise(200, 120, seed=32)
CLOSE = noise(80, 80, seed=33)
HOME_XY, CITY_XY, CLOSE_XY = (100, 1800), (700, 1800), (900, 300)
HOME = screen((HOME_TAB, *HOME_XY))
CITY = screen((CITY_TAB, *CITY_XY))
POPUP = screen((dim(HOME_TAB), *HOME_XY), (CLOSE, *CLOSE_XY))  # home, darkened by a popup


@pytest.fixture
def hub(settings):
    add_template(nav.HOME, HOME_TAB)
    add_template(nav.tab_id("city"), CITY_TAB)
    add_template(nav.CLOSE, CLOSE)
    settings["layout"] = {"nav": {"home": [200, 1860]}}


def game(device, x, y):
    """Tapping close or the Home tab leads home."""
    if device.current is POPUP and 900 <= x < 980 and 300 <= y < 380:
        device.show(HOME)
    if (x, y) == (200, 1860):
        device.show(HOME)


def test_already_home(make_session, hub):
    d = FakeDevice(HOME)
    nav.go_home(make_session(d))
    assert d.taps == []


def test_popup_is_closed(make_session, hub):
    d = FakeDevice(POPUP, on_tap=game)
    nav.go_home(make_session(d))
    assert d.taps == [(940, 340)]


def test_dimmed_home_is_not_home(make_session, hub):
    """Home under a popup (with no known close button) must not count as home."""
    d = FakeDevice(screen((dim(HOME_TAB), *HOME_XY)))
    with pytest.raises(StepFailed, match="Couldn't reach home"):
        nav.go_home(make_session(d))


def test_other_tab_goes_to_home_tab(make_session, hub):
    d = FakeDevice(CITY, on_tap=game)
    nav.go_home(make_session(d))
    assert d.taps == [(200, 1860)]


def test_unknown_screens_are_waited_out(make_session, hub):
    d = FakeDevice(screen(seed=5), screen(seed=6), screen(seed=7), POPUP, on_tap=game)
    nav.go_home(make_session(d))
    assert d.taps == [(940, 340)]


def test_go_home_timeout_report(make_session, hub, sandbox):
    with pytest.raises(StepFailed, match="Couldn't reach home"):
        nav.go_home(make_session(FakeDevice(screen(seed=5))))
    text = reports(sandbox)[0].read_text()
    assert "Waiting for:\n  go_home/tab_home" in text
    assert "go_home/close" in text


def test_go_home_needs_nav_home(make_session):
    with pytest.raises(StepFailed, match="No image yet for go_home/tab_home"):
        nav.go_home(make_session(FakeDevice(screen())))


def test_home_step(make_session, hub):
    d = FakeDevice(POPUP, on_tap=game)
    parse("home 5")(make_session(d))
    assert d.taps == [(940, 340)]


# -- routines ------------------------------------------------------------------


@pytest.fixture
def three_actions():
    save_action("first", "First", ["tap 1 1"])
    save_action("broken", "Broken", ["wait screens/nowhere"])  # no such template: fails at once
    save_action("last", "Last", ["tap 3 3"])


def test_routine_runs_actions_in_order(make_session, three_actions):
    d = FakeDevice(screen())
    ok = run_routine(make_session(d), Routine("r", "R", ["first", "last", "first"]))
    assert ok
    assert d.taps == [(1, 1), (3, 3), (1, 1)]


def test_routine_goes_home_after_a_failure_and_continues(make_session, three_actions, hub):
    d = FakeDevice(HOME)
    s = make_session(d)
    ok = run_routine(s, Routine("r", "R", ["first", "broken", "last"]))
    assert not ok
    assert d.taps == [(1, 1), (3, 3)]
    assert any(line.endswith("Failed: broken") for line in s.history)


def test_routine_stops_without_nav_home(make_session, three_actions):
    d = FakeDevice(screen())
    s = make_session(d)
    ok = run_routine(s, Routine("r", "R", ["first", "broken", "last"]))
    assert not ok
    assert d.taps == [(1, 1)]
    assert any("Not run: last" in line for line in s.history)


def test_routine_failure_report_names_the_routine(make_session, three_actions, sandbox):
    run_routine(make_session(FakeDevice(screen())), Routine("minimal", "Minimal", ["broken"]))
    assert "Where:    routine minimal > action broken > step 1" in reports(sandbox)[0].read_text()


# -- run(): never raises, reports what happened ---------------------------------


def test_run_success():
    assert run(ACCOUNT, lambda s: None)


def test_run_step_failure_returns_false():
    def fails(s):
        s.fail("nope")

    assert not run(ACCOUNT, fails)


def test_run_cancelled_returns_false(capsys):
    def cancelled(s):
        raise Cancelled()

    assert not run(ACCOUNT, cancelled)
    assert "Stopped" in capsys.readouterr().out


def test_run_unexpected_error_writes_a_report_with_traceback(sandbox):
    def crashes(s):
        raise KeyError("surprise")

    assert not run(ACCOUNT, crashes)
    text = reports(sandbox)[0].read_text()
    assert "Unexpected error: KeyError('surprise')" in text
    assert "Traceback" in text
