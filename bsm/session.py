import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TypeVar

import cv2
import numpy as np

from . import vision
from .config import SCREENSHOTS, Account, load_settings
from .device import Device

T = TypeVar("T")


class Cancelled(Exception):
    pass


class StepFailed(Exception):
    pass


class Session:
    """Everything a step needs: one account, its device, settings,
    and helpers to see, wait and tap."""

    def __init__(self, account: Account, cancel: threading.Event | None = None):
        self.account = account
        self.settings = load_settings()
        self.device = Device(account, self.settings)
        self.cancel = cancel or threading.Event()
        self.frame: np.ndarray | None = None  # last screenshot

    # -- basics ---------------------------------------------------------

    def log(self, message: str) -> None:
        print(f"{datetime.now():%H:%M:%S} [{self.account.name}] {message}", flush=True)

    def sleep(self, seconds: float) -> None:
        if self.cancel.wait(seconds):
            raise Cancelled("Stopped by user")

    def fail(self, message: str) -> None:
        if self.frame is not None:
            message += f" (screenshot: {self.save_frame('failed')})"
        raise StepFailed(message)

    def wait_until(self, check: Callable[[], T], what: str, timeout: float | None = None) -> T:
        timeout = timeout or self.settings.timeouts["screen"]
        deadline = time.monotonic() + timeout
        while True:
            self.sleep(0)
            result = check()
            if result:
                return result
            if time.monotonic() >= deadline:
                self.fail(f"Timed out after {timeout:.0f}s waiting for {what}")
            self.sleep(self.settings.poll_interval)

    def connect(self) -> None:
        self.wait_until(self.device.is_connected, "ADB connection", self.settings.timeouts["device"])

    def settle(self) -> None:
        self.sleep(self.settings.settle)

    # -- config ---------------------------------------------------------

    def layout(self, key: str) -> list[int]:
        """Value from config/layout.toml by dotted key, e.g. 'nav.home'."""
        value = self.settings.layout
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if not value:
            self.fail(f"'{key}' is not set in config/layout.toml")
        return value

    def region_for(self, template_id: str) -> vision.Region | None:
        """Search region from layout.toml [regions], by id or its closest prefix."""
        regions = self.settings.layout.get("regions", {})
        parts = template_id.split("/")
        for i in range(len(parts), 0, -1):
            region = regions.get("/".join(parts[:i]))
            if region:
                return tuple(region)
        return None

    def require(self, *ids: str) -> None:
        missing = [i for i in ids if not vision.exists(i)]
        if missing:
            self.fail(
                f"No template yet for {', '.join(missing)}. "
                "Capture one with Capture template... (see What's missing)"
            )

    # -- seeing ---------------------------------------------------------

    def capture(self) -> np.ndarray:
        self.frame = self.device.screenshot()
        return self.frame

    def match(self, template_id: str, region: vision.Region | None = None) -> vision.Match:
        """Match against the last captured frame."""
        if self.frame is None:
            self.capture()
        return vision.match(
            self.frame,
            template_id,
            self.settings.threshold_for(template_id),
            self.settings.color_tolerance,
            region or self.region_for(template_id),
        )

    def find(self, *ids: str) -> vision.Match | None:
        """Fresh screenshot; first id (in the given order) that is visible."""
        self.capture()
        for template_id in ids:
            m = self.match(template_id)
            if m.found:
                return m
        return None

    def wait_for(self, *ids: str, timeout: float | None = None) -> vision.Match:
        self.require(*ids)
        m = self.wait_until(lambda: self.find(*ids), " or ".join(ids), timeout)
        self.log(f"Found {m.id} ({m.confidence:.2f})")
        return m

    def wait_gone(self, template_id: str, timeout: float | None = None) -> None:
        self.require(template_id)
        self.wait_until(lambda: not self.find(template_id), f"{template_id} to disappear", timeout)

    # -- acting ---------------------------------------------------------

    def tap(self, x: int, y: int) -> None:
        self.device.tap(x, y)

    def tap_on(self, template_id: str, timeout: float | None = None) -> vision.Match:
        m = self.wait_for(template_id, timeout=timeout)
        self.tap(*m.center)
        return m

    def save_frame(self, label: str) -> Path:
        path = SCREENSHOTS / self.account.name / f"{datetime.now():%Y%m%d-%H%M%S}-{label}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(path), self.frame)
        return path
