"""Signs whose letters the artist filled with dots inside an outline: the English gets the same print, and an even tone is not taken for one."""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

TOOLS = Path(__file__).resolve().parents[1] / "skills" / "manga-localize" / "tools"
sys.path.insert(0, str(TOOLS))
from mtlib import tone  # noqa: E402


def sheet(kind="dots"):
    """(source, cleaned page, where to look): two block characters, 26 px thick, with a drawn outline."""
    clean = np.full((260, 420, 3), 255, np.uint8)
    m = np.zeros((260, 420), np.uint8)
    for x in (60, 220):
        for a, b in (((x, 60), (x + 120, 86)), ((x, 170), (x + 120, 196)), ((x + 47, 60), (x + 73, 196))):
            cv2.rectangle(m, a, b, 1, -1)
    y, x = np.mgrid[:260, :420]
    if kind == "dots":
        fill = np.where(((x + y) % 5 < 2) & ((x - y) % 5 < 3), 0, 255)
    elif kind == "grain":
        fill = 150 + np.random.default_rng(3).normal(0, 9, m.shape)
    else:
        fill = np.linspace(20, 235, 420)[None].repeat(260, 0)              # shaded from one end to the other
    src = clean.copy()
    src[m > 0] = np.clip(fill, 0, 255).astype(np.uint8)[m > 0][:, None]
    rim = m - cv2.erode(m, np.ones((5, 5), np.uint8))
    src[rim > 0] = 10
    return src, clean, np.ones((260, 420), np.uint8)


def test_dots_are_a_print_and_an_even_tone_is_not():
    src, clean, like = sheet("dots")
    inside, wide, edge = tone.body(src, clean, like)
    assert tone.toned(src, inside) and 1 <= wide <= 4 and edge is not None and max(edge) < 40
    for kind in ("grain", "shade"):
        s, c, k = sheet(kind)
        got = tone.body(s, c, k)
        assert got is None or not tone.toned(s, got[0]), kind


def test_the_sewn_print_is_as_dark_and_as_fine_as_the_old_one():
    src, clean, like = sheet("dots")
    inside, _, _ = tone.body(src, clean, like)
    want = np.zeros(like.shape, bool)
    want[70:190, 100:320] = True
    new = tone.sewn(src, inside, want)[want].mean(1)
    old = src[inside].mean(1)
    assert abs(new.mean() - old.mean()) < 14 and abs(new.std() - old.std()) < 14


def test_letter_fills_a_sign_with_it_and_keeps_the_outline(tmp_path):
    src, clean, _ = sheet("dots")
    cv2.imwrite(str(tmp_path / "source.png"), src)
    cv2.imwrite(str(tmp_path / "plate.png"), clean)
    region = {"id": "s1", "ja": "x", "text": "EVE", "font": "heavy-condensed", "stretch": True, "min_size": 8, "quad": [[50, 50], [350, 50], [350, 206], [50, 206]]}

    def go(**more):
        (tmp_path / "job.json").write_text(json.dumps({"source": "source.png", "regions": [{**region, **more}]}))
        r = subprocess.run([sys.executable, str(TOOLS / "mt.py"), "letter", "plate.png", "--job", "job.json", "--out", "final.png"], cwd=tmp_path, capture_output=True, text=True)
        return r.stdout + r.stderr, cv2.imread(str(tmp_path / "final.png"), 0)

    said, im = go()
    assert "filled with the print" in said, said
    ink = im[60:196, 60:340]
    assert (ink < 60).mean() > 0.1 and (ink > 230).mean() > 0.2 and ((ink > 60) & (ink < 200)).mean() < 0.35     # dots, not a grey
    for grey in ("#5a5a5a", "#404040"):                      # any plain grey was picked to look like the dots
        assert "filled with the print" in go(fill=grey)[0], grey
    for own in ("#111111", "#a02020"):                       # black and a real colour are a decision
        assert "filled with the print" not in go(fill=own)[0], own
    said, im = go(printed=False, fill="#999999")
    assert "filled with the print" not in said
