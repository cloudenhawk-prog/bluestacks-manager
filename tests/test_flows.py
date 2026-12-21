"""Whole flows on a fake device: Enter Game, going home, routines, and run()."""

import shutil

import cv2
import pytest
from conftest import ACCOUNT, FakeDevice, add_template, dim, noise, reports, screen

from bsm import config, nav, vision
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


def test_enter_game_through_the_privacy_popup(make_session, shots):
    """privacy popup -> Settings -> Save + Exit -> Notice -> START."""
    consent = cv2.imread(str(config.SCREENSHOTS / "consent.png"))
    consent_settings = cv2.imread(str(config.SCREENSHOTS / "consent_settings.png"))

    def on_tap(device, x, y):
        nxt = {id(consent): consent_settings, id(consent_settings): shots["notice"],
               id(shots["notice"]): shots["start"], id(shots["start"]): shots["loading"]}
        device.show(nxt[id(device.current)])

    d = FakeDevice(shots["loading"], consent, on_tap=on_tap)
    load_actions()["enter_game"].run(make_session(d))
    (sx, sy), (vx, vy), notice, (tx, ty) = d.taps
    assert 640 < sx < 770 and 440 < sy < 476, "Settings"
    assert 590 < vx < 720 and 1782 < vy < 1820, "Save + Exit"
    assert notice == (540, 1800)
    assert abs(tx - 540) < 30 and 1650 < ty < 1850, "START"


def test_enter_game_fails_with_a_report_if_start_never_comes(make_session, shots, sandbox):
    d = FakeDevice(shots["notice"])  # tapping the Notice does nothing
    with pytest.raises(StepFailed, match="enter_game/start"):
        load_actions()["enter_game"].run(make_session(d))
    text = reports(sandbox)[0].read_text()
    assert "Where:    action enter_game > step 7 'wait enter_game/start 60'" in text


# -- go_home (synthetic home screen) ------------------------------------------

HOME_TAB = noise(200, 120, seed=31)
CITY_TAB = noise(200, 120, seed=32)
CLOSE = noise(80, 80, seed=33)
HOME_XY, CITY_XY, CLOSE_XY = (100, 1800), (700, 1800), (900, 300)
HOME = screen((HOME_TAB, *HOME_XY))
CITY = screen((CITY_TAB, *CITY_XY))
POPUP = screen((dim(HOME_TAB), *HOME_XY), (CLOSE, *CLOSE_XY))  # home, darkened by a popup


@pytest.fixture
def no_go_home(sandbox):
    """Start from no go_home images (the sandbox has copies of the real ones)."""
    shutil.rmtree(sandbox / "images" / "go_home", ignore_errors=True)
    vision.reload()


@pytest.fixture
def hub(settings, no_go_home):
    add_template(nav.HOME, HOME_TAB)
    add_template(nav.tab_id("stage"), CITY_TAB)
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


def test_go_home_needs_nav_home(make_session, no_go_home):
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


def test_routine_stops_without_nav_home(make_session, three_actions, no_go_home):
    d = FakeDevice(screen())
    s = make_session(d)
    ok = run_routine(s, Routine("r", "R", ["first", "broken", "last"]))
    assert not ok
    assert d.taps == [(1, 1)]
    assert any("Not run: last" in line for line in s.history)


def test_routine_failure_report_names_the_routine(make_session, three_actions, sandbox, no_go_home):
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


# -- go_home on the real popups recorded on Fire (screenshots/popups/) ----------

POPUPS = [  # in the order they came after START on 2026-12-19
    "play_games_profile", "offline_earnings", "congratulations", "limited_characters", "first_recharge",
    "evil_dragon_wedding", "aloha_bubble_island", "explore_mines", "fish_pass", "treasure_battle_pass",
    "familiar_pass", "destined_rendezvous",
]


def test_go_home_closes_the_real_popups(make_session):
    """Each popup is closed by its X, Not now, Claim or Tap to continue; home ends it."""
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / name))  # noqa: E731
    queue = [shot(f"popups/{name}.png") for name in POPUPS] + [shot("home.png")]

    def on_tap(device, x, y):
        queue.pop(0)
        device.show(queue[0])

    d = FakeDevice(shot("loading.png"), queue[0], on_tap=on_tap)
    nav.go_home(make_session(d), timeout=60)  # 12 popups; the suite's default is 1 s
    assert len(d.taps) == len(POPUPS)
    assert d.taps[0][1] > 1350, "Not now is at the bottom of the Play Games sheet"
    assert all(y < 1250 for _, y in d.taps[1:]), "never the price buttons or the bottom menu"


def test_go_home_switches_back_from_another_tab(make_session):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / "tabs" / f"{name}.png"))  # noqa: E731
    home = shot("home")
    d = FakeDevice(shot("stage"), on_tap=lambda device, x, y: device.show(home))
    nav.go_home(make_session(d))
    assert d.taps == [(90, 1850)]


# -- Ranking on the real screens (screenshots/ranking/, screenshots/drakenberg/) --------


class Game(FakeDevice):
    """FakeDevice whose swipes can change the screen too."""

    def __init__(self, *screens, on_tap=None, on_swipe=None):
        super().__init__(*screens, on_tap=on_tap)
        self.on_swipe = on_swipe

    def swipe(self, *args):
        super().swipe(*args)
        if self.on_swipe:
            self.on_swipe(self)


def ranking_game(already_claimed: bool = False, drop_every: int = 0):
    """The Ranking screens as a little state machine. drop_every=N ignores every Nth Respect tap (lag)."""
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, right, left = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/left")
    cross, server, board = shot("ranking/cross_server"), shot("ranking/server"), shot("ranking/leaderboard")
    reward, done = shot("ranking/respect_reward"), shot("ranking/respected")
    state = {"respects": 0, "menu": None, "taps": 0}

    def on_tap(d, x, y):
        cur = d.screens[0]  # what the game shows now (taps in a loop may come without screenshots)
        if (x, y) == (810, 1850):
            d.show(right)  # Drakenberg opens scrolled to the right (Golemore Mine guide)
        elif (cur is left or cur is right) and abs(x - 338) < 500 and abs(y - 630) < 25:
            d.show(cross)
        elif cur is cross and (x, y) == (290, 975) or cur is server and (x, y) == (537, 600):
            state["respects"] = 4 if already_claimed else 0
            d.show(done if already_claimed else board)
        elif (x, y) == (873, 1685) and cur is board:
            state["taps"] += 1
            if drop_every and state["taps"] % drop_every == 0:
                return  # the game missed this one
            state["respects"] += 1
            d.show(reward)
        elif (x, y) == (873, 1685) and cur is reward:
            d.show(done if state["respects"] == 4 else board)
        elif (x, y) == (75, 1850) and cur is done:
            d.show(cross if state["menu"] is None else server)
            state["menu"] = state["menu"] or "cross"
        elif (x, y) == (987, 1850) and cur is cross:
            state["menu"] = "server"
            d.show(server)
        elif (x, y) == (75, 1850) and cur is server:
            d.show(left)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(left))
    return d, left


def test_ranking_respects_cross_server_then_server(make_session):
    d, left = ranking_game()
    load_actions()["ranking"].run(make_session(d))
    assert d.taps[0] == (810, 1850), "starts by switching to Drakenberg"
    assert d.taps.count((873, 1685)) == 16, "4 Respects + 4 continues, twice"
    assert (290, 650) not in d.taps, "never the Cross Server portrait"
    assert d.screens[0] is left, "ends in Drakenberg, not Home"


def test_ranking_already_claimed_taps_nothing(make_session):
    d, _ = ranking_game(already_claimed=True)
    load_actions()["ranking"].run(make_session(d))
    assert (873, 1685) not in d.taps


def test_ranking_survives_a_missed_tap(make_session):
    d, left = ranking_game(drop_every=3)
    load_actions()["ranking"].run(make_session(d))
    assert d.taps.count((873, 1685)) > 16
    assert d.screens[0] is left


