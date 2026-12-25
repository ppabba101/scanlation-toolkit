"""`mt mend`: some lines of a lettered page changed, every other line left to the pixel. A drawn page of balloons, no model."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MT = os.path.join(ROOT, "skills", "manga-localize", "tools", "mt.py")
BALLOONS = {"b1": (150, 160, 110, 120), "b2": (450, 160, 100, 130), "b3": (150, 480, 110, 130), "b4": (450, 480, 110, 120)}
TEXT = {"b1": "Are you coming along tomorrow?", "b2": "I haven't made up my mind.", "b3": "Then tell me by tonight, all right?", "b4": "Fine, fine."}


def mt(cwd, *args, stdin=None):
    return subprocess.run([sys.executable, MT, *args], cwd=cwd, input=stdin, capture_output=True, text=True, timeout=120)


def group(tmp_path):
    page = tmp_path / "p1"
    (page / "work").mkdir(parents=True)
    im = np.full((640, 600, 3), 200, np.uint8)
    regions = []
    for i, (x, y, w, h) in BALLOONS.items():
        cv2.ellipse(im, (x, y), (w, h), 0, 0, 360, (255, 255, 255), -1)
        cv2.ellipse(im, (x, y), (w, h), 0, 0, 360, (0, 0, 0), 3)
        regions.append({"id": i, "text": TEXT[i], "shape": {"ellipse": [x - w + 6, y - h + 6, x + w - 6, y + h - 6]}, "max_size": 20})
    cv2.imwrite(str(page / "source.png"), im)
    cv2.imwrite(str(page / "work" / "clean.png"), im)
    (page / "job.json").write_text(json.dumps({"regions": regions}))
    r = mt(page, "letter", "work/clean.png", "--job", "job.json", "--out", "final.png", "--layer-out", "work/letters.png")
    assert r.returncode == 0, r.stderr
    return tmp_path


def state(tmp_path):
    im = cv2.imread(str(tmp_path / "p1" / "final.png")).astype(int)
    rows = {r["id"]: r for r in json.loads((tmp_path / "p1" / "final.png.letter.json").read_text())["regions"]}
    return {i: im[y - h:y + h, x - w:x + w].copy() for i, (x, y, w, h) in BALLOONS.items()}, rows


def mend(tmp_path, changes, *more):
    r = mt(tmp_path, "mend", "-", *more, stdin=json.dumps(changes))
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def test_only_the_named_lines_change(tmp_path):
    group(tmp_path)
    before, rows = state(tmp_path)
    said = mend(tmp_path, {"p1": {"b2": {"text": "Not yet, no."}, "b3": {"move": [-6, 9]}}}, "--look", "look.png")
    after, now = state(tmp_path)
    for i in ("b1", "b4"):
        assert (before[i] == after[i]).all(), i
    assert "NOT YET" in " ".join(now["b2"]["lines"])
    assert [a - b for a, b in zip(now["b3"]["ink_bbox"], rows["b3"]["ink_bbox"])] == [-6, 9, -6, 9]
    assert now["b3"]["lines"] == rows["b3"]["lines"] and now["b3"]["size"] == rows["b3"]["size"]
    assert "b2" in said and "room left" in said and (tmp_path / "look.png").exists()


def test_quotes_and_dots_are_written_one_way():
    sys.path.insert(0, os.path.dirname(MT))
    from mtlib.letter import one_way
    for typed, set_ in (('"Yes?"', "\u201cYes?\u201d"), ('He said "no" and "maybe".', "He said \u201cno\u201d and \u201cmaybe\u201d."), ('..."Why?"', "...\u201cWhy?\u201d"),
                        ('is it?"', "is it?\u201d"), ('"Fee: 500"', "\u201cFee: 500\u201d"), ('5"', '5"'), ('"Fee:\n500"', "\u201cFee:\n500\u201d"), ("Well\u2026\u2026", "Well..."), ("Oh......", "Oh..."),
                        (".........", "........."), ("\u201cok\u201d", "\u201cok\u201d")):
        assert one_way(typed) == set_, typed


def test_type_and_place_as_ordered(tmp_path):
    group(tmp_path)
    mend(tmp_path, {"p1": {"b1": {"type": 13, "to": [150, 170]}}})
    row = state(tmp_path)[1]["b1"]
    x0, y0, x1, y1 = row["ink_bbox"]
    assert row["size"] == 13 and abs((x0 + x1) / 2 - 150) <= 1 and abs((y0 + y1) / 2 - 170) <= 1


def test_a_later_edit_by_hand_is_never_hidden(tmp_path):
    group(tmp_path)
    mend(tmp_path, {"p1": {"b4": "Oh, all right."}})
    path = tmp_path / "p1" / "job.json"
    job = json.loads(path.read_text())
    assert all("as_set" in r for r in job["regions"] if r["id"] != "b4"), "what was not asked about is kept in the job"
    next(r for r in job["regions"] if r["id"] == "b1")["text"] = "Coming?"
    path.write_text(json.dumps(job))
    before = state(tmp_path)[0]
    assert "changed in job.json" in mend(tmp_path, {}, "p1")
    after, rows = state(tmp_path)
    assert rows["b1"]["lines"] == ["COMING?"]
    assert all((before[i] == after[i]).all() for i in ("b2", "b3", "b4"))


def test_a_line_goes_and_a_wrong_name_is_said(tmp_path):
    group(tmp_path)
    before = state(tmp_path)[0]
    assert "taken out: b1" in mend(tmp_path, {"p1": {"b1": None}})
    after, rows = state(tmp_path)
    assert "b1" not in rows and (after["b1"] != before["b1"]).any() and (after["b4"] == before["b4"]).all()
    r = mt(tmp_path, "mend", "-", stdin=json.dumps({"p1": {"b9": {"move": [1, 1]}}}))
    assert r.returncode == 1 and "no region b9" in r.stdout + r.stderr


def test_a_page_set_by_an_older_typesetter_is_set_anew_in_its_old_place(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "rig"))
    import owner
    group(tmp_path)
    page = tmp_path / "p1"
    (page / "mt").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{MT}" "$@"\n')
    (page / "mt").chmod(0o755)
    assert owner.set_anew(str(tmp_path), ["p1"]) == [], "today's own page needs nothing"

    def older(**k):
        d = json.loads((page / "final.png.letter.json").read_text())
        d["typesetter"]["version"] = 1
        d["regions"][0].update(k)
        (page / "final.png.letter.json").write_text(json.dumps(d))
    before, rows = state(tmp_path)
    older()
    cv2.imwrite(str(page / "final.png"), np.zeros((640, 600, 3), np.uint8))
    assert owner.set_anew(str(tmp_path), ["p1"]) == ["p1"]
    after, now = state(tmp_path)
    assert all((before[i] == after[i]).all() for i in BALLOONS)
    assert all(now[i]["ink_bbox"] == rows[i]["ink_bbox"] and now[i]["lines"] == rows[i]["lines"] for i in rows)
    older(status="overflow")                                        # what stood there was something else: the page stays as it was
    kept = (page / "final.png").read_bytes()
    assert owner.set_anew(str(tmp_path), ["p1"]) == [] and (page / "final.png").read_bytes() == kept
