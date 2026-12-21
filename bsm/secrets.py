"""Game accounts from .env (git-ignored; format in .env.example): numbered slots
BSM_LOGIN_<NN>_NAME / _USER / _PASSWORD. Emails and passwords are never logged: nothing
here prints them, and Login's repr hides them."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import ROOT

ENV_FILE = ROOT / ".env"
PREFIX = "BSM_LOGIN_"


@dataclass(frozen=True)
class Login:
    slot: str
    name: str  # in-game account name, as shown on Home
    user: str = field(repr=False)  # login email
    password: str = field(repr=False)


def _read(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def logins(path: Path | None = None) -> list[Login]:
    """Every filled-in slot (name, email and password all set), in slot order."""
    values = _read(path or ENV_FILE)
    values.update({k: v for k, v in os.environ.items() if k.startswith(PREFIX)})
    found = []
    for key in sorted(values):
        m = re.fullmatch(PREFIX + r"(\w+?)_NAME", key)
        if not m:
            continue
        slot = m.group(1)
        name, user, password = (values.get(f"{PREFIX}{slot}_{part}", "") for part in ("NAME", "USER", "PASSWORD"))
        if name and user and password:
            found.append(Login(slot, name, user, password))
    return found


def names(path: Path | None = None) -> list[str]:
    """In-game account names that can be logged into (for the panel's list)."""
    return [x.name for x in logins(path)]


def login(name: str, path: Path | None = None) -> Login:
    """The login for an in-game account name (case-insensitive)."""
    for x in logins(path):
        if x.name.casefold() == name.casefold():
            return x
    raise KeyError(f"No login for account {name!r} in .env (see .env.example)")
