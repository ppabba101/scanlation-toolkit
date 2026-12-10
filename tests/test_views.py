"""The pictures the tools write for looking at: every one fits the view budget, is labelled after it is fitted, and
says what size and scale it is. Drawn pages only; no model, no network."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import budget, model  # noqa: E402

MT = [sys.executable, os.path.join(TOOLS, "mt.py")]
EDGE, PIXELS = 1568, 1_150_000          # the default budget, written out so a changed default is a deliberate edit here too


def mt(cwd, *args, env=None):
    base = {k: v for k, v in os.environ.items() if k != budget.ENV}
    return subprocess.run(MT + [str(a) for a in args], cwd=cwd, capture_output=True, text=True, env={**base, **(env or {})})


def big_page(d, w=2000, h=3000):
    """A page the size of a real scan: a balloon with a line of lettering in it, a block of art, and a marker
    square whose place can be measured in a view."""
    img = np.full((h, w, 3), 255, np.uint8)
    cv2.ellipse(img, (600, 700), (220, 150), 0, 0, 360, (0, 0, 0), 3)
    cv2.putText(img, "BALLOON", (480, 720), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 4)
    for i in range(12):
        cv2.line(img, (1100, 1900 + 30 * i), (1800, 2100 + 30 * i), (0, 0, 0), 2)
    img[1500:1540, 1000:1040] = 0
    Image.fromarray(img).save(d / "page.png")
    json.dump([{"id": "b1", "box": [470, 640, 730, 760], "ja": "x", "text": "HELLO THERE"}], open(d / "regions.json", "w"))
    return img


def size(path):
    with Image.open(path) as im:
        return im.size


def within_default(path):
    w, h = size(path)
    return max(w, h) <= EDGE and w * h <= PIXELS


def number_height(path):
    """Height in pixels of the ruler numbers along the top of a ruler view (they are drawn in dark blue)."""
    top = np.asarray(Image.open(path).convert("RGB"))[:16].astype(int)
    blue = (top[..., 2] > 100) & (top[..., 0] < 90) & (top[..., 1] < 90)
    rows = np.flatnonzero(blue.any(axis=1))
    return int(rows.max() - rows.min() + 1) if len(rows) else 0


# ------------------------------------------------------------------------------------------------ the budget itself

def test_the_budget_is_read_as_an_edge_a_pixel_count_or_both():
    assert (budget.parse("1568", "t").edge, budget.parse("1568", "t").pixels) == (1568, None)
    assert (budget.parse("1.15mp", "t").edge, budget.parse("1.15mp", "t").pixels) == (None, 1_150_000)
    b = budget.parse(" 2576, 3.7MP ", "t")
    assert (b.edge, b.pixels, b.text) == (2576, 3_700_000, "2576,3.7mp")
    assert budget.parse("none", "t").unlimited
    d = budget.parse(budget.DEFAULT, "t")
    assert (d.edge, d.pixels) == (EDGE, PIXELS)


@pytest.mark.parametrize("bad, says", [("12", "too small"), ("1.5", "decimal point"), ("big", "not understood"), (",", "empty")])
def test_a_budget_that_cannot_be_used_is_refused_with_the_forms_it_takes(tmp_path, bad, says):
    big_page(tmp_path, 400, 600)
    r = mt(tmp_path, "grid", "page.png", "--out", "g.png", env={budget.ENV: bad})
    assert r.returncode == 2 and says in r.stderr and "Traceback" not in r.stderr, r.stdout + r.stderr
    assert not os.path.exists(tmp_path / "g.png")


@pytest.mark.parametrize("w, h, want, across", [(2000, 3000, 1.0, 1), (2000, 3000, 1.3, 1), (2000, 3000, 1.0, 2), (4000, 6000, 1.0, 1),
                                                (3000, 400, 2.0, 1), (233, 233, 6.0, 1), (1075, 1520, 1.0, 1), (300, 5000, 1.0, 3)])
def test_a_fitted_size_is_inside_the_budget_and_is_the_largest_that_is(w, h, want, across):
    b = budget.parse(budget.DEFAULT, "t")
    s = b.fit(w, h, want, across=across, gap=8)

    def canvas(scale):
        return across * (round(w * scale) + budget.FRAME[0]) + 8 * (across - 1), round(h * scale) + budget.FRAME[1]

    assert s <= want and b.allows(*canvas(s))
    assert s == want or not b.allows(*canvas(s + 0.01)), "a larger picture would also have fitted"


def test_a_page_that_already_fits_is_not_touched_and_never_enlarged(tmp_path):
    big_page(tmp_path, 400, 600)
    r = mt(tmp_path, "grid", "page.png", "--out", "g.png")
    assert r.returncode == 0 and "REDUCED" not in r.stdout and "at 1x" in r.stdout, r.stdout + r.stderr
    assert size(tmp_path / "g.png") == (400 + 42, 600 + 20)


# ------------------------------------------------------------------------------------------------ grid, crop, sheet

def test_a_full_size_page_is_reduced_to_the_budget_and_the_command_says_so(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "grid", "page.png", "--out", "views/grid.png")
    assert r.returncode == 0, r.stdout + r.stderr
    w, h = size(tmp_path / "views" / "grid.png")
    assert within_default(tmp_path / "views" / "grid.png") and f"view {w}x{h} px" in r.stdout
    assert "REDUCED from 1x" in r.stdout and "crop a smaller box" in r.stdout and "page px" in r.stdout
    r = mt(tmp_path, "grid", "page.png", "--out", "views/full.png", env={budget.ENV: "none"})
    assert size(tmp_path / "views" / "full.png") == (2042, 3020) and "REDUCED" not in r.stdout


def test_ruler_numbers_are_drawn_after_the_fit_so_they_keep_their_size(tmp_path):
    """Drawn before the reduction, an 11 px number on a 2000 x 3000 page came out about 5 px tall."""
    big_page(tmp_path)
    mt(tmp_path, "grid", "page.png", "--out", "reduced.png")
    mt(tmp_path, "grid", "page.png", "--out", "full.png", env={budget.ENV: "none"})
    assert number_height(tmp_path / "reduced.png") == number_height(tmp_path / "full.png") >= 7


def test_ruler_numbers_stay_in_page_pixels_on_a_reduced_view(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "grid", "page.png", "--out", "g.png")
    s = float(r.stdout.split("shown at ")[1].split("x")[0])
    g = np.asarray(Image.open(tmp_path / "g.png").convert("L"))
    ys, xs = np.nonzero(g[18:, 40:] < 60)
    marker = (np.abs(xs - 1020 * s) < 30 * s) & (np.abs(ys - 1520 * s) < 30 * s)       # the square drawn at 1000..1040, 1500..1540
    assert marker.sum() > 50
    assert abs(xs[marker].mean() - 1020 * s) < 1.5 and abs(ys[marker].mean() - 1520 * s) < 1.5


def test_a_grid_step_too_fine_for_the_scale_is_widened_and_said(tmp_path):
    big_page(tmp_path, 4000, 6000)
    r = mt(tmp_path, "grid", "page.png", "--step", "100", "--out", "g.png")
    assert r.returncode == 0 and "asked for 100" in r.stdout and within_default(tmp_path / "g.png"), r.stdout + r.stderr
    step = int(r.stdout.split("grid every ")[1].split("px")[0])
    s = float(r.stdout.split("shown at ")[1].split("x")[0])
    assert step * s >= 36, "ruler numbers would run into each other"


def test_boxes_and_their_ids_are_drawn_on_the_fitted_view(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "grid", "page.png", "--boxes", "regions.json", "--out", "g.png")
    assert r.returncode == 0 and "1 box(es) drawn" in r.stdout, r.stdout + r.stderr
    s = float(r.stdout.split("shown at ")[1].split("x")[0])
    im = np.asarray(Image.open(tmp_path / "g.png").convert("RGB")).astype(int)
    red = (im[..., 0] > 200) & (im[..., 1] < 70) & (im[..., 2] < 70)
    ys, xs = np.nonzero(red)
    assert abs(xs.min() - (40 + 470 * s)) <= 2 and abs(xs.max() - (40 + 730 * s)) <= 2, "the box is where the rulers say it is"
    label = red[: int(18 + 640 * s) - 1]                           # the id sits above the box
    rows = np.flatnonzero(label.any(axis=1))
    assert len(rows) and rows.max() - rows.min() + 1 >= 7, "the id is drawn at full size, not shrunk with the page"


def test_crop_obeys_the_budget_only_when_the_asked_scale_does_not_fit(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "crop", "page.png", "--box", "400,500,820,880", "--out", "c.png")
    assert r.returncode == 0 and "REDUCED" not in r.stdout and "at 2.1x" in r.stdout, r.stdout + r.stderr
    r = mt(tmp_path, "crop", "page.png", "--box", "0,0,2000,1500", "--scale", "2", "--out", "c2.png")
    assert "REDUCED from 2x" in r.stdout and within_default(tmp_path / "c2.png"), r.stdout
    r = mt(tmp_path, "crop", "page.png", "--box", "0,0,2000,1500", "--scale", "2", "--view-max", "none", "--out", "c3.png")
    assert size(tmp_path / "c3.png") == (4042, 3020) and "REDUCED" not in r.stdout


def test_the_flag_wins_over_the_environment(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "grid", "page.png", "--view-max", "600", "--out", "g.png", env={budget.ENV: "none"})
    assert max(size(tmp_path / "g.png")) <= 600 and "600 (--view-max)" in r.stdout, r.stdout + r.stderr


def test_a_sheet_of_several_pages_is_one_picture_inside_the_budget(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "sheet", "page.png", "page.png", "page.png", "--out", "s.png")
    assert r.returncode == 0 and within_default(tmp_path / "s.png") and "REDUCED" in r.stdout, r.stdout + r.stderr
    assert number_height(tmp_path / "s.png") >= 7


# ------------------------------------------------------------------------------------------------ previews

def test_every_preview_fits_the_budget_and_nothing_that_is_not_a_view_is_resized(tmp_path):
    """The budget is for pictures to look at. A mask, a cleaned page or a heat map that lines up with the page keeps
    the page's size whatever the budget."""
    big_page(tmp_path)
    tiny = {budget.ENV: "500"}
    page = (2000, 3000)

    r = mt(tmp_path, "ink", "page.png", "--box", "440,600,780,800", "--out", "masks/ink.png", "--preview", "views/ink.png", env=tiny)
    assert r.returncode == 0 and "REDUCED" in r.stdout, r.stdout + r.stderr
    assert size(tmp_path / "masks/ink.png") == page and max(size(tmp_path / "views/ink.png")) <= 500

    r = mt(tmp_path, "flood", "page.png", "--seed", "600,600", "--out", "masks/int.png", "--preview", "views/flood.png", env=tiny)
    assert r.returncode == 0 and size(tmp_path / "masks/int.png") == page and max(size(tmp_path / "views/flood.png")) <= 500, r.stdout + r.stderr

    r = mt(tmp_path, "shape", "--like", "page.png", "--ellipse", "380,550,820,850", "--out", "masks/sh.png", "--preview", "views/shape.png", env=tiny)
    assert r.returncode == 0 and size(tmp_path / "masks/sh.png") == page and max(size(tmp_path / "views/shape.png")) <= 500, r.stdout + r.stderr

    r = mt(tmp_path, "hollowmask", "page.png", "--seed", "600,600", "--box", "360,530,840,870", "--max-area", "200000",
           "--out", "masks/hollow.png", "--preview", "views/hollow.png", env=tiny)
    assert r.returncode == 0 and size(tmp_path / "masks/hollow.png") == page and max(size(tmp_path / "views/hollow.png")) <= 500, r.stdout + r.stderr

    r = mt(tmp_path, "quad", "page.png", "--pts", "400,500;800,520;820,880;380,860", "--preview", "views/quad.png", "--scale", "4", env=tiny)
    assert r.returncode == 0 and max(size(tmp_path / "views/quad.png")) <= 500 and "REDUCED from 4x" in r.stdout, r.stdout + r.stderr

    r = mt(tmp_path, "sfxdescribe", "page.png", "--glyph", "masks/ink.png", "--view", "views/sfx.png", env=tiny)
    assert r.returncode == 0 and max(size(tmp_path / "views/sfx.png")) <= 500, r.stdout + r.stderr
    shown = r.stdout.split("LOOK at views/sfx.png (")[1].split(")")[0]
    assert f"at {shown} the page" in r.stdout, "the scale it tells the agent to look at is the scale of the file"

    r = mt(tmp_path, "balloons", "page.png", "--regions", "regions.json", "--out", "work/clean.png", "--job", "job.json",
           "--preview", "views/balloons.png", env=tiny)
    assert r.returncode == 0 and "REDUCED from 1.3x" in r.stdout, r.stdout + r.stderr
    assert size(tmp_path / "work/clean.png") == page and max(size(tmp_path / "views/balloons.png")) <= 500

    r = mt(tmp_path, "diff", "page.png", "work/clean.png", "--heat", "views/heat.png", env=tiny)
    assert size(tmp_path / "views/heat.png") == page, "the heat map lines up with the page, so it is not reduced"
    assert "over the view budget" in r.stdout and "mt crop views/heat.png" in r.stdout, r.stdout


