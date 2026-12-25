"""Balloons that run into each other: `mt balloons` cuts a joined balloon at its neck, leaves separate balloons
alone and says when one balloon was given two regions. Pages are drawn here; no model, no network."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MT = [sys.executable, os.path.join(ROOT, "skills", "manga-localize", "tools", "mt.py")]


def blank(w=700, h=500):
    img = np.full((h, w, 3), 255, np.uint8)
    cv2.rectangle(img, (20, 20), (w - 20, h - 20), (0, 0, 0), 3)             # a panel border round the page
    return img


def balloon(img, *ovals):
    """One outline round the ovals taken together: where two of them overlap the line is open, as joined balloons are drawn."""
    shape = np.zeros(img.shape[:2], np.uint8)
    for centre, radii in ovals:
        cv2.ellipse(shape, centre, radii, 0, 0, 360, 1, -1)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    img[(cv2.dilate(shape, k) - cv2.erode(shape, k)) > 0] = 0


def column(img, x, y, n):
    """n marks the size of characters, stacked as vertical lettering is. Returns the box round them."""
    for i in range(n):
        cv2.putText(img, "MWBEHK"[i % 6], (x, y + (i + 1) * 26), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 3)
    return [x - 5, y + 2, x + 30, y + n * 26 + 8]


def two_columns(img, x, y):
    a, b = column(img, x, y, 5), column(img, x - 40, y, 4)
    return [b[0], a[1], a[2], a[3]]


def balloons(d, img, regions, *extra):
    Image.fromarray(img).save(d / "page.png")
    json.dump(regions, open(d / "regions.json", "w"))
    r = subprocess.run(MT + ["balloons", "page.png", "--regions", "regions.json", "--out", "clean.png", *extra],
                       cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    job = {x["id"]: x for x in json.load(open(d / "job.json"))["regions"]}
    mask = lambda p: np.asarray(Image.open(d / p).convert("L")) > 127        # noqa: E731
    return r.stdout, job, {k: mask(v["shape"]["mask"]) for k, v in job.items()}, {k: mask(v["like"]) for k, v in job.items()}


def alone(d, img, region):
    """The interior a region gets when it is the only one on the list."""
    sub = d / ("alone-" + region["id"])
    sub.mkdir()
    return balloons(sub, img, [region])[2][region["id"]]


def region(rid, box, text="A LINE OF ENGLISH"):
    return {"id": rid, "box": box, "ja": "あ", "text": text}


def test_a_joined_balloon_is_cut_at_its_neck_and_each_region_gets_its_own_lobe(tmp_path):
    """Two balloons drawn touching, open where they meet. Each region's interior used to run through the opening
    into the other lobe, nothing was said, and the two lines were centred against each other."""
    img = blank()
    balloon(img, ((230, 220), (120, 130)), ((430, 240), (120, 130)))          # the ovals cross at x = 330
    regs = [region("b1", two_columns(img, 235, 150)), region("b2", two_columns(img, 435, 170))]
    whole = alone(tmp_path, img, regs[0])
    assert np.nonzero(whole)[1].max() > 350, "drawn so that the flood from the left text does leak into the right lobe"
    out, job, lobe, text = balloons(tmp_path, img, regs)
    assert not (lobe["b1"] & lobe["b2"]).any(), "the lobes share nothing"
    assert abs(int(np.nonzero(lobe["b1"])[1].max()) - 330) <= 8 and abs(int(np.nonzero(lobe["b2"])[1].min()) - 330) <= 8, "cut at the neck"
    for mine, other in (("b1", "b2"), ("b2", "b1")):
        assert (text[mine] & lobe[mine]).sum() == text[mine].sum() and not (text[other] & lobe[mine]).any(), "each lobe holds its own text"
        assert job[mine]["joined_with"] == [other]
    said = [ln for ln in out.splitlines() if "JOINED BALLOON" in ln]
    assert len(said) == 1 and "b1 + b2" in said[0] and "px shared" in said[0] and "Cut along the seam between its two inward corners" in said[0], out
    assert "2 balloon(s), 0 flagged, 1 joined balloon cut(s)" in out, out


def test_a_small_lobe_under_a_large_one_and_three_lobes_in_a_row_are_cut_too(tmp_path):
    img = blank(500, 700)
    balloon(img, ((250, 200), (150, 120)), ((270, 420), (90, 110)))           # the lower oval starts at y = 310
    out, job, lobe, text = balloons(tmp_path, img, [region("b1", two_columns(img, 255, 130)), region("b2", column(img, 265, 370, 3), "SHORT")])
    assert not (lobe["b1"] & lobe["b2"]).any() and abs(int(np.nonzero(lobe["b2"])[0].min()) - 318) <= 8, out
    assert job["b1"]["joined_with"] == ["b2"] and out.count("JOINED BALLOON") == 1
    three = tmp_path / "three"
    three.mkdir()
    img = blank(900, 500)
    balloon(img, ((180, 230), (130, 120)), ((400, 250), (130, 120)), ((640, 230), (130, 120)))
    out, job, lobe, text = balloons(three, img, [region(f"b{i + 1}", two_columns(img, x, 170)) for i, x in enumerate((185, 405, 645))])
    assert out.count("JOINED BALLOON") == 2 and "2 joined balloon cut(s)" in out, out
    assert job["b2"]["joined_with"] == ["b1", "b3"] and job["b1"]["joined_with"] == ["b2", "b3"]
    for a, b in (("b1", "b2"), ("b2", "b3"), ("b1", "b3")):
        assert not (lobe[a] & lobe[b]).any()
    assert all((text[k] & lobe[k]).sum() == text[k].sum() for k in lobe)


def test_separate_balloons_are_left_exactly_as_they_were(tmp_path):
    img = blank()
    balloon(img, ((180, 230), (120, 130)))
    balloon(img, ((500, 250), (120, 130)))
    regs = [region("b1", two_columns(img, 185, 160)), {**region("b2", two_columns(img, 505, 180)), "joined_with": ["b1"]}]
    out, job, lobe, _ = balloons(tmp_path, img, regs)
    assert "JOINED" not in out and "ONE balloon" not in out and "2 balloon(s), 0 flagged;" in out, out
    assert all("joined_with" not in job[k] and "shares_balloon_with" not in job[k] for k in job), "a mark left over in the list is not passed on"
    for r in regs:
        assert (lobe[r["id"]] == alone(tmp_path, img, r)).all()


def test_a_small_balloon_drawn_inside_a_large_one_is_not_taken_for_a_lobe(tmp_path):
    """The large balloon's interior is filled over the small one, so the two overlap; but an outline stands between
    their texts."""
    img = blank(700, 600)
    balloon(img, ((350, 300), (300, 250)))
    balloon(img, ((470, 400), (70, 80)))
    regs = [region("b1", two_columns(img, 255, 170)), region("b2", column(img, 460, 350, 3), "SHORT")]
    out, job, lobe, _ = balloons(tmp_path, img, regs)
    assert (lobe["b1"] & lobe["b2"]).any() and "JOINED" not in out and "ONE balloon" not in out, out
    assert all("joined_with" not in job[k] for k in job)
    for r in regs:
        assert (lobe[r["id"]] == alone(tmp_path, img, r)).all()


def test_one_balloon_given_two_regions_is_said_and_no_neck_is_invented(tmp_path):
    img = blank()
    balloon(img, ((350, 240), (230, 150)))
    out, job, lobe, text = balloons(tmp_path, img, [region("b1", two_columns(img, 285, 170)), region("b2", two_columns(img, 445, 170))])
    assert "JOINED" not in out and "2 balloon(s), 2 flagged;" in out, out
    rows = {ln.split()[0]: ln for ln in out.splitlines() if ln.startswith("  b")}
    assert "in ONE balloon with b2, no neck between them" in rows["b1"] and "in ONE balloon with b1" in rows["b2"], out
    assert job["b1"]["shares_balloon_with"] == ["b2"] and "joined_with" not in job["b1"]
    # so that the two lines are not set on top of each other, each keeps the part nearest its own lettering
    assert not (lobe["b1"] & lobe["b2"]).any() and all((text[k] & lobe[k]).sum() == text[k].sum() for k in lobe)


# ------------------------------------------------------------------------------------------------ small marks beside the text

def marked_balloon(d, marks):
    """Two columns of lettering in a balloon, the box tight round them, and small dark marks just outside the box
    beside the top characters (where reading aids and dots sit). Each mark is (column side, row, width, height)."""
    img = blank()
    balloon(img, ((330, 240), (100, 120)))
    column(img, 340, 170, 5)
    column(img, 300, 170, 4)
    for side, row, w, h in marks:
        x = 364 if side == "right" else 296 - w
        cv2.rectangle(img, (x, 185 + row * 26), (x + w - 1, 185 + row * 26 + h - 1), (0, 0, 0), -1)
    return balloons(d, img, [{**region("b1", [297, 176, 361, 303]), "marks_cleared_px": 999}])


def test_a_dot_cleared_beside_the_text_is_counted_in_the_job_and_not_flagged(tmp_path):
    """Every balloon on a page used to carry the same warning, for a handful of pixels beside thousands of lettering."""
    out, job, _, text = marked_balloon(tmp_path, [("right", 0, 3, 3), ("left", 1, 4, 4)])
    assert job["b1"]["marks_cleared_px"] == 25, "the exact count is kept, and a figure left in the list is not passed on"
    assert "small marks" not in out and "1 balloon(s), 0 flagged;" in out, out
    assert text["b1"][185:188, 364:367].all(), "the dot is still cleared"


def test_marks_that_are_a_fair_share_of_the_lettering_are_still_flagged(tmp_path):
    out, job, _, _ = marked_balloon(tmp_path, [("right", 0, 7, 9), ("right", 1, 7, 9), ("left", 0, 7, 9), ("left", 1, 7, 9)])
    assert job["b1"]["marks_cleared_px"] == 252
    assert "also cleared 252 px of small marks beside the text, 19% of the lettering" in out and "1 balloon(s), 1 flagged;" in out, out
    out, job, _, _ = marked_balloon(tmp_path, [])
    assert "marks_cleared_px" not in job["b1"] and "0 flagged" in out


def test_a_block_stands_in_the_middle_of_its_lobe_even_when_its_lines_are_unequal():
    """The long line of a block was given more room at the sides by sliding the whole block to where the oval is widest: "Guess he's back / on his
    feet." stood low in its lobe, and a block with its long line last stood high."""
    sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
    from mtlib import together
    font = os.path.join(ROOT, "skills", "manga-localize", "fonts", "comicneue", "ComicNeue-Bold.ttf")
    yy, xx = np.mgrid[:440, :640]
    a = ((xx - 180) / 140) ** 2 + ((yy - 130) / 95) ** 2 <= 1
    b = (((xx - 400) / 170) ** 2 + ((yy - 285) / 90) ** 2 <= 1) & ~a
    page = np.where(a | b, 255, 90).astype(np.uint8)
    for lines in (["Guess it's back up", "on its shelf."], ["Even I,", "the old lamp maker,", "had some days like that."],
                  ["had some days like that.", "the old lamp maker,", "even I."]):
        T = [{"text": " ".join(t), "written": " ".join(t), "fpath": font, "most": 44.0, "goal": 44.0, "least": 14.0, "spacing": 1.1, "stroke": 0.0, "lines": t, "margin": 0.0}
             for t in (["Heard it took", "a beating."], lines)]
        fit = together.layout(T, [a, b], page)["fits"][1]
        assert abs(fit["top"] + fit["block_h"] / 2 - 285) <= 0.35 * fit["size"], (lines, fit["top"], fit["block_h"], fit["size"])
