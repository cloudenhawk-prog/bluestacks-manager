"""Template loading and matching. Pure image work, no device access.

A template id is a folder under templates/ (e.g. "nav/home"). Every .png in
that folder is a variant; the id matches if any variant matches.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from .config import TEMPLATES

ID_PATTERN = re.compile(r"[a-z0-9_]+(/[a-z0-9_]+)+")

Region = tuple[int, int, int, int]  # x, y, width, height


@dataclass(frozen=True)
class Match:
    id: str
    found: bool
    confidence: float
    center: tuple[int, int]
    color_diff: float


def all_ids() -> list[str]:
    return sorted({p.parent.relative_to(TEMPLATES).as_posix() for p in TEMPLATES.rglob("*.png")})


def exists(template_id: str) -> bool:
    return any((TEMPLATES / template_id).glob("*.png"))


@cache
def load(template_id: str) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return (color, gray) for every variant of a template id."""
    paths = sorted((TEMPLATES / template_id).glob("*.png"))
    if not paths:
        raise FileNotFoundError(f"No templates in {TEMPLATES / template_id}")
    images = [cv2.imread(str(p), cv2.IMREAD_COLOR) for p in paths]
    return [(img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)) for img in images]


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

    for color, tpl in load(template_id):
        th, tw = tpl.shape
        if th > gray.shape[0] or tw > gray.shape[1]:
            continue

        result = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, confidence, _, (x, y) = cv2.minMaxLoc(result)
        if confidence <= best.confidence:
            continue

        patch = screen[y:y + th, x:x + tw]
        color_diff = float(np.abs(patch.mean(axis=(0, 1)) - color.mean(axis=(0, 1))).max())
        found = confidence >= threshold and color_diff <= color_tolerance
        best = Match(template_id, found, confidence, (ox + x + tw // 2, oy + y + th // 2), color_diff)

    return best


def check_id(template_id: str) -> None:
    if not ID_PATTERN.fullmatch(template_id):
        raise ValueError(
            f"Invalid template id '{template_id}'. Use lowercase kind/name, e.g. nav/home"
        )


def save_template(template_id: str, image: np.ndarray) -> Path:
    """Add a variant to a template id (creates the folder if new)."""
    check_id(template_id)
    folder = TEMPLATES / template_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{datetime.now():%Y%m%d-%H%M%S}.png"
    cv2.imwrite(str(path), image)
    load.cache_clear()
    return path
