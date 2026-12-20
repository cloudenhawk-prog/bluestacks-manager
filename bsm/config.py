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
    human: dict = None  # [human]: random pauses / tap offsets; None or zeros = exact


CONF_KEY = re.compile(r'^bst\.instance\.([A-Za-z0-9_]+)\.(display_name|adb_port)="(.*)"$')


def discover_instances(conf: Path | None = None) -> list[Account]:
    """Every BlueStacks instance in bluestacks.conf, named as in the Multi-Instance Manager.

    e.g. bst.instance.Pie64_1.display_name="Fire" + adb_port="5565"
    -> Account("Fire", "Pie64_1", "127.0.0.1:5565"). Missing file -> [].
    """
    if conf is None:
        conf = Path(read_toml("settings.toml")["bluestacks"].get("conf", ""))
    if not conf.is_file():
        return []
    found: dict[str, dict[str, str]] = {}
    for line in conf.read_text(encoding="utf-8", errors="replace").splitlines():
        if m := CONF_KEY.match(line.strip()):
            found.setdefault(m[1], {})[m[2]] = m[3]
    return [
        Account(v.get("display_name") or instance, instance, f"127.0.0.1:{v['adb_port']}")
        for instance, v in found.items()
        if v.get("adb_port")
    ]


def load_accounts() -> list[Account]:
    """BlueStacks instances (bluestacks.conf), in that order. accounts.json can add
    instances or override one's name/device; an entry there wins for its instance."""
    path = CONFIG_DIR / "accounts.json"
    listed = json.loads(path.read_text())["accounts"] if path.is_file() else []
    overrides = {a["instance"]: Account(a["name"], a["instance"], a["device"]) for a in listed}
    accounts = [overrides.pop(a.instance, a) for a in discover_instances()]
    return accounts + list(overrides.values())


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
        human=data.get("human", {}),
    )