# -- Trading Post on the real screens (screenshots/trading_post/) ---------------------


def trading_post_game(used_up: bool = False):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, right, left = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/left")
    main, claimed, ticked = shot("trading_post/main"), shot("trading_post/claimed"), shot("trading_post/quick_on")
    dialog, results = shot("trading_post/quick_negotiate"), shot("trading_post/battle_results")

    def on_tap(d, x, y):
        cur = d.screens[0]
        if (x, y) == (810, 1850):
            d.show(right)
        elif cur is left and abs(x - 192) < 110 and abs(y - 1209) < 25:
            d.show(main)
        elif cur is main and (x, y) == (637, 285):
            d.show(claimed)
        elif cur is claimed and abs(x - 700) < 30 and abs(y - 1612) < 30:
            d.show(ticked)
        elif cur is ticked and (x, y) == (850, 1420):
            d.show(dialog)
        elif cur is dialog and abs(x - 540) < 80 and abs(y - 1642) < 40:
            d.show(dialog if used_up else results)  # used up: just a floating text
        elif cur is results and abs(x - 975) < 30 and abs(y - 202) < 30:
            d.show(ticked)
        elif cur is dialog and abs(x - 975) < 30 and abs(y - 258) < 30:
            d.show(ticked)
        elif cur is ticked and (x, y) == (75, 1850):
            d.show(left)

    return Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(left)), left


@pytest.mark.parametrize("used_up", [False, True])
def test_trading_post_claims_ticks_and_negotiates(make_session, used_up):
    d, left = trading_post_game(used_up)
    load_actions()["trading_post"].run(make_session(d))
    assert d.taps.count((850, 1420)) == 1, "negotiates once"
    assert d.screens[0] is left, "ends in Drakenberg"


def test_tab_backs_out_of_a_sub_menu(make_session):
    """Started inside the Trading Post (no bottom menu): tap the back arrow, then it's Drakenberg."""
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    inside, left = shot("trading_post/quick_on"), shot("drakenberg/left")
    d = FakeDevice(inside, on_tap=lambda d, x, y: d.show(left) if x < 150 and y > 1800 else None)
    nav.go_to(make_session(d), "drakenberg")
    assert len(d.taps) == 1 and d.taps[0][0] < 150 and d.taps[0][1] > 1800


# -- Hall of Fame on the real screens (screenshots/hall_of_fame/) ---------------------


@pytest.mark.parametrize(("fairy", "celebrated"), [(True, False), (False, False), (False, True)])
def test_hall_of_fame(make_session, fairy, celebrated):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, right, left = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/left")
    hf = {n: shot(f"hall_of_fame/{n}") for n in (
        "main_fairy", "main", "celebrated", "rising_prominent", "fairy_speech", "fairy_reward",
        "celebrate_speech", "celebrate_reward", "blessing")}
    after_fairy = hf["celebrated"] if celebrated else hf["main"]
    first = hf["main_fairy"] if fairy else after_fairy
    nxt = {  # tap anywhere on these -> next screen
        id(hf["fairy_speech"]): hf["fairy_reward"], id(hf["fairy_reward"]): after_fairy,
        id(hf["celebrate_speech"]): hf["celebrate_reward"], id(hf["celebrate_reward"]): hf["blessing"],
        id(hf["blessing"]): hf["celebrated"],
    }

    def on_tap(d, x, y):
        cur = d.screens[0]
        if (x, y) == (810, 1850):
            d.show(right)
        elif (cur is left or cur is right) and abs(x - 620) < 600 and abs(y - 1073) < 25:
            d.show(first)
        elif cur is hf["main_fairy"] and (x, y) == (100, 470):
            d.show(hf["rising_prominent"])
        elif cur is hf["rising_prominent"] and abs(x - 540) < 120 and abs(y - 1610) < 25:
            d.show(hf["fairy_speech"])
        elif cur is hf["main"] and abs(x - 540) < 90 and abs(y - 1580) < 60:
            d.show(hf["celebrate_speech"])
        elif id(cur) in nxt:
            d.show(nxt[id(cur)])
        elif (x, y) == (75, 1850) and cur is hf["celebrated"]:
            d.show(left)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(left))
    load_actions()["hall_of_fame"].run(make_session(d))
    assert ((100, 470) in d.taps) == fairy
    assert d.screens[0] is left, "ends in Drakenberg"
    if celebrated:
        assert (540, 1230) not in d.taps, "nothing to tap through"


# -- Roaming on the real screens (screenshots/roaming/) -------------------------------


@pytest.mark.parametrize(("start", "goes", "encounter"), [
    ("main", True, False), ("quick_off", True, False), ("main", True, True), ("main", True, 2), ("main", True, "contract"),
    ("letter", False, False), ("no_stamina", False, False)])
def test_roaming(make_session, start, goes, encounter):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, right, left = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/left")
    r = {n: shot(f"roaming/{n}") for n in (
        "main", "quick_off", "results", "no_stamina", "no_stamina_on", "encounter", "encounter_reward", "theater",
        "letter", "letter_story", "letter_narration", "letter_cutscene", "new_family", "invitation")}
    ticked = {id(r["quick_off"]): r["main"], id(r["no_stamina"]): r["no_stamina_on"]}
    seen: list[int] = []  # encounters finished

    def on_tap(d, x, y):
        cur = d.screens[0]
        if (x, y) == (810, 1850):
            d.show(right)
        elif (cur is left or cur is right) and abs(y - 1452) < 25 and abs(x - 550) < 500:
            d.show(r[start])
        elif id(cur) in ticked and abs(x - 329) < 30 and abs(y - 1700) < 30:
            d.show(ticked[id(cur)])
        elif cur is r["main"] and abs(x - 880) < 60 and abs(y - 1560) < 80:
            d.show(r["results"])
        elif cur is r["results"] and abs(x - 540) < 70 and abs(y - 1717) < 30:
            d.show({True: r["encounter"], 2: r["encounter"], "contract": r["letter"]}.get(encounter, r["no_stamina_on"]))
        elif cur is r["letter"] and (x, y) == (715, 705):
            d.show(r["letter_story"])
        elif cur is r["letter_story"] and abs(x - 960) < 80 and abs(y - 127) < 30:
            d.show(r["letter_narration"])
        elif cur is r["letter_narration"] and (x, y) == (540, 1500):
            d.show(r["letter_cutscene"])
        elif cur is r["letter_cutscene"] and (x, y) == (540, 1500):
            d.show(r["new_family"])
        elif cur is r["new_family"] and abs(x - 540) < 150 and abs(y - 1845) < 40:
            d.show(r["invitation"])
        elif cur is r["invitation"] and (x, y) == (540, 1500):
            d.show(r["no_stamina_on"])
        elif cur is r["encounter"] and abs(x - 960) < 80 and abs(y - 127) < 30:
            d.show(r["encounter_reward"])
        elif cur is r["encounter_reward"] and abs(x - 540) < 150 and abs(y - 1388) < 40:
            seen.append(1)
            d.show(r["encounter"] if encounter == 2 and len(seen) == 1 else r["theater"])
        elif (x, y) == (75, 1850) and (cur is r["no_stamina_on"] or cur is r["theater"]):
            d.show(left)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(left))
    load_actions()["roaming"].run(make_session(d))
    assert any(abs(x - 880) < 60 and abs(y - 1560) < 80 for x, y in d.taps) == goes
    if encounter == 2:
        assert len(seen) == 2, "both encounters"
    assert not any(abs(x - 848) < 90 and abs(y - 1085) < 40 for x, y in d.taps), "never the invitation's Go"
    assert d.screens[0] is left, "ends in Drakenberg"


# -- Banquet on the real screens (screenshots/banquet/) -------------------------------


