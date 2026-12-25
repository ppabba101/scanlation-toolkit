"""Lettering smeared by speed: measured on the source, given to the English (mtlib/motion.py)."""
import os
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools"))
from mtlib import finish, motion  # noqa: E402


def word(text="KRSO", ground=255, ink=(230, 20, 140)):
    plate = np.full((360, 760, 3), ground, np.uint8); page = plate.copy()
    cv2.putText(page, text, (60, 260), cv2.FONT_HERSHEY_SIMPLEX, 7, ink, 26, cv2.LINE_AA)
    return page, plate, np.abs(page.astype(int) - plate).max(axis=2) > 40


def test_direction_and_length_are_read_off_the_letters():
    page, plate, m = word()
    for angle, length in ((0, 14), (90, 18), (45, 16)):
        q = motion.measure(motion.apply(page, plate, m, angle, length), m)
        off = abs((q["angle"] - angle + 90) % 180 - 90)
        assert off <= 15 and abs(q["length"] - length) < 0.35 * length and q["sure"] > 0.75, (angle, length, q)


def test_sharp_letters_are_not_called_smeared():
    page, _, m = word()
    assert not motion.smeared(motion.measure(page, m), 180)


def test_a_loose_mask_does_not_invent_a_smear():
    page, _, m = word()
    loose = cv2.dilate(m.astype(np.uint8), np.ones((61, 61), np.uint8)) > 0
    assert not motion.smeared(motion.measure(page, loose), 180)


def test_only_the_letters_change():
    page, plate, m = word(ground=180)
    page[20:40, 20:40] = plate[20:40, 20:40] = 7
    out = motion.apply(page, plate, m, 90, 16)
    far = ~(cv2.dilate(m.astype(np.uint8), np.ones((61, 61), np.uint8)) > 0)
    assert (out[far] == page[far]).all() and (out != page).any()


def test_what_the_english_has_already_is_not_added_again():
    want = {"angle": 90, "length": 20.0, "sure": 0.9}
    assert motion.missing(want, {"angle": 90, "length": 19.0, "sure": 0.9}) < 8
    assert motion.missing(want, {"angle": 0, "length": 19.0, "sure": 0.9}) > 19


def test_type_can_be_smeared():
    layer = Image.new("RGBA", (120, 120), (0, 0, 0, 0)); layer.paste((0, 0, 0, 255), (50, 40, 70, 80))
    r = {"fill": "#000", "motion": {"angle": 90, "length": 20}}
    assert finish.wanted(r)
    top, low = finish.finish(layer, (0, 0), (120, 120), r, 1.0, lambda c: (0, 0, 0))
    a = np.array(top)[..., 3]
    assert low is None and 20 < a[34, 60] < 235 and a[60, 60] > 250 and a[60, 45] < 5


def test_a_smear_left_out_is_found_on_the_finished_page(tmp_path):
    import json
    page, plate, m = word()
    (tmp_path / "work").mkdir(); (tmp_path / "masks").mkdir()
    Image.fromarray(motion.apply(page, plate, m, 90, 18)).save(tmp_path / "source.png")
    Image.fromarray(page).save(tmp_path / "final.png")
    Image.fromarray(m.astype(np.uint8) * 255).save(tmp_path / "masks" / "s1.png")
    of = {k: str(tmp_path / "masks" / "s1.png") for k in ("glyph", "letters")}
    (tmp_path / "work" / "s1.style.json").write_text(json.dumps({"faults": ["SHARPER than the source"], "of": of}))
    found = motion.left_sharp(str(tmp_path))
    assert len(found) == 1 and "mt blur" in found[0][3]
    Image.fromarray(motion.apply(page, plate, m, 90, 18)).save(tmp_path / "final.png")
    assert motion.left_sharp(str(tmp_path)) == []


def test_a_prompt_that_asks_for_blur_is_told_so():
    from mtlib.model import asks_for_blur
    assert asks_for_blur("teal with dark outlines and the existing blue motion blur")
    assert not asks_for_blur("crisp clean edges and no motion blur at all")
    assert not asks_for_blur("Do not change the blurred dark green trees")
