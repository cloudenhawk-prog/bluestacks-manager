"""Account stats (Level, Gems, goblets) read off the screen with Windows' built-in OCR and kept
in stats/<account>.json: one file per account, each value overwritten by its newest reading."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
STATS = ROOT / "stats"
SCRIPT = Path(__file__).with_name("ocr.ps1")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SUFFIX = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}


def ocr(image: np.ndarray) -> list[str]:
    """Text lines in an image (enlarged first: the OCR misses small game text)."""
    big = cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        cv2.imwrite(path, big)
        out = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), path],
            capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
        return [line.strip() for line in out.stdout.splitlines() if line.strip()]
    finally:
        os.unlink(path)


def number(text: str) -> float | None:
    """The first number in a text: '23/ Demon Prince' -> 23, '27/1' -> 27, '42.67K' -> 42670."""
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*([KMBT])?", text.replace(" ", ""))
    if not m:
        return None
    value = float(m.group(1).replace(",", "")) * SUFFIX.get(m.group(2) or "", 1)
    return int(value) if value == int(value) else value


def path_for(account: str) -> Path:
    return STATS / f"{account}.json"


def load(account: str) -> dict:
    try:
        return json.loads(path_for(account).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(account: str, name: str, value: float, text: str) -> None:
    """Overwrite one value (with when it was read and the raw text) in the account's file."""
    data = load(account)
    data[name] = {"value": value, "text": text, "at": datetime.now().isoformat(timespec="seconds")}
    STATS.mkdir(exist_ok=True)
    path_for(account).write_text(json.dumps(data, indent=2), encoding="utf-8")