@pytest.mark.parametrize(("quick_seat", "free"), [(True, 4), (False, 4), (True, 0), (True, 7)])
def test_banquet_attends_until_the_free_seats_are_used(make_session, quick_seat, free):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, right, left = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/left")
    b = {n: shot(f"banquet/{n}") for n in (
        "main", "list", "party", "party_quick_off", "choose_gift", "attended", "party_seated", "paid_gifts")}
    seats = {"free": free, "attended": 0}

    def on_tap(d, x, y):
        cur = d.screens[0]
        if (x, y) == (810, 1850):
            d.show(right)
        elif (cur is left or cur is right) and abs(y - 903) < 25:
            d.show(b["main"])
        elif cur is b["main"] and abs(x - 540) < 80 and abs(y - 1660) < 30:
            d.show(b["list"])
        elif cur is b["list"] and abs(x - 310) < 90 and abs(y - 958) < 30:
            d.show(b["party"] if quick_seat else b["party_quick_off"])
        elif cur is b["party_quick_off"] and abs(x - 462) < 25 and abs(y - 1530) < 25:
            d.show(b["choose_gift"])
        elif cur is b["choose_gift"] and (x, y) == (810, 696):
            d.show(b["party"])
        elif cur is b["party"] and abs(x - 540) < 110 and abs(y - 1622) < 30:
            if seats["free"]:
                seats["free"] -= 1
                seats["attended"] += 1
                d.show(b["attended"])
            else:
                d.show(b["paid_gifts"])
        elif cur is b["paid_gifts"]:
            assert (x, y) == (898, 466), f"only the paid chooser's X, not {(x, y)}"
            d.show(b["party"])
        elif cur is b["attended"] and abs(x - 540) < 150 and abs(y - 1230) < 40:
            d.show(b["party_seated"])
        elif (x, y) == (75, 1850) or (x < 150 and y > 1800):
            d.show(b["main"] if cur is b["party_seated"] or cur is b["party"] else left if cur is b["main"] else cur)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(left))
    key_back = d.back
    d.back = lambda: (key_back(), on_tap(d, 75, 1850))  # the Android back key acts like the arrow
    load_actions()["banquet"].run(make_session(d))
    assert d.screens[0] is left, "ends in Drakenberg"
    assert seats["attended"] == min(free, 4)
    assert ((810, 696) in d.taps) == (not quick_seat and free > 0), "Gift Money only when Quick Seat was off"
    assert not any(abs(x - 810) < 80 and 760 < y < 1350 for x, y in d.taps), "never a lower gift row"


# -- Guild on the real screens (screenshots/guild/) -----------------------------------


@pytest.mark.parametrize(("notice", "already"), [(True, False), (False, False), (False, True)])
def test_guild_donates_basic_four_times(make_session, notice, already):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, mid, right = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/right")
    g = {n: shot(f"guild/{n}") for n in ("notice", "main", "donation", "donated", "donation_done")}
    donations: list[int] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        if (x, y) == (810, 1850):
            d.show(mid)
        elif cur is right and abs(x - 308) < 80 and abs(y - 1215) < 25:
            d.show(g["notice"] if notice else g["main"])
        elif cur is g["notice"] and abs(x - 540) < 80 and abs(y - 1813) < 30:
            d.show(g["main"])
        elif cur is g["main"] and abs(x - 978) < 80 and abs(y - 1658) < 60:
            d.show(g["donation_done"] if already else g["donation"])
        elif cur is g["donation"] and abs(x - 894) < 110 and abs(y - 822) < 40:
            donations.append(1)
            d.show(g["donated"])
        elif cur is g["donated"] and abs(x - 540) < 150 and abs(y - 1167) < 40:
            d.show(g["donation_done"] if len(donations) == 4 else g["donation"])
        elif x < 150 and y > 1800:
            d.show(g["main"] if cur is g["donation_done"] else right if cur is g["main"] else cur)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(right))
    load_actions()["guild"].run(make_session(d))
    assert len(donations) == (0 if already else 4)
    assert d.screens[0] is right, "ends in Drakenberg"
    assert not any(abs(x - 894) < 120 and 1000 < y < 1600 for x, y in d.taps), "never a gem donation"


# -- Golemore Mine on the real screens (screenshots/golemore_mine/) -------------------


@pytest.mark.parametrize("fresh", [True, False])
def test_golemore_mine_auto_then_five_assists(make_session, fresh):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, mid, right = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/right")
    g = {n: shot(f"golemore_mine/{n}") for n in (
        "main", "battle", "done", "select_fellows", "fellow_selected", "assist_ready", "assist_cleared",
        "assist_used_up")}
    attacks: list[int] = []
    picked: list[tuple[int, int]] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        if (x, y) == (810, 1850):
            d.show(mid)
        elif cur is right and abs(x - 895) < 130 and abs(y - 966) < 25:
            d.show(g["main"])
        elif cur is g["main"] and abs(x - 536) < 90 and abs(y - 1595) < 30:
            d.show(g["battle"] if fresh else g["done"])
        elif cur is g["battle"] and abs(x - 856) < 30 and abs(y - 1304) < 30:
            d.show(g["done"])  # Auto fights everything
        elif cur is g["done"] and abs(x - 84) < 70 and abs(y - 1600) < 40:
            d.show(g["select_fellows"] if fresh and len(attacks) < 5 else g["assist_used_up"])
        elif cur is g["select_fellows"] and y in (800, 1200):
            picked.append((x, y))
            d.show(g["fellow_selected"])
        elif cur is g["fellow_selected"] and abs(x - 540) < 120 and abs(y - 1536) < 40:
            d.show(g["assist_ready"])
        elif cur is g["assist_ready"] and (x, y) == (540, 1030):
            attacks.append(1)
            d.show(g["assist_cleared"])
        elif cur is g["assist_cleared"] and (x, y) == (540, 1450):
            d.show(g["done"])
        elif (cur is g["assist_used_up"] or cur is g["select_fellows"]) and abs(x - 975) < 40 and abs(y - 268) < 40:
            d.show(g["done"])
        elif x < 150 and y > 1800:
            d.show(g["main"] if cur is g["done"] else right if cur is g["main"] else cur)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(right))
    load_actions()["golemore_mine"].run(make_session(d))
    assert d.screens[0] is right, "ends in Drakenberg"
    assert ((856, 1304) in d.taps) == fresh, "Auto only with attempts left"
    if fresh:
        assert picked == [(540, 1200), (244, 1200), (830, 800), (540, 800), (244, 800)], "5th to 1st"
        assert len(attacks) == 5
    else:
        assert not picked and not attacks


# -- Archdemon Temple on the real screens (screenshots/archdemon_temple/) -------------


