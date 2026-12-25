"""How large the source lettering is, read off the page: columns of vertical text, lines of horizontal text with gaps between the words."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "manga-localize" / "tools"))
from mtlib.style import measure_style, pale  # noqa: E402


def page(boxes, size=(400, 400)):
    """Each character is a hollow square."""
    g = np.full(size, 255, np.uint8)
    for x, y, s in boxes:
        g[y:y + s, x:x + s] = 0
        g[y + 4:y + s - 4, x + 4:x + s - 4] = 255
    return g, np.pad(np.ones((size[0] - 40, size[1] - 40), bool), 20)


def test_words_of_a_horizontal_text_are_not_one_character():
    line = lambda y, words: [(60 + 30 * i, y, 26) for i, c in enumerate(words) if c != " "]          # noqa: E731
    touching = lambda y, words: [(60 + 26 * i, y, 26) for i, c in enumerate(words) if c != " "]      # noqa: E731
    for make in (line, touching):
        assert 24 <= measure_style(*page(make(100, "ab cdef gh") + make(140, "abcd ef")))["glyph"] <= 28


def test_vertical_columns_keep_their_width_even_with_gaps():
    column = lambda x, n: [(x, 60 + 32 * i, 26) for i in range(n)]                                  # noqa: E731
    assert measure_style(*page(column(200, 8) + column(160, 5)))["glyph"] == 26
    dots = [(170, 60 + 14 * i, 9) for i in range(6)] + [(160, 160, 26), (160, 200, 26)]
    assert measure_style(*page(dots))["glyph"] == 26


def test_white_letters_in_a_dark_rim_are_measured_by_their_face():
    """Over a drawing of middle tone the rims of neighbours run together; the face says how large and how heavy a letter is."""
    import cv2
    g = np.full((300, 400), 140, np.uint8); m = np.zeros_like(g)
    at = [(60 + 34 * i, 100) for i in range(7)]
    for col, grow in ((20, 5), (250, 0)):
        for x, y in at:
            cv2.rectangle(g, (x + 3, y + 3), (x + 23, y + 23), col, 5 + 2 * grow); cv2.rectangle(m, (x + 3, y + 3), (x + 23, y + 23), 255, 17)
    st = measure_style(g, m > 0)
    assert st["light_on_dark"] and 24 <= st["glyph"] <= 29 and 4 <= st["stroke"] <= 7, st


def test_the_number_of_characters_bounds_their_size():
    """Two slanted lines without a gap between them measured as one character of 80 px."""
    import cv2
    flat = np.zeros((300, 300), np.uint8)
    for row, n in ((0, 5), (1, 6)):
        for i in range(n):
            cv2.rectangle(flat, (70 + 27 * i, 110 + 32 * row), (90 + 27 * i, 132 + 32 * row), 255, 4)
    turned = cv2.warpAffine(flat, cv2.getRotationMatrix2D((150, 150), 28, 1), (300, 300))
    g = 255 - turned; m = cv2.dilate(turned, np.ones((5, 5), np.uint8)) > 60
    cv2.line(g, (90, 100), (190, 190), 0, 4)                     # a stroke that ties the two lines together
    m |= g < 100
    plain = measure_style(g, m)["glyph"]
    assert plain > 60
    assert 20 <= measure_style(g, m, "수강신청을가야지하는데")["glyph"] <= 36
    assert measure_style(g, m, "Go there now")["glyph"] == plain               # Latin letters are of many widths: nothing is said about them


def test_english_much_thinner_than_the_original_is_named_with_a_weight_that_mends_it(tmp_path):
    """A line in a regular face where the original was plainly bolder."""
    import json
    import subprocess
    from PIL import Image
    g, m = page([(60 + 44 * i, 100, 36) for i in range(6)])
    for x in range(6):                                                     # strokes of 8 px instead of 4
        g[100:136, 60 + 44 * x:96 + 44 * x] = 0
        g[108:128, 68 + 44 * x:88 + 44 * x] = 255
    Image.fromarray(np.dstack([g] * 3)).save(tmp_path / "source.png")
    Image.fromarray((m * 255).astype(np.uint8)).save(tmp_path / "m.png")
    Image.new("RGB", (400, 400), "white").save(tmp_path / "plate.png")
    tools = Path(__file__).resolve().parents[1] / "skills" / "manga-localize" / "tools" / "mt.py"

    def letter(**more):
        region = {"id": "b1", "text": "I demand it.", "font": "SourceSerif4-Regular.ttf", "caps": False, "shape": {"box": [40, 60, 360, 180]}, "like": "m.png", "max_size": 44, **more}
        (tmp_path / "job.json").write_text(json.dumps({"source": "source.png", "regions": [region]}))
        r = subprocess.run([sys.executable, str(tools), "letter", str(tmp_path / "plate.png"), "--job", str(tmp_path / "job.json"), "--out", str(tmp_path / "o.png")],
                           capture_output=True, text=True, cwd=tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout, json.load(open(tmp_path / "o.png.letter.json"))["regions"][0]

    said, row = letter()
    assert "may look pale" in said and row["pale"] > 0 and row["stroke_px"] < 0.78 * row["src_stroke_px"]
    said, row = letter(weight=row["pale"])
    assert "may look pale" not in said and row["pale"] == 0


def test_a_rim_measured_as_letters_is_no_reason_to_call_the_english_pale():
    like = {"stroke": 8.0, "t_vertical": 8.0, "light_on_dark": True}
    assert pale(like, 4.0, True) > 0 and pale(like, 4.0, False) == 0 and pale({**like, "rimmed": True}, 4.0, True) == 0 and pale(like, 7.0) == 0
