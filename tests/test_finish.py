"""Glow, gradient, shadow, softness and mirrored type (finish.py): they do what they say, and plain type is drawn exactly as before."""
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import finish  # noqa: E402
from mtlib.common import parse_color  # noqa: E402


def letter(tmp, **look):
    Image.new("RGB", (300, 160), (20, 24, 40)).save(tmp / "plate.png")
    region = {"id": "b1", "text": "FAR", "shape": {"box": [40, 30, 260, 130]}, "max_size": 60, "fill": "#ffffff",
              "font": "ComicNeue-Bold.ttf", **look}     # named: the face picked by role differs by machine
    (tmp / "job.json").write_text(json.dumps({"source": "plate.png", "regions": [region]}))
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "letter", str(tmp / "plate.png"), "--job", str(tmp / "job.json"), "--out", str(tmp / "o.png")],
                       capture_output=True, text=True, cwd=tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    return np.asarray(Image.open(tmp / "o.png").convert("RGB")).astype(int)


def test_a_glow_lies_round_the_letters_and_leaves_them_alone(tmp_path):
    plain, lit = letter(tmp_path), letter(tmp_path, glow={"color": "#40a0ff", "width": 8})
    core = plain.min(2) > 250
    assert core.sum() > 300 and np.abs(plain[core] - lit[core]).max() <= 5   # (the rim is not quite opaque)
    gained = (lit - plain)[~core]
    assert gained[:, 2].max() > 100 and gained[:, 2].sum() > 2 * gained[:, 0].clip(0).sum()
    assert np.array_equal(lit[:5], plain[:5])                    # it ends


def test_a_gradient_runs_down_the_letters_and_spares_the_outline():
    a = np.zeros((40, 20, 4), np.float32)
    a[..., :3], a[..., 3] = 255, 255
    a[:, 4:16, :3] = 0
    out = finish._shade(a, {"gradient": ["#000080", "#80ffff"], "fill": "#000", "stroke": {"width": 4, "color": "#fff"}}, parse_color)
    assert tuple(out[0, 10, :3].round()) == (0, 0, 128) and tuple(out[-1, 10, :3].round()) == (128, 255, 255)
    assert (out[:, :3, :3] == 255).all()


def test_mirrored_type_is_the_same_block_turned_over(tmp_path):
    plain, back = letter(tmp_path), letter(tmp_path, mirror=True)
    ink = lambda p: np.argwhere(p.min(2) > 200)  # noqa: E731
    (y0, x0), (y1, x1) = ink(plain).min(0), ink(plain).max(0)
    b0, b1 = ink(back).min(0), ink(back).max(0)
    # turned over about the middle of its place (x = 150): the left edge lands where the right one was, and the other way round
    assert abs(b0 - (y0, 300 - x1)).max() <= 2 and abs(b1 - (y1, 300 - x0)).max() <= 2
    h, w = y1 - y0 + 1, min(x1 - x0, b1[1] - b0[1]) + 1        # the last column too, or the two are compared one pixel apart
    a, b = plain[y0:y0 + h, x0:x0 + w].min(2) > 128, back[b0[0]:b0[0] + h, b0[1]:b0[1] + w].min(2) > 128
    assert (a[:, ::-1] == b).mean() > 0.93 and (a == b).mean() < 0.9


def test_opacity_and_softness(tmp_path):
    plain, dim, soft = letter(tmp_path), letter(tmp_path, opacity=0.5), letter(tmp_path, soften=2)
    assert plain.max() == 255 and 130 <= dim[..., 0].max() <= 142
    assert np.abs(np.diff(soft[..., 0], axis=1)).max() < 0.6 * np.abs(np.diff(plain[..., 0], axis=1)).max()


def test_weight_takes_fractions_and_keeps_the_letters_where_they_are(tmp_path):
    ink = [letter(tmp_path, **k).min(2) for k in ({}, {"weight": 0.4}, {"weight": 1})]
    dark = [(i.astype(float) - 20).clip(0).sum() for i in ink]
    assert dark[0] * 1.03 < dark[1] < dark[2] * 0.97
    mid = [np.argwhere(i > 128).mean(0) for i in ink]
    assert np.abs(mid[0] - mid[2]).max() < 0.6


def test_a_streak_reaches_up_and_down_and_not_sideways(tmp_path):
    plain, smeared = letter(tmp_path), letter(tmp_path, streak={"length": 12, "strength": 0.6})
    ys, xs = np.nonzero(plain.min(2) > 60)
    grown = np.argwhere((smeared - plain).max(2) > 12)
    assert grown[:, 0].min() < ys.min() - 3 and grown[:, 0].max() > ys.max() + 3
    assert grown[:, 1].min() >= xs.min() - 2 and grown[:, 1].max() <= xs.max() + 2