@pytest.mark.parametrize("fresh", [True, False])
def test_archdemon_temple_fights_open_portraits(make_session, fresh):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, mid, right = shot("home"), shot("tabs/drakenberg"), shot("drakenberg/right")
    a = {n: shot(f"archdemon_temple/{n}") for n in (
        "main", "detail", "detail_done", "select_empty", "select_team", "confirm_partial", "battle", "results",
        "tasks", "tasks_done")}
    portraits = {1: (714, 560), 2: (244, 660), 3: (830, 1040), 4: (280, 1190), 5: (720, 1440)}
    used = {1: not fresh, 2: not fresh}
    opened: list[int] = []
    fought: list[int] = []
    picks: list[tuple[int, int]] = []
    state = {"at": 0}
    gifts: list[int] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        if cur is a["main"] and (x, y) == (88, 1520):
            d.show(a["tasks"] if fresh and not gifts else a["tasks_done"])
        elif cur is a["tasks"] and abs(x - 925) < 40 and abs(y - 447) < 40:
            gifts.append(1)
            d.show(a["tasks_done"])
        elif (cur is a["tasks"] or cur is a["tasks_done"]) and x < 150 and y > 1800:
            d.show(a["main"])
        elif (x, y) == (810, 1850):
            d.show(mid)
        elif cur is right and abs(x - 787) < 130 and abs(y - 664) < 25:
            d.show(a["main"])
        elif cur is a["main"] and (x, y) in portraits.values():
            k = next(k for k, p in portraits.items() if p == (x, y))
            opened.append(k)
            state["at"] = k
            d.show(a["detail_done"] if used.get(k, True) else a["detail"])
        elif cur is a["detail"] and abs(x - 540) < 120 and abs(y - 1686) < 30:
            picks.clear()
            d.show(a["select_empty"])
        elif cur is a["select_empty"] and y in (900, 1264):
            picks.append((x, y))
            if len(picks) == 6:
                d.show(a["select_team"])
        elif cur is a["select_team"] and abs(x - 865) < 100 and abs(y - 1672) < 30:
            d.show(a["confirm_partial"] if state["at"] == 2 else a["battle"])
        elif cur is a["confirm_partial"] and abs(x - 755) < 80 and abs(y - 1083) < 35:
            d.show(a["battle"])
        elif cur is a["battle"] and abs(x - 905) < 80 and abs(y - 1412) < 30:
            d.show(a["results"])
        elif cur is a["results"] and abs(x - 540) < 100 and abs(y - 1606) < 20:
            fought.append(state["at"])
            used[state["at"]] = True
            d.show(a["detail_done"])
        elif x < 150 and y > 1800:
            d.show(a["main"] if cur is a["detail"] or cur is a["detail_done"] else right if cur is a["main"] else cur)

    d = Game(home, on_tap=on_tap, on_swipe=lambda d: d.show(right))
    load_actions()["archdemon_temple"].run(make_session(d))
    assert d.screens[0] is right, "ends in Drakenberg"
    assert opened == [1, 2], "locked portraits 3-5 are never pressed"
    assert fought == ([1, 2] if fresh else [])
    assert len(gifts) == (1 if fresh else 0), "green gifts turned in"


# -- Stage > campaign on the real screens (screenshots/stage/) ------------------------


@pytest.mark.parametrize("event, boss_first, boss_next", [
    (None, False, False),
    ("notice", False, False),
    ("question", False, False),
    ("assign", False, False),
    ("unlocked", False, False),
    ("question", True, False),
    (None, False, True),
])
def test_campaign_presses_go_once(make_session, event, boss_first, boss_next):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home = shot("home")
    st = {n: shot(f"stage/{n}") for n in (
        "main", "after_go", "notice", "question", "question_reward", "assign", "assign_reward",
        "unlocked", "boss", "negotiate", "boss_reward")}
    gos: list[int] = []
    bosses: list[int] = []
    tab = st["boss"] if boss_first else st["main"]

    def after_go():
        return st["boss"] if boss_next else st["after_go"]

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=90, h=35: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        if near(540, 1850, 700, 80) and y > 1780:  # bottom menu
            d.show(tab if not gos and not bosses else (after_go() if gos else st["main"]))
        elif (cur is st["main"] or cur is st["after_go"]) and near(880, 1565, 110, 60):
            gos.append(1)
            d.show(st[event] if event else after_go())
        elif cur is st["boss"] and near(880, 1578, 110, 60):
            d.show(st["negotiate"])
        elif cur is st["negotiate"] and near(560, 1627, 200, 40):
            bosses.append(1)
            d.show(st["boss_reward"])
        elif cur is st["boss_reward"] and near(540, 1450, 300, 60):
            d.show(st["main"])
        elif cur is st["notice"] and near(540, 1346):
            d.show(after_go())
        elif cur is st["question"] and near(272, 940, 80, 40):
            d.show(st["question_reward"])
        elif cur is st["question_reward"] and near(540, 1500, 300, 50):
            d.show(after_go())
        elif cur is st["assign"] and near(295, 1653, 120, 35):
            d.show(st["assign_reward"])
        elif cur is st["assign_reward"] and near(540, 1370, 300, 50):
            d.show(after_go())
        elif cur is st["unlocked"] and near(294, 1410, 100, 35):
            d.show(after_go())

    d = Game(home, on_tap=on_tap)
    load_actions()["campaign"].run(make_session(d))
    assert len(gos) == 1, "exactly one Go"
    assert len(bosses) == (1 if boss_first else 0), "a boss is fought only before the Go"
    assert d.screens[0] is (st["boss"] if boss_next else st["after_go"])


# -- Village: Farmstead and Building upgrade (screenshots/village/) ------------------


def test_farmstead_taps_the_scarecrow(make_session):
    left = cv2.imread(str(config.SCREENSHOTS / "village/left.png"))
    d = Game(cv2.imread(str(config.SCREENSHOTS / "home.png")),
             on_tap=lambda d, x, y: d.show(left) if y > 1780 else None)
    load_actions()["farmstead"].run(make_session(d))
    taps = [t for t in d.taps if t[1] < 1780]
    assert taps == [(607, 1385), (607, 1385)], "only the scarecrow, twice"
    assert d.screens[0] is left


@pytest.mark.parametrize("x10", [False, True])
def test_building_hires_on_x1(make_session, x10):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, b1, b10 = shot("village/left"), shot("village/building"), shot("village/building_x10")
    hires: list[str] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        if y > 1780 and x > 150:
            d.show(left)
        elif cur is left and abs(x - 554) < 60 and abs(y - 840) < 60:
            d.show(b10 if x10 else b1)
        elif cur is b10 and abs(x - 938) < 35 and abs(y - 998) < 20:
            d.show(b1)
        elif (cur is b1 or cur is b10) and abs(x - 898) < 80 and abs(y - 1077) < 30:
            hires.append("x1" if cur is b1 else "x10")
        elif (cur is b1 or cur is b10) and x < 150 and y > 1800:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap)
    load_actions()["building"].run(make_session(d))
    assert hires == ["x1"] * 6
    assert d.screens[0] is left


# -- Village > Mini Games > Inn (screenshots/inn/) -----------------------------------


@pytest.mark.parametrize("case", ["normal", "guest", "served"])
def test_inn_serves_once(make_session, case):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left = shot("village/left")
    i = {n: shot(f"inn/{n}") for n in (
        "mini_games", "main", "main_guest", "main_auto_on", "serve_blocked", "guest_talk", "dishes",
        "cutscene", "story", "gift", "served", "use_item")}
    state = {"talk": 0, "cut": 0, "served": case == "served"}
    serves: list[str] = []

    def inn_screen():
        return i["served"] if state["served"] else i["main"]

    def on_tap(d, x, y):
        cur = d.screens[0]
        assert not (cur is i["use_item"] and abs(y - 1250) < 60), "never Use"
        assert not (cur is i["gift"] and abs(y - 1440) < 50), "never Activate"
        if cur is left and abs(x - 990) < 100 and abs(y - 1610) < 40:
            d.show(i["mini_games"])
        elif cur is i["mini_games"] and abs(x - 292) <= 40 and abs(y - 716) <= 30:  # the card's Go button
            d.show(i["main_guest"] if case == "guest" else inn_screen())
        elif cur is i["main_guest"] and abs(x - 752) < 30 and abs(y - 1722) < 30:
            d.show(i["main_auto_on"])
        elif abs(x - 855) < 60 and abs(y - 1500) < 60 and any(cur is i[n] for n in ("main_auto_on", "main", "served")):
            if cur is i["main_auto_on"]:
                d.show(i["serve_blocked"])
            elif state["served"]:
                d.show(i["use_item"])
            else:
                serves.append("serve")
                state["served"] = True
                d.show(i["served"])
        elif cur is i["use_item"] and abs(x - 975) < 40 and abs(y - 578) < 40:
            d.show(i["served"])
        elif cur is i["serve_blocked"] and abs(x - 710) < 60 and abs(y - 1440) < 60:
            d.show(i["guest_talk"])
        elif cur is i["guest_talk"] and (x, y) == (540, 1846):
            state["talk"] += 1
            if state["talk"] == 3:
                d.show(i["dishes"])
        elif cur is i["dishes"] and (x, y) == (534, 1572):
            d.show(i["cutscene"])
        elif cur is i["cutscene"] and (x, y) == (540, 1846):
            state["cut"] += 1
            if state["cut"] == 3:
                d.show(i["story"])
        elif cur is i["story"] and abs(x - 950) < 60 and abs(y - 125) < 30:
            d.show(i["gift"])
        elif cur is i["gift"] and abs(x - 540) < 100 and abs(y - 1650) < 40:
            d.show(i["main"])
        elif y > 1780 and x > 150:
            d.show(left)
        elif x < 150 and y > 1800:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap)
    load_actions()["inn"].run(make_session(d))
    assert serves == ([] if case == "served" else ["serve"])
    assert d.screens[0] is left
    if case == "guest":
        assert (752, 1722) in d.taps, "Auto Serve ticked"


