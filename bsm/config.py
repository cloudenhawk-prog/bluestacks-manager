import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
ACTIONS_DIR = CONFIG_DIR / "actions"
ROUTINES_DIR = CONFIG_DIR / "routines"
IMAGES = ROOT / "images"  # images/<action>/<name>/*.png, id = "<action>/<name>"
SCREENSHOTS = ROOT / "screenshots"
FAILURES = ROOT / "failures"

NAME_PATTERN = re.compile(r"[a-z0-9_]+")


@dataclass(frozen=True)
class Account:
    name: str
    instance: str
    device: str


@dataclass(frozen=True)
class Settings:
    player: Path
    adb: Path
    package: str
    threshold: float
    color_tolerance: float
    relax: dict[str, float]
    poll_interval: float
    settle: float
    timeouts: dict[str, float]
    swipe: dict[str, float]
    layout: dict  # config/layout.toml as-is


def load_accounts() -> list[Account]:
    data = json.loads((CONFIG_DIR / "accounts.json").read_text())
    return [Account(a["name"], a["instance"], a["device"]) for a in data["accounts"]]


def read_toml(name: str) -> dict:
    return tomllib.loads((CONFIG_DIR / name).read_text())


def read_folder(folder: Path) -> dict[str, dict]:
    """Every <name>.toml in a folder, by name (file stem), sorted."""
    files = sorted(folder.glob("*.toml")) if folder.is_dir() else []
    return {p.stem: tomllib.loads(p.read_text(encoding="utf-8")) for p in files}


def to_name(text: str) -> str:
    """'Daily Quest A' -> 'daily_quest_a' (file and CLI name)."""
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def write_list_file(path: Path, label: str, key: str, items: list[str]) -> None:
    """Write `label = "..."` and `key = [...]` as TOML (JSON strings are valid TOML strings)."""
    lines = [f"label = {json.dumps(label, ensure_ascii=False)}", f"{key} = ["]
    lines += [f"  {json.dumps(item, ensure_ascii=False)}," for item in items]
    lines.append("]")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_settings() -> Settings:
    data = read_toml("settings.toml")
    matching = data["matching"]
    return Settings(
        player=Path(data["bluestacks"]["player"]),
        adb=Path(data["bluestacks"]["adb"]),
        package=data["game"]["package"],
        threshold=matching["threshold"],
        color_tolerance=matching["color_tolerance"],
        relax=matching["relax"],
        poll_interval=matching["poll_interval"],
        settle=matching["settle"],
        timeouts=data["timeouts"],
        swipe=data["swipe"],
        layout=read_toml("layout.toml"),
    )