def test_the_balloon_preview_of_a_full_size_page_fits_the_default_budget_with_its_ids_full_size(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "balloons", "page.png", "--regions", "regions.json", "--out", "work/clean.png", "--job", "job.json",
           "--preview", "views/balloons.png")
    assert r.returncode == 0 and within_default(tmp_path / "views/balloons.png"), r.stdout + r.stderr
    s = float(r.stdout.split(" px at ")[1].split("x")[0])
    im = np.asarray(Image.open(tmp_path / "views/balloons.png").convert("RGB")).astype(int)
    magenta = (im[..., 0] > 200) & (im[..., 1] < 90) & (im[..., 2] > 120)
    assert magenta.sum() > 200, "the balloon outline survives the reduction"
    label = (im[..., 2] > 150) & (im[..., 0] < 80) & (im[..., 1] < 140)             # the id, in blue, above the lettering
    label[:18] = False
    label[:, :40] = False
    rows = np.flatnonzero(label.any(axis=1))
    assert len(rows) and rows.max() - rows.min() + 1 >= 8 and abs(rows.mean() - (18 + 640 * s - 9)) < 12


def test_the_letters_preview_of_an_edit_fits_the_budget(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(budget.ENV, "400")
    crop = np.full((600, 900, 3), 255, np.uint8)
    full = np.zeros((1000, 1200), bool)
    full[300:340, 200:400] = True
    comps = [{"id": 1, "kept": True, "cx": 300.0, "cy": 320.0}]
    model._letters_preview(crop, full, comps, (100, 200, 1000, 800), str(tmp_path / "p.png"))
    assert max(size(tmp_path / "p.png")) <= 400 and "REDUCED" in capsys.readouterr().out
