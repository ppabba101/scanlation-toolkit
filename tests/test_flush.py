"""`"align"`: lines lined up on one side, where the original runs along a straight edge (a balloon cut off by its panel, a letter, a list)."""
import numpy as np
from PIL import Image

from test_typeset import job, letter_here

LINES = ["Well, well.", "To paint", "a fence like", "this..."]


def edges(png):
    """The first and last ink column of every line of black text on white."""
    dark = np.array(Image.open(png).convert("L")) < 128
    on = np.flatnonzero(dark.any(1))
    out = []
    for b in np.split(on, np.flatnonzero(np.diff(on) > 4) + 1):
        xs = np.flatnonzero(dark[b[0]:b[-1] + 1].any(0))
        out.append((int(xs[0]), int(xs[-1])))
    return out


def set_with(tmp_path, **k):
    job(tmp_path, [{"id": "b1", "text": " ".join(LINES), "lines": LINES, "keep_lines": True, "shape": {"box": [20, 20, 380, 280]}, "max_size": 30, **k}])
    rep = letter_here(tmp_path)
    assert rep["regions"][0]["status"] == "set"
    got = edges(tmp_path / "out.png")
    assert len(got) == 4, got
    return np.ptp([a for a, _ in got]), np.ptp([b for _, b in got])


def test_lines_are_lined_up_on_the_side_that_was_asked_for(tmp_path):
    left, right = set_with(tmp_path, align="left")
    assert left <= 4 and right > 25
    left, right = set_with(tmp_path, align="right")
    assert right <= 4 and left > 25


def test_without_it_a_balloon_is_centred(tmp_path):
    left, right = set_with(tmp_path)
    assert left > 12 and right > 12 and abs(left - right) <= 5


def test_a_placed_text_is_lined_up_too(tmp_path):
    left, right = set_with(tmp_path, align="left", mode="place", center=[200, 150], size=30)
    assert left <= 4 and right > 25


def test_a_short_line_is_fitted_where_it_will_stand(tmp_path):
    """In a round balloon a short first line has room in the middle and none at the side: lined up, the block has to be smaller."""
    size = {}
    for a in ("center", "left"):
        job(tmp_path, [{"id": "b1", "text": " ".join(LINES), "lines": LINES, "keep_lines": True, "shape": {"ellipse": [80, 40, 320, 260]}, "max_size": 60, "align": a}])
        size[a] = letter_here(tmp_path)["regions"][0]["size"]
    assert size["left"] < size["center"]


def test_a_balloon_that_narrows_beside_the_short_lines_does_not_push_the_block_away(tmp_path):
    """The room is measured on each side by itself: a short line needs none where the longest line would."""
    from PIL import ImageDraw
    m = Image.new("L", (400, 300), 0)
    ImageDraw.Draw(m).polygon([(150, 20), (390, 20), (390, 280), (60, 280), (60, 140), (150, 125)], fill=255)      # cut off on the right, narrow at the top left
    m.save(tmp_path / "m.png")
    lines = ["Still,", "washing", "that kettle here", "took so long"]
    job(tmp_path, [{"id": "b1", "text": " ".join(lines), "lines": lines, "keep_lines": True, "shape": {"mask": "m.png"}, "center": [250, 150], "max_size": 34, "min_size": 34, "align": "right"}])
    r = letter_here(tmp_path)["regions"][0]
    assert r["status"] == "set" and abs((r["ink_bbox"][1] + r["ink_bbox"][3]) / 2 - 150) <= 8, r["ink_bbox"]
