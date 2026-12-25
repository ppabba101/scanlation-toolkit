"""What is under the lettering: a smooth ground is carried on, a drawing is left to the network, a caption in white is found on any picture, and printed
lettering that stays keeps its place in the balloon."""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools"))
from mtlib import balloons, ground  # noqa: E402


def letters(shape, text="TITLE", at=(40, 130), size=2.4, thick=9):
    m = np.zeros(shape, np.uint8)
    cv2.putText(m, text, at, cv2.FONT_HERSHEY_SIMPLEX, size, 1, thick)
    return m > 0


def sky(h=220, w=460):
    y, x = np.mgrid[0:h, 0:w]
    return np.stack([90 + 0.6 * y + 0.05 * x, 120 + 0.45 * y, 200 - 0.3 * y + 0.08 * x], 2).round().astype(np.uint8)


def test_a_smooth_ground_comes_back_as_it_was():
    bare = sky(); page = bare.copy(); m = letters(page.shape[:2]); page[m] = (200, 10, 10)
    mask = cv2.dilate(m.astype(np.uint8), np.ones((9, 9))) > 0
    out, left, n = ground.carry_on(page, mask)
    assert n == 1 and not left.any()
    assert np.abs(out.astype(int) - bare).max() <= 4 and (out[~mask] == page[~mask]).all()


def test_a_drawing_is_left_to_the_network():
    page = sky(); cv2.line(page, (0, 60), (459, 170), (20, 20, 20), 3)
    mask = cv2.dilate(letters(page.shape[:2]).astype(np.uint8), np.ones((9, 9))) > 0
    out, left, n = ground.carry_on(page, mask)
    assert n == 0 and (left == mask).all() and (out == page).all()


def test_even_smooth_and_drawn_are_told_apart():
    ring = np.zeros((220, 460), bool); ring[40:160, 30:430] = True
    assert ground.kind(np.full((220, 460, 3), (250, 220, 90), np.uint8), ring) == "even"
    assert ground.kind(sky(), ring) == "smooth"
    assert ground.kind(np.random.default_rng(1).integers(0, 255, (220, 460, 3), dtype=np.uint8), ring) == "drawn"


def test_a_white_caption_is_found_across_light_and_dark():
    page = sky(); page[:, 230:] = (205, 200, 190); page[:, :110] = (25, 25, 60)
    m = letters(page.shape[:2], "CAPTION", (20, 130), 2.0, 5); page[m] = 255
    found = m.copy(); found[:, 230:] = False                         # what the search by ground had found: the half on the dark
    got = balloons.white_letters(page, (15, 80, 330, 140), found)
    assert got is not None and got[m].mean() > 0.95 and got[~m].mean() < 0.02
    assert balloons.white_letters(np.full_like(page, 255), (15, 80, 330, 140), found) is None


def test_printed_lettering_that_stays_keeps_its_place():
    g = np.full((200, 400), 255, np.uint8); inside = np.zeros((200, 400), bool); inside[10:190, 10:390] = True
    text, printed = letters(g.shape, "HALLO", (90, 80), 1.6, 5), letters(g.shape, "hello there", (120, 140), 0.7, 2)
    g[text | printed] = 0
    box = balloons.beside(g, inside, text, np.zeros_like(text), 255, False)
    assert box is not None and abs(box[1] - np.nonzero(printed)[0].min()) <= 2
    room = balloons.room_beside(inside, text, box)
    assert (room & text).sum() == text.sum() and not (room & printed).any()
    assert balloons.beside(g, inside, text, printed, 255, False) is None, "a line that is a region of its own does not count"


def test_a_caption_whose_box_is_wrong_is_found_nearby_and_may_run_to_the_edge_of_its_picture():
    page = np.full((400, 460, 3), 255, np.uint8); page[60:340, 30:430] = sky(280, 400); page[60:340, 200:] = np.where(page[60:340, 200:] > 0, (40, 60, 40), 0)
    m = letters(page.shape[:2], "CAPTION", (80, 300), 1.4, 4); page[m] = 255
    ys, xs = np.nonzero(m); right = (xs.min(), ys.min(), xs.max(), ys.max()); h = ys.max() - ys.min()
    wrong = (int(xs.min()), int(ys.min() - 4 * h), int(xs.max()), int(ys.max() - 4 * h))
    got = balloons.elsewhere(page, wrong, [])
    assert got is not None and got[1] <= right[1] + 1 and got[3] >= right[3]
    room = balloons.caption_room(page, right); rx = np.nonzero(room.any(axis=0))[0]
    assert rx.min() < right[0] - 15 and rx.max() > right[2] + 15 and 30 <= rx.min() and rx.max() <= 430


def _printed(paper=255, noise=0.0):
    """Black letters on even paper with a frame line beside them, saved as a JPEG the way a page on the web is."""
    page = np.full((200, 320, 3), paper, np.uint8)
    if noise:
        page = (page + np.random.default_rng(1).normal(0, noise, page.shape)).clip(0, 255).astype(np.uint8)
    ink = np.zeros(page.shape[:2], np.uint8)
    cv2.putText(ink, "ABC", (90, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, 255, 5, cv2.LINE_AA)
    page[ink > 0] = page[ink > 0] * (1 - ink[ink > 0][:, None] / 255)
    cv2.line(page, (290, 0), (290, 199), (0, 0, 0), 3)
    page = cv2.imdecode(cv2.imencode(".jpg", page, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], cv2.IMREAD_COLOR)
    return page, cv2.dilate(ink, np.ones((7, 7), np.uint8)) > 0


def test_the_grain_a_compressed_picture_has_round_its_letters_goes_with_them():
    page, paint = _printed()
    inside = np.zeros(paint.shape, bool)
    inside[5:195, 5:280] = True
    got = ground.speckle(page, np.array([255.0] * 3), paint, inside)
    clean = page.copy()
    clean[paint | got] = 255
    before = page[inside & ~paint].min(axis=1)
    assert (before < 254).sum() > 100, "the picture has no grain to test with"
    assert (clean[inside].min(axis=1) < 254).sum() < 0.1 * (before < 254).sum()


def test_paper_with_a_grain_of_its_own_and_the_edge_of_a_line_are_left_alone():
    page, paint = _printed(paper=245, noise=3.0)
    assert not ground.speckle(page, np.array([245.0] * 3), paint, np.ones(paint.shape, bool)).any()
    page, paint = _printed()
    got = ground.speckle(page, np.array([255.0] * 3), paint, np.ones(paint.shape, bool))
    assert not got[:, 287:294].any()
