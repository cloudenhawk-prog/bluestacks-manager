"""Session behavior: loosening when stuck, failure reports, cancelling."""

import threading

import cv2
import numpy as np
import pytest
from conftest import FakeDevice, add_template, dim, noise, reports, screen

from bsm import vision
from bsm.actions import parse, run_steps
from bsm.session import Cancelled, StepFailed

BUTTON = noise(160, 80, seed=21)


def blurred(img: np.ndarray) -> np.ndarray:
    """Same thing, a bit off: confidence drops below 1 but stays well above chance."""
    return cv2.GaussianBlur(img, (0, 0), 3)


@pytest.fixture
def almost():
    """A screen where buttons/ok scores c < its threshold, but within one loosening step.
    Returns (screen, c)."""
    add_template("buttons/ok", BUTTON)
    img = screen((blurred(BUTTON), 400, 1000))
    c = vision.match(img, "buttons/ok", 0, 255).confidence
    assert 0.3 < c < 0.97, "test image should be a near miss"
    vision.save_match_settings("buttons/ok", {"threshold": round(c + 0.02, 3)})
    return img, c


def test_loosening_finds_a_near_miss_and_suggests_a_threshold(make_session, almost):
    img, c = almost
    s = make_session(FakeDevice(img))
    m = s.wait_for("buttons/ok")
    assert m.found
    log = "\n".join(s.history)
    assert "loosening matching (1/3" in log
    assert f"set threshold = {c - 0.02:.2f}" in log
    assert s.level == 0, "loosening must be reset after the wait"


def test_no_loosening_when_found_right_away(make_session):
    add_template("buttons/ok", BUTTON)
    s = make_session(FakeDevice(screen((BUTTON, 0, 0))))
    s.wait_for("buttons/ok")
    assert not any("loosen" in line for line in s.history)


def test_loosening_stops_at_max_steps(make_session):
    add_template("buttons/ok", BUTTON)
    s = make_session(FakeDevice(screen()))
    with pytest.raises(StepFailed):
        s.wait_for("buttons/ok")
    assert any("(3/3" in line for line in s.history)
    assert not any("(4/3" in line for line in s.history)


def test_gone_does_not_loosen(make_session, almost):
    """A near miss counts as gone: loosening would make 'gone' unreachable."""
    img, _ = almost
    parse("gone buttons/ok")(make_session(FakeDevice(img)))


def test_tap_if_visible_does_not_loosen(make_session, almost):
    img, _ = almost
    d = FakeDevice(img)
    parse("tap? buttons/ok")(make_session(d))
    assert d.taps == []


def test_failure_report(make_session, sandbox):
    add_template("buttons/ok", BUTTON)
    s = make_session(FakeDevice(screen()))
    step = run_steps("daily_quest_a", [("tap 1 2", parse("tap 1 2")), ("wait buttons/ok", parse("wait buttons/ok"))])
    with pytest.raises(StepFailed) as error:
        with s.within("routine minimal"):
            step(s)

    [report] = reports(sandbox)
    assert str(report) in str(error.value)
    text = report.read_text()
    assert text.startswith("FAILED: Timed out after 1s waiting for buttons/ok")
    assert "Account:  Test (instance Pie64, device 127.0.0.1:5555)" in text
    assert "Where:    routine minimal > action daily_quest_a > step 2 'wait buttons/ok'" in text
    assert "loosened 3/3" in text
    assert "Waiting for:\n  buttons/ok" in text
    assert "no: shape too different" in text
    assert "enter_game/notice" in text and "enter_game/start" in text  # every template is scored
    assert "  tap 1 2" in text  # log tail
    assert report.with_suffix(".png").exists()
    assert s.where == [], "the Where stack must unwind"


def test_report_explains_a_color_miss(make_session, sandbox):
    add_template("buttons/ok", BUTTON)
    s = make_session(FakeDevice(dim(screen((BUTTON, 0, 0)))))
    with pytest.raises(StepFailed):
        s.wait_for("buttons/ok")
    assert "no: color too different" in reports(sandbox)[0].read_text()


def test_reports_in_the_same_second_do_not_overwrite(make_session, sandbox):
    s = make_session(FakeDevice(screen()))
    for _ in range(3):
        with pytest.raises(StepFailed):
            s.fail("boom")
    assert len(reports(sandbox)) == 3


def test_report_without_a_screenshot(make_session, sandbox):
    s = make_session(FakeDevice(screen()))
    with pytest.raises(StepFailed):
        s.fail("before any screenshot")
    assert "no screenshot taken yet" in reports(sandbox)[0].read_text()


def test_cancel_stops_a_wait(make_session):
    add_template("buttons/ok", BUTTON)
    s = make_session(FakeDevice(screen()))
    s.cancel = threading.Event()
    threading.Timer(0.1, s.cancel.set).start()
    with pytest.raises(Cancelled):
        s.wait_for("buttons/ok", timeout=5)


def test_own_color_tolerance_is_used(make_session):
    add_template("buttons/ok", BUTTON)
    img = dim(screen((BUTTON, 0, 0)), 0.7)
    s = make_session(FakeDevice(img))
    s.capture()
    assert not s.match("buttons/ok").found
    vision.save_match_settings("buttons/ok", {"color_tolerance": 255})
    assert s.match("buttons/ok").found
