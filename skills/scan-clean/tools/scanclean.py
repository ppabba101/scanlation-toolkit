#!/usr/bin/env python3
"""scanclean — clean scanned manga pages: black-and-white and colour.

  scanclean.py survey IN_DIR [--out survey.json]         classify every page and measure it; changes nothing
  scanclean.py clean  IN_DIR OUT_DIR [--only GLOB ...]   write cleaned PNGs to OUT_DIR, same folder layout
  scanclean.py sheet  BEFORE AFTER --out sheet.png [--box x0,y0,x1,y1] [--zoom 2]   before/after for a look
  scanclean.py models [--fetch]                          the upscaling networks: what is there, download the rest

The originals are never modified. Needs numpy, opencv-python-headless and pillow; upscaling (--scale 2) also needs
torch and spandrel: pip install -e ".[scanclean]" from the repository root.

What a page gets
  bw      grey from the red and green channels (the blue channel carries the paper's yellow and most of the
          compression noise); paper flattened to an even white; ink taken to black; isolated specks removed;
          deskewed when the panel borders say the page is turned.
  colour  paper cast neutralised from the page's own bare paper; compression and screen noise smoothed where the
          picture is flat, edges kept; white and black points set; deskewed like bw.
  blank   (almost nothing printed) treated as bw with the gentlest settings.
"""
from __future__ import annotations

import argparse
import fnmatch
import glob
import json
import os
import sys

_here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "manga-localize", "tools")
if os.path.exists(os.path.join(_here, "findpython.py")):                    # this skill may also be used alone
    sys.path.insert(0, _here)
    import findpython  # noqa: E402
    findpython.need()

import cv2
import numpy as np
from PIL import Image

EXTS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp")


# ---------------------------------------------------------------- reading and measuring

def read_rgb(path: str) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


def paper_colour(rgb: np.ndarray) -> np.ndarray:
    """Colour of bare paper: the median colour of the brightest fifth of the page."""
    g = rgb.astype(np.float32).mean(2)
    bright = g >= np.percentile(g, 80)
    return np.array([np.median(rgb[..., c][bright]) for c in range(3)], np.float32)


