"""The second look, after a page was mended: the reader sees how the place stood before, so that a worse version is not passed."""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "rig"))
import eyes  # noqa: E402

BLUE, GREEN, PINK = (200, 90, 20), (40, 170, 60), (170, 90, 220)


def page(tmp, before):
    d = tmp / "g" / "p001" / "work"
    d.mkdir(parents=True)
    for name, colour in (("source", BLUE), ("final", GREEN)) + ((("work/as-read", before),) if before else ()):
        im = np.full((900, 700, 3), 255, np.uint8)
        cv2.rectangle(im, (200, 300), (400, 420), colour, -1)
        cv2.imwrite(str(tmp / "g" / "p001" / f"{name}.png"), im)
    to = tmp / "to"
    to.mkdir()
    assert eyes.nearsheets(str(tmp / "g"), [("p001", [150, 250, 450, 470])], str(to)) == 1
    return cv2.imread(str(to / "near-1.png"))


def where(im, colour):
    x = np.nonzero((np.abs(im.astype(int) - colour).max(2) < 12).any(0))[0]
    return int(x.mean()) if len(x) else None


def test_a_place_that_was_worked_on_is_shown_as_original_before_and_now(tmp_path):
    im = page(tmp_path, PINK)
    assert where(im, BLUE) < where(im, PINK) < where(im, GREEN)


def test_a_place_that_did_not_change_is_shown_as_original_and_now(tmp_path):
    im = page(tmp_path, GREEN)
    green = np.nonzero((np.abs(im.astype(int) - GREEN).max(2) < 12).any(0))[0]
    assert where(im, BLUE) < green[0] and green[-1] - green[0] == len(green) - 1         # once, in one piece


def test_a_page_no_reader_has_seen_yet_has_no_before(tmp_path):
    im = page(tmp_path, None)
    assert where(im, BLUE) < where(im, GREEN)
