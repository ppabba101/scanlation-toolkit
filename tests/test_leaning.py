"""Writing on a window that leans away from the reader: found by its letters, and said when the English is set straight."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import surface  # noqa: E402
from mtlib.letter import one_way  # noqa: E402


def window(tilt: float, slant: float = 0.0):
    """A line of upright strokes on blue, seen square on or leaning away (tilt = how much narrower the top is)."""
    flat = np.zeros((90, 460), np.uint8)
    for x in range(20, 440, 20):
        cv2.line(flat, (x, 15), (x, 75), 255, 4)
        cv2.line(flat, (x, 45), (x + 9, 45), 255, 4)
    d, s = 460 * tilt / 2, 90 * slant
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [460, 0], [460, 90], [0, 90]]), np.float32([[70 + d + s, 100], [530 - d + s, 100], [530, 190], [70, 190]]))
    ink = cv2.warpPerspective(flat, M, (600, 300))
    a = ink[..., None] / 255.0
    page = (np.full((300, 600, 3), (230, 150, 60)) * (1 - a) + 255 * a).astype(np.uint8)
    return page, (ink > 90).astype(np.uint8)


@pytest.mark.parametrize("tilt,slant,leans", [(0.2, 0, True), (0, 0, False), (0, 0.25, False)])
def test_only_writing_seen_at_an_angle_leans_both_ways(tilt, slant, leans):
    page, ink = window(tilt, slant)
    assert bool(surface.leaning(cv2.cvtColor(page, cv2.COLOR_BGR2GRAY), cv2.dilate(ink, np.ones((3, 3), np.uint8)))) is leans


@pytest.mark.parametrize("tilt,told", [(0.2, True), (0, False)])
def test_straight_type_in_a_leaning_window_is_named(tmp_path, tilt, told):
    page, ink = window(tilt)
    cv2.imwrite(str(tmp_path / "source.png"), page)
    cv2.imwrite(str(tmp_path / "clean.png"), np.full_like(page, (230, 150, 60)))
    job = {"source": "source.png", "regions": [{"id": "g1", "text": "The lift is out of service", "shape": {"box": [60, 90, 540, 200]}, "font": "system", "fill": "#ffffff", "caps": False}]}
    (tmp_path / "job.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "letter", "clean.png", "--job", "job.json", "--out", "out.png"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert ("FLAT ON A TILTED SURFACE" in r.stdout) is told, r.stdout


def test_single_quotes_are_written_one_way():
    for typed, set_ in (("[The character 'Kim Namwoon' waits.]", "[The character ‘Kim Namwoon’ waits.]"), ("Reader's 'Ways of It'?", "Reader’s ‘Ways of It’?"),
                        ("'It's mine,' they said", "‘It’s mine,’ they said"), ("endless '1's", "endless ‘1’s"), ("'Cause it's the dogs' fault", "'Cause it’s the dogs' fault"),
                        ("rock 'n' roll in the '90s", "rock 'n' roll in the '90s"), ("‘ok’", "‘ok’")):
        assert one_way(typed) == set_, typed
