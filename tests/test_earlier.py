"""The pages before one's own (`mt earlier`) and what a group is handed of them. Drawn pages, invented lines, no model."""
import json
import os
import subprocess

import numpy as np
from PIL import Image

from test_owner import owned, rig


def book(tmp_path):
    """Two chapters of five and four pages; the first is lettered, and so is the first group of the second."""
    root = owned(tmp_path, chapters=(("ch1", 5), ("ch2", 6)))
    r = rig.Run(str(root))
    Q = r.queue()
    for g in Q:
        r.stage(g)
    mine = [g for g in Q if g["chapter"] == "ch2"][-1]
    assert mine["first"] > 1
    for g in Q:
        if g is mine:
            continue
        for n, src in zip(range(g["first"], g["last"] + 1), g["pages"]):
            out = os.path.join(r.out, g["chapter"], os.path.splitext(os.path.basename(src))[0] + ".png")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            Image.fromarray(np.full((900, 600, 3), 90, np.uint8)).save(out)
            with open(os.path.join(r.gdir(g), f"p{n:03d}", "job.json"), "w") as f:
                json.dump({"regions": [{"id": "b1", "ja": "灯台守は帰らなかった", "text": f"The keeper never came back, {g['chapter']} {n}."}]}, f)
    return r, Q, mine


def mt(r, g, *args):
    d = os.path.join(r.gdir(g), g["folders"][0])
    return subprocess.run(["./mt", "earlier", *args], cwd=d, capture_output=True, text=True), d


def test_the_first_group_of_a_chapter_sees_how_the_last_one_ended(tmp_path):
    r, Q, _ = book(tmp_path)
    first = [next(g for g in Q if g["chapter"] == c) for c in ("ch1", "ch2")]
    names = [sorted(os.listdir(os.path.join(r.gdir(g), "context"))) for g in first]
    assert not [n for n in names[0] if n.startswith("before")], "the book begins here"
    assert [n for n in names[1] if n.startswith("before")] == [f"before-ch1-{i:03d}.jpg" for i in (2, 3, 4, 5)]
    assert "mt earlier" in open(os.path.join(r.gdir(first[1]), "brief.txt")).read()


def test_an_earlier_page_is_shown_beside_its_english(tmp_path):
    r, Q, mine = book(tmp_path)
    p, d = mt(r, mine, "ch1:2", "--out", "e.png")
    assert p.returncode == 0 and "ch1:2" in p.stdout and "not lettered" not in p.stdout, p.stderr
    im = np.array(Image.open(os.path.join(d, "e.png")).convert("RGB"))
    assert im.shape[1] >= 1200 and (im[100, 1100] == 90).all() and im[100, 100].min() > 200, "the original left, the English right"
    p, d = mt(r, mine, "1", "1:last", "--box", "0,0,100,100", "--out", "f.png")
    assert p.returncode == 0 and "ch2:1" in p.stdout and "ch1:5" in p.stdout, "a chapter by its number, a page of this chapter by its place alone"


def test_nothing_after_ones_own_pages_is_shown(tmp_path):
    r, Q, mine = book(tmp_path)
    p, _ = mt(r, mine, str(mine["first"]), "--out", "e.png")
    assert p.returncode and "before yours" in p.stderr
    p, _ = mt(r, Q[0], "ch2:1", "--out", "e.png")
    assert p.returncode and "ch2" in p.stderr


def test_a_line_is_found_in_either_language_with_its_page(tmp_path):
    r, Q, mine = book(tmp_path)
    for word in ("Keeper never", "灯台守"):
        p, _ = mt(r, mine, "--find", word)
        assert p.returncode == 0 and "ch1:4 | " in p.stdout and f"{5 + mine['first'] - 1} line(s)" in p.stdout, p.stdout + p.stderr
    p, _ = mt(r, mine, "--find", "submarine")
    assert "0 line(s)" in p.stdout
    p, _ = mt(r, mine)
    assert "ch1: pages 1-5, 5 of them in English" in p.stdout


def test_a_page_not_lettered_yet_gives_the_original_and_the_scripts_line(tmp_path):
    r, Q, mine = book(tmp_path)
    os.remove(os.path.join(r.out, "ch1", "003.png"))
    os.makedirs(os.path.join(r.root, "script", "ch1"), exist_ok=True)
    with open(os.path.join(r.root, "script", "ch1", "script.json"), "w") as f:
        json.dump({"lines": [{"p": "p003", "n": 7, "ja": "橋の下", "en": "Under the bridge."}, {"p": "p002", "n": 3, "ja": "古い", "en": "An old wording."}]}, f)
    p, _ = mt(r, mine, "ch1:3", "--out", "e.png")
    assert p.returncode == 0 and "not lettered yet" in p.stdout
    p, _ = mt(r, mine, "--find", "bridge")
    assert "ch1:3 | 橋の下 | Under the bridge.  (script" in p.stdout
    p, _ = mt(r, mine, "--find", "old wording")
    assert "0 line(s)" in p.stdout, "a finished page speaks for itself"


def test_a_page_lettered_by_itself_says_there_is_no_book(tmp_path):
    r, Q, mine = book(tmp_path)
    os.remove(os.path.join(r.gdir(mine), "earlier.json"))
    p, _ = mt(r, mine, "1", "--out", "e.png")
    assert p.returncode and "no list of earlier pages" in p.stderr