def paper_reference(files: list[str], n: int = 40) -> list[float]:
    """The normal paper colour of a VOLUME: the median, over a spread of its pages, of each page's paper colour.

    One page cannot tell yellowed paper from a background printed in tan: both are "the brightest large area,
    slightly coloured". The volume can. Where every ordinary page has white paper, a tan page is print."""
    pick = files[:: max(1, len(files) // n)][:n]
    cols = []
    for f in pick:
        try:
            im = Image.open(f).convert("RGB")
            im.thumbnail((400, 600))
            cols.append(paper_colour(np.asarray(im)))
        except Exception:  # noqa: BLE001
            continue
    return [float(x) for x in np.median(np.array(cols), axis=0)] if cols else [255.0, 255.0, 255.0]


def background_is_print(own, ref) -> bool:
    """A page's own "paper" colour is clearly MORE tinted than its volume's paper: it is a printed background.
    (Less tinted is fine: covers and inserts are on better stock that yellows less.)"""
    if ref is None:
        return False
    own, ref = np.asarray(own, np.float32), np.asarray(ref, np.float32)
    return bool(float(own.mean()) > 150 and float(own.max() - own.min()) > float(ref.max() - ref.min()) + 12)


def classify(rgb: np.ndarray, ref=None) -> dict:
    """bw / colour / blank, from how much of the page still has colour once the paper's own cast is taken out.

    Old paper is yellow, so raw saturation calls every page coloured. Scale each channel so the paper is
    neutral; ink on a black-and-white page is then neutral too, and what is left with real chroma is colour."""
    h, w = rgb.shape[:2]
    small = cv2.resize(rgb, (max(1, w // 2), max(1, h // 2)), interpolation=cv2.INTER_AREA).astype(np.float32)
    own = paper_colour(small.astype(np.uint8))
    printed = background_is_print(own, ref)
    # A printed background must not be mistaken for the paper's cast and "corrected" away: pages with
    # pink, tan and orange backgrounds are made white that way. Measured
    # against the volume's paper, such a page is plainly a colour page.
    paper = np.asarray(ref, np.float32) if printed else own
    wb = np.clip(small / np.maximum(paper, 1) * 235.0, 0, 255)
    lum = wb.mean(2)
    chroma = wb.max(2) - wb.min(2)
    coloured = (chroma > 40) & (lum > 40)
    frac = float(coloured.mean())                      # share of the WHOLE page: a small picture on a blank page stays small
    ink = float((lum < 150).mean())
    kind = "colour" if (frac >= 0.012 or printed) else ("blank" if ink < 0.004 else "bw")
    # a FLAT tinted page (one background colour over most of the page, pale lettering on it) as against a
    # full-colour picture whose brightest area merely happens to be coloured (a cover)
    flat = bool(printed and float((np.abs(small - own).max(2) < 16).mean()) > 0.6)
    return {"kind": kind, "colour_fraction": round(frac, 4), "ink_fraction": round(ink, 4), "paper_rgb": [round(float(x), 1) for x in own],
            "background_is_print": printed, "flat_tint": flat}


def _sharpness(ink: np.ndarray, deg: float) -> float:
    """How sharply the rows and columns of ink line up when the page is turned by `deg`."""
    h, w = ink.shape
    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), deg, 1.0)
    r = cv2.warpAffine(ink, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
    m = int(min(h, w) * 0.06)                          # the corners swing in and out of frame: leave the edge out
    r = r[m:h - m, m:w - m]
    rows, cols = r.sum(1), r.sum(0)
    return float((np.diff(rows) ** 2).sum() / max(len(rows), 1) + (np.diff(cols) ** 2).sum() / max(len(cols), 1))


def skew_angle(gray: np.ndarray) -> tuple[float, float]:
    """Degrees to turn the page so its panel borders are level, and how sure the measurement is.

    Panel borders are long straight strokes. When the page is level, a border falls in one row (or column) of
    pixels and the row sums jump sharply; turned by half a degree, the same border smears over many rows. So try
    small turns and keep the one where the sums are sharpest. Counting individual straight lines was tried first
    and found too few of them on most pages to trust.

    Confidence is how far the best turn stands above the typical one (1.0 = no better than any other: a page
    with no straight borders). Positive angle = counter-clockwise, the value to pass to rotate()."""
    h, w = gray.shape
    k = max(1, int(round(w / 470)))
    small = cv2.resize(gray, (w // k, h // k), interpolation=cv2.INTER_AREA)
    ink = (255 - small).astype(np.float32) / 255.0
    ink[ink < 0.35] = 0                                 # paper and its grain say nothing about the angle
    coarse = np.arange(-2.5, 2.5001, 0.1)
    sc = np.array([_sharpness(ink, float(d)) for d in coarse])
    best = float(coarse[int(sc.argmax())])
    fine = np.arange(best - 0.1, best + 0.1001, 0.02)
    sf = np.array([_sharpness(ink, float(d)) for d in fine])
    ang = float(fine[int(sf.argmax())])
    conf = float(sf.max() / max(float(np.median(sc)), 1e-6))
    return ang, conf


def rotate(img: np.ndarray, deg: float, fill) -> np.ndarray:
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), deg, 1.0)
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=fill)


# ---------------------------------------------------------------- black and white

def paper_map(gray: np.ndarray, order: int = 3, grid: int = 60) -> np.ndarray:
    """Brightness of the bare paper at every pixel (it varies: gutter shadow, uneven yellowing).

    Paper brightness changes SLOWLY across a page, so it is modelled as a smooth surface (a low-order polynomial)
    fitted to the brightest value in each small tile, as an upper envelope: tiles that come out darker than the
    surface are covered by tone or ink, not paper, and are dropped and the surface refitted.

    The first version took the brightest value in a neighbourhood. Inside a large pale screentone there is no
    paper in the neighbourhood, so it read the TONE as paper and the division turned the tone white: on two of
    nineteen test pages a whole toned area vanished. A smooth surface cannot follow a tone's outline."""
    h, w = gray.shape
    ny, nx = max(4, h // grid), max(4, w // grid)
    ys = np.linspace(0, h, ny + 1).astype(int)
    xs = np.linspace(0, w, nx + 1).astype(int)
    val = np.zeros((ny, nx), np.float32)
    for i in range(ny):
        for j in range(nx):
            val[i, j] = np.percentile(gray[ys[i]:ys[i + 1], xs[j]:xs[j + 1]], 92)
    cy = ((ys[:-1] + ys[1:]) / 2.0 / h * 2 - 1)[:, None].repeat(nx, 1).ravel()
    cx = ((xs[:-1] + xs[1:]) / 2.0 / w * 2 - 1)[None, :].repeat(ny, 0).ravel()
    v = val.ravel().astype(np.float64)

    def basis(x, y):
        return np.stack([x ** i * y ** j for i in range(order + 1) for j in range(order + 1 - i)], axis=-1)

    A = basis(cx, cy)
    level = float(np.percentile(v, 75))
    # A page with NO bare paper (a solid black page with white lettering, art printed to every edge in dark
    # tones) has nothing to fit: the brightest large areas are ink. Fitted anyway, the surface follows the ink,
    # and dividing by it turns a flat black page into a black-to-white gradient (a contents page
    # whose background is grey 42 in the scan is taken for paper). The page's true white is still
    # there in small amounts (lettering, highlights): when the fitted level is far below it, there is no paper,
    # and the page is measured against that white as a constant.
    top = max(float(np.percentile(gray, 99.5)), 215.0)
    if level < 0.82 * top:
        return np.full((h, w), top, np.float32)
    keep = v > level - 30                               # start from tiles that could be paper at all
    coef = None
    for _ in range(6):
        if keep.sum() < A.shape[1] * 3:
            break
        coef, *_ = np.linalg.lstsq(A[keep], v[keep], rcond=None)
        fit = A @ coef
        new_keep = (v > fit - 4.0) & (v > level - 30)   # below the surface by more than paper grain: not paper
        if (new_keep == keep).all():
            break
        keep = new_keep
    if coef is None:
        return np.full((h, w), level, np.float32)
    yy, xx = np.meshgrid(np.linspace(-1, 1, h), np.linspace(-1, 1, w), indexing="ij")
    bg = (basis(xx.ravel(), yy.ravel()) @ coef).reshape(h, w)
    return np.clip(bg, level - 30, 255).astype(np.float32)


def paper_weight(flat: np.ndarray, win: int = 15) -> np.ndarray:
    """How sure it is, 0..1 at every pixel, that the pixel sits on BARE PAPER rather than on a screentone.

    Paper grain and a pale tone have the same brightness range pixel by pixel; what tells them apart is the
    average over a small window. Bare paper averages to paper (1.0); a tone averages to its grey. Ink is left out
    of the average, so a stroke crossing bare paper does not make the paper round it look like tone."""
    notink = (flat > 0.62).astype(np.float32)
    num = cv2.boxFilter(np.where(notink > 0, flat, 0).astype(np.float32), -1, (win, win), normalize=False)
    den = cv2.boxFilter(notink, -1, (win, win), normalize=False)
    lm = num / np.maximum(den, 1.0)
    t = np.clip((lm - 0.925) / (0.965 - 0.925), 0, 1)
    t[den < 0.12 * win * win] = 0                       # almost all ink nearby: nothing to say, and nothing to whiten
    return cv2.GaussianBlur(t, (0, 0), 2.0)


def despeckle(out: np.ndarray, paper: np.ndarray, max_area: int = 4, reach: int = 7, min_dark: int = 60, crowd: int = 60) -> tuple[np.ndarray, int]:
    """Whiten tiny isolated marks on bare paper: dust and scanner grit.

    A mark goes only if ALL of these hold: it is at most `max_area` pixels; it never gets really dark (ink does);
    it sits on bare paper (`paper` weight above one half); there is no other ink within `reach` pixels; and it
    is not one of many such marks close together. Dust is rare and scattered. Screentone dots, stippling, rain,
    and stars come in crowds, and the first version, which lacked the last two tests, removed 21,000 "specks"
    from one page: its screentone."""
    ink = (out < 215).astype(np.uint8)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(ink, connectivity=8)
    small = np.zeros(n, bool)
    small[1:] = stats[1:, cv2.CC_STAT_AREA] <= max_area
    if not small.any():
        return out, 0
    cand = small[lab]
    others = (ink > 0) & ~cand
    near = cv2.dilate(others.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))) > 0
    h, w = out.shape
    pts = np.zeros((h, w), np.float32)
    idx = np.nonzero(small)[0]
    cyx = np.clip(np.round(cent[idx]).astype(int), 0, [w - 1, h - 1])
    pts[cyx[:, 1], cyx[:, 0]] = 1
    crowded = cv2.boxFilter(pts, -1, (2 * crowd + 1, 2 * crowd + 1), normalize=False)     # small marks within `crowd` px, itself included
    removed = 0
    res = out.copy()
    for k, i in enumerate(idx):
        x, y, bw_, bh_ = stats[i, cv2.CC_STAT_LEFT], stats[i, cv2.CC_STAT_TOP], stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
        sub = lab[y:y + bh_, x:x + bw_] == i
        px, py = cyx[k]
        if paper[py, px] < 0.5 or crowded[py, px] > 3.5:
            continue                                   # on a tone, or one of a crowd: drawn, not dust
        if near[y:y + bh_, x:x + bw_][sub].any():
            continue                                   # part of a texture or a letter
        if out[y:y + bh_, x:x + bw_][sub].min() < min_dark:
            continue                                   # a real ink dot, however small
        res[y:y + bh_, x:x + bw_][cv2.dilate(sub.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = 255
        removed += 1
    return res, removed


def whiten_faint(out: np.ndarray, paper: np.ndarray, floor: int = 205, ink_below: int = 150, reach: int = 2) -> np.ndarray:
    """On bare paper only: take pale marks that are not touching ink to pure white.

    After levels, what is left on bare paper is the faint end of compression ringing and paper grain: pale grey
    pixels a few pixels from a stroke. An upscaling network reads them as detail and draws them as dots. A pixel
    paler than `floor` goes to white unless it lies within `reach` pixels of real ink (the soft edge of a
    stroke) or is not on bare paper at all (a pale tone is made of exactly such pixels)."""
    ink = (out < ink_below).astype(np.uint8)
    near = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))) > 0
    res = out.copy()
    res[(out >= floor) & ~near & (paper > 0.6)] = 255
    return res


def _near(mask: np.ndarray, r: int) -> np.ndarray:
    return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0


def grain_sigma(flat: np.ndarray) -> float:
    """Pixel-to-pixel paper grain, measured away from ink with slow changes taken out (so a tone does not count)."""
    sel = (flat > 0.8) & ~_near(flat < 0.62, 3)
    if int(sel.sum()) < 5000:
        return 0.01
    r = (flat - cv2.GaussianBlur(flat, (0, 0), 2.5))[sel]
    return float(1.4826 * np.median(np.abs(r - np.median(r))))


def recentre(flat: np.ndarray, sigma: float) -> tuple[np.ndarray, float]:
    """Scale the page so the MOST COMMON bare-paper brightness is 1.0.

    `paper_map` is an upper envelope: it follows the bright end of the grain, so on grainy stock it sits above
    the paper's typical value (5% above on the first set). Everything downstream then read bare paper as "a
    little below paper", which is how a pale tone reads: three quarters of the white on such pages was levelled
    gently, and the network sharpened the grain left there into dots and grey blotches all over faces, clothes
    and balloons. The peak is looked for only as far below 1.0 as the page's grain can explain, so on a clean
    scan a pale flat tone cannot be mistaken for the paper."""
    sel = (flat > 0.8) & ~_near(flat < 0.62, 3)
    if int(sel.sum()) < 5000:
        return flat, 1.0
    lo = max(0.92, 1.0 - 2.5 * sigma - 0.015)
    hist, edges = np.histogram(flat[sel], bins=int(round((1.03 - lo) / 0.0025)), range=(lo, 1.03))
    if hist.sum() < 2000:
        return flat, 1.0
    hist = np.convolve(hist, np.ones(5) / 5, mode="same")
    m = float(edges[int(hist.argmax())] + (edges[1] - edges[0]) / 2)
    return flat / m, m


def wash_share(flat: np.ndarray, win: int = 15) -> float:
    """How much of the page's ink-free area is smooth GREY rather than white, as a ratio to the white.

    An ink-wash illustration (a chapter's title page, printed through a fine halftone) is made of soft greys a
    few percent below paper. Blotchy bare paper measures the same pixel by pixel, so the two cannot be told
    apart locally; but a wash page has as much smooth grey as it has white, and an ordinary page almost none.
    On the first test of the paper fix, two wash pages of 114 lost the pale shading on a shirt and a face."""
    notink = (flat > 0.62).astype(np.float32)
    den = cv2.boxFilter(notink, -1, (win, win), normalize=False)
    lm = cv2.boxFilter(np.where(notink > 0, flat, 0).astype(np.float32), -1, (win, win), normalize=False) / np.maximum(den, 1.0)
    clear = den > 0.97 * win * win                      # no ink at all in the window
    grey = float((clear & (lm > 0.70) & (lm < 0.955)).mean())
    white = float((clear & (lm >= 0.955)).mean())
    return grey / max(white, 0.01)


def _nn_dist(c: np.ndarray, shape, reach: int = 14) -> np.ndarray:
    """Distance from each point to its nearest other point (numpy only: this file also runs where scipy is absent).
    Every offset within `reach` pixels of a point's rounded position is looked at; where another point sits there,
    the exact distance between the two centres is taken. Nothing within reach = reach + 1."""
    h, w = shape
    n = len(c)
    ci = np.clip(np.round(c).astype(int), 0, [w - 1, h - 1])
    idx = np.full((h + 2 * reach, w + 2 * reach), -1, np.int32)
    idx[ci[:, 1] + reach, ci[:, 0] + reach] = np.arange(n)
    best = np.full(n, float(reach + 1), np.float32)
    me = np.arange(n)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            if (dx == 0 and dy == 0) or dx * dx + dy * dy > reach * reach:
                continue
            j = idx[ci[:, 1] + reach + dy, ci[:, 0] + reach + dx]
            ok = (j >= 0) & (j != me)
            if ok.any():
                best[ok] = np.minimum(best[ok], np.hypot(c[ok, 0] - c[j[ok], 0], c[ok, 1] - c[j[ok], 1]).astype(np.float32))
    return best


def dot_tone(flat: np.ndarray, sigma: float, win: int = 25, need: float = 5.0, grid: float = 0.36, region: int = 61) -> np.ndarray:
    """0..1: where a PALE screentone is, one whose dots never get dark (a 10% tint behind an advert, a sky).

    Pixel by pixel such a tone is "a little below paper", which is also what blotchy paper is, and the paper fix
    thinned one into patches on the first test (a back-matter page). A tone is many small compact dots packed
    close; lines are not compact.

    COUNTING THE DOTS IS NOT ENOUGH. The first version asked only for five compact dots in a 25 px window, and on
    grainy blotchy stock the grain supplies them: it claimed a median 40% of the page as tone on the 90 pages it
    claimed most, whitening was switched off there, and the network drew the grain left behind as grey stipple
    over shirts, faces and balloons: a light grey haze over the whole page.
    What grain cannot imitate is the GRID. On a printed screen of pitch p every dot's nearest neighbour is p away
    and a window of area A holds A/p^2 dots, so count x distance^2 / A is 1; for specks scattered at random the
    same number is 0.25. Measured: 0.48 inside a real pale tone on grainy paper (grain specks between the dots
    pull it down), 0.24 on blotchy paper. Window by window the two overlap, so the number is averaged over the
    candidate windows of a neighbourhood before the cut (0.36: 95% of the real tone kept, under 2% of a grain
    page claimed)."""
    sm = cv2.GaussianBlur(flat, (0, 0), 0.6)
    low = (sm < 1.0 - max(3.5 * sigma, 0.06)).astype(np.uint8)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(low, connectivity=8)
    compact = (stats[:, cv2.CC_STAT_WIDTH] <= 5) & (stats[:, cv2.CC_STAT_HEIGHT] <= 5)
    compact[0] = False
    idx = np.nonzero(compact)[0]
    h, w = flat.shape
    pts = np.zeros((h, w), np.float32)
    dist = np.zeros((h, w), np.float32)
    if len(idx) > 1:
        c = cent[idx]
        ci = np.clip(np.round(c).astype(int), 0, [w - 1, h - 1])
        pts[ci[:, 1], ci[:, 0]] = 1
        dist[ci[:, 1], ci[:, 0]] = _nn_dist(c, (h, w))
    dens = cv2.boxFilter(pts, -1, (win, win), normalize=False)
    mean = cv2.boxFilter(dist, -1, (win, win), normalize=False) / np.maximum(dens, 1.0)
    lattice = dens * mean * mean / float(win * win)     # 1 = dots on a grid, 0.25 = scattered at random
    cand = (dens >= need).astype(np.float32)
    support = cv2.boxFilter(cand, -1, (region, region), normalize=True)
    regional = cv2.boxFilter(lattice * cand, -1, (region, region), normalize=True) / np.maximum(support, 1e-6)
    m = ((cand > 0) & (regional >= grid) & (support >= 0.25)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))    # a tone has no holes: where its dots fade for a few pixels it is still the tone
    return cv2.GaussianBlur(m.astype(np.float32), (0, 0), 3.0)


