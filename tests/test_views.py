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


def test_an_inventorys_effects_and_their_parts_are_drawn_apart_from_its_regions(tmp_path):
    big_page(tmp_path)
    json.dump({"regions": [{"id": "b1", "kind": "balloon", "box": [470, 640, 730, 760]}],
               "effects": [{"id": "s1", "box": [1000, 1800, 1900, 2500], "text": "CRASH",
                            "parts": [{"box": [1000, 1800, 1400, 2100]}, {"id": "s1b", "box": [1500, 2200, 1900, 2500]}]},
                           {"id": "s2", "box": [200, 2600, 500, 2900], "text": "TAP"}]}, open(tmp_path / "inventory.json", "w"))
    r = mt(tmp_path, "grid", "page.png", "--boxes", "inventory.json", "--out", "g.png")
    assert r.returncode == 0 and "3 box(es) drawn and 2 part(s) of effects" in r.stdout and "green = one part of an effect" in r.stdout, r.stdout + r.stderr
    s = float(r.stdout.split("shown at ")[1].split("x")[0])
    im = np.asarray(Image.open(tmp_path / "g.png").convert("RGB")).astype(int)
    blue = (im[..., 2] > 200) & (im[..., 0] < 70) & (im[..., 1] < 120)
    green = (im[..., 1] > 130) & (im[..., 0] < 60) & (im[..., 2] < 100)
    red = (im[..., 0] > 200) & (im[..., 1] < 70) & (im[..., 2] < 70)
    at = lambda v, off: int(round(off + v * s))                     # noqa: E731
    # each effect's own outline, in blue, where the rulers say it is; the balloon's stays red
    assert blue[at(1800, 18), at(1100, 40):at(1800, 40)].mean() > 0.9 and blue[at(2600, 18), at(250, 40):at(450, 40)].mean() > 0.9
    assert red[at(640, 18), at(500, 40):at(700, 40)].mean() > 0.9
    # the second part's left edge is a line of its own, inside the effect's box
    assert green[at(2250, 18):at(2450, 18), at(1500, 40)].mean() > 0.9 and not blue[at(2250, 18):at(2450, 18), at(1500, 40)].any()
    # a file with regions alone says nothing of parts
    r = mt(tmp_path, "grid", "page.png", "--boxes", "regions.json", "--out", "g2.png")
    assert "1 box(es) drawn (red" in r.stdout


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
    r = mt(tmp_path, "sheet", "page.png", "page.png", "--scale", "0.8", "--out", "s.png")
    side = budget.parse(budget.DEFAULT, "t").square_at_full_size()
    assert f"up to about {side}x{side} page px at 1x" in r.stdout, "the box it names is sized for the scale it names"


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


def test_balloons_names_the_folder_its_masks_went_to(tmp_path):
    """The masks are written beside the job file. With the job in another folder the summary still said masks/."""
    big_page(tmp_path)
    r = mt(tmp_path, "balloons", "page.png", "--regions", "regions.json", "--out", "work/clean.png", "--job", "work/x.json",
           "--preview", "views/balloons.png", env={budget.ENV: "500"})
    assert r.returncode == 0 and (tmp_path / "work" / "masks" / "b1.int.png").exists() and not (tmp_path / "masks").exists(), r.stdout + r.stderr
    assert "work/masks/<id>.text.png and work/masks/<id>.int.png written" in r.stdout
    assert "--mask work/masks/<id>.text.png --mask work/masks/<id>.int.png" in r.stdout, "the hint for a closer look names files that exist"
    assert json.load(open(tmp_path / "work" / "x.json"))["regions"][0]["shape"] == {"mask": "masks/b1.int.png"}, "the job names them relative to itself"
    r = mt(tmp_path, "balloons", "page.png", "--regions", "regions.json", "--out", "work/clean.png", "--job", "job.json")
    assert r.returncode == 0 and " masks/<id>.text.png and masks/<id>.int.png written" in r.stdout and (tmp_path / "masks" / "b1.int.png").exists()


