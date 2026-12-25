"""--composite changed: a glowing word on colour art is taken whole, and the rest of the page stays the page's own."""
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
from mtlib import model  # noqa: E402


def word(art, at, text):
    """A light word with a wide glow."""
    ink = np.zeros(art.shape[:2], np.uint8)
    cv2.putText(ink, text, at, cv2.FONT_HERSHEY_SIMPLEX, 3, 255, 14)
    lay = ink.astype(np.float32) / 255
    glow = np.clip(cv2.GaussianBlur(lay, (0, 0), 6) * 1.5, 0, 1) * 0.6
    out = art * (1 - glow[..., None]) + np.array([60, 200, 255]) * glow[..., None]
    return out * (1 - lay[..., None]) + np.array([240, 250, 255]) * lay[..., None], lay > 0.5


def scene():
    rng = np.random.default_rng(3)
    art = np.zeros((400, 500, 3)) + np.linspace([20, 40, 90], [120, 60, 70], 400)[:, None]
    art += rng.normal(0, 5, (400, 500, 1))                    # grain, as a balloon's
    old, _ = word(art, (60, 160), "AB")
    noise = rng.normal(0, 2, (400, 500, 1))                   # the model redraws everything a little
    new, letters = word(art, (150, 260), "XYZ")
    u8 = lambda a: a.clip(0, 255).round().astype(np.uint8)  # noqa: E731
    return u8(art), u8(old), u8(new + noise + 2), letters


def test_the_word_is_whole_also_past_the_mask_and_the_old_one_is_gone():
    art, page, res, letters = scene()
    mask = np.zeros((400, 500), bool)
    mask[80:270, 40:330] = True                               # rough, and too small for the new word
    out, taken = model.composite_changed(page, page, res, (0, 0, 500, 400), mask)
    assert np.abs(out[letters].astype(int) - res[letters].astype(int)).mean() < 4 and taken[letters].all()
    was = np.abs(page.astype(int) - art.astype(int)).max(2) > 60
    assert np.abs(out[was & ~letters].astype(int) - res[was & ~letters].astype(int)).mean() < 5


def test_art_away_from_the_word_is_not_touched():
    _, page, res, _ = scene()
    mask = np.zeros((400, 500), bool)
    mask[80:300, 40:420] = True
    out, _ = model.composite_changed(page, page, res, (0, 0, 500, 400), mask)
    assert np.array_equal(out[330:], page[330:]) and np.array_equal(out[:50], page[:50])


def test_a_page_already_worked_on_keeps_what_was_done():
    _, page, res, letters = scene()
    onto = page.copy()
    onto[340:390, 20:200] = (255, 255, 255)                   # lettering set earlier
    mask = np.zeros((400, 500), bool)
    mask[80:300, 40:420] = True
    out, _ = model.composite_changed(onto, page, res, (0, 0, 500, 400), mask)
    assert np.array_equal(out[340:390, 20:200], onto[340:390, 20:200])


def test_an_outline_redrawn_half_a_pixel_off_is_left_alone():
    _, page, res, _ = scene()
    for y in range(20, 380):
        x = 440 + y / 20                                      # a thin white line, as a balloon's edge
        for pic, at in ((page, x), (res, x + 0.6)):
            for k in range(int(at) - 1, int(at) + 4):
                c = max(0, 1 - abs(k - at) / 1.6)
                pic[y, k] = (pic[y, k] * (1 - c) + 255 * c).astype(np.uint8)
    mask = np.zeros((400, 500), bool)
    mask[80:300, 40:495] = True
    out, _ = model.composite_changed(page, page, res, (0, 0, 500, 400), mask)
    assert np.array_equal(out[:, 436:], page[:, 436:])


def test_on_bare_paper_no_ghost_of_the_old_word_stays():
    page, was = word(np.full((300, 400, 3), 255.0), (40, 120), "AB")
    dark = np.full((300, 400, 3), 255.0)
    dark[was] = (200, 30, 40)
    page, res = dark.astype(np.uint8), np.full((300, 400, 3), 253, np.uint8)
    res[200:240, 100:300] = (20, 30, 160)                     # what the model drew instead
    mask = np.ones((300, 400), bool)
    out, _ = model.composite_changed(page, page, res, (0, 0, 400, 300), mask)
    assert (out[:190] == 255).all() and out[220, 200, 2] > 150


def test_a_box_is_told_from_a_file_name():
    assert model._is_box("10, 20,30,40") and not model._is_box("work/a,b.png") and not model._is_box("mask.png")


def test_an_even_ground_keeps_its_shade_where_a_word_was_taken_away():
    page = np.full((300, 400, 3), 244.0) + np.random.default_rng(1).normal(0, 1, (300, 400, 1))
    clean = page.copy()
    ink = np.zeros((300, 400), np.uint8)
    cv2.putText(ink, "AB", (120, 190), cv2.FONT_HERSHEY_SIMPLEX, 4, 255, 18)
    page[ink > 0] = (20, 30, 110)
    reply = clean - np.linspace(4, 12, 400)[None, :, None]    # the word is gone, the ground a little darker, more so to the right
    u8 = lambda a: a.clip(0, 255).round().astype(np.uint8)  # noqa: E731
    out, _ = model.composite_changed(u8(page), u8(page), u8(reply), (0, 0, 400, 300), np.ones((300, 400), bool))
    assert np.abs(cv2.GaussianBlur(out.astype(np.float32), (0, 0), 3) - 244).max() < 4


def test_an_effect_laid_over_set_type_covers_it_and_leaves_the_rest_alone():
    from mtlib import over
    plate = np.zeros((300, 400, 3), np.uint8) + np.linspace(120, 220, 300)[:, None, None].astype(np.uint8)
    drawn, lettered, ink, text = plate.copy(), plate.copy(), np.zeros((300, 400), np.uint8), np.zeros((300, 400), np.uint8)
    cv2.putText(ink, "BAM", (40, 180), cv2.FONT_HERSHEY_SIMPLEX, 3, 255, 16)
    cv2.putText(text, "some words here", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 1, 255, 2)
    drawn[ink > 0] = (20, 30, 110)
    lettered[text > 0] = 255
    out, took = over.lay_over(lettered, plate, drawn)
    assert (out[ink > 0] == drawn[ink > 0]).all() and took[ink > 0].all()
    far = ~(cv2.dilate(ink, np.ones((13, 13), np.uint8)) > 0)
    assert (out[far] == lettered[far]).all() and (far & (text > 0)).any()