def demottle(flat: np.ndarray, sigma: float, win: int = 61, tone=None) -> np.ndarray:
    """Divide out slow blotches in the paper (uneven yellowing, show-through shadows) that the smooth paper
    surface cannot follow: the local average of paper-like pixels that are not beside ink or screentone dots.
    How far it may go is tied to the grain: a clean scan has no blotches, and there a pale flat tone is left alone."""
    lo = 1.0 - float(np.clip(2.0 * sigma + 0.01, 0.015, 0.07))
    valid = ((flat > 0.8) & ~_near(flat < 0.70, 2)).astype(np.float32)
    if tone is not None:
        valid[tone > 0.3] = 0                           # a pale tone is not paper to be averaged
    num = cv2.boxFilter(flat * valid, -1, (win, win), normalize=False)
    den = cv2.boxFilter(valid, -1, (win, win), normalize=False)
    r = np.where(den > 0.15 * win * win, num / np.maximum(den, 1.0), 1.0)
    r = cv2.GaussianBlur(np.clip(r, lo, 1.03).astype(np.float32), (0, 0), 8)
    return flat / r


def line_guard(flat: np.ndarray, sigma: float) -> np.ndarray:
    """Where something fine is DRAWN: pixels a little below paper that are joined to something plainly drawn,
    in pieces too long to be grain. These are levelled gently, as a tone is, so thin strokes and hatching keep
    their soft edges instead of being clipped to hairlines that the network breaks into dashes."""
    sm = cv2.GaussianBlur(flat, (0, 0), 0.6)
    weak = (sm < min(0.94, 1.0 - 1.5 * sigma)).astype(np.uint8)
    strong = (flat < 0.80) | (sm < 0.86)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(weak, connectivity=8)
    has = np.zeros(n, bool)
    has[np.unique(lab[strong])] = True
    span = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    keep = has & (span >= 6)
    keep[0] = False
    return _near(keep[lab], 1)


