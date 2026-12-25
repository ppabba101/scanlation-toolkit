"""Lines of one handwritten text keep one size (mtlib/evensize.py one_hand)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools"))
from mtlib import evensize  # noqa: E402


def line(i, size, y, x=100, w=300, **k):
    return {"id": f"b{i}", "status": "set", "mode": "fit", "role": "hand", "style": "letter-hand", "size": size, "ink_bbox": [x, y, x + w, y + 20], **k}


def test_a_line_shrunk_to_fit_is_named():
    page = [line(1, 22, 100), line(2, 17, 130), line(3, 22, 170), line(4, 22, 230)]
    assert evensize.one_hand(page) == [("b2", 17, 22.0)]


def test_an_even_letter_and_scattered_asides_are_left_alone():
    assert evensize.one_hand([line(i, 21 + i % 2, 100 + 30 * i) for i in range(5)]) == []
    assert evensize.one_hand([line(1, 22, 100), line(2, 14, 900), line(3, 22, 1700)]) == []


def test_speech_is_not_looked_at():
    assert evensize.one_hand([line(i, s, 100 + 30 * i, role="dialogue") for i, s in enumerate((22, 14, 22, 22))]) == []


def test_a_forum_posts_shrunken_line_is_named_and_a_subtitle_is_not():
    def page(sizes):
        job = {"regions": [{"id": f"g{i}", "style": "screen-text", "fill": "#333333"} for i in range(len(sizes))]}
        return job, [{"id": f"g{i}", "status": "set", "mode": "place", "size": s, "ink_bbox": [100, 100 + 27 * i, 300, 113 + 27 * i]} for i, s in enumerate(sizes)]
    assert evensize.listed(*page([14, 14, 13, 14])) == [("g2", 13, 14.0)]
    assert evensize.listed(*page([61, 61, 61, 19])) == []
    job, report = page([14, 14, 13, 14])
    job["regions"][2]["style"] = "screen-heading"
    assert evensize.listed(job, report) == [], "another style is another text"
