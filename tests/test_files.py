"""Action and routine files: saving, loading, and clear errors for broken files."""

import pytest

from bsm import actions, routines
from bsm.actions import load_actions, save_action
from bsm.config import to_name
from bsm.routines import load_routines, save_routine


def test_action_round_trip():
    lines = ["wait screens/start 5", "tap 1 2", "swipe down", "home 30", "repeat 2: back", "tap? buttons/x"]
    save_action("daily_quest_a", 'Daily "Quest" A – ä', lines)
    action = load_actions()["daily_quest_a"]
    assert action.label == 'Daily "Quest" A – ä'
    assert action.lines == tuple(lines)
    assert not action.builtin


def test_save_action_refuses_lines_that_would_not_load():
    with pytest.raises(ValueError):
        save_action("broken", "Broken", ["tap 1 2", "fly away"])
    assert not (actions.ACTIONS_DIR / "broken.toml").exists()


def test_broken_action_file_names_file_and_line():
    (actions.ACTIONS_DIR / "oops.toml").write_text('label = "Oops"\nsteps = ["tap 1 2", "wiat screens/start"]\n')
    with pytest.raises(ValueError, match=r"oops\.toml 'wiat screens/start'"):
        load_actions()


def test_action_file_may_not_use_a_builtin_name():
    save_action("go_home", "Mine", ["back"])
    with pytest.raises(ValueError, match="built-in"):
        load_actions()


def test_action_file_name_must_be_lowercase():
    (actions.ACTIONS_DIR / "Daily.toml").write_text('steps = ["back"]\n')
    with pytest.raises(ValueError, match="lowercase"):
        load_actions()


def test_action_without_label_gets_one_from_its_name():
    (actions.ACTIONS_DIR / "claim_mail.toml").write_text('steps = ["back"]\n')
    assert load_actions()["claim_mail"].label == "Claim mail"


def test_routine_round_trip():
    save_action("daily_quest_a", "Daily Quest A", ["back"])
    save_routine("minimal_checkin", "Minimal Check-in", ["launch", "enter_game", "go_home", "daily_quest_a"])
    r = load_routines()["minimal_checkin"]
    assert r.label == "Minimal Check-in"
    assert r.actions == ["launch", "enter_game", "go_home", "daily_quest_a"]


def test_routine_with_unknown_action_fails_clearly():
    save_routine("bad", "Bad", ["launch", "daily_quest_z"])
    with pytest.raises(ValueError, match="daily_quest_z"):
        load_routines()


def test_routine_file_name_must_be_lowercase():
    (routines.ROUTINES_DIR / "Daily.toml").write_text('actions = ["launch"]\n')
    with pytest.raises(ValueError, match="lowercase"):
        load_routines()


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("Enter Game", "enter_game"),
        ("Daily Quest A", "daily_quest_a"),
        ("  Minimal Check-in! ", "minimal_check_in"),
        ("Guild: donate x4", "guild_donate_x4"),
        ("!!!", ""),
    ],
)
def test_to_name(title, name):
    assert to_name(title) == name


def test_resaving_a_routine_keeps_its_order():
    from bsm.routines import load_routines, save_routine
    save_routine("start_game", "Start game", ["launch"])
    assert list(load_routines())[0] == "start_game"
    assert load_routines()["start_game"].actions == ["launch"]
