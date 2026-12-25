"""The cleaner's levels on a made-up page (no network, no upscaling)."""
import argparse
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "scan-clean", "tools"))
pytest.importorskip("cv2")
import scanclean  # noqa: E402


def options(*args):
    ap = argparse.ArgumentParser()
    scanclean.add_options(ap)
    return ap.parse_args(["--scale", "1", "--no-deskew", *args])


def page():
    """Yellowed paper with a patch of solid black whose print is mottled, and a patch of dark dotted tone."""
    rng = np.random.default_rng(3)
    g = 226 + rng.normal(0, 2, (700, 500))
    g[100:300, 60:240] = 34 + np.abs(rng.normal(0, 18, (200, 180)))
    tone = np.full((200, 180), 40.0)
    tone[::5, ::5] = tone[1::5, ::5] = tone[::5, 1::5] = tone[1::5, 1::5] = 190
    g[100:300, 280:460] = tone + rng.normal(0, 3, tone.shape)
    return np.stack([g, g * 0.98, g * 0.84], 2).clip(0, 255).astype(np.uint8)


def test_mottled_solid_black_comes_out_black_and_dark_tone_keeps_its_holes():
    out, info = scanclean.clean_bw(page(), options())
    fixed, before = scanclean.clean_bw(page(), options("--black-margin", "0.06"))
    solid = np.s_[110:290, 70:230]
    assert info["black_point"] > before["black_point"]
    assert (fixed[solid] > 20).mean() > 0.02, "the page shows the fault with the fixed margin"
    assert (out[solid] > 20).mean() < 0.01
    assert out[110:290:5, 290:450:5].mean() > 170, "the white holes of a dark tone stay white"
    assert out[400:650, 60:440].min() == 255


def test_a_clean_scan_keeps_its_black_point():
    g = np.full((700, 500), 250, np.uint8)
    g[100:300, 60:240] = 3
    out, info = scanclean.clean_bw(np.stack([g] * 3, 2), options())
    assert info["black_point"] < 0.09
