"""`mt check --interiors`: ink inside a balloon that is not the new lettering. Drawn pages only; no model."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
MT = [sys.executable, os.path.join(TOOLS, "mt.py")]
FACE = "ComicNeue-Bold.ttf"
FURIGANA = (318, 150, 334, 250)        # where the small characters beside the column are drawn


def mt(cwd, *args):
    return subprocess.run(MT + [str(a) for a in args], cwd=cwd, capture_output=True, text=True)


def balloon_page(d, erase_furigana=False, grain=False, burst=False, mask_grow=0):
    """One balloon whose source lettering is a column of big strokes with a column of small ones beside it (furigana).
    The glyph mask, as an agent draws it, covers the big strokes only. Returns the folder, lettered for real.
    mask_grow: how many pixels the interior mask runs past the true interior, onto the balloon's outline."""
    os.makedirs(d / "masks", exist_ok=True)
    os.makedirs(d / "work", exist_ok=True)
    paper, ink = (0, 255) if burst else (255, 0)
    src = np.full((500, 600), 255, np.uint8)
    cv2.ellipse(src, (300, 200), (200, 150), 0, 0, 360, 0, 4)
    inside = np.zeros(src.shape, np.uint8)
    cv2.ellipse(inside, (300, 200), (192, 142), 0, 0, 360, 255, -1)
    src[inside > 0] = paper
    for y in range(120, 280, 40):                                   # the big characters
        cv2.rectangle(src, (270, y), (300, y + 30), ink, 3)
        cv2.line(src, (270, y + 15), (300, y + 15), ink, 3)
    glyph = np.zeros(src.shape, bool)
    glyph[112:288, 262:308] = True
    small = np.zeros(src.shape, bool)
    for y in range(FURIGANA[1], FURIGANA[3] - 8, 12):               # the small ones, a few pixels each
        cv2.line(src, (320, y), (330, y + 6), ink, 1)
        cv2.line(src, (330, y), (322, y + 7), ink, 1)
        small[y - 1:y + 9, 318:333] = True
    cv2.line(src, (0, 440), (600, 470), 0, 2)                       # some art outside the balloon
    if grain:
        rng = np.random.default_rng(3)
        ys, xs = np.nonzero(inside)
        pick = rng.choice(len(ys), 400, replace=False)
        src[ys[pick], xs[pick]] = np.where(src[ys[pick], xs[pick]] == paper, 215 if not burst else 40, src[ys[pick], xs[pick]])
    clean = src.copy()
    clean[glyph] = paper
    if erase_furigana:
        clean[small] = paper
    Image.fromarray(src).save(d / "source.png")
    Image.fromarray(clean).save(d / "clean.png")
    Image.fromarray(glyph.astype(np.uint8) * 255).save(d / "masks" / "b1.text.png")
    mask = np.zeros(src.shape, np.uint8)
    cv2.ellipse(mask, (300, 200), (192 + mask_grow, 142 + mask_grow), 0, 0, 360, 255, -1)
    Image.fromarray(mask).save(d / "masks" / "b1.int.png")
    job = {"source": "source.png", "defaults": {"font": FACE, "min_size": 10, "max_size": 30},
           "regions": [{"id": "b1", "text": "GOOD MORNING, EVERYONE.", "shape": {"mask": "masks/b1.int.png"}, **({"fill": "#fff"} if burst else {})}]}
    (d / "job.json").write_text(json.dumps(job))
    r = mt(d, "letter", "clean.png", "--job", "job.json", "--out", "final.png", "--layer-out", "work/letters.png")
    assert r.returncode == 0, r.stdout + r.stderr
    return d


def check(d, *more):
    r = mt(d, "check", "--source", "source.png", "--final", "final.png", "--glyph", "masks/b1.text.png", "--letters", "work/letters.png",
           "--json", "work/check.json", *more)
    return r, json.load(open(d / "work" / "check.json"))


def inside_furigana(box):
    return FURIGANA[0] - 2 <= box[0] and box[2] <= FURIGANA[2] + 2 and FURIGANA[1] - 4 <= box[1] and box[3] <= FURIGANA[3] + 4


def test_furigana_left_beside_the_mask_passes_check_and_is_listed_by_the_interior_sweep(tmp_path):
    d = balloon_page(tmp_path)
    r, got = check(d)
    assert r.returncode == 0 and got["ok"] and "interiors" not in got, "the gap: nothing under the glyph mask is wrong\n" + r.stdout
    r, got = check(d, "--interiors", "masks")
    assert r.returncode == 1, r.stdout + r.stderr
    (b,) = got["interiors"]
    assert b["id"] == "b1" and b["px"] >= 40 and b["marks"] and all(inside_furigana(m["bbox"]) for m in b["marks"]), b
    assert all(m["in_source"] >= 0.9 for m in b["marks"]), "it survived the cleaning: it was in the source"
    assert got["ok"] is True and got["interiors_clear"] is False, "the old verdict keeps its meaning; the sweep has its own"
    assert "interior b1" in r.stdout and "was in the source" in r.stdout and "not a verdict" in r.stdout and "1 hold ink" in r.stdout


