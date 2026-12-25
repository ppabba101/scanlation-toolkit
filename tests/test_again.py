"""`mt again`: a picture the series has shown before is found, whatever else is on the page, and its finished lettering taken over to the pixel."""
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools"))
from mtlib import again  # noqa: E402


def drawing(seed, h=420, w=690):
    r = np.random.default_rng(seed)
    a = np.full((h, w, 3), 255, np.uint8)
    for _ in range(30):
        x, y = int(r.integers(0, w - 90)), int(r.integers(0, h - 60))
        cv2.rectangle(a, (x, y), (x + int(r.integers(20, 160)), y + int(r.integers(10, 80))), tuple(int(v) for v in r.integers(0, 255, 3)), -1)
    return a


def word(a, text, y):
    a = a.copy()
    cv2.putText(a, text, (150, y), cv2.FONT_HERSHEY_SIMPLEX, 3, (0, 0, 0), 12)
    return a


def test_a_title_that_returns_is_found_and_taken_over(tmp_path, capsys):
    run, white = tmp_path / "run", np.full((200, 690, 3), 255, np.uint8)
    title, english = word(drawing(1), "XOXO", 230), word(drawing(1), "TITLE", 230)
    raw = tmp_path / "raw"
    for d in (raw / "ch1", run / "out" / "ch1"):
        d.mkdir(parents=True)
    Image.fromarray(np.vstack([white, title, drawing(2)])).save(raw / "ch1" / "0001.png")
    Image.fromarray(np.vstack([white, english, drawing(2)])).save(run / "out" / "ch1" / "0001.png")
    (run / "queue.json").write_text(json.dumps([{"id": "g1", "chapter": "ch1", "status": "done", "pages": [str(raw / "ch1" / "0001.png")], "folders": ["p001"]}]))
    page = tmp_path / "p007"
    page.mkdir()
    here = np.vstack([drawing(3, 300), title, white])
    Image.fromarray(here).save(tmp_path / "x.jpg", quality=92)                   # compressed another time, as a site does
    Image.open(tmp_path / "x.jpg").save(page / "source.png")
    other = tmp_path / "p008"
    other.mkdir()
    Image.fromarray(np.vstack([drawing(5, 300), drawing(6)])).save(other / "source.png")
    said = again.note(str(page), str(run))
    hit = json.loads((page / "work" / "again.json").read_text())
    assert len(said) == len(hit) == 1 and hit[0]["at"] - hit[0]["rows"][0] == 200 - 300
    assert abs(hit[0]["rows"][0] - 300) <= 6 and abs(hit[0]["rows"][1] - 720) <= 210
    assert again.note(str(other), str(run)) == []
    src = np.asarray(Image.open(page / "source.png"))
    out, m = again.lay(src, hit[0])
    assert np.abs(out[300:720].astype(int) - np.vstack([english])).max(axis=2).mean() < 6 and (out[~m] == src[~m]).all() and m[:290].sum() == 0


def test_a_page_gone_over_again_does_not_find_itself(tmp_path):
    p = tmp_path / "a.png"
    Image.fromarray(drawing(1)).save(p)
    (tmp_path / "out" / "ch1").mkdir(parents=True)
    Image.fromarray(word(drawing(1), "HI", 200)).save(tmp_path / "out" / "ch1" / "a.png")
    (tmp_path / "queue.json").write_text(json.dumps([{"id": "g1", "chapter": "ch1", "status": "done", "pages": [str(p)], "folders": ["p001"]}]))
    assert again.finished(str(tmp_path), str(tmp_path / "groups" / "g1" / "p001")) == []
    assert len(again.finished(str(tmp_path), str(tmp_path / "groups" / "g2" / "p001"))) == 1


def test_the_black_between_panels_is_no_repeat():
    black = np.zeros((500, 690, 3), np.uint8)
    a, b = np.vstack([drawing(8), black]), np.vstack([drawing(9), black])
    assert again.stretches(a, b, again.small(a), again.small(b)) == []