def pale_specks(out: np.ndarray, paper: np.ndarray, max_area: int = 48, pale: int = 110, reach: int = 4) -> tuple[np.ndarray, int]:
    """After the network, on bare paper: small marks that never get dark and touch no real ink go to white,
    crowds included. `despeckle` spares crowds because screentone is a crowd; but the network draws screentone
    dots DARK, and what it makes of leftover grain stays pale, so darkness tells them apart where counting cannot."""
    marks = (out < 247).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(marks, connectivity=8)
    mins = np.full(n, 255, np.uint8)
    np.minimum.at(mins, lab.ravel(), out.ravel())
    small = (stats[:, cv2.CC_STAT_AREA] <= max_area) & (mins > pale)
    small[0] = False
    kill = small[lab] & ~_near(out < pale, reach) & (paper > 0.5)
    res = out.copy()
    res[kill] = 255
    return res, int(len(np.unique(lab[kill])))


def tone_check(flat: np.ndarray, out: np.ndarray, block: int = 32) -> dict:
    """Did any toned area of the scan come out white? Compares average brightness in blocks.

    `flat` is the scan with paper at 1.0; `out` the cleaned page (any scale). A block that was clearly grey in
    the scan (a screentone or a wash) and is all but white afterwards is a lost tone. A few such blocks at the
    edge of a tone are normal; a patch of them is a page to look at."""
    h, w = flat.shape
    o1 = cv2.resize(out, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    by, bx = h // block, w // block
    def blocks(a):
        return a[: by * block, : bx * block].reshape(by, block, bx, block).mean((1, 3))
    src, dst = blocks(np.clip(flat, 0, 1)), blocks(o1)
    toned = (src > 0.60) & (src < 0.93)
    lost = toned & (dst > 0.985)
    darker = (dst < src - 0.25) & (src > 0.6)           # the opposite failure: paper or pale tone turned dark
    return {"toned_blocks": int(toned.sum()), "tone_blocks_lost": int(lost.sum()), "blocks_darkened": int(darker.sum())}


def raw_check(gray: np.ndarray, out: np.ndarray, block: int = 32) -> dict:
    """A check that owes nothing to the paper estimate: against the scan's own brightest value, did an area that
    was plainly dark come out light, or one that was plainly light come out dark?

    tone_check compares against the flattened page, so when the paper estimate itself is wrong it sees nothing
    (it passed a page whose black background had been turned into a gradient). This one cannot be fooled that way."""
    h, w = gray.shape
    top = max(float(np.percentile(gray, 99.5)), 1.0)
    src = np.clip(gray / top, 0, 1)
    o1 = cv2.resize(out, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    by, bx = h // block, w // block
    def blocks(a):
        return a[: by * block, : bx * block].reshape(by, block, bx, block).mean((1, 3))
    s_, d_ = blocks(src), blocks(o1)
    return {"blocks_dark_to_light": int(((s_ < 0.45) & (d_ > 0.75)).sum()), "blocks_light_to_dark": int(((s_ > 0.8) & (d_ < 0.4)).sum())}


def clean_bw(rgb: np.ndarray, o) -> tuple[np.ndarray, dict]:
    f = rgb.astype(np.float32)
    gray = 0.6 * f[..., 0] + 0.4 * f[..., 1]            # red and green only: blue is the yellowed, noisy channel
    info = {}
    if o.denoise > 0:
        gray = cv2.fastNlMeansDenoising(np.clip(gray, 0, 255).astype(np.uint8), None, h=float(o.denoise), templateWindowSize=5, searchWindowSize=15).astype(np.float32)
    if o.deskew:
        a, conf = skew_angle(np.clip(gray, 0, 255).astype(np.uint8))
        info["skew"], info["skew_conf"] = round(a, 2), round(conf, 2)
        if abs(a) >= o.deskew_min and conf >= o.deskew_conf:
            gray = rotate(gray, a, float(np.percentile(gray, 85)))
            info["deskewed"] = True
    g8 = np.clip(gray, 0, 255).astype(np.uint8)

    def level_with(bg):
        info = {}
        flat = gray / np.maximum(bg, 1.0)                   # 1.0 = bare paper
        fix = bool(o.paper_fix)
        if fix:
            gs = grain_sigma(flat)
            cand, mode = recentre(flat, gs)
            ws = wash_share(cand)
            info.update(grain=round(gs, 4), paper_mode=round(mode, 4), wash_share=round(ws, 3))
            # a wash illustration: its soft greys are what the fix would take for blotchy paper. Left on the
            # earlier, gentler path (a fine halftone also reads as very high grain, which nothing else here has)
            if ws >= 0.35 or gs >= 0.045:
                fix = False
                info["wash_page"] = True
            else:
                tone = dot_tone(cand, gs)
                flat = demottle(cand, gs, tone=tone)
                info["pale_tone_share"] = round(float((tone > 0.5).mean()), 3)
        paper = paper_weight(flat)
        if fix:
            paper = paper * (1.0 - tone)
        dark = flat[flat < 0.45]
        ink = float(np.percentile(dark, 35)) if dark.size > 200 else 0.16
        bp = min(ink + (0.06 if o.black_margin is None else o.black_margin), 0.36)
        if o.black_margin is None:
            # Solid black is not one value either. JPEG noise and a mottled print spread it, and what lies above the
            # black point comes out of the network as white pinpricks in black hair. So the point goes above nearly all
            # of the page's solid black: pixels with only dark ones around them, which the holes of a dark tone are not.
            solid = flat[cv2.dilate(flat, np.ones((7, 7))) < 0.45]
            if solid.size > 2000:
                bp = float(np.clip(np.percentile(solid, 99), bp, 0.36))
        # The white point is not one number. On bare paper everything within `white_margin` of paper is grain and
        # goes to white. On a screentone that same range IS the tone, so there only true paper white clips.
        # How far below paper still counts as white is MEASURED, not fixed. Grainy yellowed stock needs a wide band
        # (its grain reaches 10% below paper); a scan whose paper is already clean white needs almost none, and a
        # wide band there eats the artist's faintest lines: on the first clean-paper set, fine hair strands came
        # out as dashes with the band that the grainy set needed.
        if o.white_margin is None:
            sel = (paper > 0.9) & (flat > 0.8)
            if int(sel.sum()) > 5000:
                v = flat[sel]
                sigma = 1.4826 * float(np.median(np.abs(v - np.median(v))))
            else:
                sigma = 0.01                                # too little bare paper to measure: a middling band
            margin = float(np.clip(4.5 * sigma, 0.025, 0.10))
            info["paper_noise"] = round(sigma, 4)
        else:
            margin = float(o.white_margin)
        info["white_margin"] = round(margin, 3)
        if fix:                                             # fine drawn lines are levelled as tone is, not as paper
            g = line_guard(flat, sigma if o.white_margin is None else 0.02)
            paper = paper * (1.0 - cv2.GaussianBlur(g.astype(np.float32), (0, 0), 0.7))
        wp_tone, wp_paper = 0.985, 1.0 - margin
        wp = wp_tone - paper * (wp_tone - wp_paper)
        out = np.clip((flat - bp) / (wp - bp), 0, 1)
        if o.gamma != 1.0:
            out = out ** (1.0 / o.gamma)
        out = (out * 255.0 + 0.5).astype(np.uint8)
        info["bare_paper_share"] = round(float((paper > 0.5).mean()), 3)
        if o.despeckle:
            out, n = despeckle(out, paper)
            info["specks_removed"] = n
            out = whiten_faint(out, paper, floor=int(round(255 - margin / 0.10 * 50)))      # 205 on grainy paper, 242 on clean
        info.update({"black_point": round(bp, 3), "white_point_paper": round(wp_paper, 3)})
        return out, flat, paper, info

    # The page is levelled against a model of its paper, and a model can be wrong in ways nobody listed in
    # advance. So the result is CHECKED against the scan itself before it goes any further: if an area that was
    # plainly dark has come out light, or a light one dark, that result is thrown away and the page is redone
    # against a plain constant white, which cannot invent a gradient. The rule: a broken
    # page is not something to fix one at a time; the pipeline must not be able to produce it.
    bg = paper_map(g8)
    out, flat, paper, linfo = level_with(bg)
    chk = raw_check(gray, out)
    if chk["blocks_dark_to_light"] + chk["blocks_light_to_dark"] >= 6 and float(bg.std()) >= 1e-3:
        bg = np.full(gray.shape, max(float(np.percentile(gray, 99.5)), 215.0), np.float32)
        out, flat, paper, linfo = level_with(bg)
        linfo["fallback"] = "constant white: the paper model changed the page's tones"
    info.update(linfo)
    if o.scale > 1:
        out = upscale(out, "bw", o)
        if o.despeckle:                                # what the network sharpened out of leftover noise, on bare paper only
            big = cv2.resize(paper, (out.shape[1], out.shape[0]), interpolation=cv2.INTER_LINEAR)
            out, n2 = despeckle(out, big, max_area=4 * o.scale * o.scale, reach=7 * o.scale, min_dark=40, crowd=60 * o.scale)
            info["specks_removed_after_upscale"] = n2
            if o.paper_fix and not info.get("wash_page"):
                k = o.scale * o.scale
                out, info["pale_specks_removed"] = pale_specks(out, big, max_area=12 * k, reach=2 * o.scale)
        out[out >= 247] = 255
        out[out <= 8] = 0
    info.update(tone_check(flat, out))
    info.update(raw_check(gray, out))
    info["no_bare_paper"] = bool(float(bg.std()) < 1e-3)
    return out, info


# ---------------------------------------------------------------- colour

def white_reference(rgb: np.ndarray) -> tuple[np.ndarray, bool]:
    """The colour of bare paper on a colour page, and whether the page shows any.

    Bare paper is the brightest thing on the page and is nearly neutral (old stock: a little yellow). On a page
    printed edge to edge the brightest thing is artwork, often strongly coloured: neutralising THAT would bleach
    the picture, so such a page is reported as having no white and is only levelled."""
    f = rgb.astype(np.float32)
    lum = f.mean(2)
    top = lum >= np.percentile(lum, 97)
    ref = np.array([np.median(f[..., c][top]) for c in range(3)], np.float32)
    chroma = float(ref.max() - ref.min())
    is_paper = ref.mean() > 190 and chroma < 55 and ref[2] <= ref[0] + 6      # bright, not strongly coloured, never bluish
    return ref, bool(is_paper)


def paper_map_colour(f: np.ndarray, wref: np.ndarray, vref=None, grid: int = 60, order: int = 2):
    """The colour of bare paper at every pixel of a colour page, or None when too little paper shows.

    One white reference per page leaves whatever the page's yellowing does ACROSS it: old stock is yellower and
    darker toward one edge, so a page made neutral on its left kept a yellow band down its right. Here each channel gets its own
    smooth surface, fitted only to tiles that are plainly paper: bright, and no more coloured than yellowing
    makes paper (blue down, red and green together). A low-order surface cannot follow a picture's outline, and
    a pale printed tint is rejected as lying below the surface."""
    h, w = f.shape[:2]
    if vref is not None:
        # Only a page whose own white IS the volume's yellowed paper. Covers and inserts are on whiter stock
        # (their white differs from the body paper by a tenth or more in blue) and their large flat areas are
        # print: a tan back cover came out cream and a pale blue cover white when this ran on them. Story pages
        # in colour sit within 0.05 of the volume's paper; nothing in between was found on the volumes it was measured on.
        a, v = np.asarray(wref, np.float32), np.asarray(vref, np.float32)
        if float(np.abs(a / max(float(a.max()), 1.0) - v / max(float(v.max()), 1.0)).max()) > 0.07:
            return None
    n = f / np.maximum(wref, 1.0)                       # the page's own white = (1,1,1)
    r, g, b = n[..., 0], n[..., 1], n[..., 2]
    # paper, and only as far from the page's white as yellowing goes (measured across pages: red and green vary
    # by up to 0.09, blue by up to 0.17). A tan or cream print is further off than that and is not a candidate.
    cand = (r > 0.90) & (g > 0.88) & (b > 0.76) & (r < 1.08) & (np.abs(r - g) < 0.05) & (b <= r + 0.03)
    ny, nx = max(4, h // grid), max(4, w // grid)
    ys = np.linspace(0, h, ny + 1).astype(int)
    xs = np.linspace(0, w, nx + 1).astype(int)
    val = np.full((ny, nx, 3), np.nan, np.float32)
    for i in range(ny):
        for j in range(nx):
            c = cand[ys[i]:ys[i + 1], xs[j]:xs[j + 1]]
            if c.mean() >= 0.20:
                val[i, j] = np.median(n[ys[i]:ys[i + 1], xs[j]:xs[j + 1]][c], axis=0)
    ok = ~np.isnan(val[..., 0])
    if ok.sum() < max(20, 0.10 * ok.size) or ok.any(1).sum() < 0.6 * ny or ok.any(0).sum() < 0.6 * nx:
        return None                                     # paper shows in too few places, or not across the page
    cy = ((ys[:-1] + ys[1:]) / 2.0 / h * 2 - 1)[:, None].repeat(nx, 1)
    cx = ((xs[:-1] + xs[1:]) / 2.0 / w * 2 - 1)[None, :].repeat(ny, 0)

    def basis(x, y):
        return np.stack([x ** i * y ** j for i in range(order + 1) for j in range(order + 1 - i)], axis=-1)

    A = basis(cx[ok].astype(np.float64), cy[ok].astype(np.float64))
    V = val[ok].astype(np.float64)
    keep = np.ones(len(V), bool)
    coef = None
    for _ in range(6):
        if keep.sum() < A.shape[1] * 4:
            return None
        coef, *_ = np.linalg.lstsq(A[keep], V[keep], rcond=None)
        fit = A @ coef
        new_keep = ((V - fit) > -0.035).all(1)          # a tile below the surface in any channel is a pale tint, not paper
        if (new_keep == keep).all():
            break
        keep = new_keep
    yy, xx = np.meshgrid(np.linspace(-1, 1, h), np.linspace(-1, 1, w), indexing="ij")
    surf = (basis(xx.ravel(), yy.ravel()) @ coef).reshape(h, w, 3)
    return (np.clip(surf, 0.70, 1.10) * wref).astype(np.float32)


def clean_colour(rgb: np.ndarray, o, ref=None, printed: bool = False, flat: bool = False) -> tuple[np.ndarray, dict]:
    info = {}
    img = rgb
    if o.deskew:
        a, conf = skew_angle(cv2.cvtColor(img, cv2.COLOR_RGB2GRAY))
        info["skew"], info["skew_conf"] = round(a, 2), round(conf, 2)
        if abs(a) >= o.deskew_min and conf >= o.deskew_conf:
            ref0, _ = white_reference(img)
            img = rotate(img, a, tuple(float(x) for x in ref0))
            info["deskewed"] = True
    if o.colour_denoise > 0:
        # Pale lettering on a flat tint is low contrast, and the smoothing that flattens a print screen on a
        # picture erodes it (a title page lost its small reading aids). Flat tinted pages get light smoothing;
        # pictures, covers included, keep the full strength.
        hh = min(float(o.colour_denoise), 3.0) if flat else float(o.colour_denoise)
        info["colour_denoise"] = hh
        bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        bgr = cv2.fastNlMeansDenoisingColored(bgr, None, h=hh, hColor=hh * 1.6, templateWindowSize=5, searchWindowSize=15)
        img = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    f = img.astype(np.float32)
    wref, has_white = white_reference(img)
    keep_tint = False
    if printed and ref is not None and background_is_print(wref, ref):
        # Even the brightest thing on the page is tinted beyond the volume's paper: the page shows no white at
        # all, only its printed background. Nothing is neutralised; brightness alone is scaled. (A printed page
        # that DOES show white, lettering or a cover's highlights, is measured against that white as usual:
        # using the body paper's colour there shifted a cover's colours.)
        keep_tint, has_white = True, False
    info["white_ref"] = [round(float(x), 1) for x in wref]
    info["has_paper_white"] = has_white
    if keep_tint:
        f = f / max(float(np.asarray(ref, np.float32).max()), 1.0)
    elif has_white:
        # Never on a page whose background is PRINT (a cover on cream stock, a tinted title page): its "paper"
        # is ink, and fitting a surface to it turned a cream cover white and its greys blue (first colour test).
        pm = paper_map_colour(f, wref, ref) if (o.paper_fix and not printed and not flat) else None
        if pm is not None:
            spread = (pm / np.maximum(wref, 1.0)).reshape(-1, 3)
            info["paper_cast_range"] = [round(float(spread[:, c].max() - spread[:, c].min()), 3) for c in range(3)]
            f = f / np.maximum(pm, 1.0)                 # paper -> (1,1,1) everywhere, not only where the reference was taken
        else:
            f = f / np.maximum(wref, 1.0)               # paper -> (1,1,1): the yellow cast goes with it
    else:
        f = f / max(float(wref.max()), 1.0)             # no paper showing: keep the colours, only scale brightness
    lum = f.mean(2)
    dark = lum[lum < 0.4]
    ink = float(np.percentile(dark, 25)) if dark.size > 200 else 0.1
    bp = min(ink * o.colour_black, 0.22)                # take the black ink most of the way down without crushing shadows
    wp = 1.0 - ((o.white_margin if o.white_margin is not None else 0.10) * 0.6 if has_white else 0.0)
    out = np.clip((f - bp) / (wp - bp), 0, 1)
    info.update({"black_point": round(bp, 3), "white_point": round(wp, 3)})
    out = (out * 255.0 + 0.5).astype(np.uint8)
    if o.scale > 1:
        out = upscale(out, "colour", o)
    return out, info


# ---------------------------------------------------------------- upscaling

MODEL_DIR = os.path.expanduser(os.environ.get("SCANCLEAN_MODELS", "~/.cache/scan-clean/models"))
RELEASES = "https://github.com/the-database/MangaJaNai/releases/download"
ARCHIVES = {"MangaJaNai_V1": f"{RELEASES}/1.0.0/MangaJaNai_V1_ModelsOnly.zip",
            "IllustrationJaNai_V3denoise": f"{RELEASES}/3.0.0/IllustrationJaNai_V3denoise.zip"}
BW_HEIGHTS = (1200, 1300, 1400, 1500, 1600, 1920, 2048)       # the manga models are trained per page height
COLOUR_MODEL = "IllustrationJaNai_V3denoise/2x_IllustrationJaNai_V3denoise_FDAT_M_unshuffle_30k_fp16.safetensors"


def model_path(kind: str, height: int, o) -> str:
    if kind == "bw":
        if o.bw_model:
            return o.bw_model
        hgt = min(BW_HEIGHTS, key=lambda v: abs(v - height))
        hits = glob.glob(os.path.join(MODEL_DIR, "MangaJaNai_V1", f"2x_MangaJaNai_{hgt}p_V1_ESRGAN_*.pth"))
        if not hits:
            sys.exit(f"no black-and-white model for {hgt}p in {MODEL_DIR}: run `scanclean.py models --fetch`, or pass --scale 1")
        return hits[0]
    path = o.colour_model or os.path.join(MODEL_DIR, COLOUR_MODEL)
    if not os.path.exists(path):
        sys.exit(f"no colour model at {path}: run `scanclean.py models --fetch`, or pass --scale 1")
    return path


def upscale(img: np.ndarray, kind: str, o) -> np.ndarray:
    """2x through a network trained on manga (black and white) or on colour illustration.

    Always AFTER cleaning: fed a raw scan, the black-and-white network takes paper grain for texture and covers
    the white areas in stipple; fed the levelled page it gives smooth lines and crisp screentone dots."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import scmodel
    m = scmodel.load(model_path(kind, img.shape[0], o), scmodel.device(o.device))
    return scmodel.run(m, img, o.tile, 16)


def unzip_safely(z: str, dst: str) -> None:
    """Unpack archive `z` as folder `dst`: every member must stay inside it (no absolute path, no ".."), and the
    folder appears only when the whole archive is out, so a download cut short is never taken for a model set."""
    import shutil
    import zipfile
    tmp = f"{dst}.{os.getpid()}.unpacking"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        with zipfile.ZipFile(z) as zf:
            root = os.path.realpath(tmp)
            for m in zf.infolist():
                target = os.path.realpath(os.path.join(tmp, m.filename))
                if target != root and not target.startswith(root + os.sep):
                    sys.exit(f"{os.path.basename(z)} holds a path that leaves its folder ({m.filename!r}): not unpacked")
            zf.extractall(tmp)
        shutil.rmtree(dst, ignore_errors=True)
        os.replace(tmp, dst)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_models(a) -> None:
    import urllib.request
    os.makedirs(MODEL_DIR, exist_ok=True)
    for name, url in ARCHIVES.items():
        dst = os.path.join(MODEL_DIR, name)
        have = os.path.isdir(dst) and any(os.scandir(dst))
        print(f"{'have   ' if have else 'missing'} {name}  ({url})")
        if a.fetch and not have:
            z = os.path.join(MODEL_DIR, f"{name}.{os.getpid()}.zip")
            print("   downloading ...", flush=True)
            try:
                urllib.request.urlretrieve(url, z)
                unzip_safely(z, dst)
            finally:
                if os.path.exists(z):
                    os.remove(z)
    # NOTE: the archives are taken as published, with no checksum pinned here. They hold weights only (.pth and
    # .safetensors); no code is downloaded.
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import scmodel
        if not scmodel._has_fdat():
            print("this spandrel is too old for the colour model (no FDAT architecture): pip install -U 'spandrel>=0.4.2'")
    except ImportError:
        print('spandrel is not installed: pip install -e ".[scanclean]" from the repository root')


# ---------------------------------------------------------------- commands

def save_png(arr, mode: str, path: str, optimize: bool = False) -> None:
    """Written under another name and moved into place: `--resume` takes a file that exists for a finished page, so
    one cut off half-way must never be left under the page's name."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.part.png"
    try:
        Image.fromarray(arr, mode).save(tmp, optimize=optimize)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def dump_json(obj, path: str) -> None:
    tmp = f"{path}.{os.getpid()}.part"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1)
    os.replace(tmp, path)


def pages_in(root: str) -> list[str]:
    out = []
    for dp, _, fs in os.walk(root):
        for f in fs:
            if f.lower().endswith(EXTS) and not f.startswith("."):
                out.append(os.path.join(dp, f))
    return sorted(out)


def folder_refs(files: list[str]) -> dict:
    """{folder: its volume's paper colour}. Folders with too few pages to say borrow the whole run's reference."""
    by = {}
    for f in files:
        by.setdefault(os.path.dirname(f), []).append(f)
    overall = paper_reference(files)
    return {d: (paper_reference(fs) if len(fs) >= 20 else overall) for d, fs in by.items()}


def cmd_paperref(a) -> None:
    """Print {relative folder: paper colour} as JSON (used by the cloud run, whose own Python has no image libraries)."""
    refs = folder_refs(pages_in(a.in_dir))
    print(json.dumps({os.path.relpath(d, a.in_dir): v for d, v in refs.items()}))


def load_refs(path: str, in_dir: str) -> dict:
    """{folder: paper colour} from a file written by `paperref` on the real volumes ({relative folder: colour}).
    For a test folder of picked pages, which cannot measure its volumes' paper. A file that cannot be read stops
    the run: cleaning without it would bleach every page with a printed background."""
    try:
        with open(os.path.expanduser(path)) as fh:
            got = json.load(fh)
        assert isinstance(got, dict)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"--refs-file {path}: {type(e).__name__}: {e}. It is the JSON that `scanclean.py paperref IN_DIR` prints.")
    return {os.path.normpath(os.path.join(in_dir, d)): v for d, v in got.items()}


def cmd_survey(a) -> None:
    rows = []
    files = pages_in(a.in_dir)
    refs = load_refs(a.refs_file, a.in_dir) if a.refs_file else folder_refs(files)     # as `clean` judges them
    for p in files:
        rgb = read_rgb(p)
        c = classify(rgb, refs.get(os.path.dirname(p)))
        ang, conf = skew_angle(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
        c.update({"file": os.path.relpath(p, a.in_dir), "size": [rgb.shape[1], rgb.shape[0]], "skew": round(ang, 2), "skew_conf": round(conf, 2)})
        rows.append(c)
    kinds = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print(f"{len(rows)} page(s): " + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())))
    edge = [r["file"] for r in rows if 0.006 <= r["colour_fraction"] < 0.03]
    if edge:
        print(f"close to the colour line (look at these): {', '.join(edge)}")
    turned = [f"{r['file']} ({r['skew']:+.2f})" for r in rows if abs(r["skew"]) >= 0.6]
    print(f"turned by 0.6 degrees or more: {len(turned)}" + (": " + ", ".join(turned[:12]) + (" ..." if len(turned) > 12 else "") if turned else ""))
    if a.out:
        dump_json(rows, a.out)
        print("->", a.out)


