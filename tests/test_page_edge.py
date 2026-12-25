"""A balloon cut by the edge of the page: the edge is a border like a drawn line, for the ruler and for `mt mend`."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import mend, ruler  # noqa: E402


def page(tmp_path, cx, side="right"):
    """One balloon that runs off the page at the side, one line in it with its middle at cx."""
    g = tmp_path / "g"; d = g / "p1"; (d / "work").mkdir(parents=True)
    im = np.full((400, 400, 3), 170, np.uint8); at = 320 if side == "right" else 80
    cv2.ellipse(im, (at, 200), (140, 110), 0, 0, 360, (255, 255, 255), -1); cv2.ellipse(im, (at, 200), (140, 110), 0, 0, 360, (0, 0, 0), 3)
    cv2.imwrite(str(d / "source.png"), im); cv2.imwrite(str(d / "work" / "clean.png"), im)
    (d / "job.json").write_text(json.dumps({"regions": [{"id": "b1", "text": "You have arrived.", "lines": ["You have", "arrived."], "center": [cx, 200], "max_size": 30, "min_size": 30,
                                                         "shape": {"box": [184, 100, 400, 300] if side == "right" else [0, 100, 216, 300]}, "margin": 0}]}))
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "letter", "work/clean.png", "--job", "job.json", "--out", "final.png", "--layer-out", "work/letters.png"],
                       cwd=d, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    row = json.loads((d / "final.png.letter.json").read_text())["regions"][0]
    assert row["status"] == "set", row
    return str(d), row


def test_the_ruler_names_a_line_close_to_the_edge_of_the_page(tmp_path):
    for side in ("right", "left"):
        d, row = page(tmp_path / side, 330 if side == "right" else 70, side)
        half = (row["ink_bbox"][2] - row["ink_bbox"][0]) / 2; job = json.load(open(d + "/job.json"))
        job["regions"][0]["center"][0] = 400 - half - 4 if side == "right" else half + 4
        json.dump(job, open(d + "/job.json", "w"))
        subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "letter", "work/clean.png", "--job", "job.json", "--out", "final.png", "--layer-out", "work/letters.png"], cwd=d, check=True, capture_output=True, timeout=120)
        row = json.load(open(d + "/final.png.letter.json"))["regions"][0]
        said = [x for x in ruler.measured(d) if x["kind"] == "near a line"]
        assert said and "edge of the page" in said[0]["what"], (side, row["ink_bbox"], said)
        assert ("moved left" if side == "right" else "moved right") in said[0]["what"]
        assert mend.room(d, row["ink_bbox"])[side] <= 8


def test_a_line_in_the_middle_of_a_cut_balloon_is_left_alone(tmp_path):
    d, row = page(tmp_path, 292)
    assert not ruler.measured(d)
    assert mend.room(d, row["ink_bbox"])["above"] is None or mend.room(d, row["ink_bbox"])["above"] > 20
