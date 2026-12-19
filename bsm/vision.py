"""Template loading and matching. Pure image work, no device access.

A template id is a folder under images/, named after the action that uses it:
"<action>/<name>" (e.g. "enter_game/notice", "go_home/close"). Every .png in
that folder is a variant; the id matches if any variant matches. An optional
match.toml in the folder overrides how strict matching is for that id:

    threshold = 0.8        # shape similarity needed (default: settings.toml)
    color_tolerance = 30   # max average color difference (default: settings.toml)
    topmost = 1            # several matches on screen: take the highest one, not the best
    tap_dy = 200           # tap this far below the image (text that ignores taps on itself)
"""

import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from .config import IMAGES

ID_PATTERN = re.compile(r"[a-z0-9_]+(/[a-z0-9_]+)+")
MATCH_FILE = "match.toml"
MATCH_KEYS = ("threshold", "color_tolerance", "topmost", "tap_dy")

Region = tuple[int, int, int, int]  # x, y, width, height


@dataclass(frozen=True)
class Match:
    id: str
    found: bool
    confidence: float
    center: tuple[int, int]
    color_diff: float


def all_ids() -> list[str]:
    return sorted({p.parent.relative_to(IMAGES).as_posix() for p in IMAGES.rglob("*.png")})


def exists(template_id: str) -> bool:
    return any((IMAGES / template_id).glob("*.png"))


def count(template_id: str) -> int:
    return len(list((IMAGES / template_id).glob("*.png")))


def reload() -> None:
    """Forget cached images and match.toml files (picks up edits made by hand)."""
    load.cache_clear()
    match_settings.cache_clear()


@cache
def load(template_id: str) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return (color, gray) for every variant of a template id."""
    paths = sorted((IMAGES / template_id).glob("*.png"))
    if not paths:
        raise FileNotFoundError(f"No images in {IMAGES / template_id}")
    images = [cv2.imread(str(p), cv2.IMREAD_COLOR) for p in paths]
    return [(img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)) for img in images]


@cache
def match_settings(template_id: str) -> dict[str, float]:
    """Overrides from images/<id>/match.toml; {} = use the defaults."""
    path = IMAGES / template_id / MATCH_FILE
    if not path.is_file():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(data) - set(MATCH_KEYS)
    if unknown:
        raise ValueError(f"{path}: unknown keys {sorted(unknown)}. Known: {', '.join(MATCH_KEYS)}")
    return {k: float(v) for k, v in data.items()}


def save_match_settings(template_id: str, values: dict[str, float | None]) -> Path:
    """Write match.toml for an id. None = back to the default (key removed)."""
    check_id(template_id)
    merged = {**match_settings(template_id), **values}
    path = IMAGES / template_id / MATCH_FILE
    lines = [f"{k} = {merged[k]:g}" for k in MATCH_KEYS if merged.get(k) is not None]
    if lines:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    elif path.exists():
        path.unlink()
    match_settings.cache_clear()
    return path


def match(
    screen: np.ndarray,
    template_id: str,
    threshold: float,
    color_tolerance: float,
    region: Region | None = None,
) -> Match:
    """Best match of any variant. Shape is matched in grayscale, then the
    average color is compared so dimmed or recolored lookalikes are rejected."""
    ox, oy = 0, 0
    if region:
        x, y, w, h = region
        screen = screen[y:y + h, x:x + w]
        ox, oy = x, y

    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    best = Match(template_id, False, 0.0, (0, 0), 0.0)
    topmost = bool(match_settings(template_id).get("topmost"))

    for color, tpl in load(template_id):
        th, tw = tpl.shape
        if th > gray.shape[0] or tw > gray.shape[1]:
            continue

        result = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, confidence, _, (x, y) = cv2.minMaxLoc(result)
        if topmost and confidence >= threshold:
            ys, xs = np.nonzero(result >= threshold)
            top = ys.min()
            row = result[top:top + th // 2]  # the top hit's own band: its best spot
            dy, x = np.unravel_index(int(row.argmax()), row.shape)
            x, y = int(x), int(top) + int(dy)
            confidence = float(result[y, x])
            if best.found and best.center[1] <= oy + y + th // 2:
                continue
        elif confidence <= best.confidence or (topmost and best.found):
            continue

        patch = screen[y:y + th, x:x + tw]
        color_diff = float(np.abs(patch.mean(axis=(0, 1)) - color.mean(axis=(0, 1))).max())
        found = confidence >= threshold and color_diff <= color_tolerance
        best = Match(template_id, found, confidence, (ox + x + tw // 2, oy + y + th // 2), color_diff)

    dy = int(match_settings(template_id).get("tap_dy", 0))
    if dy:
        best = Match(best.id, best.found, best.confidence, (best.center[0], best.center[1] + dy), best.color_diff)
    return best


def check_id(template_id: str) -> None:
    if not ID_PATTERN.fullmatch(template_id):
        raise ValueError(
            f"Invalid image id '{template_id}'. Use lowercase action/name, e.g. go_home/close"
        )


def save_template(template_id: str, image: np.ndarray) -> Path:
    """Add a variant to a template id (creates the folder if new)."""
    check_id(template_id)
    folder = IMAGES / template_id
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    path = folder / f"{stamp}.png"
    for n in range(1, 1000):  # two saves in one second must not overwrite each other
        if not path.exists():
            break
        path = folder / f"{stamp}_{n}.png"
    cv2.imwrite(str(path), image)
    load.cache_clear()
    return path