def cmd_clean(a) -> None:
    files = pages_in(a.in_dir)
    if a.only:
        files = [p for p in files if any(fnmatch.fnmatch(os.path.relpath(p, a.in_dir), g) for g in a.only)]
    force = {}
    if a.kinds:
        force = json.load(open(a.kinds))
    # With --scale 2 two sets are written: OUT/2x (the network's output) and OUT/1x, the 2x page averaged back
    # down to the scan's own size. The 1x set is not the same as cleaning without the network: averaging crisp
    # 2x strokes gives the smooth, softly edged line a good scan has, where levels alone leave it ragged.
    sub = (lambda size: os.path.join(a.out_dir, size)) if a.scale > 1 else (lambda size: a.out_dir)
    log_path = os.path.join(a.out_dir, "scanclean.log.json")
    os.makedirs(a.out_dir, exist_ok=True)
    log = json.load(open(log_path)) if (a.resume and os.path.exists(log_path)) else []
    done = {r["file"] for r in log}
    import time
    t0 = time.time()
    # from EVERY page of each folder, whatever --only selects; or measured elsewhere and handed in
    refs = load_refs(a.refs_file, a.in_dir) if a.refs_file else folder_refs(pages_in(a.in_dir))
    for i, p in enumerate(files):
        rel = os.path.relpath(p, a.in_dir)
        stem = os.path.splitext(rel)[0] + ".png"
        if a.resume and rel in done and os.path.exists(os.path.join(sub("2x" if a.scale > 1 else ""), stem)):
            continue
        rgb = read_rgb(p)
        ref = refs.get(os.path.dirname(p))
        c = classify(rgb, ref)
        kind = force.get(rel, c["kind"])
        try:
            out, info = clean_colour(rgb, a, ref, c["background_is_print"], c["flat_tint"]) if kind == "colour" else clean_bw(rgb, a)
        except Exception as e:  # noqa: BLE001  (one bad page must not stop a thousand)
            log.append({"file": rel, "kind": kind, **c, "error": repr(e)[:300]})
            print(f"  FAILED {rel}: {e!r}", flush=True)
            continue
        mode = "RGB" if kind == "colour" else "L"
        if a.scale > 1:
            d2 = os.path.join(sub("2x"), stem)
            save_png(out, mode, d2)
            small = cv2.resize(out, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA)
            d1 = os.path.join(sub("1x"), stem)
            save_png(small, mode, d1, optimize=True)
        else:
            dst = os.path.join(a.out_dir, stem)
            save_png(out, mode, dst, optimize=True)
        log = [r for r in log if r["file"] != rel] + [{"file": rel, "kind": kind, **c, **info}]
        if i % 20 == 0 or i == len(files) - 1:
            dump_json(log, log_path)
            if not a.quiet:
                print(f"  {i + 1}/{len(files)}  {rel}  {kind}  ({(time.time() - t0) / 60:.1f} min)", flush=True)
    dump_json(log, log_path)
    lost = [f"{r['file']} ({r['tone_blocks_lost']} of {r['toned_blocks']})" for r in log if r.get("tone_blocks_lost", 0) >= 12]
    if lost:
        print(f"LOOK AT THESE, a toned area may have come out white: {', '.join(lost[:30])}")
    flipped = [r["file"] for r in log if r.get("blocks_dark_to_light", 0) + r.get("blocks_light_to_dark", 0) >= 12]
    if flipped:
        print(f"LOOK AT THESE, a dark area came out light or a light one dark: {', '.join(flipped[:30])}")
    kinds = {}
    for r in log:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print(f"cleaned {len(log)} page(s) -> {a.out_dir}: " + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items()))
          + f"; deskewed {sum(1 for r in log if r.get('deskewed'))}; specks removed {sum(r.get('specks_removed', 0) for r in log)}")