# -- Village > Mini Games > Apothecary (screenshots/apothecary/) ---------------------


@pytest.mark.parametrize("free", [True, False])
def test_apothecary_free_idle_and_restock(make_session, free):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, mg = shot("village/left"), shot("inn/mini_games")
    a = {n: shot(f"apothecary/{n}") for n in ("main", "details", "details_used", "quick_idle", "restocked")}
    done: list[str] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        if cur is left and abs(x - 990) < 100 and abs(y - 1610) < 40:
            d.show(mg)
        elif cur is mg and abs(x - 788) <= 40 and abs(y - 716) <= 30:  # the card's Go button
            d.show(a["main"])
        elif cur is a["main"] and abs(x - 827) < 80 and abs(y - 1082) < 30:
            d.show(a["details"] if free else a["details_used"])
        elif cur is a["details"] and abs(x - 926) < 40 and abs(y - 1452) < 50:
            d.show(a["quick_idle"])
        elif cur is a["details_used"] and abs(x - 926) < 60 and abs(y - 1460) < 80:
            raise AssertionError("Quick Idle pressed without Free")
        elif cur is a["quick_idle"] and abs(x - 750) < 70 and abs(y - 1120) < 30:
            done.append("claim")
            d.show(a["details_used"])
        elif (cur is a["details"] or cur is a["details_used"]) and abs(x - 540) < 60 and abs(y - 1480) < 30:
            d.show(a["main"])
        elif cur is a["main"] and abs(x - 932) < 80 and abs(y - 1650) < 50:
            done.append("restock")
            d.show(a["restocked"])
        elif cur is a["restocked"] and abs(x - 540) < 60 and abs(y - 1222) < 30:
            d.show(a["main"])
        elif y > 1780:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap)
    load_actions()["apothecary"].run(make_session(d))
    assert done == (["claim", "restock"] if free else ["restock"])
    assert d.screens[0] is left


# -- Village > Mini Games > Familiar (screenshots/familiar/) -------------------------


@pytest.mark.parametrize("fresh", [True, False])
def test_familiar_dispatch_tower_explore_quest(make_session, fresh):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, mg = shot("village/left"), shot("inn/mini_games")
    f = {n: shot(f"familiar/{n}") for n in (
        "main", "main_exploring", "main_done", "dispatch", "dispatch_running", "tower", "earnings",
        "earnings_reward", "earnings_empty", "explore", "auto_settings", "auto_exploring", "quest_reward")}
    done: list[str] = []
    st = {"home": f["main"] if fresh else f["main_done"]}

    def on_tap(d, x, y):
        cur = d.screens[0]
        assert not (cur is f["dispatch_running"] and abs(y - 1667) < 40), "never Cancel"
        near = lambda cx, cy, w=80, h=35: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        homes = (f["main"], f["main_exploring"], f["main_done"])
        if cur is left and near(990, 1610, 100, 40):
            d.show(mg)
        elif cur is mg and abs(x - 292) <= 40 and abs(y - 1336) <= 30:  # the card's Go button
            d.show(st["home"])
        elif any(cur is h for h in homes) and near(625, 369, 150):
            d.show(f["dispatch"] if fresh and "dispatch" not in done else f["dispatch_running"])
        elif cur is f["dispatch"] and near(540, 1667):
            done.append("dispatch")
            d.show(f["dispatch_running"])
        elif any(cur is h for h in homes) and near(855, 1189, 150):
            d.show(f["tower"])
        elif cur is f["tower"] and near(985, 1682, 100):
            d.show(f["earnings"] if fresh and "claim" not in done else f["earnings_empty"])
        elif cur is f["earnings"] and near(540, 1381):
            done.append("claim")
            d.show(f["earnings_reward"])
        elif cur is f["earnings_reward"] and near(540, 1168, 150):
            d.show(f["earnings_empty"])
        elif cur is f["earnings_empty"] and near(975, 391, 40, 40):
            d.show(f["tower"])
        elif any(cur is h for h in homes) and near(905, 1710, 110):
            d.show(f["explore"] if fresh and "explore" not in done else f["auto_exploring"])
        elif cur is f["explore"] and near(965, 1340, 90):
            d.show(f["auto_settings"])
        elif cur is f["auto_settings"] and near(540, 1563):
            done.append("explore")
            d.show(f["auto_exploring"])
        elif any(cur is h for h in homes) and near(446, 1548, 40, 40):
            done.append("quest")
            d.show(f["quest_reward"])
        elif cur is f["quest_reward"] and near(540, 1168, 150):
            st["home"] = f["main_done"]
            d.show(f["main_done"])
        elif x < 150 and y > 1800:
            home = f["main_exploring"] if fresh and "quest" not in done else st["home"]
            d.show(home if not any(cur is h for h in homes) else left)
        elif y > 1780:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap)
    load_actions()["familiar"].run(make_session(d))
    assert done == (["dispatch", "claim", "explore", "quest"] if fresh else [])
    assert d.screens[0] is left


# -- Village > School (screenshots/school/) --------------------------------------------


def test_school_names_educates_and_graduates(make_session):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, v2 = shot("village/left"), shot("school/village_2")
    s = {n: shot(f"school/{n}") for n in (
        "empty_slot", "name", "educate", "educate_3", "educating", "restore_ep", "no_ep", "no_ep_2",
        "graduate", "graduation", "graduation_unite", "after_graduate")}
    st = {"named": False, "ep": True, "polls": 0}
    done: list[str] = []
    slot_x = {343: 2, 540: 3}

    def on_swipe(d):
        x1, _, x2, _ = d.swipes[-1][:4]
        if d.screens[0] is left and x2 < x1:
            d.show(v2)

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=70, h=35: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        empty = (s["empty_slot"], s["after_graduate"])
        assert not (any(cur is e for e in empty) and near(540, 1270)), "never Go on an empty slot"
        assert not (cur is s["restore_ep"] and abs(y - 1410) < 60), "never spend Focus Candy"
        assert not (cur is s["graduation_unite"] and near(722, 1690)), "never Unite"
        if cur is v2 and near(887, 1180, 80, 60):
            d.show(s["empty_slot"])
        elif y == 1610 and x in slot_x:
            k = slot_x[x]
            if not st["named"]:
                d.show(s["name"])
            elif "educate" not in done:
                d.show(s["educate"] if k == 2 else s["educate_3"])
            elif "graduate" in done:
                d.show(s["after_graduate"])
            else:
                d.show(s["no_ep_2"] if k == 2 else s["graduate"] if "restore" in done else s["no_ep"])
        elif cur is s["name"] and near(540, 1270):
            st["named"] = True
            done.append("name")
            d.show(s["educate"])
        elif any(cur is e for e in (s["educate"], s["educate_3"], s["no_ep"], s["no_ep_2"])) and near(540, 1302, 90, 60):
            done.append("educate" if st["ep"] else "educate_no_ep")
            d.show(s["educating"] if st["ep"] else s["restore_ep"])
            st["ep"] = False
        elif cur is s["restore_ep"] and near(975, 419, 40, 40):
            done.append("restore")
            d.show(s["no_ep_2"])
        elif cur is s["graduate"] and near(542, 1306, 90, 60):
            done.append("graduate")
            d.show(s["graduation"])
        elif cur is s["graduation"] and near(540, 1690):
            done.append("ok")
            d.show(s["graduation_unite"])
        elif cur is s["graduation_unite"] and near(340, 1690):
            done.append("ok")
            d.show(s["after_graduate"])
        elif x < 150 and y > 1800:
            d.show(left)
        elif y > 1780:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap, on_swipe=on_swipe)
    real_capture = d.screenshot

    def screenshot():  # educating ends with the Restore EP popup after a few looks
        if d.screens[0] is s["educating"]:
            st["polls"] += 1
            if st["polls"] > 3:
                d.show(s["restore_ep"])
        return real_capture()

    d.screenshot = screenshot
    load_actions()["school"].run(make_session(d))
    assert done[:2] == ["name", "educate"]
    assert done.count("graduate") == 1 and done.count("ok") == 2
    assert "restore" in done
    assert d.screens[0] is left


