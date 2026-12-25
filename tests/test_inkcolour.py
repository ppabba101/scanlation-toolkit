"""The colour of drawn lettering: measured on the source, given to the English (mtlib/inkcolour.py). All pictures are made here."""
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools"))
from mtlib import inkcolour  # noqa: E402


def word(rim=(255, 255, 255), ink=(0, 0, 0), ground=(60, 50, 70), text="GRIN", fade=None):
    page = np.full((240, 460, 3), ground, np.uint8); m = np.zeros((240, 460), np.uint8)
    body = np.zeros_like(m); cv2.putText(body, text, (40, 160), cv2.FONT_HERSHEY_SIMPLEX, 4, 255, 14, cv2.LINE_AA)
    m = cv2.dilate(body, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
    colour = np.full(page.shape, ink, np.float32)
    if fade:
        colour += np.linspace(0, 1, 460)[None, :, None] * (np.array(fade, np.float32) - np.array(ink, np.float32))
    a, b = m[..., None] / 255.0, body[..., None] / 255.0
    page = page * (1 - a) + np.array(rim, np.float32) * a
    return (page * (1 - b) + colour * b).round().astype(np.uint8), m > 127


def test_a_cream_rim_is_told_from_a_white_one_and_shifted():
    src, m = word(); page, _ = word(rim=(200, 190, 178)); want, have = inkcolour.measure(src, m), inkcolour.measure(page, m)
    assert min(want["light"]) > 250 and inkcolour.off(want, have) == ["light"] and "pure white" in inkcolour.words(want)
    out = inkcolour.shift(page, m, want, have)
    assert inkcolour.off(want, inkcolour.measure(out, m)) == []
    far = cv2.dilate(m.astype(np.uint8), np.ones((11, 11), np.uint8)) == 0
    assert (out[far] == page[far]).all(), "nothing outside the letters changes"


def test_the_same_colours_are_no_fault():
    src, m = word()
    page, n = word(rim=(248, 249, 250), ink=(8, 8, 8), text="HAH")
    assert inkcolour.off(inkcolour.measure(src, m), inkcolour.measure(page, n)) == []


def test_ink_that_fades_is_named_and_left_alone():
    src, m = word(ground=(230, 225, 220), ink=(10, 5, 5), fade=(150, 30, 30)); page, _ = word(ground=(230, 225, 220), ink=(70, 10, 14))
    want = inkcolour.measure(src, m)
    assert "fades" in want and inkcolour.off(want, inkcolour.measure(page, m)) == []
    assert "fades" not in inkcolour.measure(page, m)


def test_art_as_dark_as_the_ink_is_not_taken_for_it():
    src, m = word(ground=(3, 3, 5))
    assert "dark" not in inkcolour.measure(src, m) and "light" in inkcolour.measure(src, m)


def test_a_colour_left_off_is_found_on_the_finished_page_with_its_command(tmp_path):
    src, m = word(); page, _ = word(rim=(200, 190, 178)); d = str(tmp_path)
    for n, i in (("source", src), ("final", page), ("m", m.astype(np.uint8) * 255)):
        Image.fromarray(i).save(tmp_path / f"{n}.png")
    of = {k: str(tmp_path / "m.png") for k in ("glyph", "letters")}
    (tmp_path / "s1.style.json").write_text(json.dumps({"faults": ["COLOUR OFF: its lightest parts"], "of": of}))
    got = inkcolour.left_off(d)
    assert len(got) == 1 and "mt recolour" in got[0][3]
    want, have = inkcolour.measure(src, m), inkcolour.measure(page, m)
    Image.fromarray(inkcolour.shift(page, m, want, have)).save(tmp_path / "final.png")
    assert inkcolour.left_off(d) == []