def cmd_recheck(a) -> None:
    """Find pages an EARLIER version of the cleaner got wrong and remove their outputs, so `clean --resume` (or the
    cloud run) redoes just those. Today: black-and-white pages with no bare paper, cleaned before that case was
    handled (their log entry has no "no_bare_paper" field)."""
    log_path = os.path.join(a.out_dir, "scanclean.log.json")
    if not os.path.exists(log_path):
        print("no log in", a.out_dir)
        return
    log = json.load(open(log_path))
    keep, redo = [], []
    refs = folder_refs([os.path.join(a.in_dir, r["file"]) for r in log if os.path.exists(os.path.join(a.in_dir, r["file"]))])
    for r in log:
        src = os.path.join(a.in_dir, r["file"])
        if r.get("error") or not os.path.exists(src):
            keep.append(r)
            continue
        if "background_is_print" not in r:              # cleaned before printed backgrounds were recognised
            if r.get("kind") != "colour" and r.get("paper_rgb") and background_is_print(r["paper_rgb"], refs.get(os.path.dirname(src))):
                redo.append(r["file"])
                continue
            r["background_is_print"] = False
        if r.get("kind") == "colour" or "no_bare_paper" in r:
            keep.append(r)
            continue
        f = read_rgb(src).astype(np.float32)
        gray = np.clip(0.6 * f[..., 0] + 0.4 * f[..., 1], 0, 255).astype(np.uint8)
        if float(paper_map(gray).std()) < 1e-3:         # the constant surface: this page has no bare paper
            redo.append(r["file"])
        else:
            keep.append(r)
    for rel in redo:
        stem = os.path.splitext(rel)[0] + ".png"
        for sub in ("2x", "1x", ""):
            q = os.path.join(a.out_dir, sub, stem)
            if os.path.exists(q):
                os.remove(q)
    json.dump(keep, open(log_path, "w"), indent=1)
    if redo:
        done = os.path.join(a.out_dir, "run.done")
        if os.path.exists(done):
            os.remove(done)
    print(f"{len(redo)} page(s) to redo in {a.out_dir}" + (": " + ", ".join(os.path.basename(x) for x in redo[:12]) + (" ..." if len(redo) > 12 else "") if redo else ""))