# -- Village > Union Hall (screenshots/union_hall/) -------------------------------------


@pytest.mark.parametrize("available", [0, 2])
def test_union_hall_starts_cross_server_searches(make_session, available):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, v = shot("village/left"), shot("school/village_union")
    u = {n: shot(f"union_hall/{n}") for n in ("list", "popup", "requirement", "all_searching")}
    st = {"left": available}
    posted: list[str] = []

    def on_swipe(d):
        x1, _, x2, _ = d.swipes[-1][:4]
        if d.screens[0] is left and x2 < x1:
            d.show(v)

    def lst():
        return u["list"] if st["left"] else u["all_searching"]

    def on_tap(d, x, y):
        cur = d.screens[0]
        assert not (cur is u["popup"] and x > 700 and y < 1400), "never Union on another player's graduate"
        if cur is v and abs(x - 785) < 80 and abs(y - 1352) < 40:  # just under the label (tap_dy 25)
            d.show(lst())
        elif cur is u["list"] and abs(x - 842) < 80 and abs(y - 832) < 30:
            d.show(u["popup"])
        elif cur is u["popup"] and abs(x - 540) < 100 and abs(y - 1585) < 40:
            d.show(u["requirement"])
        elif cur is u["requirement"] and abs(x - 540) < 70 and abs(y - 1167) < 30:
            posted.append("post")
            st["left"] -= 1
            d.show(lst())
        elif y > 1780:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap, on_swipe=on_swipe)
    load_actions()["union_hall"].run(make_session(d))
    assert len(posted) == available
    assert d.screens[0] is left


# -- Village > Field Trip (screenshots/field_trip/) -------------------------------------


@pytest.mark.parametrize("misclick", [False, True])
def test_field_trip_runs_once(make_session, misclick):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, v = shot("village/left"), shot("school/village_union")
    main, rewards, after = shot("field_trip/main"), shot("field_trip/rewards"), shot("field_trip/main_after")
    union = shot("union_hall/list")
    st = {"miss": misclick}
    trips: list[str] = []

    def on_swipe(d):
        x1, _, x2, _ = d.swipes[-1][:4]
        if d.screens[0] is left and x2 < x1:
            d.show(v)

    def on_tap(d, x, y):
        cur = d.screens[0]
        if cur is v and abs(x - 917) < 60 and abs(y - 1378) < 15:
            d.show(union if st["miss"] else main)
            st["miss"] = False
        elif (cur is main or cur is after) and abs(x - 880) < 120 and abs(y - 1572) < 40:
            trips.append("trip")
            d.show(rewards)
        elif cur is rewards and abs(x - 540) < 60 and abs(y - 1710) < 30:
            d.show(after)
        elif y > 1780:
            d.show(left)

    d = Game(shot("home"), on_tap=on_tap, on_swipe=on_swipe)
    load_actions()["field_trip"].run(make_session(d))
    assert trips == ["trip"]
    assert d.screens[0] is left


# -- Home > Family: Dates (screenshots/dates/) -----------------------------------------


@pytest.mark.parametrize(("dp", "children"), [(True, 3), (True, 0), (False, 0)])
def test_dates_auto_date_and_adopt(make_session, dp, children):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, mid, left = shot("home"), shot("dates/home_mid"), shot("dates/home_left")
    fam, res, adopt, use = (shot(f"dates/{n}") for n in ("family", "results", "adopt", "use_item"))
    st = {"kids": children}
    done: list[str] = []

    def on_swipe(d):
        x1, _, x2, _ = d.swipes[-1][:4]
        if x2 > x1:
            d.show(left if d.screens[0] is mid else mid if d.screens[0] is home else d.screens[0])

    def on_tap(d, x, y):
        cur = d.screens[0]
        assert not (cur is adopt and x > 600 and abs(y - 1617) < 40), "never Go Educate"
        assert not (cur is use and abs(y - 1250) < 60), "never Use"
        if cur is left and abs(x - 500) < 70 and abs(y - 1377) < 30:
            d.show(fam)
        elif cur is fam and abs(x - 875) < 90 and abs(y - 1712) < 30:
            done.append("date")
            d.show(res if dp else use)
        elif cur is use and abs(x - 975) < 40 and abs(y - 578) < 40:
            d.show(fam)
        elif cur is res and (x, y) == (540, 1560):
            d.show(adopt if st["kids"] else fam)
        elif cur is adopt and abs(x - 295) < 60 and abs(y - 1617) < 30:
            done.append("ok")
            st["kids"] -= 1
            d.show(adopt if st["kids"] else fam)
        elif y > 1780:
            d.show(home)

    d = Game(home, on_tap=on_tap, on_swipe=on_swipe)
    load_actions()["dates"].run(make_session(d))
    assert done == ["date"] + ["ok"] * children
    assert d.screens[0] is home


# -- Home > Tasks (screenshots/tasks/) --------------------------------------------------


@pytest.mark.parametrize("start_on_achievement", [False, True])
def test_tasks_claims_and_opens_chests(make_session, start_on_achievement):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home = shot("tasks/home")
    t = {n: shot(f"tasks/{n}") for n in (
        "daily_before", "claimed_rewards", "daily_unlocked", "chest_rewards", "daily_opened",
        "locked_preview", "achievement")}
    done: list[str] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        assert not (cur is t["achievement"] and x > 700 and y < 1700), "never claim achievements"
        if cur is home and near(980, 1160, 50, 60):
            d.show(t["achievement"] if start_on_achievement else t["daily_before"])
        elif cur is t["achievement"] and near(995, 1850, 80, 70):
            d.show(t["daily_before"])
        elif cur is t["daily_before"] and near(890, 693, 80):
            done.append("claim")
            d.show(t["claimed_rewards"])
        elif cur is t["claimed_rewards"] and near(540, 1292, 150):
            d.show(t["daily_unlocked"])
        elif cur is t["daily_unlocked"] and (x, y) == (437, 292):
            done.append("chest")
            d.show(t["chest_rewards"])
        elif cur is t["chest_rewards"] and near(540, 1206, 150):
            d.show(t["daily_opened"])
        elif cur is t["daily_opened"] and (x, y) == (692, 292):
            done.append("preview")
            d.show(t["locked_preview"])
        elif cur is t["locked_preview"] and (x, y) == (540, 112):
            d.show(t["daily_opened"])
        elif y > 1780 and x < 150:
            d.show(home)

    d = Game(home, on_tap=on_tap)
    load_actions()["tasks"].run(make_session(d))
    assert done == ["claim", "chest", "preview"]
    assert d.screens[0] is home


# -- Home > Family Gift & Skill (screenshots/family_gift/) ------------------------------


