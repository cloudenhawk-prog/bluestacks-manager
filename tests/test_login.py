"""Switch Account replay (screenshots/login/, typed fields blurred). The OCR of the name on Home
and the enter_game / go_home / settle_home actions are stubbed: they have their own tests."""

import cv2
import pytest
from conftest import FakeDevice

from bsm import actions, config, login
from bsm.session import StepFailed

PASSWORD = "s3cret pw"
EMAIL = "angel@test.example"


class Phone(FakeDevice):
    def __init__(self, *screens, on_tap=None):
        super().__init__(*screens, on_tap=on_tap)
        self.typed: list[str] = []
        self.cleared = 0

    def clear_text(self):
        self.cleared += 1

    def type_text(self, text):
        self.typed.append(text)


@pytest.fixture
def game(monkeypatch, make_session, tmp_path):
    monkeypatch.setattr(login, "GAME_NAMES", tmp_path / "game_names.json")
    monkeypatch.setattr(login, "INSTANCES", tmp_path / "instances.json")
    monkeypatch.setenv("BSM_LOGIN_01_NAME", "Other")
    monkeypatch.setenv("BSM_LOGIN_01_USER", EMAIL)
    monkeypatch.setenv("BSM_LOGIN_01_PASSWORD", PASSWORD)
    monkeypatch.setattr(login.secrets, "ENV_FILE", config.ROOT / "no-such.env")
    shot = lambda name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))  # noqa: E731
    sc = {n: shot(f"login/{n}") for n in ("settings", "logout_notice", "login_modal", "login_methods", "email_form")}
    sc["home"] = shot("mails/home")
    sc["profile"] = shot("profile/main_angel")
    state = {"name": "xXAngelXx", "accept": True, "ran": []}

    def near(x, y, cx, cy, w=80, h=30):
        return abs(x - cx) < w and abs(y - cy) < h

    def on_tap(d, x, y):
        cur = d.screens[0]
        if cur is sc["home"] and (x, y) == login.AVATAR:
            d.show(sc["profile"])
        elif cur is sc["profile"] and (x, y) == login.SETTINGS_BUTTON:
            d.show(sc["settings"])
        elif cur is sc["settings"] and near(x, y, 360, 1290):
            d.show(sc["logout_notice"])
        elif cur is sc["logout_notice"] and (x, y) == login.LOGOUT_OK:
            d.show(sc["login_modal"])
        elif cur is sc["login_modal"] and near(x, y, 540, 1086):
            d.show(sc["login_methods"])
        elif cur is sc["login_methods"] and near(x, y, 540, 882, 230):
            d.show(sc["email_form"])
        elif cur is sc["email_form"] and (x, y) == login.LOGIN_BUTTON and state["accept"]:
            state["name"] = "Other"
            d.show(sc["home"])

    stub = lambda name: type("A", (), {"run": staticmethod(lambda s: state["ran"].append(name))})  # noqa: E731
    monkeypatch.setattr(actions, "load_actions", lambda: {n: stub(n) for n in ("enter_game", "go_home", "settle_home")})
    monkeypatch.setattr(login, "current_name", lambda s: state["name"])
    d = Phone(sc["home"], on_tap=on_tap)
    d.is_connected = lambda: True
    return d, make_session(d), state


def test_switch_account_logs_in_with_email(game, capsys):
    d, s, state = game
    login.switch_account(s, "other")
    assert d.typed == [EMAIL, PASSWORD] and d.cleared == 2
    assert state["ran"] == ["enter_game", "go_home", "settle_home"]
    assert login.game_names() == {"Other": "Other"}  # the in-game name, learned for next time
    last = login.last_accounts()[s.account.name]
    assert (last["label"], last["game_name"]) == ("Other", "Other")
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err and EMAIL not in out.out + out.err


def test_switch_account_to_the_current_account_does_nothing(game):
    d, s, state = game
    login.remember("Other", "OtherInGame")  # the label needn't match the in-game name
    state["name"] = "OtherInGame"
    login.switch_account(s, "Other")
    assert d.taps == [] and d.typed == []


def test_a_refused_login_fails_without_showing_the_password(game, capsys):
    d, s, state = game
    state["accept"] = False
    with pytest.raises(StepFailed, match="refused") as e:
        login.switch_account(s, "Other")
    assert PASSWORD not in str(e.value)
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err


def test_an_account_missing_from_env_fails_before_touching_the_game(game):
    d, s, state = game
    with pytest.raises(KeyError):
        login.switch_account(s, "Nobody")
    assert d.taps == []


def test_names_match_despite_small_ocr_slips():
    assert login.same_name("xXAngeIXx", "xXAngelXx")
    assert not login.same_name("Dasper", "xXAngelXx")