def test_a_balloon_holding_only_paper_and_new_lettering_is_clear(tmp_path):
    r, got = check(balloon_page(tmp_path, erase_furigana=True), "--interiors", "masks/b1.int.png")
    assert r.returncode == 0 and got["interiors_clear"] and got["interiors"][0]["marks"] == [], r.stdout
    assert "1 balloon(s) swept, 0 hold ink" in r.stdout and "not a verdict" not in r.stdout


def test_pale_scan_grain_is_not_listed_and_a_new_stray_stroke_is(tmp_path):
    d = balloon_page(tmp_path, erase_furigana=True, grain=True)
    r, got = check(d, "--interiors", "masks")
    assert r.returncode == 0 and got["interiors"][0]["marks"] == [], "pale grain is not ink\n" + r.stdout
    final = np.array(Image.open(d / "final.png").convert("L"))
    cv2.line(final, (150, 250), (175, 256), 0, 2)                   # a stroke nobody drew in the source: an artefact
    Image.fromarray(final).save(d / "final.png")
    r, got = check(d, "--interiors", "masks")
    (m,) = got["interiors"][0]["marks"]
    assert r.returncode == 1 and m["in_source"] == 0 and 145 <= m["bbox"][0] and m["bbox"][2] <= 180 and "not in the source" in r.stdout


def test_an_interior_mask_that_runs_onto_the_outline_lists_the_outline_apart_and_does_not_fail(tmp_path):
    r, got = check(balloon_page(tmp_path, erase_furigana=True, mask_grow=12), "--interiors", "masks")
    b = got["interiors"][0]
    assert r.returncode == 0 and got["interiors_clear"] and b["marks"] == [] and b["on_edge"] and b["on_edge"][0]["px"] > 500, r.stdout
    assert "on its edge, not counted" in r.stdout and "0 hold ink" in r.stdout
    # the furigana, well inside, is still counted on the same page
    r, got = check(balloon_page(tmp_path / "left", mask_grow=12), "--interiors", "masks")
    b = got["interiors"][0]
    assert r.returncode == 1 and b["on_edge"] and b["marks"] and all(inside_furigana(m["bbox"]) for m in b["marks"]), r.stdout


def test_a_leftover_a_few_dozen_pixels_in_size_on_a_large_page_is_listed(tmp_path):
    # a stroke about 17 by 8 px on a page 2800 px high: the size of the thing this sweep is for
    d = tmp_path
    os.makedirs(d / "masks")
    src = np.full((2800, 1900), 255, np.uint8)
    cv2.ellipse(src, (900, 1200), (420, 520), 0, 0, 360, 0, 9)
    mask = np.zeros(src.shape, np.uint8)
    cv2.ellipse(mask, (900, 1200), (414, 514), 0, 0, 360, 255, -1)
    final = src.copy()
    cv2.line(final, (1100, 1000), (1116, 1006), 0, 4)
    none = np.zeros(src.shape, np.uint8)
    for name, im in (("source.png", src), ("final.png", final), ("masks/b1.int.png", mask), ("none.png", none)):
        Image.fromarray(im).save(d / name)
    r = mt(d, "check", "--source", "source.png", "--final", "final.png", "--glyph", "none.png", "--letters", "none.png", "--interiors", "masks",
           "--json", "check.json")
    (m,) = json.load(open(d / "check.json"))["interiors"][0]["marks"]
    assert r.returncode == 1 and 40 <= m["px"] <= 120 and 1095 <= m["bbox"][0] and m["bbox"][2] <= 1122 and m["in_source"] == 0, r.stdout


def test_a_black_burst_is_swept_for_light_marks(tmp_path):
    r, got = check(balloon_page(tmp_path, burst=True), "--interiors", "masks")
    b = got["interiors"][0]
    assert r.returncode == 1 and b["ground"] < 30 and b["marks"] and all(inside_furigana(m["bbox"]) for m in b["marks"]), r.stdout
    assert got["interiors_clear"] is False
    # (the older measures have their own opinion of this crude burst; only the sweep's result is asserted here)
    r, got = check(balloon_page(tmp_path / "clean", erase_furigana=True, burst=True), "--interiors", "masks")
    assert got["interiors_clear"] is True and got["interiors"][0]["marks"] == [], r.stdout


def test_the_sweep_says_when_it_was_not_told_where_the_new_lettering_is_or_given_no_masks(tmp_path):
    d = balloon_page(tmp_path, erase_furigana=True)
    r = mt(d, "check", "--source", "source.png", "--final", "final.png", "--glyph", "masks/b1.text.png", "--interiors", "masks")
    assert r.returncode == 1 and "no --letters was given" in r.stdout, r.stdout
    os.makedirs(d / "empty")
    r = mt(d, "check", "--source", "source.png", "--final", "final.png", "--glyph", "masks/b1.text.png", "--interiors", "empty")
    assert r.returncode != 0 and "int.png" in r.stderr
