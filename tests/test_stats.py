"""Account stats: number parsing, and the OCR on the reference shots (Windows OCR, no install)."""
import sys

import cv2
import pytest

from bsm import stats
from bsm.actions import load_actions

from conftest import FakeDevice


@pytest.mark.parametrize("text, value", [
    ("23/ Demon Prince D 11", 23), ("27/1", 27), ("6/1", 6), ("36958/100", 36958),
    ("42.67K", 42670), ("1.2M", 1200000), ("1,234", 1234), ("Save", None), ("", None),
])
def test_number_reads_the_first_number(text, value):
    assert stats.number(text) == value


needs_windows_ocr = pytest.mark.skipif(sys.platform != "win32", reason="Windows OCR")


@needs_windows_ocr
@pytest.mark.parametrize("shot, area, value", [
    ("profile/profile", (310, 1240, 460, 70), 23),        # level
    ("profile/profile", (815, 10, 200, 55), 42670),       # gems, top right
    ("banquet/choose_gift", (700, 985, 220, 60), 27),     # premium goblets
    ("banquet/choose_gift", (700, 1183, 220, 60), 6),     # deluxe goblets
    ("banquet/paid_gifts", (700, 985, 220, 60), 27),
    ("banquet/paid_gifts", (700, 1183, 220, 60), 6),
])
def test_ocr_reads_the_stats_areas(shot, area, value):
    x, y, w, h = area
    image = cv2.imread(f"screenshots/{shot}.png")
    assert stats.number(" ".join(stats.ocr(image[y:y + h, x:x + w]))) == value


@needs_windows_ocr
@needs_windows_ocr
@pytest.mark.parametrize("shot, level", [("profile/profile", 23), ("profile/level_26", 26)])
def test_the_level_badge_is_read(shot, level):
    image = cv2.imread(f"screenshots/{shot}.png")
    assert stats.number(" ".join(stats.read_badge(image[1245:1305, 320:400]))) == level


def test_account_stats_records_gems_and_level_once(make_session, tmp_path, monkeypatch):
    monkeypatch.setattr(stats, "STATS", tmp_path)
    profile = cv2.imread("screenshots/profile/profile.png")
    d = FakeDevice(profile)
    s = make_session(d)
    s.record_stats = True
    lines = load_actions()["account_stats"].lines
    from bsm.actions import parse
    for line in [l for l in lines if l.startswith("record")] * 2:  # the second time: skipped
        parse(line)(s)
    data = stats.load(s.account.name)
    assert data["gems"]["value"] == 42670 and data["level"]["value"] == 23
    stats.save(s.account.name, "level", 24, "24")
    assert stats.load(s.account.name)["level"]["value"] == 24, "newest reading overwrites"
