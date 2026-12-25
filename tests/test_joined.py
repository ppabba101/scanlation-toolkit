"""The lobes of a joined balloon are lettered at one size, clear of the cut between them. Pages are drawn here
(the same joined ovals `mt balloons` is tested on); no model, no network, and only a bundled face."""
import json
import subprocess

import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "manga-localize", "tools"))
from test_lobes import MT, balloon, balloons, blank, column, region, two_columns

FACE = "ComicNeue-Bold.ttf"
LONG = ("I told you already that we cannot stay here any longer, not after what happened at the gate this morning, "
        "and you know it")
SHORT = "Then go"


def joined_page(d, texts=(LONG, SHORT), change=None, big_right=False):
    """Two ovals drawn overlapping, cut by `balloons` into the lobes b1 and b2. Returns the job as written."""
    img = blank()
    balloon(img, ((230, 220), (120, 130)), ((430, 240), (120, 130)))
    right = two_columns(img, 435, 170)
    if big_right:                                                   # the right lobe's source characters half as large again
        img[right[1]:right[3], right[0]:right[2]] = 255
        for i in range(3):
            cv2.putText(img, "MWB"[i], (420, 190 + (i + 1) * 40), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 4)
        right = [412, 190, 462, 320]
    balloons(d, img, [region("b1", two_columns(img, 235, 150), texts[0]), region("b2", right, texts[1])])
    doc = json.load(open(d / "job.json"))
    for x in doc["regions"]:
        x["font"] = FACE
    if change:
        change(doc)
    json.dump(doc, open(d / "job.json", "w"))
    return doc


