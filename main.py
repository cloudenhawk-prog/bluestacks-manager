
import argparse
import json
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np


BLUESTACKS = Path(r"C:\Program Files\BlueStacks_nxt\HD-Player.exe")
ADB = Path(r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe")

GAME_PACKAGE = "com.iskslowtest.mislen"

CONFIG = Path("config/accounts.json")
SCREENSHOTS = Path("screenshots")

NOTICE_REGION = {
    "x": 45,
    "y": 230,
    "width": 990,
    "height": 1475,
}

NOTICE_TEMPLATE = "notice_template.png"
NOTICE_THRESHOLD = 0.85


def run_adb(device: str, *args: str) -> bytes:
    result = subprocess.run(
        [str(ADB), "-s", device, *args],
        capture_output=True,
        check=True,
    )
    return result.stdout


def start_instance(instance: str) -> None:
    subprocess.Popen(
        [str(BLUESTACKS), "--instance", instance],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_for_device(device: str, timeout: int = 120) -> None:
    print(f"Waiting for {device}...")

    deadline = time.time() + timeout

    while time.time() < deadline:
        subprocess.run(
            [str(ADB), "connect", device],
            capture_output=True,
            text=True,
        )

        result = subprocess.run(
            [str(ADB), "-s", device, "get-state"],
            capture_output=True,
            text=True,
        )

        if result.returncode == 0 and result.stdout.strip() == "device":
            print("ADB connected!")
            return

        time.sleep(2)

    raise TimeoutError(f"Device {device} did not become available")


def wait_for_android(device: str, timeout: int = 120) -> None:
    print("Waiting for Android...")

    deadline = time.time() + timeout

    while time.time() < deadline:
        result = subprocess.run(
            [str(ADB), "-s", device, "shell", "getprop", "sys.boot_completed"],
            capture_output=True,
            text=True,
        )

        if result.returncode == 0 and result.stdout.strip() == "1":
            print("Android is ready!")
            return

        time.sleep(2)

    raise TimeoutError("Android did not finish booting")


def launch_game(device: str) -> None:
    run_adb(
        device,
        "shell", "monkey",
        "-p", GAME_PACKAGE,
        "1",
    )


def take_screenshot(device: str) -> np.ndarray:
    image_bytes = run_adb(device, "exec-out", "screencap", "-p")

    image = cv2.imdecode(
        np.frombuffer(image_bytes, dtype=np.uint8),
        cv2.IMREAD_COLOR,
    )

    if image is None:
        raise RuntimeError("Failed to capture screenshot")

    return image


def tap_screen(device: str, x: int, y: int) -> None:
    run_adb(
        device,
        "shell", "input", "tap",
        str(x), str(y),
    )


def find_template(
    screenshot: np.ndarray,
    template_path: Path,
    threshold: float = 0.85,
) -> tuple[bool, float]:
    template = cv2.imread(str(template_path))

    if template is None:
        raise FileNotFoundError(f"Could not load template: {template_path}")

    screenshot_gray = cv2.cvtColor(screenshot, cv2.COLOR_BGR2GRAY)
    template_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)

    screen_height, screen_width = screenshot_gray.shape
    template_height, template_width = template_gray.shape

    if template_width > screen_width or template_height > screen_height:
        raise ValueError("Template is larger than the screenshot")

    result = cv2.matchTemplate(
        screenshot_gray,
        template_gray,
        cv2.TM_CCOEFF_NORMED,
    )

    _, max_confidence, _, _ = cv2.minMaxLoc(result)

    return max_confidence >= threshold, max_confidence


def crop_notice_template(account: str) -> None:
    source = SCREENSHOTS / account / "notice.png"

    image = cv2.imread(str(source))

    if image is None:
        raise FileNotFoundError(f"Could not load screenshot: {source}")

    x = NOTICE_REGION["x"]
    y = NOTICE_REGION["y"]
    width = NOTICE_REGION["width"]
    height = NOTICE_REGION["height"]

    cropped = image[y:y + height, x:x + width]

    if cropped.shape[1] != width or cropped.shape[0] != height:
        raise ValueError("Notice crop exceeds screenshot boundaries")

    output = SCREENSHOTS / account / NOTICE_TEMPLATE
    cv2.imwrite(str(output), cropped)

    print(f"Notice template saved: {output}")
    print(f"Template resolution: {width}x{height}")


def test_notice(account: str, device: str) -> None:
    print(f"[{account}] Testing Notice detection...")

    wait_for_device(device)

    screenshot = take_screenshot(device)

    template_path = SCREENSHOTS / account / NOTICE_TEMPLATE

    detected, confidence = find_template(
        screenshot,
        template_path,
        NOTICE_THRESHOLD,
    )

    diagnostic_path = SCREENSHOTS / account / "notice_test.png"
    cv2.imwrite(str(diagnostic_path), screenshot)

    print(f"[{account}] Confidence: {confidence:.4f}")
    print(f"[{account}] Threshold: {NOTICE_THRESHOLD}")

    if detected:
        print(f"[{account}] NOTICE DETECTED!")
    else:
        print(f"[{account}] NOTICE NOT DETECTED.")

    print(f"[{account}] Diagnostic screenshot: {diagnostic_path}")


def dismiss_notice(account: str, device: str) -> None:
    print(f"[{account}] Checking for Notice...")

    wait_for_device(device)

    template_path = SCREENSHOTS / account / NOTICE_TEMPLATE

    screenshot = take_screenshot(device)

    detected, confidence = find_template(
        screenshot,
        template_path,
        NOTICE_THRESHOLD,
    )

    print(f"[{account}] Confidence: {confidence:.4f}")

    if not detected:
        print(f"[{account}] Notice is not visible. Nothing to dismiss.")
        return

    print(f"[{account}] Notice detected. Dismissing...")

    tap_screen(device, 540, 1800)

    deadline = time.time() + 10

    while time.time() < deadline:
        time.sleep(1)

        screenshot = take_screenshot(device)

        detected, confidence = find_template(
            screenshot,
            template_path,
            NOTICE_THRESHOLD,
        )

        if not detected:
            print(f"[{account}] Notice successfully dismissed!")
            print(f"[{account}] New confidence: {confidence:.4f}")

            path = SCREENSHOTS / account / "after_notice.png"
            cv2.imwrite(str(path), screenshot)

            print(f"[{account}] Screenshot saved: {path}")
            return

    path = SCREENSHOTS / account / "notice_dismiss_failed.png"
    cv2.imwrite(str(path), screenshot)

    raise TimeoutError(
        f"[{account}] Notice is still visible after tapping. "
        f"Confidence: {confidence:.4f}. Screenshot: {path}"
    )


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--account", required=True)

    parser.add_argument(
        "--screenshot",
        help="Capture current screen with the given name",
    )

    parser.add_argument(
        "--crop-notice",
        action="store_true",
        help="Generate a cropped Notice reference image",
    )

    parser.add_argument(
        "--test-notice",
        action="store_true",
        help="Test Notice detection against the current screen",
    )

    parser.add_argument(
        "--dismiss-notice",
        action="store_true",
        help="Automatically detect and dismiss the Notice popup",
    )

    args = parser.parse_args()

    accounts = json.loads(CONFIG.read_text())["accounts"]

    account = next(
        (
            account for account in accounts
            if account["name"].lower() == args.account.lower()
        ),
        None,
    )

    if account is None:
        raise ValueError(f"Unknown account: {args.account}")

    name = account["name"]
    instance = account["instance"]
    device = account["device"]

    if args.crop_notice:
        crop_notice_template(name)
        return

    if args.test_notice:
        test_notice(name, device)
        return

    if args.dismiss_notice:
        dismiss_notice(name, device)
        return

    try:
        print(f"\n[{name}] Starting BlueStacks instance {instance}...")
        start_instance(instance)

        wait_for_device(device)
        wait_for_android(device)

        print(f"[{name}] Launching Isekai: Slow Life...")
        launch_game(device)

        # TODO: Replace fixed delay with visual game-state detection.
        time.sleep(5)

        screenshot = take_screenshot(device)

        path = SCREENSHOTS / f"{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(path), screenshot)

        height, width = screenshot.shape[:2]

        print(f"[{name}] Game launched!")
        print(f"[{name}] Resolution: {width}x{height}")
        print(f"[{name}] Screenshot saved: {path}")

    except Exception as error:
        print(f"[{name}] FAILED: {error}")


if __name__ == "__main__":
    main()
