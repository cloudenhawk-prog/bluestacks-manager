"""Step words: what parses, what's rejected, and what each step does on a fake device."""

import time

import pytest
from conftest import FakeDevice, add_template, noise, screen

from bsm.actions import parse
from bsm.session import Session, StepFailed

BUTTON = noise(160, 80, seed=11)
OTHER = noise(160, 80, seed=12)


@pytest.fixture
def button():
    add_template("buttons/ok", BUTTON)
    add_template("buttons/other", OTHER)
    return screen((BUTTON, 400, 1000))  # center (480, 1040)


@pytest.mark.parametrize(
    "line",
    [
        "wait screens/start",
        "wait screens/start 30",
        "wait screens/a screens/b 2.5",
        "tap buttons/ok",
        "tap buttons/ok 60",
        "tap 540 1800",
        "tap nav.city",
        "tap? buttons/ok",
        "tap? buttons/ok buttons/ok else 540 1500",
        "tap? buttons/ok 6",
        "tap? buttons/ok 6 else 540 1500",
        "tap 1 2 3 4 5 6",
        "gone buttons/ok",
        "swipe up",
        "tab drakenberg",
        "tab home 30",
        "until buttons/ok: tap 1 2",
        "if buttons/ok: tap buttons/ok",
        "unless buttons/ok: if buttons/ok: tap 1 2",
        "tap buttons/ok buttons/ok 20",
        "gone buttons/ok 90",
        "swipe left 900 1000",
        "drag left",
        "drag left 400",
        "drag left 810 900 1230",
        "while buttons/ok: tap buttons/ok; sleep 1; back",
        "repeat 2: if buttons/ok: back; sleep 1",
        "back",
        "home",
        "home 60",
        "sleep 0.5",
        "repeat 3: back",
        "repeat 2: tap 1 2",
        "while buttons/ok: tap buttons/ok",
        "  tap 1 2  ",
    ],
)
def test_valid_lines_parse(line):
    assert callable(parse(line))


@pytest.mark.parametrize(
    "line",
    [
        "",
        "click 1 2",
        "wait",
        "wait 30",
        "wait Screens/Start",
        "tap",
        "tap 1",
        "tap 1 2 3",
        "tap one two",
        "tap buttons/ok soon",
        "tap buttons/ok 1 2",
        "tap buttons/ok 1 2 3",
        "tap? 1 2",
        "tap? buttons/ok else 1",
        "tap? buttons/ok else",
        "gone",
        "swipe",
        "swipe sideways",
        "drag",
        "drag left 1 2",
        "drag left 810 900",
        "repeat 2: back; ; back",
        "repeat 2: back;",
        "tab",
        "tab city",
        "until buttons/ok",
        "if buttons/ok",
        "if: back",
        "unless buttons/ok",
        "swipe up 5",
        "back now",
        "home a",
        "home 1 2",
        "sleep",
        "sleep soon",
        "repeat 3 back",
        "repeat: back",
        "repeat x: back",
        "repeat 3:",
        "while buttons/ok tap 1 2",
        "while buttons/ok: fly",
    ],
)
def test_invalid_lines_are_rejected(line):
    with pytest.raises(ValueError):
        parse(line)


def test_tap_point(make_session):
    d = FakeDevice(screen())
    parse("tap 540 1800")(make_session(d))
    assert d.taps == [(540, 1800)]


def test_tap_layout_key(make_session, settings):
    settings["layout"] = {"nav": {"city": [700, 1850]}}
    d = FakeDevice(screen())
    parse("tap nav.city")(make_session(d))
    assert d.taps == [(700, 1850)]


def test_tap_missing_layout_key_fails(make_session, settings):
    settings["layout"] = {}
    with pytest.raises(StepFailed, match="nav.city"):
        parse("tap nav.city")(make_session(FakeDevice(screen())))


def test_tap_template_taps_its_center(make_session, button):
    d = FakeDevice(button)
    parse("tap buttons/ok")(make_session(d))
    assert d.taps == [(480, 1040)]


def test_tap_template_waits_until_it_appears(make_session, button):
    d = FakeDevice(screen(), screen(), screen(), button)
    parse("tap buttons/ok")(make_session(d))
    assert d.taps == [(480, 1040)]


def test_tap_template_gives_up_after_its_own_timeout(make_session, button, monkeypatch):
    monkeypatch.setattr(Session, "write_report", lambda self, *a, **k: None)  # time the wait only
    start = time.monotonic()
    with pytest.raises(StepFailed, match="Timed out after 0s"):
        parse("tap buttons/ok 0.3")(make_session(FakeDevice(screen())))
    assert time.monotonic() - start < 0.9  # the default (1 s in tests) wasn't used