@pytest.mark.parametrize("first_maxed", [False, True])
def test_family_gift_and_skill(make_session, first_maxed):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, mid, left = shot("home"), shot("dates/home_mid"), shot("dates/home_left")
    fam = shot("dates/family")
    g = {n: shot(f"family_gift/{n}") for n in (
        "member", "gift_window", "gifted", "skills", "search3_1", "search3_2", "fathomed_4")}
    done: list[str] = []

    def on_swipe(d):
        x1, _, x2, _ = d.swipes[-1][:4]
        if x2 > x1:
            d.show(left if d.screens[0] is mid else mid if d.screens[0] is home else d.screens[0])

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        assert not ((cur is g["gift_window"] or cur is g["gifted"]) and x > 540 and abs(y - 1792) < 40), "never Batch Gift"
        assert not (abs(y - 1677) < 40 and 380 < x < 680), "never Advanced"
        if cur is left and near(500, 1377, 70):
            d.show(fam)
        elif cur is fam and (x, y) == (200, 480):
            d.show(g["member"])
        elif cur is g["member"] and near(975, 1677, 70, 50):
            d.show(g["gift_window"])
        elif cur is g["gift_window"] and near(305, 1792):
            done.append("gift")
            d.show(g["gifted"])
        elif cur is g["gifted"] and near(1002, 1282, 40, 40):
            d.show(g["member"])
        elif cur is g["member"] and near(640, 1882, 60, 40):
            d.show(g["search3_1"] if first_maxed else g["skills"])
        elif cur is g["search3_1"] and 960 < y < 1420:
            done.append("pick")
            d.show(g["search3_2"])
        elif (cur is g["skills"] or cur is g["search3_2"]) and near(855, 1677, 70):
            done.append("fathom")
            d.show(g["fathomed_4"])
        elif cur is g["fathomed_4"] and near(1002, 833, 40, 40):
            d.show(g["member"])
        elif y > 1780 and x < 150:
            d.show(fam if cur is g["member"] else home)

    d = Game(home, on_tap=on_tap, on_swipe=on_swipe)
    load_actions()["family_gift"].run(make_session(d))
    assert done == ["gift"] + (["pick"] if first_maxed else []) + ["fathom"]
    assert d.screens[0] is home


# -- Home > Artifacts (screenshots/artifacts/) ------------------------------------------


@pytest.mark.parametrize("ur", [False, True])
def test_artifacts_reforges_once(make_session, ur):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home, mid = shot("home"), shot("dates/home_mid")
    a = {n: shot(f"artifacts/{n}") for n in (
        "home_left", "list", "artifact", "node", "reforged_4", "ur_artifact", "ur_reforge_panel")}
    art, panel = (a["ur_artifact"], a["ur_reforge_panel"]) if ur else (a["artifact"], a["node"])
    done: list[str] = []

    def on_swipe(d):
        x1, _, x2, _ = d.swipes[-1][:4]
        if x2 > x1:
            cur = d.screens[0]
            d.show(a["home_left"] if cur is mid else mid if cur is home else cur)

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        assert not (cur is panel and abs(y - 1655) < 50 and x < 600), "never Advanced / Auto Reforge"
        assert not (cur is panel and near(810, 1500, 60, 50)), "never the New check"
        if cur is a["home_left"] and near(865, 970, 80):
            d.show(a["list"])
        elif cur is a["list"] and (x, y) == (203, 480):
            d.show(art)
        elif cur is art and (x, y) == (153, 1325):
            d.show(panel)
        elif cur is panel and near(810, 1654, 90):
            done.append("reforge")
            d.show(a["reforged_4"])
        elif near(1009, 664, 40, 40):
            d.show(art)
        elif y > 1780 and x < 150:
            d.show(a["list"] if cur is art else home)

    d = Game(home, on_tap=on_tap, on_swipe=on_swipe)
    load_actions()["artifacts"].run(make_session(d))
    assert done == ["reforge"]
    assert d.screens[0] is home


# -- Home > Mails (screenshots/mails/) ---------------------------------------------------


@pytest.mark.parametrize("fresh", [True, False])
def test_mails_claims_daily_and_system(make_session, fresh):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    m = {n: shot(f"mails/{n}") for n in (
        "home", "daily", "daily_rewards", "daily_claimed", "system", "system_rewards", "system_claimed")}
    daily, system = (m["daily"], m["system"]) if fresh else (m["daily_claimed"], m["system_claimed"])
    done: list[str] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        assert not (abs(y - 1420) < 50 and x < 540), "never Delete Read"
        if cur is m["home"] and near(980, 1307, 50, 40):
            d.show(daily)
        elif near(790, 1420, 120):
            if cur is m["daily"]:
                done.append("daily")
                d.show(m["daily_rewards"])
            elif cur is m["system"]:
                done.append("system")
                d.show(m["system_rewards"])
        elif cur is m["daily_rewards"] and near(540, 1250, 150):
            d.show(m["daily_claimed"])
        elif cur is m["system_rewards"] and near(540, 1375, 150):
            d.show(m["system_claimed"])
        elif near(870, 1570, 80, 40) and (cur is daily or cur is m["daily_claimed"]):
            d.show(system)
        elif near(975, 295, 40, 40):
            d.show(m["home"])

    d = Game(m["home"], on_tap=on_tap)
    load_actions()["mails"].run(make_session(d))
    assert done == (["daily", "system"] if fresh else [])
    assert d.screens[0] is m["home"]


# -- Home > Profile (screenshots/profile/) -----------------------------------------------


@pytest.mark.parametrize("unclaimed", [True, False])
def test_profile_claims_rank_reward(make_session, unclaimed):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home = shot("mails/home")
    p = {n: shot(f"profile/{n}") for n in ("profile", "rewards", "claimed")}
    done: list[str] = []

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        assert not near(540, 1670, 160, 50), "never Upgrade"
        if cur is home and (x, y) == (90, 90):
            d.show(p["profile"] if unclaimed else p["claimed"])
        elif cur is p["profile"] and near(965, 1145, 50, 50):
            done.append("chest")
            d.show(p["rewards"])
        elif cur is p["rewards"] and near(540, 1168, 150):
            d.show(p["claimed"])
        elif y > 1780 and x < 150:
            d.show(home)

    d = Game(home, on_tap=on_tap)
    load_actions()["profile"].run(make_session(d))
    assert done == (["chest"] if unclaimed else [])
    assert d.screens[0] is home


# -- Shop > Bundles (screenshots/shop_bundles/) -------------------------------------------


@pytest.mark.parametrize("opens_on_item_shop", [False, True])
def test_shop_bundles_claims_free_on_every_tab(make_session, opens_on_item_shop):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    home = shot("mails/home")
    b = {n: shot(f"shop_bundles/{n}") for n in ("rewards", "tab3_claimed", "opens_item_shop", "paid_dialog")}
    # the 8 tabs of 2026-12-20; tab 2 (Lucky Bubble) has the only Free
    tabs = [shot(f"shop_bundles/tabs/start_{i}") for i in range(1, 6)] + [
        shot(f"shop_bundles/tabs/end_{i}") for i in (3, 2, 1)]
    st = {"off": 0, "tab": 0, "seen": set()}
    done: list[str] = []
    max_off = 116 + 7 * 190 - 965

    def on_swipe(d):
        x1, y1, x2, _ = d.swipes[-1][:4]
        if abs(y1 - 213) < 40:
            st["off"] = min(max_off, max(0, st["off"] + (x1 - x2)))

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        if cur is home and near(980, 1560, 60, 60):
            d.show(b["opens_item_shop"] if opens_on_item_shop else tabs[0])
        elif cur is b["opens_item_shop"] and near(815, 1880, 80, 50):
            d.show(tabs[0])
        elif y == 213 and cur is not b["opens_item_shop"]:
            k = round((x - 116 + st["off"]) / 190)
            if 0 <= k < len(tabs) and abs(x - (116 + 190 * k - st["off"])) < 85:
                st["tab"] = k
                st["seen"].add(k)
                d.show(b["tab3_claimed"] if k == 2 and "free" in done else tabs[k])
        elif near(853, 681, 120, 40) and cur is not b["rewards"]:
            assert cur is tabs[2], "pressed a priced pack"
            done.append("free")
            d.show(b["rewards"])
        elif cur is b["rewards"] and near(540, 1168, 150):
            d.show(b["tab3_claimed"])
        elif y > 1780 and x < 150:
            d.show(home)

    d = Game(home, on_tap=on_tap, on_swipe=on_swipe)
    load_actions()["shop_bundles"].run(make_session(d))
    assert done == ["free"]
    assert st["seen"] == set(range(len(tabs)))
    assert d.screens[0] is home


