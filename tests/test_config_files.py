"""The real files in config/ and images/ load and fit together.

These catch typos and missing pieces before a run on the device does.
"""

from bsm import checklist, config, vision
from bsm.actions import load_actions
from bsm.routines import load_routines
from bsm.steps import STEPS


def test_settings_load_with_all_keys():
    s = config.load_settings()
    assert 0 < s.threshold <= 1
    assert s.color_tolerance >= 0
    assert {"after", "steps", "threshold", "color"} <= set(s.relax)
    assert {"distance", "duration", "max", "still"} <= set(s.swipe)
    assert {"device", "boot", "home", "screen"} <= set(s.timeouts)


def test_accounts_load_with_unique_names():
    accounts = config.load_accounts()
    assert accounts
    names = [a.name.lower() for a in accounts]
    assert len(names) == len(set(names))
    assert all(a.instance and a.device for a in accounts)


def test_all_actions_load():
    actions = load_actions()
    assert set(STEPS) <= set(actions), "built-in actions missing"
    for name, action in actions.items():
        assert action.label
        assert action.builtin or action.lines, f"action {name} has no steps"


def test_all_routines_load_and_only_use_known_actions():
    actions = load_actions()
    for name, routine in load_routines().items():
        assert routine.actions, f"routine {name} is empty"
        assert set(routine.actions) <= set(actions)


def test_every_template_used_by_an_action_has_an_image():
    missing = [i for i in checklist.words_in_actions(vision.ID_PATTERN) if not vision.exists(i)]
    assert not missing, f"capture these templates: {missing}"


def test_every_layout_key_used_by_an_action_is_set():
    layout = config.load_settings().layout
    missing = [k for k in checklist.words_in_actions(checklist.LAYOUT_KEY) if not checklist.layout_value(layout, k)]
    assert not missing, f"set these in config/layout.toml: {missing}"


def test_every_template_is_valid():
    ids = vision.all_ids()
    assert ids
    for template_id in ids:
        vision.check_id(template_id)
        for color, gray in vision.load(template_id):
            h, w = gray.shape
            assert 0 < w <= 1080 and 0 < h <= 1920, f"{template_id}: {w}x{h} is bigger than the screen"
        own = vision.match_settings(template_id)  # raises on unknown keys
        assert 0 < own.get("threshold", 0.5) <= 1, f"{template_id}: threshold out of range"
        assert own.get("color_tolerance", 0) >= 0, f"{template_id}: negative color_tolerance"


def test_enter_game_is_notice_then_start():
    action = load_actions()["enter_game"]
    assert action.label == "Enter Game"
    assert action.lines[0] == "wait enter_game/notice enter_game/consent 180"
    assert action.lines[-4:] == (
        "wait enter_game/notice 60", "tap 540 1800", "wait enter_game/start 60", "tap enter_game/start"
    )


def test_start_game_routine():
    assert load_routines()["start_game"].actions == ["launch", "enter_game"]


def test_discover_instances_reads_bluestacks_conf(tmp_path):
    conf = tmp_path / "bluestacks.conf"
    conf.write_text(
        'bst.instance.Pie64.adb_port="5555"\n'
        'bst.instance.Pie64.display_name="Recoil"\n'
        'bst.instance.Pie64_1.display_name="Fire"\n'
        'bst.instance.Pie64_1.status.adb_port="5565"\n'
        'bst.instance.Pie64_1.adb_port="5565"\n'
        'bst.instance.Pie64_9.display_name="NoPort"\n'
    )
    assert config.discover_instances(conf) == [
        config.Account("Recoil", "Pie64", "127.0.0.1:5555"),
        config.Account("Fire", "Pie64_1", "127.0.0.1:5565"),
    ]
    assert config.discover_instances(tmp_path / "missing.conf") == []
