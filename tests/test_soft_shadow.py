"""Lettering in a balloon with a soft shadow: the shadow goes with the letters, the balloon's own shading stays."""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools"))
from mtlib import balloons  # noqa: E402


def balloon(shaded=False, grain=0.0):
    page = np.full((240, 360, 3), 255.0)
    inside = np.zeros((240, 360), np.uint8)
    cv2.ellipse(inside, (180, 120), (150, 95), 0, 0, 360, 1, -1)
    ink = np.zeros((240, 360), np.uint8)
    cv2.putText(ink, "AB", (130, 140), cv2.FONT_HERSHEY_SIMPLEX, 2, 1, 5)
    blur = cv2.GaussianBlur(np.roll(ink, 7, axis=0).astype(np.float32), (0, 0), 2.5)
    page -= 110 * blur[..., None]
    if shaded:                                                    # the balloon's own shading, from the rim to the letters
        page -= np.clip((np.arange(240) - 130) * 1.0, 0, 60)[:, None, None]
    page += np.random.default_rng(0).normal(0, grain, (240, 360, 1)) if grain else 0
    page[ink > 0] = 10
    page[inside == 0] = (60, 90, 140)
    return page.clip(0, 255).astype(np.uint8), inside > 0, cv2.dilate(ink, np.ones((5, 5), np.uint8)) > 0


def test_the_shadow_is_found_whole():
    page, inside, paint = balloon()
    got = balloons.soft_shadow(page, np.array([255.0] * 3), paint, inside)
    left = inside & ~paint & ~got & cv2.erode(inside.astype(np.uint8), np.ones((9, 9))).astype(bool)
    assert got.sum() > 300 and page[left].min() >= 250


def test_shading_of_the_balloon_and_scan_grain_are_left_alone():
    for kw in ({"shaded": True}, {"grain": 6.0}):
        page, inside, paint = balloon(**kw)
        assert not balloons.soft_shadow(page, np.array([255.0] * 3), paint, inside).any(), kw