def cmd_sheet(a) -> None:
    b, c = Image.open(a.before).convert("RGB"), Image.open(a.after).convert("RGB")
    k = c.width / b.width                               # the cleaned page may be 2x: the box is in BEFORE's pixels
    if a.box:
        x0, y0, x1, y1 = (int(v) for v in a.box.split(","))
        b, c = b.crop((x0, y0, x1, y1)), c.crop((int(x0 * k), int(y0 * k), int(x1 * k), int(y1 * k)))
    z = a.zoom
    size = (int(b.width * z * max(k, 1)), int(b.height * z * max(k, 1)))
    b, c = b.resize(size, Image.LANCZOS), c.resize(size, Image.LANCZOS)
    sh = Image.new("RGB", (b.width * 2 + 8, b.height), (220, 30, 30))
    sh.paste(b, (0, 0))
    sh.paste(c, (b.width + 8, 0))
    sh.save(a.out)
    print(a.out)


def add_options(s) -> None:
    s.add_argument("--white-margin", type=float, default=None, help="how far below bare paper still counts as white (0.10 = the top 10%%); default: measured from each page's paper noise, 0.025 to 0.10")
    s.add_argument("--black-margin", type=float, default=None, help="how far above the page's ink level still counts as black; default: measured from the page's solid blacks, at least 0.06")
    s.add_argument("--gamma", type=float, default=1.0)
    s.add_argument("--denoise", type=float, default=0.0, help="strength of smoothing before levels on bw pages (0 = off)")
    s.add_argument("--colour-denoise", type=float, default=8.0, help="strength of smoothing on colour pages (0 = off); 8 is what lets the upscaler flatten a coarse print screen")
    s.add_argument("--colour-black", type=float, default=1.0, help="share of the black ink level taken to pure black on colour pages")
    s.add_argument("--scale", type=int, default=2, choices=(1, 2), help="2 = upscale with the manga networks after cleaning (default); 1 = clean only")
    s.add_argument("--bw-model", help="model file for black-and-white pages (default: the manga model nearest the page height)")
    s.add_argument("--colour-model", help="model file for colour pages")
    s.add_argument("--tile", type=int, default=256); s.add_argument("--device", help="mps, cuda or cpu (default: the best available)")
    s.add_argument("--no-despeckle", dest="despeckle", action="store_false")
    s.add_argument("--no-paper-fix", dest="paper_fix", action="store_false", help="turn off the paper fix: paper recentred on its most common value, slow blotches divided out, fine lines guarded, pale leftovers removed after upscaling")
    s.add_argument("--no-deskew", dest="deskew", action="store_false")
    s.add_argument("--deskew-min", type=float, default=0.4, help="smallest turn, in degrees, worth correcting")
    s.add_argument("--deskew-conf", type=float, default=3.0, help="how far the best angle must stand above the typical one before the page is turned")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    refs_help = "paper colours measured on the real volumes (the JSON `paperref` prints), for a folder of picked pages"
    s = sub.add_parser("survey"); s.add_argument("in_dir"); s.add_argument("--out"); s.add_argument("--refs-file", help=refs_help); s.set_defaults(fn=cmd_survey)
    s = sub.add_parser("clean"); s.add_argument("in_dir"); s.add_argument("out_dir"); s.add_argument("--only", nargs="*")
    s.add_argument("--refs-file", help=refs_help)
    s.add_argument("--kinds", help="JSON {relative file: bw|colour} to override the automatic choice"); s.add_argument("--quiet", action="store_true")
    s.add_argument("--resume", action="store_true", help="skip pages already written by an earlier run into the same OUT_DIR")
    add_options(s); s.set_defaults(fn=cmd_clean)
    s = sub.add_parser("paperref", help="print each folder's paper colour as JSON"); s.add_argument("in_dir"); s.set_defaults(fn=cmd_paperref)
    s = sub.add_parser("recheck", help="remove the outputs of pages an earlier version got wrong, so a resumed run redoes them")
    s.add_argument("in_dir"); s.add_argument("out_dir"); s.set_defaults(fn=cmd_recheck)
    s = sub.add_parser("models", help="list the networks upscaling needs; --fetch downloads the missing ones")
    s.add_argument("--fetch", action="store_true"); s.set_defaults(fn=cmd_models)
    s = sub.add_parser("sheet"); s.add_argument("before"); s.add_argument("after"); s.add_argument("--out", required=True)
    s.add_argument("--box"); s.add_argument("--zoom", type=float, default=1.0); s.set_defaults(fn=cmd_sheet)
    a = ap.parse_args()
    if getattr(a, "in_dir", None) and not os.path.isdir(a.in_dir):
        sys.exit(f"not a folder: {a.in_dir}")
    a.fn(a)


if __name__ == "__main__":
    main()
