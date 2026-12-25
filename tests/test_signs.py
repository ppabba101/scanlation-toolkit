"""Lettering on drawn boards: hollow letters, ink lifted off a board, and a line that runs with the board's edges."""
import pathlib
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "skills" / "manga-localize" / "tools"))
from mtlib import inked, surface  # noqa: E402


def board(slant_top=-12.0, slant_bottom=-9.0):
    """A pale board with a drawn frame that narrows to the right, and a line of blocks on it standing for the source's characters."""
    im = np.full((300, 500, 3), 150, np.uint8)
    at = lambda y, d, x: y + np.tan(np.radians(d)) * (x - 60)
    q = np.array([[60, 130], [440, at(130, slant_top, 440)], [440, at(230, slant_bottom, 440)], [60, 230]])
    cv2.fillPoly(im, [q.round().astype(np.int32)], (240, 240, 240)); cv2.polylines(im, [q.round().astype(np.int32)], True, (20, 20, 20), 2, cv2.LINE_AA)
    mask = np.zeros(im.shape[:2], np.uint8)
    for x in range(90, 400, 44):
        lo, hi = at(130, slant_top, x + 14), at(230, slant_bottom, x + 14)
        a, b = int(lo + 0.35 * (hi - lo)), int(lo + 0.7 * (hi - lo))
        cv2.rectangle(im, (x, a), (x + 28, b), (90, 90, 90), 5); cv2.rectangle(mask, (x - 4, a - 4), (x + 32, b + 4), 1, -1)
    return im, mask > 0


def test_a_line_runs_with_the_boards_edges_not_with_the_corners_given():
    im, mask = board()
    wrong = [[86, 150], [402, 60], [402, 110], [86, 200]]                    # one slope for both sides, too steep
    q = surface.on_board(im.astype(np.float32).mean(axis=2), mask, inked.ink_in(im, mask)[0], wrong)
    assert q is not None
    top, bottom = surface.levels(q)
    assert 9.3 < bottom < 10.5 < top < 12.2                                          # between the board's 9 and 12, the foot nearer its lower edge


def test_corners_stay_where_the_board_has_no_edges_or_the_sign_is_half_hidden():
    im, mask = board()
    q = [[86, 150], [402, 60], [402, 110], [86, 200]]
    bare = np.full_like(im, 240); bare[mask] = im[mask]
    assert surface.on_board(bare.astype(np.float32).mean(axis=2), mask, inked.ink_in(bare, mask)[0], q) is None
    part = mask.copy(); part[:, 220:] = False
    assert surface.on_board(im.astype(np.float32).mean(axis=2), part, inked.ink_in(im, part)[0], q) is None


def test_hollow_letters_leave_the_board_bare_inside():
    glyph = np.zeros((120, 200), bool); glyph[20:100, 40:160] = True
    a = inked.line(glyph, 6, rough=0.5)
    assert a[60, 100] == 0 and a[5, 5] == 0
    assert 0.6 < a.sum() / (6 * 2 * (80 + 120)) < 1.5


def test_only_the_ink_is_lifted_and_a_line_running_on_stays():
    rng = np.random.default_rng(0)
    im = np.clip(180 + rng.normal(0, 3, (160, 320, 1)) + np.linspace(-20, 20, 320)[None, :, None], 0, 255).repeat(3, 2).astype(np.uint8)
    clean = im.copy()
    cv2.line(im, (0, 112), (319, 112), (10, 10, 10), 2)
    for x in (70, 130, 190):
        cv2.rectangle(im, (x, 50), (x + 36, 100), (10, 10, 10), 2)
    mask = np.zeros((160, 320), bool); mask[44:116, 62:236] = True
    out, took = inked.lift(im, mask)
    assert np.abs(out[46:104, 64:234].astype(int) - clean[46:104, 64:234]).max() < 40        # the letters are gone, no patch
    assert (out[112, 70:230].mean(axis=1) < 80).mean() > 0.9                                # the drawn line still runs
    assert took.sum() < 0.35 * mask.sum()


def test_ink_left_standing_is_named():
    im = np.full((100, 200, 3), 200, np.uint8); cv2.rectangle(im, (20, 30), (26, 60), (0, 0, 0), -1); cv2.rectangle(im, (80, 30), (110, 60), (0, 0, 0), 3)
    page = im.copy(); page[25:66, 74:118] = 200
    place = np.zeros((100, 200), bool); place[20:70, 10:190] = True
    assert inked.standing(im, page, place, 30) == [[20, 30, 27, 61]]
    page[25:66, 15:30] = 200
    assert inked.standing(im, page, place, 30) == []


def test_letters_go_behind_what_stands_in_front():
    layer = Image.new("RGBA", (100, 60), (0, 0, 0, 255))
    a = np.array(surface.clipped(layer, [10, 5, 50, 40], (60, 100)))[..., 3]
    assert a[20, 30] == 255 and a[20, 70] == 0 and a[50, 30] == 0


def test_the_boards_edge_and_what_lies_past_it_stay_on_a_picture_that_is_mostly_black():
    im = np.full((220, 420, 3), 12, np.uint8)
    cv2.fillPoly(im, [np.array([[20, 60], [400, 60], [400, 170], [20, 170]])], (120, 130, 150))
    cv2.line(im, (20, 78), (399, 78), (10, 10, 10), 2); cv2.line(im, (20, 142), (399, 142), (10, 10, 10), 2)      # the board's two edges
    for y in range(148, 170, 6):
        cv2.line(im, (20, y), (110, y), (10, 10, 10), 1)                                                          # a shutter below it
    cv2.line(im, (30, 142), (30, 169), (10, 10, 10), 2)                                                           # the shutter's side
    for x in range(60, 360, 50):
        cv2.rectangle(im, (x, 92), (x + 32, 128), (10, 10, 10), 2)
    mask = np.zeros((220, 420), bool); mask[86:134, 52:352] = True; mask[134:156, 52:150] = True                                               # too low at the left: there it covers the lower edge and part of the shutter
    out, _ = inked.lift(im, mask)
    assert (out[142, 60:350].mean(axis=1) < 60).mean() > 0.95 and (out[148, 54:108].mean(axis=1) < 60).mean() > 0.9
    assert out[92:129, 58:360].mean(axis=2).min() > 70                                                            # and the letters are gone


def test_the_lean_is_measured_at_each_end():
    im = np.full((160, 460), 220, np.uint8); mask = np.zeros(im.shape, bool)
    for x in range(40, 420, 38):
        lean = -10 + 30 * (x - 40) / 380
        d = np.tan(np.radians(lean)) * 25
        cv2.line(im, (int(x + d), 55), (int(x - d), 105), 20, 4, cv2.LINE_AA); cv2.line(im, (int(x - d), 105), (int(x - d) + 14, 105), 20, 4, cv2.LINE_AA)
    mask[48:112, 25:445] = True
    left, right = surface.uprights(im.astype(np.float32), mask, [[25, 48], [445, 48], [445, 112], [25, 112]])
    assert abs(left + 10) < 5 and abs(right - 20) < 5


def test_an_end_that_runs_past_the_sources_text_is_cut_and_a_good_one_left():
    ink = np.zeros((100, 400), bool); ink[40:60, 60:340:3] = True
    q = surface.reach([[30, 35], [342, 35], [342, 65], [30, 65]], ink)
    assert 54 < q[0][0] < 61 and abs(q[1][0] - 342) < 0.5
