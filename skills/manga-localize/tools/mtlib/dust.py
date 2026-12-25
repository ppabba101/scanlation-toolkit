"""Grey dust left by an inpaint on plain white paper: found by comparing with the source, and wiped to white. No model."""
import cv2
import numpy as np


def _pieces(ink: np.ndarray, side: int):
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    small = np.maximum(st[:, 2], st[:, 3]) <= side
    small[0] = False
    return n, lab, st, small


def dust_mask(src: np.ndarray, fin: np.ndarray) -> np.ndarray:
    """True on specks that are new in `fin` and lie where the source paper is clean white.

    Guards against touching drawing or lettering: a speck is a separate piece, pale all over or only a few pixels (a full stop, the
    dot of a "!" or an "i" is solid black and larger: never taken); it is absent from the source; and the source has no tone there."""
    s, f = (cv2.cvtColor(x, cv2.COLOR_RGB2GRAY) if x.ndim == 3 else x for x in (src, fin))
    u = f.shape[1] / 1600
    side = max(5, round(9 * u))
    n, lab, st, small = _pieces(f < 252, side)
    low = np.full(n, 255, np.float64)
    np.minimum.at(low, lab.ravel(), f.ravel())
    area = st[:, cv2.CC_STAT_AREA]
    pale = (small & (low > 110)) | (low > 190)
    pale[0] = False
    # a few solid pixels: dust only inside a cloud of pale specks, else it may be the stop of very small print
    tiny = small & (area <= 9 * u * u) & ~pale
    k = int(41 * u) | 1
    cloud = cv2.boxFilter(pale[lab].astype(np.float32), -1, (k, k), normalize=False) > 14 * u * u
    lone = np.unique(lab[tiny[lab] & ~cloud])
    take = pale | tiny
    take[lone] = False
    new = take[lab] & (np.abs(s.astype(np.int16) - f) > 3)      # lighter counts too: under erased ink the source was black
    # source tone is made of small pieces; the erased Japanese and drawn lines are large ones
    _, lab2, _, sm2 = _pieces(s < 235, side)
    ink = s < 235
    # crumbs beside a pen stroke are its ragged edge, not tone
    dot = sm2[lab2] & (cv2.distanceTransform((~(ink & ~sm2[lab2])).astype(np.uint8), cv2.DIST_L2, 5) > 6 * u)
    # The ground the lettering covered, hollow insides and all: nothing in it says what the paper was. (The white inside a hollow
    # Japanese letter once passed for open paper, and the tone rebuilt there was wiped.)
    hull = _covered(s, f, u)
    out = ~hull
    # tone, hatching or any other fine ink outside it; every covered pixel takes the answer of the nearest uncovered place
    fine = (dot | (ink & ~cv2.erode(ink.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool) & sm2[lab2])) & out
    k = int(61 * u) | 1
    share = cv2.boxFilter(fine.astype(np.float32), -1, (k, k)) / np.maximum(cv2.boxFilter(out.astype(np.float32), -1, (k, k)), 1e-3)
    white = cv2.boxFilter(((s > 245) & out).astype(np.float32), -1, (k, k)) / np.maximum(cv2.boxFilter(out.astype(np.float32), -1, (k, k)), 1e-3)
    paper = (share < 0.002) & (white > 0.75)
    if hull.any() and out.any():
        _, near = cv2.distanceTransformWithLabels(hull.astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        ys, xs = np.nonzero(out)
        val = np.zeros(int(near.max()) + 1, bool)
        val[near[ys, xs]] = paper[ys, xs]
        paper = np.where(hull, val[near], paper)
        # and tone on ANY side within reach keeps the speck: which ground went on under the letters is then a guess
        reach = int(90 * u) | 1
        paper &= cv2.boxFilter(fine.astype(np.float32), -1, (reach, reach), normalize=False) < 30 * u * u
    m = new & paper
    # A rebuilt tone is far denser than dust, and a hole bitten in one is worse than dust left standing: dense places stay, and a
    # place stays whole unless nearly all its specks go.
    small_dark = np.where(small[lab] | pale[lab], 255.0 - f, 0).astype(np.float32) / 255
    k = int(45 * u) | 1
    all_ = cv2.boxFilter(small_dark, -1, (k, k))
    for _ in range(4):
        gone = cv2.boxFilter(small_dark * m, -1, (k, k))
        keep = m & ((all_ > 0.06) | (gone < 0.7 * all_))
        if not keep.any():
            break
        m &= ~keep
    return m


def false_tone(src: np.ndarray, fin: np.ndarray) -> np.ndarray:
    """Specks of tone made up on white paper, however dense and however near real tone. For places that a reader has called dirty: call it inside
    their boxes only. Asks the source at the very spot: open white there, without a dot or a line within reach, and the speck is false. Under a
    Japanese stroke, or in the white of a hollow one, the source cannot say; there the nearest open place answers."""
    s, f = (cv2.cvtColor(x, cv2.COLOR_RGB2GRAY) if x.ndim == 3 else x for x in (src, fin))
    u = f.shape[1] / 1600
    ink = s < 200
    gone = ink & (f > 200) | (ink & (cv2.blur(np.abs(s.astype(np.float32) - f), (5, 5)) > 90))
    # white patches of the source whose rim has mostly vanished: the inside of a hollow letter
    n, lab, st, _ = cv2.connectedComponentsWithStats((~ink).astype(np.uint8), connectivity=4)
    ring = cv2.dilate(lab.astype(np.float32), np.ones((3, 3), np.uint8)).astype(np.int32)
    rim = np.bincount(ring[ink], minlength=n).astype(np.float64)
    lost = np.bincount(ring[ink & gone], minlength=n)
    hollow = (lost > 0.6 * np.maximum(rim, 1)) & (st[:, cv2.CC_STAT_AREA] < 0.03 * s.size)
    hollow[0] = False
    big, lab2, _, small2 = _pieces(ink, max(5, round(9 * u)))
    under = cv2.dilate((hollow[lab] | (gone & ~small2[lab2])).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    r = int(8 * u) | 1
    open_white = cv2.erode(((s > 235) | under).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r, r))).astype(bool) & ~under
    if under.any() and (~under).any():
        _, near = cv2.distanceTransformWithLabels(under.astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
        # the answer of the ground just outside, a little way off the rim: mostly open white or not
        k = int(31 * u) | 1
        off = (~under).astype(np.float32)
        lean = cv2.boxFilter(open_white.astype(np.float32), -1, (k, k)) / np.maximum(cv2.boxFilter(off, -1, (k, k)), 1e-3) > 0.6
        ys, xs = np.nonzero(~under)
        val = np.zeros(int(near.max()) + 1, bool)
        val[near[ys, xs]] = lean[ys, xs]
        open_white = np.where(under, val[near], open_white)
    # at 250 a near-white haze joins the dots into one large piece
    n, lab, st, small = _pieces(f < 190, max(6, round(12 * u)))
    white = np.bincount(lab.ravel(), open_white.ravel(), n) / np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    take = small & (white > 0.7)
    # Solid black is never made-up haze: it is a full stop, the "..." of a line, or the dots of a letter that was filled like the Japanese one
    # (all three were wiped once). A few black pixels are allowed only where pale specks crowd round.
    dark = np.bincount(lab.ravel(), (f < 90).ravel(), n)
    pale = np.bincount(lab.ravel(), ((f >= 90) & (f < 190)).ravel(), n)
    take &= (dark < 3 * u * u) | ((dark < 7 * u * u) & (pale > 2 * dark))
    m = take[lab]
    stays = cv2.dilate(((f < 190) & ~m).astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)     # with the soft rim of what stays
    return (m | ((f < 254) & open_white)) & ~stays | m


def _covered(s: np.ndarray, f: np.ndarray, u: float) -> np.ndarray:
    """Everything the erased Japanese and the new English cover, with the space inside and between their strokes."""
    k = int(41 * u) | 1
    d = cv2.morphologyEx((cv2.absdiff(s, f) > 60).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    d = cv2.morphologyEx(cv2.copyMakeBorder(d, k, k, k, k, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    shapes, _ = cv2.findContours(d, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(d, shapes, -1, 1, cv2.FILLED)
    return cv2.dilate(d, np.ones((9, 9), np.uint8))[k:-k, k:-k].astype(bool)


def visible(fin: np.ndarray, mask: np.ndarray) -> int:
    """Dust a reader could see: the pale ring round a typeset letter (lighter than 225) does not count."""
    g = cv2.cvtColor(fin, cv2.COLOR_RGB2GRAY) if fin.ndim == 3 else fin
    return int((mask & (g < 225)).sum())


def clean(src: np.ndarray, fin: np.ndarray) -> tuple[np.ndarray, int]:
    m = dust_mask(src, fin)
    out = fin.copy()
    out[m] = 255
    return out, int(m.sum())