def letter(d, *args, job="job.json", out="final.png"):
    r = subprocess.run(MT + ["letter", "clean.png", "--job", job, "--out", out, *args], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout, {x["id"]: x for x in json.load(open(d / (out + ".letter.json")))["regions"]}


def without_the_join(d, doc):
    """The same two lobes and masks with the mark that joins them taken off: each fitted on its own."""
    solo = json.loads(json.dumps(doc))
    for x in solo["regions"]:
        x.pop("joined_with")
    json.dump(solo, open(d / "solo.json", "w"))
    return letter(d, job="solo.json", out="solo.png")[1]


def test_the_lobes_of_a_joined_balloon_are_set_at_one_size(tmp_path):
    """Fitted alone, the lobe with two words took the largest size its own words allowed and the lobe with a
    long line a much smaller one: one balloon, two sizes. Letterers set it at one."""
    doc = joined_page(tmp_path)
    assert doc["regions"][0]["joined_with"] == ["b2"] and doc["regions"][1]["joined_with"] == ["b1"]
    solo = without_the_join(tmp_path, doc)
    assert solo["b2"]["size"] >= 1.4 * solo["b1"]["size"], "drawn so that the two lobes differ when fitted alone"
    out, rows = letter(tmp_path)
    a, b = rows["b1"], rows["b2"]
    assert a["size"] == b["size"] == a["shared_size"] == b["shared_size"]
    assert a["scale_x"] == b["scale_x"] == 1.0                      # none narrowed, though alone the long one was
    assert solo["b1"]["scale_x"] < 1.0 and solo["b1"]["size"] <= a["size"] and b["size"] < solo["b2"]["size"]
    assert b["lines"] == ["THEN", "GO"] or b["lines"] == ["THEN GO"]            # its breaks were worked out again for the size
    assert a["sized_with"] == ["b2"] and b["sized_with"] == ["b1"] and a["joined_with"] == ["b2"]
    assert a["centred_on"] == "its lobe (joined with b2), sized with b2" and b["centred_on"] == "its lobe (joined with b1), sized with b1"
    assert "[centred on its lobe (joined with b2), sized with b2]" in out and "centred on the balloon" not in out, out
    # a lobe re-lettered alone comes out as it did with its neighbour: same size, same breaks, same place
    for rid in ("b1", "b2"):
        _, alone = letter(tmp_path, "--only", rid, out="only.png")
        assert list(alone) == [rid]
        assert all(alone[rid][k] == rows[rid][k] for k in ("size", "lines", "ink_bbox", "scale_x", "sized_with")), rid


def test_a_lobe_keeps_a_wider_margin_from_the_cut_than_from_its_outline(tmp_path):
    """The cut is not a line the artist drew: nothing on the page separates the two blocks there. Two square
    lobes side by side, each full of words, so that the margin is what stops the block on every side."""
    from PIL import Image
    Image.new("RGB", (420, 240), "white").save(tmp_path / "clean.png")
    words = "We should leave before the rain gets any worse and the road goes under again like last year"
    lobes = [{"id": "b1", "text": words, "font": FACE, "max_size": 24, "margin": 5, "shape": {"box": [20, 20, 210, 220]}, "joined_with": ["b2"]},
             {"id": "b2", "text": words, "font": FACE, "max_size": 24, "margin": 5, "shape": {"box": [210, 20, 400, 220]}, "joined_with": ["b1"]}]
    json.dump({"regions": lobes}, open(tmp_path / "job.json", "w"))
    _, rows = letter(tmp_path)
    solo = without_the_join(tmp_path, {"regions": lobes})
    cut = 210
    for rid, near, far, edge in (("b1", 2, 0, 20), ("b2", 0, 2, 400)):
        row = rows[rid]
        assert row["cut_margin"] == 10 and solo[rid]["cut_margin"] is None        # 0.4 of the 24 px size, more than the margin of 5
        to_cut, to_outline = abs(row["ink_bbox"][near] - cut), abs(row["ink_bbox"][far] - edge)
        assert to_cut >= 5 + 10 - 1 and to_cut >= to_outline + 5, (rid, to_cut, to_outline)
        assert abs(solo[rid]["ink_bbox"][near] - cut) < to_cut                    # treated as an outline, the block came nearer
    assert rows["b2"]["ink_bbox"][0] - rows["b1"]["ink_bbox"][2] >= 2 * (5 + 10) - 2
    assert rows["b1"]["size"] == rows["b2"]["size"]
    for x in lobes:                                                               # the job can state the strip itself
        x["cut_margin"] = 20
    json.dump({"regions": lobes}, open(tmp_path / "job.json", "w"))
    _, wide = letter(tmp_path)
    assert wide["b1"]["cut_margin"] == 20 and abs(wide["b1"]["ink_bbox"][2] - cut) >= 24
    # on the drawn ovals the strip follows the cut and nothing else
    from mtlib import joined, letter as lt
    doc = joined_page(tmp_path)
    raw = doc["regions"][0]
    whole = lt.shape_mask(raw["shape"], (500, 700), str(tmp_path))
    other = lt.shape_mask(doc["regions"][1]["shape"], (500, 700), str(tmp_path))
    kept, strip = joined.clear_of_cut(whole, {"margin": 5, "max_size": 20}, raw, doc, str(tmp_path), (500, 700))
    assert strip == 8 and not (kept & ~whole).any()
    gone = whole & ~kept
    assert gone.any() and np.nonzero(gone)[1].min() > np.nonzero(other)[1].min() - strip - 2      # only beside the other lobe
    assert kept[:, :np.nonzero(other)[1].min() - strip - 2].sum() == whole[:, :np.nonzero(other)[1].min() - strip - 2].sum()


def test_lobes_that_are_not_the_same_lettering_keep_their_own_sizes(tmp_path):
    """A whisper joined to a shout: source characters more than about 15% apart, or two styles, are not levelled."""
    joined_page(tmp_path, big_right=True)
    out, rows = letter(tmp_path)
    a, b = rows["b1"], rows["b2"]
    assert b["src_glyph"] > 1.15 * a["src_glyph"], (a["src_glyph"], b["src_glyph"])
    assert a["sized_with"] is None and b["sized_with"] is None and b["size"] > 1.2 * a["size"]
    assert a["centred_on"] == "its lobe (joined with b2)" and a["cut_margin"] >= 4      # still a lobe, still clear of the cut
    def two_faces(d):
        d["regions"][1]["font"] = "ComicNeue-Regular.ttf"
    joined_page(tmp_path, change=two_faces)
    _, rows = letter(tmp_path)
    assert rows["b1"]["size"] == rows["b2"]["size"]                 # two faces, but characters of one size in the source: one size here too


def test_type_is_narrowed_in_every_lobe_alike_or_in_none(tmp_path):
    def smallest(size):
        def change(d):
            for x in d["regions"]:
                x["min_size"] = size
        return change
    joined_page(tmp_path, change=smallest(21))                     # the long lobe fits at 21 px only at 95% width
    _, rows = letter(tmp_path)
    assert rows["b1"]["scale_x"] == rows["b2"]["scale_x"] == 0.95 and rows["b1"]["size"] == rows["b2"]["size"] == 21.0, rows
    joined_page(tmp_path, change=smallest(23))                     # and at 23 px not at any width down to the floor
    out, rows = letter(tmp_path)
    assert rows["b1"]["status"] == "overflow" and rows["b2"]["status"] == "set" and rows["b2"]["sized_with"] is None
    assert rows["b2"]["scale_x"] == 1.0