def test_sfxdescribe_takes_out_for_its_picture_as_well_as_view(tmp_path):
    """Its one file is a picture, and every other command that writes one names it --out: agents typed --out."""
    big_page(tmp_path)
    assert mt(tmp_path, "ink", "page.png", "--box", "440,600,780,800", "--out", "masks/ink.png").returncode == 0
    r = mt(tmp_path, "sfxdescribe", "page.png", "--glyph", "masks/ink.png", "--out", "views/look.png")
    assert r.returncode == 0 and "LOOK at views/look.png" in r.stdout and (tmp_path / "views" / "look.png").exists(), r.stdout + r.stderr
    assert not (tmp_path / "views" / "sfx-ink-zoom.png").exists(), "the picture went where it was asked to, not to the default name as well"
    r = mt(tmp_path, "sfxdescribe", "page.png", "--glyph", "masks/ink.png", "--view", "views/look2.png")
    assert r.returncode == 0 and (tmp_path / "views" / "look2.png").exists()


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


# ------------------------------------------------------------------------------------------------ tiles

def tiles_page(d, n=6, w=900, h=1300, leave=None):
    """A source page with n lettered regions and a finished page where each is replaced by a grey patch of its
    own shade, so a tile's two halves can be told apart and matched to their region by measuring."""
    src = np.full((h, w, 3), 255, np.uint8)
    fin = src.copy()
    regions = []
    for i in range(n):
        x, y = 60 + (i % 3) * 280, 80 + (i // 3) * 240
        box = [x, y, x + 120, y + 150]
        cv2.putText(src, "JA", (x + 20, y + 90), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 4)
        if i != leave:
            fin[y + 30:y + 120, x + 10:x + 110] = 60 + 12 * i
        else:
            fin[y:y + 150, x:x + 120] = src[y:y + 150, x:x + 120]
        regions.append({"id": f"b{i + 1}", "kind": "balloon", "box": box, "ja": "x", "text": f"LINE {i}"})
    Image.fromarray(src).save(d / "source.png")
    Image.fromarray(fin).save(d / "final.png")
    return src, fin, regions


def test_tiles_shows_every_region_source_beside_result_and_indexes_them(tmp_path):
    src, fin, regions = tiles_page(tmp_path)
    json.dump({"scene": ["P1: someone speaks"], "regions": regions[:4],
               "effects": [dict(regions[4], id="s1"), dict(regions[5], id="s2"), {"id": "s3", "ja": "x", "text": "no box yet"}]},
              open(tmp_path / "inventory.json", "w"))
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inventory.json", "--out", "views/tiles.png", "--json", "views/tiles.json")
    assert r.returncode == 0, r.stdout + r.stderr
    idx = json.load(open(tmp_path / "views/tiles.json"))
    assert [(t["n"], t["id"]) for t in idx["tiles"]] == [(1, "b1"), (2, "b2"), (3, "b3"), (4, "b4"), (5, "s1"), (6, "s2")]
    assert idx["no_box"] == ["s3"] and "NOT shown: s3" in r.stdout
    assert within_default(tmp_path / "views/tiles.png") and idx["sheets"] == ["views/tiles.png"]
    sheet = np.asarray(Image.open(tmp_path / "views/tiles.png").convert("L")).astype(int)
    for i, (t, reg) in enumerate(zip(idx["tiles"], regions)):
        rx0, ry0, rx1, ry1 = t["result_at"]
        assert abs(int(np.median(sheet[(ry0 + ry1) // 2 - 3:(ry0 + ry1) // 2 + 3, (rx0 + rx1) // 2 - 3:(rx0 + rx1) // 2 + 3])) - (60 + 12 * i)) <= 3, \
            f"tile {t['n']} shows another region's result"
        assert t["box"] == reg["box"] and ",".join(str(v) for v in reg["box"]) in r.stdout
        sx0, sy0, sx1, sy1 = t["shown"]
        assert sx0 <= reg["box"][0] and sy0 <= reg["box"][1] and sx1 >= reg["box"][2] and sy1 >= reg["box"][3], "the tile takes in its whole region"
        for at, page in ((t["source_at"], src), (t["result_at"], fin)):
            x0, y0, x1, y1 = at
            want = cv2.resize(page[sy0:sy1, sx0:sx1, 0], (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(int)
            got = sheet[y0 + 2:y1 - 2, x0 + 2:x1 - 2]
            assert np.abs(got - want[2:-2, 2:-2]).mean() < 12, f"tile {t['n']} does not show {t['id']} of that page"


def test_tiles_spreads_over_several_sheets_each_inside_the_budget(tmp_path):
    _, _, regions = tiles_page(tmp_path, n=12)
    json.dump(regions, open(tmp_path / "regions.json", "w"))
    for stale in ("t-7.png", "t-notes.png"):
        Image.new("RGB", (10, 10)).save(tmp_path / stale)
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "regions.json", "--out", "t.png", "--json", "t.json", env={budget.ENV: "700"})
    assert r.returncode == 0, r.stdout + r.stderr
    idx = json.load(open(tmp_path / "t.json"))
    assert len(idx["sheets"]) > 1 and idx["sheets"][:2] == ["t.png", "t-2.png"]
    assert sorted(t["n"] for t in idx["tiles"]) == list(range(1, 13)), "every region is on some sheet, once"
    for s in idx["sheets"]:
        assert max(size(tmp_path / s)) <= 700, s
    assert not os.path.exists(tmp_path / "t-7.png"), "a sheet from an earlier, longer run would be read as part of this one"
    assert os.path.exists(tmp_path / "t-notes.png"), "only its own numbered sheets are removed"


def test_tiles_only_and_failed_lay_out_the_named_regions(tmp_path):
    _, _, regions = tiles_page(tmp_path)
    json.dump({"regions": regions}, open(tmp_path / "inventory.json", "w"))
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inventory.json", "--only", "b2,b5", "--out", "o.png", "--json", "o.json")
    assert r.returncode == 0 and [t["id"] for t in json.load(open(tmp_path / "o.json"))["tiles"]] == ["b2", "b5"], r.stdout + r.stderr
    assert "4 other listed region(s) not shown" in r.stdout
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inventory.json", "--only", "b2,nope", "--out", "o.png")
    assert r.returncode == 2 and "nope" in r.stderr and "b1" in r.stderr, r.stdout + r.stderr

    # what `check --json` writes: a leftover inside b3, and lost art that lies in no region
    b3 = regions[2]["box"]
    json.dump({"ok": False, "residue_blobs": [{"bbox": [b3[0] + 30, b3[1] + 40, b3[0] + 60, b3[1] + 70], "px": 90}],
               "lost_art_blobs": [{"bbox": [700, 1100, 730, 1130], "px": 40}], "continuity": [{"mask": "masks/b1.text.png"}]},
              open(tmp_path / "check.json", "w"))
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inventory.json", "--failed", "check.json", "--out", "f.png", "--json", "f.json")
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.load(open(tmp_path / "f.json"))["tiles"]
    assert [t["id"] for t in got] == ["b3", "lost_art-1"], "the flagged region, and the flagged place that is in no region"
    assert got[0]["flags"] == [[b3[0] + 30, b3[1] + 40, b3[0] + 60, b3[1] + 70]] and "flagged at" in r.stdout
    im = np.asarray(Image.open(tmp_path / "f.png").convert("RGB")).astype(int)
    red = (im[..., 0] > 200) & (im[..., 1] < 70) & (im[..., 2] < 70)
    x0, y0, x1, y1 = got[0]["result_at"]
    assert red[y0:y1, x0:x1].sum() > 40, "the flagged place is outlined on the result"
    x0, y0, x1, y1 = got[0]["source_at"]
    assert red[y0:y1, x0:x1].sum() == 0

    json.dump({"ok": True, "residue_px": 0}, open(tmp_path / "clean.json", "w"))
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inventory.json", "--failed", "clean.json", "--out", "none.png")
    assert r.returncode == 0 and "nothing to show" in r.stdout and not os.path.exists(tmp_path / "none.png")


def test_tiles_reads_job_regions_by_their_shapes_and_shows_a_wide_region_source_over_result(tmp_path):
    tiles_page(tmp_path)
    m = np.zeros((1300, 900), np.uint8)
    m[400:520, 100:300] = 255
    os.makedirs(tmp_path / "masks")
    Image.fromarray(m).save(tmp_path / "masks/b1.int.png")
    json.dump({"regions": [{"id": "b1", "text": "A", "shape": {"mask": "masks/b1.int.png"}},
                           {"id": "b2", "text": "B", "shape": {"poly": [[400, 100], [600, 100], [600, 300]]}},
                           {"id": "b3", "text": "", "note": "left as drawn"}],
               "sfx": [{"id": "s1", "text": "RUMBLE", "box": [40, 900, 860, 1000]}]}, open(tmp_path / "job.json", "w"))
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "job.json", "--out", "t.png", "--json", "t.json")
    assert r.returncode == 0, r.stdout + r.stderr
    got = {t["id"]: t for t in json.load(open(tmp_path / "t.json"))["tiles"]}
    assert got["b1"]["box"] == [100, 400, 300, 520] and got["b2"]["box"] == [400, 100, 600, 300] and "b3" not in got
    s = got["s1"]
    assert s["result_at"][1] >= s["source_at"][3] and s["result_at"][0] == s["source_at"][0], "a wide region: result under source"
    assert got["b1"]["result_at"][0] >= got["b1"]["source_at"][2], "otherwise: result to the right of source"


def test_tiles_says_what_it_is_not_for_and_names_the_fix_when_it_cannot_run(tmp_path):
    r = mt(tmp_path, "tiles", "-h")
    assert "smaller than a 4x crop" in r.stdout and "Example" in r.stdout and "--failed" in r.stdout
    tiles_page(tmp_path)
    json.dump({"regions": [{"id": "b1", "text": "no box"}]}, open(tmp_path / "inv.json", "w"))
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inv.json", "--out", "t.png")
    assert r.returncode == 2 and "\"box\"" in r.stderr and not os.path.exists(tmp_path / "t.png"), r.stdout + r.stderr
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "missing.json", "--out", "t.png")
    assert r.returncode == 2 and "no such region list" in r.stderr


def test_tiles_failed_takes_the_file_check_really_writes(tmp_path):
    """Not a hand-written stand-in: a page whose lettering was removed in one balloon and left in the other, run
    through `check`, and its JSON handed to tiles."""
    src = np.full((700, 900, 3), 255, np.uint8)
    cv2.putText(src, "LEFT", (80, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 4)
    cv2.putText(src, "GONE", (520, 500), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 4)
    glyph = cv2.dilate((src[..., 0] < 128).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    fin = src.copy()
    fin[350:][glyph[350:]] = 255                                   # only the lower lettering was erased
    Image.fromarray(src).save(tmp_path / "source.png")
    Image.fromarray(fin).save(tmp_path / "final.png")
    Image.fromarray(glyph.astype(np.uint8) * 255).save(tmp_path / "glyph.png")
    json.dump({"regions": [{"id": "kept", "box": [70, 150, 230, 210]}, {"id": "done", "box": [510, 450, 680, 510]}]},
              open(tmp_path / "inventory.json", "w"))
    r = mt(tmp_path, "check", "--source", "source.png", "--final", "final.png", "--glyph", "glyph.png", "--json", "check.json")
    assert r.returncode == 1, r.stdout + r.stderr
    r = mt(tmp_path, "tiles", "source.png", "final.png", "--regions", "inventory.json", "--failed", "check.json", "--out", "f.png", "--json", "f.json")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [t["id"] for t in json.load(open(tmp_path / "f.json"))["tiles"]] == ["kept"], r.stdout


def test_the_heat_map_of_check_stays_page_size_and_says_so_when_it_is_over_the_budget(tmp_path):
    """Like `diff`'s: it lines up with the page so `crop` takes it with the page's boxes, and a picture a model would
    receive reduced must say so. `check` wrote it with no word about its size."""
    src = big_page(tmp_path)
    glyph = np.zeros(src.shape[:2], np.uint8)
    glyph[640:760, 470:730] = (src[640:760, 470:730, 0] < 128) * 255
    Image.fromarray(glyph).save(tmp_path / "glyph.png")
    args = ("check", "--source", "page.png", "--final", "page.png", "--glyph", "glyph.png", "--heat", "views/heat.png")
    r = mt(tmp_path, *args)
    assert size(tmp_path / "views" / "heat.png") == (2000, 3000), r.stdout + r.stderr
    assert "views/heat.png is page size (2000x3000 px), over the view budget" in r.stdout and "mt crop views/heat.png --box" in r.stdout, r.stdout
    r = mt(tmp_path, *args, "--view-max", "none")
    assert "over the view budget" not in r.stdout and "heatmap" in r.stdout, "a page that fits the budget gets no such line"


# ------------------------------------------------------------------------------------------------ crop --rotate

def slanted_page(d, angle):
    """A page with one line of lettering drawn at `angle` degrees counter-clockwise, a red dot where the line starts
    and a green dot where it ends. Returns the box of the lettering in page pixels."""
    from PIL import ImageDraw
    line = Image.new("RGBA", (420, 60), (0, 0, 0, 0))
    d2 = ImageDraw.Draw(line)
    d2.rectangle([60, 22, 360, 38], fill=(0, 0, 0, 255))                 # the line of lettering, as a bar
    d2.ellipse([8, 18, 32, 42], fill=(230, 0, 0, 255))                   # where a reader starts
    d2.ellipse([388, 18, 412, 42], fill=(0, 170, 0, 255))                # where a reader ends
    turned = line.rotate(angle, expand=True, resample=Image.BICUBIC)
    page = Image.new("RGB", (1000, 1000), "white")
    page.paste(turned, (300, 300), turned)
    page.save(d / "page.png")
    return 300, 300, 300 + turned.size[0], 300 + turned.size[1]


def dot(im, which):
    r, g, b = (im[..., i].astype(int) for i in range(3))
    sel = (r > 180) & (g < 90) & (b < 90) if which == "red" else (g > 120) & (r < 90) & (b < 90)
    ys, xs = np.nonzero(sel)
    assert len(xs) > 30, f"no {which} dot in the view"
    return float(xs.mean()), float(ys.mean())


@pytest.mark.parametrize("angle", [30, 90, -90, 200])
def test_crop_rotate_turns_lettering_drawn_at_that_angle_level_and_left_to_right(tmp_path, angle):
    box = slanted_page(tmp_path, angle)
    r = mt(tmp_path, "crop", "page.png", "--box", ",".join(str(v) for v in box), "--rotate", angle, "--out", "t.png")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "box {},{},{},{}".format(*box) in r.stdout, "the printed box is the page-pixel box that was asked for"
    assert within_default(tmp_path / "t.png") and f"view {size(tmp_path / 't.png')[0]}x" in r.stdout
    im = np.asarray(Image.open(tmp_path / "t.png").convert("RGB"))
    (rx, ry), (gx, gy) = dot(im, "red"), dot(im, "green")
    assert abs(ry - gy) < 3, "the line of lettering is level in the turned view"
    assert rx < gx, "and it reads from left to right"
    plain = mt(tmp_path, "crop", "page.png", "--box", ",".join(str(v) for v in box), "--out", "p.png")
    assert "turned" not in plain.stdout and "has no rulers" not in plain.stdout


def test_a_turned_view_labels_the_box_corners_where_they_land(tmp_path):
    from mtlib import view
    img = np.full((600, 800, 3), 255, np.uint8)
    out, corners = view.turned_view(img, (100, 200, 500, 300), 90, 2.0)
    # a quarter turn clockwise: the box's bottom-left corner is the view's top-left, its top-left the view's top-right
    m = view.TURN_MARGIN
    assert out.size == (200 + 2 * m, 800 + 2 * m)
    want = [(200 + m, m), (200 + m, 800 + m), (m, 800 + m), (m, m)]          # top-left, top-right, bottom-right, bottom-left of the BOX
    assert all(abs(c[0] - w[0]) < 1.5 and abs(c[1] - w[1]) < 1.5 for c, w in zip(corners, want)), corners
    a = np.asarray(out).astype(int)
    blue = (a[..., 2] > 150) & (a[..., 0] < 60)
    assert blue[m:m + 3, m:-m].any() and blue[-m - 3:-m, m:-m].any(), "the box is outlined"


def test_crop_rotate_is_fitted_to_the_budget_like_any_view(tmp_path):
    big_page(tmp_path)
    r = mt(tmp_path, "crop", "page.png", "--box", "0,0,2000,3000", "--rotate", "45", "--scale", "2", "--lines", "--out", "t.png")
    assert r.returncode == 0 and "REDUCED from 2x" in r.stdout and within_default(tmp_path / "t.png"), r.stdout + r.stderr
    assert "--tick and --lines are ignored" in r.stdout
    assert "--rotate" in mt(tmp_path, "crop", "-h").stdout and "Example" in mt(tmp_path, "crop", "-h").stdout


# ------------------------------------------------------------------------------------------------ probe

def ring_page(d):
    """A balloon outline 6 px thick, centred at 300,300 with radius 150, and the mask of its interior."""
    img = np.full((600, 600, 3), 255, np.uint8)
    cv2.circle(img, (300, 300), 150, (0, 0, 0), 6)
    inside = np.zeros((600, 600), np.uint8)
    cv2.circle(inside, (300, 300), 145, 255, -1)
    Image.fromarray(img).save(d / "page.png")
    Image.fromarray(inside).save(d / "int.png")


def test_probe_says_what_is_at_each_point_and_which_seed_is_safe(tmp_path):
    ring_page(tmp_path)
    r = mt(tmp_path, "probe", "page.png", "--at", "300,300;300,150;300,155;300,20", "--mask", "int.png", "--json", "p.json")
    assert r.returncode == 0, r.stdout + r.stderr
    centre, on_line, near_line, outside = json.load(open(tmp_path / "p.json"))["points"]
    assert centre["grey"] == 255 and not centre["ink"] and abs(centre["nearest_ink_px"] - 147) <= 2
    assert centre["masks"]["int.png"] == {"inside": True, "distance_px": None}
    assert on_line["ink"] and on_line["grey"] < 40 and on_line["nearest_paper_px"] <= 4
    assert not near_line["ink"] and near_line["nearest_ink_px"] < 3
    assert not outside["ink"] and outside["masks"]["int.png"]["inside"] is False and abs(outside["masks"]["int.png"]["distance_px"] - 135) <= 2
    lines = {int(l.split()[0]): l for l in r.stdout.splitlines() if l[:4].strip().isdigit()}
    assert "ON INK" in lines[2] and "move the point" in lines[3], r.stdout
    assert "<--" not in lines[1] and "<--" not in lines[4], "a point well inside the paper is not warned about"
    assert "int.png: INSIDE" in r.stdout and "int.png: outside, 135 px from it" in r.stdout


def test_probe_draws_the_point_where_the_rulers_say_it_is(tmp_path):
    ring_page(tmp_path)
    r = mt(tmp_path, "probe", "page.png", "--at", "320,280", "--mask", "int.png", "--out", "views/p.png")
    assert r.returncode == 0 and within_default(tmp_path / "views/p.png"), r.stdout + r.stderr
    s = float(r.stdout.split(" px at ")[1].split("x")[0])
    x0, y0 = (int(v) for v in r.stdout.split("on box ")[1].split(",")[:2])
    im = np.asarray(Image.open(tmp_path / "views/p.png").convert("RGB")).astype(int)
    mark = (im[..., 0] > 190) & (im[..., 1] < 60) & (im[..., 2] > 130)
    ys, xs = np.nonzero(mark)
    assert len(xs) > 40
    assert abs(xs.mean() - (40 + (320 - x0 + 0.5) * s)) < 1.5 and abs(ys.mean() - (18 + (280 - y0 + 0.5) * s)) < 1.5
    centre = im[int(18 + (280 - y0 + 0.5) * s), int(40 + (320 - x0 + 0.5) * s)]
    assert not mark[int(18 + (280 - y0 + 0.5) * s), int(40 + (320 - x0 + 0.5) * s)], f"the pixel itself stays visible: {centre}"


def test_probe_refuses_a_point_off_the_page_and_shows_an_example(tmp_path):
    ring_page(tmp_path)
    r = mt(tmp_path, "probe", "page.png", "--at", "900,10")
    assert r.returncode == 2 and "outside the 600x600 page" in r.stderr
    r = mt(tmp_path, "probe", "page.png", "--at", "12;x")
    assert r.returncode == 2 and "Traceback" not in r.stderr
    assert "Example" in mt(tmp_path, "probe", "-h").stdout


def test_every_brief_takes_the_last_look_with_tiles_then_close_crops():
    """The full-page brief still told the agent to review the whole page at 1x and each row at 2x, after the method
    had moved to tile sheets of every region and 3-4x crops: a whole scan is shown well under 1x."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    flat = lambda path: " ".join(open(path, encoding="utf-8").read().split())     # noqa: E731
    brief = flat(os.path.join(root, "skills", "manga-localize", "prompts", "agent-brief-full-page.md"))
    step = brief[brief.index("7. **The last look"):brief.index("8. `./mt check")]
    assert "./mt tiles source.png final.png --regions inventory.json --regions job.json --out views/tiles.png" in step
    assert "3-4x every effect" in step and step.index("./mt tiles") < step.index("3-4x") < step.index("./mt sheet")
    for top in ("rig", "skills", "docs"):
        for folder, _, names in os.walk(os.path.join(root, top)):
            for name in names:
                if name.endswith((".md", ".txt")):
                    text = flat(os.path.join(folder, name))
                    assert "whole page at 1x" not in text and "whole at 1x" not in text, name