# -- Drakenberg > Trading Post > Shop: item shops (screenshots/item_shop/) ----------------


def item_shop_game(fresh: bool, pearl: bool = True):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left, tp = shot("drakenberg/left"), shot("trading_post/main")
    i = {n: shot(f"item_shop/{n}") for n in (
        "tp_shop", "tp_after1", "tp_done", "buy_dialog", "bought_rewards", "switch_menu", "switch_menu_scrolled",
        "drakenberg_done", "banquet_done", "fishing_shop", "fishing_done", "pearl_dialog")}
    st = {"shop": i["tp_done"], "buys": []}
    after = {id(i["tp_shop"]): i["tp_after1"], id(i["tp_after1"]): i["tp_done"], id(i["fishing_shop"]): i["fishing_done"]}
    if fresh:
        st["shop"] = i["tp_shop"]

    def on_swipe(d):
        x1, y1, x2, y2 = d.swipes[-1][:4]
        if d.screens[0] is i["switch_menu"] and y2 < y1:
            d.show(i["switch_menu_scrolled"])

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=30: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        if cur is left and y < 1700:
            d.show(tp)
        elif cur is tp and near(220, 930, 80):
            d.show(st["shop"])
        elif cur is tp and x < 150 and y > 1780:
            d.show(left)
        elif cur is st["shop"] and near(935, 1745, 90, 50):
            d.show(i["switch_menu"])
        elif cur is i["switch_menu"] or cur is i["switch_menu_scrolled"]:
            target = {(664, False): "drakenberg_done", (1038, False): "tp_done", (1164, False): "banquet_done",
                      (1194, True): "fishing_shop" if pearl else "fishing_done", (819, True): "banquet_done"}
            for (ty, scrolled), name in target.items():
                if near(537, ty, 200, 30) and (cur is i["switch_menu_scrolled"]) == scrolled:
                    st["shop"] = i[name] if not (name == "tp_done" and fresh and not st["buys"]) else i["tp_shop"]
                    d.show(st["shop"])
        elif cur is st["shop"] and id(cur) in after and 760 < y < 1320 and x > 100:
            d.show(i["pearl_dialog"] if cur is i["fishing_shop"] else i["buy_dialog"])
            st["from"] = cur
        elif (cur is i["buy_dialog"] or cur is i["pearl_dialog"]) and near(540, 1251, 150, 40):
            st["buys"].append("pearl" if cur is i["pearl_dialog"] else "tp")
            st["shop"] = after[id(st["from"])]
            d.show(i["bought_rewards"])
        elif cur is i["bought_rewards"] and near(540, 1168, 150):
            d.show(st["shop"])
        elif near(975, 297, 50, 40) and cur is st["shop"]:
            d.show(tp)

    return Game(left, on_tap=on_tap, on_swipe=on_swipe), st, left


@pytest.mark.parametrize("fresh", [True, False])
def test_trading_post_shop_buys_the_75_ores(make_session, fresh):
    d, st, left = item_shop_game(fresh)
    load_actions()["item_shop_trading_post"].run(make_session(d))
    assert st["buys"] == (["tp", "tp"] if fresh else [])
    assert d.screens[0] is left


@pytest.mark.parametrize("shop", ["item_shop_drakenberg", "item_shop_banquet"])
def test_sold_out_shops_buy_nothing_and_end_on_drakenberg(make_session, shop):
    d, st, left = item_shop_game(False)
    load_actions()[shop].run(make_session(d))
    assert st["buys"] == []
    assert d.screens[0] is left


@pytest.mark.parametrize("fresh", [True, False])
def test_fishing_pearl_buys_the_200_gem_pearl(make_session, fresh):
    d, st, left = item_shop_game(False, pearl=fresh)
    load_actions()["fishing_pearl"].run(make_session(d))
    assert st["buys"] == (["pearl"] if fresh else [])
    assert d.screens[0] is left


# -- Village > Mini Games > Fish (screenshots/fish/, from Recoil) --------------------------


@pytest.mark.parametrize(("gear", "bait"), [("rod", "level_up"), ("net_off", "plain"), ("net_on", "none")])
def test_fish_nets_until_the_bait_is_gone(make_session, gear, bait):
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    left = shot("village/left")
    f = {n: shot(f"fish/{n}") for n in (
        "mini_games", "location", "rod_mode", "net_mode", "net_ticked", "congratulations", "level_up",
        "congratulations_2", "source_no_bait")}
    # what each Net press brings up, in order
    presses = {"level_up": [("congratulations", "level_up"), ("congratulations_2",)], "plain": [("congratulations_2",)],
               "none": []}[bait]
    st = {"screen": {"rod": f["rod_mode"], "net_off": f["net_mode"], "net_on": f["net_ticked"]}[gear],
          "queue": [], "presses": 0}

    def on_tap(d, x, y):
        cur = d.screens[0]
        near = lambda cx, cy, w=60, h=40: abs(x - cx) < w and abs(y - cy) < h  # noqa: E731
        if cur is left and abs(x - 990) < 100 and abs(y - 1610) < 40:
            d.show(f["mini_games"])
        elif cur is f["mini_games"] and abs(x - 788) <= 40 and abs(y - 1336) <= 30:  # the card's Go button
            d.show(f["location"])
        elif cur is f["location"] and near(915, 1675, 80, 60):
            d.show(st["screen"])
        elif cur is f["rod_mode"] and near(988, 1245):
            st["screen"] = f["net_mode"]
            d.show(st["screen"])
        elif cur is f["net_mode"] and near(730, 1696, 30, 30):
            st["screen"] = f["net_ticked"]
            d.show(st["screen"])
        elif cur is f["rod_mode"] and near(850, 1500, 90, 90):
            raise AssertionError("fished with the Rod")
        elif cur is f["net_mode"] and near(850, 1500, 90, 90):
            raise AssertionError("netted without x100")
        elif cur is f["net_ticked"] and near(850, 1500, 90, 90):
            st["presses"] += 1
            if presses:
                st["queue"] = list(presses.pop(0))
                d.show(f[st["queue"].pop(0)])
            else:
                d.show(f["source_no_bait"])
        elif (cur is f["congratulations"] or cur is f["congratulations_2"] or cur is f["level_up"]) and (
                near(540, 1722, 120) or near(540, 1397, 120)):
            d.show(f[st["queue"].pop(0)] if st["queue"] else st["screen"])
        elif cur is f["source_no_bait"]:
            assert near(965, 662, 40, 40), f"only the Source X, not {(x, y)}"
            d.show(st["screen"])
        elif x < 150 and y > 1780:
            d.show(f["location"] if cur is st["screen"] else left)

    d = Game(left, on_tap=on_tap)
    key_back = d.back
    d.back = lambda: (key_back(), on_tap(d, 75, 1850))
    load_actions()["fish"].run(make_session(d))
    assert st["presses"] == {"level_up": 3, "plain": 2, "none": 1}[bait], "Net until Source"
    assert d.screens[0] is left, "ends on the Village"
