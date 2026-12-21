"""Switch the game to another account, with the email login from .env (bsm.secrets).

Home > avatar > Settings > Switch Account > OK > Other Login Methods > Login with Email >
email + password > LOGIN, then the usual pre-start screen (enter_game) and Home. The account
name on Home (top left) is read before, to skip a switch to the account that is already on,
and after, to check the switch worked. Shots: screenshots/login/ (typed fields blurred).

NAME in .env is the user's own label for the account; the real in-game name is learned at
each login (read on Home) and kept in stats/game_names.json, so the label needn't match it.

The email and password are never logged, and the screenshots taken while they are on screen
are dropped from the failure report's recent frames.
"""

import difflib
import json
from datetime import datetime

from . import nav, secrets, stats
from .session import Session, StepFailed

NAME_REGION = (8, 62, 185, 420)  # y0, y1, x0, x1: the account name on Home, next to the avatar
EMAIL_FIELD = (540, 884)
PASSWORD_FIELD = (540, 974)
LOGIN_BUTTON = (540, 1062)
LOGOUT_OK = (752, 1062)
SETTINGS_BUTTON = (296, 1845)  # Profile, bottom left
AVATAR = (90, 90)
GAME_NAMES = stats.STATS / "game_names.json"  # .env label -> in-game name seen after its login


def game_names() -> dict[str, str]:
    try:
        return json.loads(GAME_NAMES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


INSTANCES = stats.STATS / "instances.json"  # instance -> the account last logged in there


def last_accounts() -> dict[str, dict]:
    """Per instance (accounts.json name): {"label", "game_name", "at"} of the last login."""
    try:
        return json.loads(INSTANCES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember_instance(instance: str, label: str, game_name: str) -> None:
    data = last_accounts()
    data[instance] = {"label": label, "game_name": game_name, "at": f"{datetime.now():%Y-%m-%d %H:%M}"}
    INSTANCES.parent.mkdir(parents=True, exist_ok=True)
    INSTANCES.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def remember(label: str, game_name: str) -> None:
    names = game_names()
    names[label] = game_name
    GAME_NAMES.parent.mkdir(parents=True, exist_ok=True)
    GAME_NAMES.write_text(json.dumps(names, indent=2, ensure_ascii=False), encoding="utf-8")


def same_name(seen: str, wanted: str) -> bool:
    """OCR can drop or swap a character in fancy names: close enough counts."""
    a, b = seen.casefold().strip(), wanted.casefold().strip()
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def current_name(s: Session) -> str:
    """The account name on Home (call on Home)."""
    y0, y1, x0, x1 = NAME_REGION
    lines = stats.ocr(s.capture()[y0:y1, x0:x1])
    return lines[0] if lines else ""


def name_on_clean_home(s: Session, tries: int = 5) -> str:
    """Go Home, give late popups (events after a login) a few seconds to show, close them, and
    read the name; again while it can't be read (a popup came up during the read)."""
    for _ in range(tries):
        nav.go_to(s, "home")
        s.sleep(3)
        nav.go_to(s, "home")
        name = current_name(s)
        if name:
            return name
    return ""


def type_into(s: Session, field: tuple[int, int], text: str) -> None:
    s.tap(*field)
    s.sleep(1)
    s.device.clear_text()
    s.device.type_text(text)
    s.sleep(1)


def switch_account(s: Session, name: str) -> None:
    """Log the instance into the account called `name` (as on Home; must be in .env)."""
    account = secrets.login(name)  # fails early when .env has no such account
    from .actions import load_actions  # here: actions imports steps, which import this module

    actions = load_actions()
    s.connect()
    seen_first = s.find("enter_game/notice", "enter_game/consent", "enter_game/start")
    if seen_first and seen_first.id == "enter_game/start":
        s.tap_on("enter_game/start")  # pre-start screen, its notice already closed
    elif seen_first:
        actions["enter_game"].run(s)  # pre-start screen with its notice
    if seen_first:
        actions["settle_home"].run(s)  # late popups after the game starts (e.g. Google Play Games)
    seen = name_on_clean_home(s)
    known = game_names().get(account.name)
    if seen and same_name(seen, known or account.name):
        s.log(f"Already on {account.name} ({seen})")
        remember_instance(s.account.name, account.name, seen)
        return
    s.log(f"Switching from {seen or '?'} to {account.name}")
    s.tap(*AVATAR)
    s.wait_for("profile/title")
    s.sleep(2)
    s.tap(*SETTINGS_BUTTON)
    s.tap_on("login/switch_account")
    s.wait_for("login/logout_notice")
    s.tap(*LOGOUT_OK)
    s.tap_on("login/other_methods", timeout=60)
    s.tap_on("login/with_email")
    s.wait_for("login/forgot_password")
    s.sleep(1)
    s.log("Typing the email and password")
    type_into(s, EMAIL_FIELD, account.user)
    type_into(s, PASSWORD_FIELD, account.password)
    s.tap(*LOGIN_BUTTON)
    s.sleep(5)
    s.recent.clear()  # the form with the typed email: keep it out of failure reports
    if s.find("login/forgot_password"):
        raise StepFailed(f"Login for {account.name} was refused (still on the email form): check .env")
    for step in ("enter_game", "go_home", "settle_home"):
        actions[step].run(s)
    seen = name_on_clean_home(s)
    if seen:
        if known and not same_name(seen, known):
            s.log(f"Note: {account.name} logged in as {seen}, last time it was {known}")
        remember(account.name, seen)
    remember_instance(s.account.name, account.name, seen)
    s.log(f"Now on {account.name} ({seen or 'name not read'})")