def test_tap_if_visible(make_session, button):
    d = FakeDevice(button)
    parse("tap? buttons/ok")(make_session(d))
    assert d.taps == [(480, 1040)]


def test_tap_if_visible_skips_quickly_when_absent(make_session, button):
    d = FakeDevice(screen())
    start = time.monotonic()
    parse("tap? buttons/ok")(make_session(d))
    assert d.taps == []
    assert time.monotonic() - start < 0.5


def test_wait_returns_the_first_visible_in_order(make_session, button):
    s = make_session(FakeDevice(screen((BUTTON, 0, 0), (OTHER, 500, 500))))
    parse("wait buttons/other buttons/ok")(s)
    assert any("Found buttons/other" in line for line in s.history)


def test_wait_timeout_in_seconds(make_session, button, monkeypatch):
    monkeypatch.setattr(Session, "write_report", lambda self, *a, **k: None)  # time the wait only
    s = make_session(FakeDevice(screen()))
    start = time.monotonic()
    with pytest.raises(StepFailed, match="0s waiting for buttons/ok"):
        parse("wait buttons/ok 0.3")(s)
    assert time.monotonic() - start < 0.9  # not the 1 s default


def test_wait_for_missing_template_fails_clearly(make_session):
    with pytest.raises(StepFailed, match="No image yet for screens/nowhere"):
        parse("wait screens/nowhere")(make_session(FakeDevice(screen())))


def test_gone(make_session, button):
    parse("gone buttons/ok")(make_session(FakeDevice(button, button, screen())))


def test_gone_fails_if_it_stays(make_session, button):
    with pytest.raises(StepFailed, match="buttons/ok to disappear"):
        parse("gone buttons/ok")(make_session(FakeDevice(button)))


def test_repeat(make_session):
    d = FakeDevice(screen())
    parse("repeat 3: back")(make_session(d))
    assert d.backs == 3


def test_while_taps_until_gone(make_session, button):
    taps = []

    def on_tap(device, x, y):
        taps.append((x, y))
        if len(taps) == 2:
            device.show(screen())

    d = FakeDevice(button, on_tap=on_tap)
    parse("while buttons/ok: tap buttons/ok")(make_session(d))
    assert len(d.taps) == 2


def test_while_has_a_safety_limit(make_session, button):
    d = FakeDevice(button)
    with pytest.raises(StepFailed, match="still visible after 50"):
        parse("while buttons/ok: back")(make_session(d))
    assert d.backs == 50


def moving_then_still(count: int) -> list:
    """Screens that change `count` times and then stop (the list reached its end)."""
    return [noise(1080, 1920, seed=i) for i in range(count + 1)] + [noise(1080, 1920, seed=count)]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("swipe up 540 1500", (540, 1500, 540, 700)),
        ("swipe down 540 500", (540, 500, 540, 1300)),
        ("swipe down 540 1500", (540, 1500, 540, 1919)),  # clamped to the screen
        ("swipe left 900 1000", (900, 1000, 100, 1000)),
        ("swipe right 900 1000", (900, 1000, 1079, 1000)),
        ("swipe up", (540, 960, 540, 160)),  # default: from the center
    ],
)
def test_swipe_direction(make_session, line, expected):
    d = FakeDevice(*moving_then_still(1))
    parse(line)(make_session(d))
    assert d.swipes[0][:4] == expected


def test_loop_body_with_several_steps(make_session, button):
    d = FakeDevice(button)
    parse("repeat 2: back; back; if buttons/ok: back")(make_session(d))
    assert d.backs == 6


@pytest.mark.parametrize(
    ("line", "expected"),
    [("drag left 400", (540, 960, 140, 960)), ("drag up", (540, 960, 540, 160)),
     ("drag left 810 900 1230", (900, 1230, 90, 1230))],
)
def test_drag_once(make_session, line, expected):
    d = FakeDevice(*moving_then_still(3))
    parse(line)(make_session(d))
    assert [w[:4] for w in d.swipes] == [expected]


def test_swipe_repeats_until_the_screen_stops(make_session):
    d = FakeDevice(*moving_then_still(3))
    parse("swipe up")(make_session(d))
    assert len(d.swipes) == 4  # 3 that moved + 1 that didn't


def test_swipe_gives_up_after_max(make_session):
    d = FakeDevice(*[noise(1080, 1920, seed=i) for i in range(30)])
    s = make_session(d)
    parse("swipe down")(s)
    assert len(d.swipes) == s.settings.swipe["max"]
    assert any("still moving" in line for line in s.history)


def test_sleep(make_session):
    start = time.monotonic()
    parse("sleep 0.2")(make_session(FakeDevice(screen())))
    assert time.monotonic() - start >= 0.2
