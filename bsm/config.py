import json
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
TEMPLATES = ROOT / "templates"
SCREENSHOTS = ROOT / "screenshots"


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
    thresholds: dict[str, float]
    color_tolerance: float
    poll_interval: float
    settle: float
    timeouts: dict[str, float]
    layout: dict  # config/layout.toml as-is

    def threshold_for(self, template_id: str) -> float:
        return self.thresholds.get(template_id, self.threshold)


def load_accounts() -> list[Account]:
    data = json.loads((CONFIG_DIR / "accounts.json").read_text())
    return [Account(a["name"], a["instance"], a["device"]) for a in data["accounts"]]


def read_toml(name: str) -> dict:
    return tomllib.loads((CONFIG_DIR / name).read_text())


def load_settings() -> Settings:
    data = read_toml("settings.toml")
    matching = data["matching"]
    return Settings(
        player=Path(data["bluestacks"]["player"]),
        adb=Path(data["bluestacks"]["adb"]),
        package=data["game"]["package"],
        threshold=matching["threshold"],
        thresholds=matching.get("thresholds", {}),
        color_tolerance=matching["color_tolerance"],
        poll_interval=matching["poll_interval"],
        settle=matching["settle"],
        timeouts=data["timeouts"],
        layout=read_toml("layout.toml"),
    )
