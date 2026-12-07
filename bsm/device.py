import subprocess

import cv2
import numpy as np

from .config import Account, Settings

# Avoid flashing console windows for every adb call when running the UI on Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Device:
    """Single-shot BlueStacks/ADB primitives. No waiting or game logic here."""

    def __init__(self, account: Account, settings: Settings):
        self.serial = account.device
        self.instance = account.instance
        self.settings = settings

    def _run(self, *args: str, check: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(self.settings.adb), *args],
            capture_output=True,
            check=check,
            creationflags=NO_WINDOW,
        )

    def adb(self, *args: str) -> bytes:
        return self._run("-s", self.serial, *args, check=True).stdout

    def start_instance(self) -> None:
        subprocess.Popen(
            [str(self.settings.player), "--instance", self.instance],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )

    def is_connected(self) -> bool:
        self._run("connect", self.serial)
        result = self._run("-s", self.serial, "get-state")
        return result.returncode == 0 and result.stdout.strip() == b"device"

    def is_booted(self) -> bool:
        result = self._run("-s", self.serial, "shell", "getprop", "sys.boot_completed")
        return result.returncode == 0 and result.stdout.strip() == b"1"

    def launch_app(self, package: str) -> None:
        self.adb("shell", "monkey", "-p", package, "1")

    def is_running(self, package: str) -> bool:
        return self._run("-s", self.serial, "shell", "pidof", package).returncode == 0

    def stop_app(self, package: str) -> None:
        self.adb("shell", "am", "force-stop", package)

    def screenshot(self) -> np.ndarray:
        data = self.adb("exec-out", "screencap", "-p")
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("Failed to capture screenshot")
        return image

    def tap(self, x: int, y: int) -> None:
        self.adb("shell", "input", "tap", str(x), str(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self.adb("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))

    def back(self) -> None:
        self.adb("shell", "input", "keyevent", "4")
