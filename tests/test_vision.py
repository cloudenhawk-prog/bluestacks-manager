"""Template matching: reference screenshots, color check, regions, variants, match.toml."""

import pytest
from conftest import add_template, dim, noise, screen

from bsm import vision

T, C = 0.85, 20  # the defaults in settings.toml


@pytest.mark.parametrize(
    ("template_id", "shot", "expected"),
    [
        ("enter_game/notice", "notice", True),
        ("enter_game/notice", "start", False),
        ("enter_game/notice", "loading", False),
        ("enter_game/start", "start", True),
        ("enter_game/start", "notice", False),
        ("enter_game/start", "loading", False),
    ],
)
def test_reference_screens(shots, template_id, shot, expected):
    assert vision.match(shots[shot], template_id, T, C).found is expected


def test_start_button_center(shots):
    m = vision.match(shots["start"], "enter_game/start", T, C)
    assert m.confidence > 0.99
    x, y = m.center
    assert abs(x - 540) < 30 and 1650 < y < 1850  # the "TAP TO START" line near the bottom


def test_dimmed_screen_is_rejected_by_color(shots):
    """A popup darkens what's under it. Same shape, so only the color check can tell."""
    m = vision.match(dim(shots["start"]), "enter_game/start", T, C)
    assert m.confidence > 0.95
    assert m.color_diff > C
    assert not m.found


def test_region_limits_the_search():
    button = noise(160, 80, seed=1)
    add_template("buttons/ok", button)
    img = screen((button, 600, 1000))
    assert vision.match(img, "buttons/ok", T, C, region=(500, 900, 400, 300)).center == (680, 1040)
    assert not vision.match(img, "buttons/ok", T, C, region=(0, 0, 400, 400)).found


def test_any_variant_matches():
    a, b = noise(120, 60, seed=1), noise(120, 60, seed=2)
    add_template("buttons/close", a)
    add_template("buttons/close", b)  # second image for the same id
    assert vision.match(screen((a, 10, 10)), "buttons/close", T, C).found
    assert vision.match(screen((b, 900, 1800)), "buttons/close", T, C).found
    assert not vision.match(screen(), "buttons/close", T, C).found


def test_template_bigger_than_region_is_skipped():
    add_template("screens/big", noise(500, 500, seed=1))
    assert not vision.match(screen(), "screens/big", T, C, region=(0, 0, 100, 100)).found


def test_match_settings_round_trip():
    tid = "enter_game/notice"
    assert vision.match_settings(tid) == {}
    vision.save_match_settings(tid, {"threshold": 0.8})
    vision.save_match_settings(tid, {"color_tolerance": 35})
    assert vision.match_settings(tid) == {"threshold": 0.8, "color_tolerance": 35}
    vision.save_match_settings(tid, {"threshold": None})
    assert vision.match_settings(tid) == {"color_tolerance": 35}
    path = vision.save_match_settings(tid, {"color_tolerance": None})
    assert not path.exists(), "an empty match.toml should be removed"
    assert vision.match_settings(tid) == {}


def test_match_toml_with_unknown_key_fails_clearly():
    (vision.IMAGES / "enter_game/start/match.toml").write_text("treshold = 0.8\n")
    vision.reload()
    with pytest.raises(ValueError, match="treshold"):
        vision.match_settings("enter_game/start")


@pytest.mark.parametrize("good", ["nav/home", "buttons/guild_donate", "a/b/c", "done/x1"])
def test_valid_ids(good):
    vision.check_id(good)


@pytest.mark.parametrize("bad", ["home", "Nav/Home", "nav/", "/home", "nav home", "nav-home/x", ""])
def test_invalid_ids(bad):
    with pytest.raises(ValueError):
        vision.check_id(bad)


def test_save_template_is_seen_at_once():
    assert not vision.exists("buttons/new")
    img = noise(50, 50, seed=3)
    add_template("buttons/new", img)
    assert vision.exists("buttons/new")
    assert "buttons/new" in vision.all_ids()
    assert vision.match(screen((img, 0, 0)), "buttons/new", T, C).found
