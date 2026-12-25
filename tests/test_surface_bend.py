"""A line of lettering on a thing that bends: the bend is read off the source's own strokes (mtlib/surface.py), at any angle, and a straight line is left alone."""
import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools"))
from mtlib import surface  # noqa: E402

BOW = {"arch": lambda t: -np.sin(t * np.pi), "s": lambda t: np.sin(2 * np.pi * t) / 1.6, "kink": lambda t: -np.minimum(t / .45, (1 - t) / .55), "straight": lambda t: 0 * t}


def drawn(shape, angle, rows=1):
    """Made-up characters (boxes, bars and crosses) along a curve: (their mask, the top edge, the bottom edge, their height)."""
    rng = np.random.default_rng(5)
    flat = np.zeros((60 * rows, 660), np.uint8)
    for row in range(rows):
        for k in range(11 if row % 2 == 0 else 6):
            x, y, kind = 60 * k + 6, 60 * row + 4, rng.integers(3)
            if kind == 0:
                cv2.rectangle(flat, (x + 4, y + 4), (x + 44, y + 46), 255, 6)
            elif kind == 1:
                cv2.line(flat, (x + 24, y), (x + 24, y + 50), 255, 6)
                cv2.line(flat, (x + 24, y + 22), (x + 46, y + 22), 255, 6)
            else:
                cv2.line(flat, (x, y + 8), (x + 46, y + 8), 255, 6)
                cv2.line(flat, (x + 10, y + 8), (x + 10, y + 50), 255, 6)
    high = 500 * flat.shape[0] / flat.shape[1]
    t = np.linspace(0, 1, 65)
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    edge = lambda d: np.stack([(t - .5) * 500, BOW[shape](t) * 0.9 * high + d], 1) @ np.array([[c, s], [-s, c]]) + 400
    top, bottom = edge(-high / 2), edge(high / 2)
    pm = np.zeros((*flat.shape, 4), np.float32)
    pm[..., 3] = flat
    return surface._lay_bent(pm, top, bottom, 1.0, (800, 800))[..., 3] > 110, top, bottom, high


@pytest.mark.parametrize("angle", [0, 40, 95, 143, 200, 285])
@pytest.mark.parametrize("shape", ["arch", "s", "kink"])
def test_the_bend_is_found_at_any_angle_and_runs_the_way_the_text_reads(shape, angle):
    mask, top, bottom, high = drawn(shape, angle)
    got = surface.bent_edges(mask, np.array([top[0], top[-1], bottom[-1], bottom[0]]), own=True)
    assert got is not None
    for mine, true in zip(got, (top, bottom)):
        assert np.hypot(*(mine[0] - true[0])) < np.hypot(*(mine[0] - true[-1]))               # from the first letter to the last
        assert max(np.hypot(*(p - true).T).min() for p in mine[4:-4]) < 0.4 * high


@pytest.mark.parametrize("rows", [1, 2, 3])
@pytest.mark.parametrize("angle", [0, 33, 90, 170])
def test_a_straight_line_and_a_ragged_block_are_not_bent(rows, angle):
    mask, top, bottom, _ = drawn("straight", angle, rows)
    assert surface.bent_edges(mask, np.array([top[0], top[-1], bottom[-1], bottom[0]]), own=True) is None


def test_letters_take_the_light_of_the_ones_they_replace():
    page = np.zeros((200, 600, 3), np.uint8)
    source, like = page.copy(), np.zeros((200, 600), bool)
    for x in range(20, 580, 40):
        like[60:140, x:x + 16] = True
    source[like] = np.stack([np.linspace(90, 230, 600)] * 3, 1).astype(np.uint8)[np.nonzero(like)[1]]
    field, _ = surface.printed(source, page, like, 60)
    assert field[100, 40].mean() < 120 and field[100, 560].mean() > 200
    assert surface.printed(page, page, like, 60) is None                                      # nothing was erased: nothing to read


def test_one_line_along_a_band_is_set_in_capitals_unless_its_region_says_otherwise(tmp_path):
    import json
    import subprocess
    from PIL import Image
    mask, top, bottom, _ = drawn("arch", 20)
    page = np.full((*mask.shape, 3), 20, np.uint8)
    page[mask] = 210
    Image.fromarray(page).save(tmp_path / "source.png")
    Image.fromarray(np.full_like(page, 20)).save(tmp_path / "clean.png")
    Image.fromarray(mask.astype(np.uint8) * 255).save(tmp_path / "like.png")
    mt = os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools", "mt.py")
    said = {}
    for name, own in (("default", {}), ("small", {"caps": False})):
        region = {"id": "g1", "text": "Bridge open at last", "font": "sign", "quad": "auto", "stretch": True, "like": "like.png", **own}
        (tmp_path / "job.json").write_text(json.dumps({"source": "source.png", "defaults": {"caps": False}, "regions": [region]}))
        said[name] = subprocess.run([sys.executable, mt, "letter", "clean.png", "--job", "job.json", "--out", name + ".png"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert "in capitals, to fill the band" in said["default"] and "bent as the source" in said["default"]
    assert "in capitals" not in said["small"] and "in small letters" in said["small"]


def test_a_headline_on_a_hand_traced_strip_needs_no_hints(tmp_path):
    """A fresh agent traced the strip itself, named neither the source's strokes nor a face, and got small thin letters in a colour picked by eye."""
    import json
    import subprocess
    from PIL import Image
    mask, _, _, _ = drawn("arch", 0)
    ys, xs = np.nonzero(mask)
    page = np.full((*mask.shape, 3), 20, np.uint8)
    page[mask] = (100, 125, 160)
    (tmp_path / "masks").mkdir()
    Image.fromarray(page).save(tmp_path / "source.png")
    Image.fromarray(np.full_like(page, 20)).save(tmp_path / "clean.png")
    Image.fromarray(mask.astype(np.uint8) * 255).save(tmp_path / "masks" / "g1.text.png")
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())
    quad = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    region = {"id": "g1", "text": "A new bridge is open along the coast road?!", "style": "sign", "stretch": True, "fill": "#98afcb", "quad": quad}
    (tmp_path / "job.json").write_text(json.dumps({"source": "clean.png", "defaults": {"caps": False}, "styles": {"sign": {"font": "sign", "caps": False}}, "regions": [region]}))
    mt = os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools", "mt.py")
    said = subprocess.run([sys.executable, mt, "letter", "clean.png", "--job", "job.json", "--out", "out.png"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert "its strokes taken from masks/g1.text.png" in said
    assert "in the source lettering's own colour" in said
    if (x1 - x0) >= 5 * (y1 - y0):
        assert "narrow heavy face of headlines" in said
