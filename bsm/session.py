import random
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TypeVar

import cv2
import numpy as np

from . import vision
from .config import FAILURES, SCREENSHOTS, Account, load_settings
from .device import Device

T = TypeVar("T")

DIRECTIONS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
HISTORY = 80  # log lines kept for failure reports
RECENT = 4  # last screenshots kept for failure reports (Daily Check-In saves them)


def view_moved(before: np.ndarray, after: np.ndarray, min_shift: float) -> bool:
    """Did the view scroll between two frames? Measures how far the picture shifted
    (phase correlation), so idle animations (clouds, people, pulsing arrows) don't count."""
    scale = 4

    def small(image: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        h, w = gray.shape
        return cv2.resize(gray, (w // scale, h // scale), interpolation=cv2.INTER_AREA).astype(np.float32)

    (dx, dy), response = cv2.phaseCorrelate(small(before), small(after))
    if response < 0.2:  # not the same picture shifted: something else is on screen
        return True
    return float(np.hypot(dx, dy)) * scale >= min_shift


class Cancelled(Exception):
    pass


class StepFailed(Exception):
    pass


FRAME_REUSE = 0.4  # seconds a screenshot may be reused by find (nothing touched since)


class Session:
    """Everything a step needs: one account, its device, settings,
    and helpers to see, wait and tap."""

    def __init__(self, account: Account, cancel: threading.Event | None = None):
        self.account = account
        self.settings = load_settings()
        vision.reload()
        self.device = Device(account, self.settings)
        self.cancel = cancel or threading.Event()
        self.frame: np.ndarray | None = None  # last screenshot
        self.frame_at = 0.0  # when it was taken (0: the screen was touched since)
        self.history: deque[str] = deque(maxlen=HISTORY)
        self.where: list[str] = []  # routine > action > step, for failure reports
        self.waiting: tuple[str, ...] = ()  # template ids the current wait looks for
        self.level = 0  # how far matching is loosened right now (0 = normal)
        self.recent: deque[tuple[str, np.ndarray]] = deque(maxlen=RECENT)  # (time, frame)
        self.deadline: float | None = None  # monotonic time a flow must be done by (Daily Check-In)
        self.reports: Path | None = None  # folder for failure reports; None = failures/
        self.sinks: list[Callable[[str], None]] = []  # extra log receivers (the run log file)

    # -- basics ---------------------------------------------------------

    def log(self, message: str) -> None:
        line = f"{datetime.now():%H:%M:%S} [{self.account.name}] {message}"
        self.history.append(line)
        for sink in self.sinks:
            sink(line)
        print(line, flush=True)

    def sleep(self, seconds: float) -> None:
        if self.deadline is not None and time.monotonic() > self.deadline:
            self.deadline = None  # once: the report and recovery after this may sleep too
            self.fail("Took too long (stuck?)")
        if self.cancel.wait(seconds):
            raise Cancelled("Stopped by user")

    @contextmanager
    def within(self, what: str) -> Iterator[None]:
        """Name what's running (routine, action, step) for failure reports."""
        self.where.append(what)
        try:
            yield
        finally:
            self.where.pop()

    def fail(self, message: str) -> None:
        report = self.write_report(message)
        raise StepFailed(f"{message} (details: {report})")

    def wait_until(
        self, check: Callable[[], T], what: str, timeout: float | None = None, relax: bool = False
    ) -> T:
        """Poll until check() is truthy. relax=True loosens matching the longer nothing turns up."""
        timeout = timeout or self.settings.timeouts["screen"]
        start = time.monotonic()
        try:
            while True:
                self.sleep(0)
                if relax:
                    self.loosen(time.monotonic() - start, what)
                result = check()
                if result:
                    return result
                if time.monotonic() - start >= timeout:
                    self.fail(f"Timed out after {timeout:.0f}s waiting for {what}")
                self.sleep(self.settings.poll_interval)
        finally:
            self.level = 0

    def loosen(self, stuck: float, what: str) -> None:
        """Set the loosening level for having seen nothing useful for `stuck` seconds."""
        relax = self.settings.relax
        steps = int(relax["steps"])
        level = min(steps, int(stuck // relax["after"])) if relax["after"] > 0 else 0
        if level > self.level:
            self.log(
                f"  nothing after {stuck:.0f}s, loosening matching ({level}/{steps}: "
                f"threshold -{level * relax['threshold']:.2f}, color +{level * relax['color']:g}) for {what}"
            )
        self.level = level

    def connect(self) -> None:
        self.wait_until(self.device.is_connected, "ADB connection", self.settings.timeouts["device"])

    def settle(self) -> None:
        self.pause(self.settings.settle)

    def pause(self, seconds: float) -> None:
        """A deliberate pause (settle, `sleep` steps), randomly a bit longer or shorter so the
        rhythm doesn't look mechanical ([human] in settings.toml)."""
        h = self.settings.human or {}
        factor = random.uniform(h.get("pause_min", 1), h.get("pause_max", 1)) * h.get("speed", 1)
        self.sleep(max(0.0, seconds * factor + random.uniform(0, h.get("pause_extra", 0))))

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
                f"No image yet for {', '.join(missing)}. "
                "Capture one in Record action ('Save image only', then drag a box)"
            )

    # -- seeing ---------------------------------------------------------

    def capture(self) -> np.ndarray:
        self.frame = self.device.screenshot()
        self.frame_at = time.monotonic()
        self.recent.append((f"{datetime.now():%H%M%S}", self.frame))
        return self.frame

    def match(self, template_id: str, region: vision.Region | None = None) -> vision.Match:
        """Match against the last captured frame, as strict as the template asks
        (match.toml or defaults), loosened by the current level."""
        if self.frame is None:
            self.capture()
        threshold, color = self.limits(template_id)
        return vision.match(
            self.frame, template_id, threshold, color, region or self.region_for(template_id)
        )

    def limits(self, template_id: str, level: int | None = None) -> tuple[float, float]:
        """(threshold, color tolerance) for a template at a loosening level."""
        level = self.level if level is None else level
        own = vision.match_settings(template_id)
        relax = self.settings.relax
        return (
            own.get("threshold", self.settings.threshold) - level * relax["threshold"],
            own.get("color_tolerance", self.settings.color_tolerance) + level * relax["color"],
        )

    def find(self, *ids: str) -> vision.Match | None:
        """First id (in the given order) that is visible. On a fresh screenshot, unless the
        last one is under FRAME_REUSE seconds old and nothing was tapped, swiped or pressed
        since (a capture takes ~0.6s: loops check the same screen several times in a row)."""
        if self.frame is None or time.monotonic() - self.frame_at > FRAME_REUSE:
            self.capture()
        for template_id in ids:
            m = self.match(template_id)
            if m.found:
                return m
        return None

    def wait_for(self, *ids: str, timeout: float | None = None) -> vision.Match:
        self.require(*ids)
        self.waiting = ids

        def check() -> vision.Match | None:
            m = self.find(*ids)
            if m:
                self.log_found(m)  # while the loosening level is still set
            return m

        try:
            m = self.wait_until(check, " or ".join(ids), timeout, relax=True)
        finally:
            self.waiting = ()
        return m

    def log_found(self, m: vision.Match) -> None:
        if not self.level:
            self.log(f"Found {m.id} ({m.confidence:.2f})")
            return
        threshold, color = self.limits(m.id, level=0)
        tip = []
        if m.confidence < threshold:
            tip.append(f"threshold = {m.confidence - 0.02:.2f}")
        if m.color_diff > color:
            tip.append(f"color_tolerance = {m.color_diff + 5:.0f}")
        if not tip:  # it simply appeared late; normal matching would have found it too
            self.log(f"Found {m.id} ({m.confidence:.2f})")
            return
        self.log(
            f"Found {m.id} ({m.confidence:.2f}, color {m.color_diff:.1f}) only with loosened matching. "
            f"To match it right away, set {', '.join(tip) or 'a lower threshold'} for it (Match strictness...)"
        )

    def wait_gone(self, template_id: str, timeout: float | None = None) -> None:
        self.require(template_id)
        self.waiting = (template_id,)
        try:
            self.wait_until(lambda: not self.find(template_id), f"{template_id} to disappear", timeout)
        finally:
            self.waiting = ()

    # -- acting ---------------------------------------------------------

    def touched(self) -> None:
        """The screen is about to change: the next find takes a fresh screenshot."""
        self.frame_at = 0.0

    def tap(self, x: int, y: int) -> None:
        jitter = int((self.settings.human or {}).get("tap_jitter", 0))
        if jitter:
            x, y = x + random.randint(-jitter, jitter), y + random.randint(-jitter, jitter)
        self.touched()
        self.device.tap(x, y)

    def drag_ms(self, ms: int) -> int:
        jitter = int((self.settings.human or {}).get("drag_jitter", 0))
        return max(100, ms + random.randint(-jitter, jitter)) if jitter else ms

    def tap_on(self, template_id: str, timeout: float | None = None) -> vision.Match:
        m = self.wait_for(template_id, timeout=timeout)
        self.tap(*m.center)
        return m

    def drag(self, direction: str, distance: int | None = None,
             start: tuple[int, int] | None = None) -> None:
        """One drag in a direction (the way the finger moves) from start (default: the
        center), then settle."""
        dx, dy = DIRECTIONS[direction]
        cfg = self.settings.swipe
        distance = distance or int(cfg["distance"])
        height, width = self.capture().shape[:2]
        x1, y1 = start or (width // 2, height // 2)
        x2 = min(max(x1 + dx * distance, 0), width - 1)
        y2 = min(max(y1 + dy * distance, 0), height - 1)
        self.touched()
        self.device.swipe(x1, y1, x2, y2, self.drag_ms(int(cfg["duration"])))
        self.settle()

    def swipe_to_end(self, direction: str, start: tuple[int, int] | None = None) -> None:
        """Drag in a direction (the way the finger moves) until the screen stops
        moving, i.e. all the way to the end of a list."""
        dx, dy = DIRECTIONS[direction]
        cfg = self.settings.swipe
        before = self.capture()
        height, width = before.shape[:2]
        x1, y1 = start or (width // 2, height // 2)
        x2 = min(max(x1 + dx * int(cfg["distance"]), 0), width - 1)
        y2 = min(max(y1 + dy * int(cfg["distance"]), 0), height - 1)
        for _ in range(int(cfg["max"])):
            self.touched()
            self.device.swipe(x1, y1, x2, y2, self.drag_ms(int(cfg["duration"])))
            self.settle()
            after = self.capture()
            if not view_moved(before, after, cfg["still"]):
                return
            before = after
        self.log(f"  (still moving after {int(cfg['max'])} swipes)")

    def save_frame(self, label: str) -> Path:
        path = SCREENSHOTS / f"{datetime.now():%Y%m%d-%H%M%S}-{label}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(path), self.frame)
        return path

    # -- failure reports ------------------------------------------------

    def describe(self, template_id: str, m: vision.Match | None = None) -> str:
        """How a template scores on the last frame, and why it does or doesn't match."""
        if not vision.exists(template_id):
            return f"  {template_id:28} NO IMAGES (images/{template_id} is empty)"
        m = m or self.match(template_id)
        threshold, color = self.limits(template_id)
        if m.found:
            verdict = "MATCH"
        elif m.confidence < threshold:
            verdict = "no: shape too different"
        else:
            verdict = "no: color too different (dimmed or covered?)"
        region = self.region_for(template_id)
        return (
            f"  {template_id:28} confidence {m.confidence:.3f} (needs {threshold:.2f})  "
            f"color diff {m.color_diff:5.1f} (max {color:g})  best spot {m.center}  "
            f"searched {list(region) if region else 'whole screen'}  -> {verdict}"
        )

    def write_report(self, message: str, details: str = "") -> Path:
        """failures/<time>.txt (+ .png of the screen): what failed, where, and how
        every template scored on the last screenshot."""
        folder = self.reports or FAILURES
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
        folder.mkdir(parents=True, exist_ok=True)
        for n in range(1, 1000):  # several failures in one second must not overwrite each other
            if not (folder / f"{stamp}.txt").exists():
                break
            stamp = f"{stamp.split('_')[0]}_{n}"
        a, cfg = self.account, self.settings
        lines = [
            f"FAILED: {message}",
            "",
            f"Time:     {datetime.now():%Y-%m-%d %H:%M:%S}",
            f"Account:  {a.name} (instance {a.instance}, device {a.device})",
            f"Where:    {' > '.join(self.where) or '-'}",
            f"Matching: defaults threshold {cfg.threshold}, color tolerance {cfg.color_tolerance}; "
            f"loosened {self.level}/{int(cfg.relax['steps'])} at the end",
        ]
        if self.frame is not None:
            png = folder / f"{stamp}.png"
            cv2.imwrite(str(png), self.frame)
            height, width = self.frame.shape[:2]
            lines.append(f"Screen:   {png.name} ({width}x{height})")
            if self.waiting:
                lines += ["", "Waiting for:", *(self.describe(i) for i in self.waiting)]
            # Only the images that can matter here (scoring all ~300 took half a minute): the
            # running actions' and the awaited images' folders, and the popups go_to closes.
            folders = {"go_home"} | {i.split("/")[0] for i in self.waiting}
            folders |= {w.split(" ", 1)[1] for w in self.where if w.startswith("action ")}
            ids = [i for i in vision.all_ids() if i.split("/")[0] in folders]
            scores = sorted((self.match(i) for i in ids), key=lambda m: -m.confidence)
            lines += ["", f"Templates of {', '.join(sorted(folders))} on this screen (best first; "
                      "the whats_on_screen tool scores all):", *(self.describe(m.id, m) for m in scores)]
        else:
            lines.append("Screen:   no screenshot taken yet")
        lines += ["", f"Last {len(self.history)} log lines:", *self.history]
        if details:
            lines += ["", details]
        for when, frame in list(self.recent)[:-1]:  # the screens before the last one
            cv2.imwrite(str(folder / f"{stamp}-before-{when}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        path = folder / f"{stamp}.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path
