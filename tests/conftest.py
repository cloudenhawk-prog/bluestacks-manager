"""Shared test setup. No device, no BlueStacks, no Tk needed.

Every test runs in a sandbox: images, actions and routines are copies in a
temp folder, failure reports and screenshots go there too, so tests never touch
the real files. Timings are shortened so waits and timeouts take ~1 s.
"""

import dataclasses
import shutil

import cv2
import numpy as np
import pytest

from bsm import actions, config, routines, session, vision
from bsm.config import Account
from bsm.session import Session

ACCOUNT = Account("Test", "Pie64", "127.0.0.1:5555")
SCREEN_W, SCREEN_H = 1080, 1920


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Point every folder the code writes to at tmp_path (with copies of the real config)."""
    shutil.copytree(config.IMAGES, tmp_path / "images")
    shutil.copytree(config.ACTIONS_DIR, tmp_path / "actions")
    shutil.copytree(config.ROUTINES_DIR, tmp_path / "routines")
    monkeypatch.setattr(vision, "IMAGES", tmp_path / "images")
    monkeypatch.setattr(session, "FAILURES", tmp_path / "failures")
    monkeypatch.setattr(session, "FRAME_REUSE", 0)  # every check takes the next scripted screen
    monkeypatch.setattr(session, "SCREENSHOTS", tmp_path / "screenshots")
    monkeypatch.setattr(actions, "ACTIONS_DIR", tmp_path / "actions")
    monkeypatch.setattr(routines, "ROUTINES_DIR", tmp_path / "routines")
    vision.reload()
    yield tmp_path
    vision.reload()


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """Fast settings for every Session. Tests can add overrides: settings["layout"] = {...}."""
    overrides: dict = {}
    real = config.load_settings

    def fast():
        s = real()
        return dataclasses.replace(
            s,
            poll_interval=0.01,
            settle=0,
            relax={**s.relax, "after": 0.2},
            timeouts={**s.timeouts, "screen": 1, "home": 1, "device": 1, "boot": 1},
            human={},  # exact taps and pauses: replays check positions
            **overrides,
        )

    monkeypatch.setattr(session, "load_settings", fast)
    return overrides


# -- images ------------------------------------------------------------------


@pytest.fixture(scope="session")
def shots():
    """The reference screenshots in screenshots/ (notice, start, loading)."""
    return {
        name: cv2.imread(str(config.SCREENSHOTS / f"{name}.png"))
        for name in ("notice", "start", "loading")
    }


def noise(width: int, height: int, seed: int) -> np.ndarray:
    """Textured image that only matches itself (random blocks, so it survives resizing)."""
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 256, (max(1, height // 8), max(1, width // 8), 3), dtype=np.uint8)
    return cv2.resize(small, (width, height), interpolation=cv2.INTER_NEAREST)


def screen(*parts: tuple[np.ndarray, int, int], seed: int = 0) -> np.ndarray:
    """A 1080x1920 background with patches pasted at (x, y)."""
    img = noise(SCREEN_W, SCREEN_H, seed)
    for patch, x, y in parts:
        h, w = patch.shape[:2]
        img[y:y + h, x:x + w] = patch
    return img


def dim(img: np.ndarray, factor: float = 0.5) -> np.ndarray:
    """Same picture, darker: what a popup overlay does to the screen below it."""
    return (img.astype(np.float32) * factor).astype(np.uint8)


def add_template(template_id: str, image: np.ndarray) -> None:
    vision.save_template(template_id, image)


# -- fake device ---------------------------------------------------------------


class FakeDevice:
    """Plays a script of screens: each screenshot shows the next one, and the
    last one stays. on_tap(device, x, y) can switch screens like the game would."""

    def __init__(self, *screens: np.ndarray, on_tap=None):
        self.screens = list(screens)
        self.current: np.ndarray | None = None
        self.taps: list[tuple[int, int]] = []
        self.swipes: list[tuple[int, ...]] = []
        self.backs = 0
        self.on_tap = on_tap

    def show(self, *screens: np.ndarray) -> None:
        self.screens = list(screens)

    def screenshot(self) -> np.ndarray:
        self.current = self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]
        return self.current

    def tap(self, x: int, y: int) -> None:
        self.taps.append((x, y))
        if self.on_tap:
            self.on_tap(self, x, y)

    def swipe(self, *args: int) -> None:
        self.swipes.append(args)

    def back(self) -> None:
        self.backs += 1

    def is_connected(self) -> bool:
        return True


@pytest.fixture
def make_session():
    def make(device: FakeDevice) -> Session:
        s = Session(ACCOUNT)
        s.device = device
        s.record_stats = False  # no OCR in replays (tests/test_stats.py covers it)
        return s

    return make


def reports(sandbox_path) -> list:
    return sorted((sandbox_path / "failures").glob("*.txt"))
