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
        self.title = account.name  # BlueStacks window title = the instance's display name
        self.pid: int | None = None  # HD-Player process started by start_instance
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
        """Start BlueStacks as its own process, so closing this tool (or killing its
        process tree) never closes BlueStacks with it."""
        args = [str(self.settings.player), "--instance", self.instance]
        # Ask Windows (WMI) to start it: then it isn't our child at all, so no job object
        # or process-tree kill around this tool can take it down.
        command = f'"{args[0]}" --instance {self.instance}'.replace("'", "''")
        wmi = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
             f"-Arguments @{{CommandLine='{command}'}}; \"$($r.ReturnValue) $($r.ProcessId)\""],
            capture_output=True, text=True, creationflags=NO_WINDOW,
        ) if NO_WINDOW else None
        if wmi is not None and wmi.returncode == 0 and wmi.stdout.split()[:1] == ["0"]:
            parts = wmi.stdout.split()
            self.pid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
            return
        detached = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
        for flags in (detached | breakaway, detached):  # breakaway is refused inside some job objects
            try:
                subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
                return
            except OSError:
                continue
        raise RuntimeError(f"Couldn't start BlueStacks: {args}")

    def _players(self) -> str:
        """PowerShell: this instance's HD-Player processes. By window title (the instance's
        name), or the process start_instance started: in an error state the title changes."""
        title = self.title.replace("'", "''")
        by_pid = f" -or $_.Id -eq {self.pid}" if self.pid else ""
        return (f"@(Get-Process HD-Player -ErrorAction SilentlyContinue | "
                f"Where-Object {{ $_.MainWindowTitle -eq '{title}'{by_pid} }})")

    def stop_instance(self) -> bool:
        """Close this instance's BlueStacks window, and only that one: other instances keep
        running. Force-closed: a normal close asks "exit?" first. Start it again only after
        a pause (a quick restart made BlueStacks fail to launch). False if none was found."""
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"$p = {self._players()}; if ($p.Count -eq 0) {{ 'none' }} "
             "else { $p | Stop-Process -Force -ErrorAction Stop; 'stopped' }"],
            capture_output=True, text=True, creationflags=NO_WINDOW,
        )
        return result.returncode == 0 and result.stdout.strip() == "stopped"

    def is_running_instance(self) -> bool:
        """Is this instance's BlueStacks window open?"""
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", f"{self._players()}.Count"],
            capture_output=True, text=True, creationflags=NO_WINDOW,
        )
        return result.stdout.strip() not in ("", "0")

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

    def foreground_package(self) -> str | None:
        """Package of the app on screen (resumed activity), if any."""
        result = self._run("-s", self.serial, "shell", "dumpsys", "activity", "activities")
        for line in result.stdout.decode(errors="replace").splitlines():
            if "mResumedActivity" in line or "topResumedActivity" in line:
                for word in line.split():
                    if "/" in word:
                        return word.split("/")[0]
        return None

    def stop_app(self, package: str) -> None:
        self.adb("shell", "am", "force-stop", package)

    def screenshot(self) -> np.ndarray:
        """The screen as BGR. Uncompressed (about twice as fast as PNG: no encoding on the
        device); PNG when the raw format isn't the usual RGBA."""
        data = self.adb("exec-out", "screencap")
        if len(data) > 16:
            w, h, fmt = (int(v) for v in np.frombuffer(data[:12], dtype="<u4"))
            size = w * h * 4
            if fmt == 1 and 0 < size <= len(data) - 12:  # RGBA_8888; header is 12 or 16 bytes
                rgba = np.frombuffer(data[len(data) - size:], dtype=np.uint8).reshape(h, w, 4)
                return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)
        data = self.adb("exec-out", "screencap", "-p")
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("Failed to capture screenshot")
        return image

    def tap(self, x: int, y: int) -> None:
        self.adb("shell", "input", "tap", str(x), str(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self.adb("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))

    def clear_text(self) -> None:
        """Empty the focused text field: to its end, then delete (64 characters at most)."""
        self.adb("shell", "input", "keyevent", "KEYCODE_MOVE_END")
        self.adb("shell", "input", "keyevent", *["KEYCODE_DEL"] * 64)

    def type_text(self, text: str) -> None:
        """Type into the focused field. The text never reaches an error message or log (it may
        be a password): a failure raises a RuntimeError without it."""
        quoted = "'" + text.replace(" ", "%s").replace("'", "'\\''") + "'"
        result = self._run("-s", self.serial, "shell", f"input text {quoted}")
        if result.returncode != 0:
            raise RuntimeError("Typing into the game failed (adb input text)")

    def back(self) -> None:
        self.adb("shell", "input", "keyevent", "4")
