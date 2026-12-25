"""Hollow lettering: letters drawn as an ink line round the bare board, as an artist letters a shop sign in a line drawing.

Set as type with a fill and an outline, such letters come out as a grey patch with an even, mechanical rim. Here nothing is laid inside the
line: the board shows through. The line has the width and the ink of the source's, and the small wander and swelling of a pen."""
from __future__ import annotations

import cv2
import numpy as np

from .common import load_mask, load_rgb, save_rgb


def _noise(shape, cell: float, rng) -> np.ndarray:
    """Smooth noise, about -1 to 1, that changes over `cell` px."""
    h, w = shape
    small = rng.standard_normal((max(2, int(h / cell) + 2), max(2, int(w / cell) + 2))).astype(np.float32)
    return np.clip(cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC) / 2, -1, 1)


def line(glyph: np.ndarray, width: float, rough: float = 0.5, seed: int = 1) -> np.ndarray:
    """0..1: a pen line `width` px wide along the edge of `glyph` (bool). `rough` 0 is a ruler's line, 1 a scratchy one."""
    g = glyph.astype(np.uint8)
    if rough > 0:
        rng, h = np.random.default_rng(seed), g.shape[0]
        amp, cell = rough * width * 0.45, max(4 * width, h / 5)
        yy, xx = np.mgrid[0:g.shape[0], 0:g.shape[1]].astype(np.float32)
        g = (cv2.remap(g.astype(np.float32), xx + amp * _noise(g.shape, cell, rng), yy + amp * _noise(g.shape, cell, rng), cv2.INTER_LINEAR) > 0.5).astype(np.uint8)
    away = cv2.distanceTransform(1 - g, cv2.DIST_L2, 5) - cv2.distanceTransform(g, cv2.DIST_L2, 5)
    half = np.full(g.shape, width / 2, np.float32)
    if rough > 0:
        half *= 1 + 0.45 * rough * _noise(g.shape, 3 * width, rng) + 0.25 * rough * _noise(g.shape, max(2.0, 0.8 * width), rng)
    return np.clip(half - np.abs(away - 0.3 * width) + 0.5, 0, 1)


def ink_in(img: np.ndarray, mask: np.ndarray, beyond: bool = False) -> tuple[np.ndarray, bool]:
    """(the drawn lines inside `mask`, whether they are darker than their ground). A mask made for erasing covers the letters whole, hollow insides and all.
    With `beyond`, the lines of the same ink in the whole picture: what is ink is still settled under the mask, for a picture that is mostly black says "light on dark"."""
    g = img.astype(np.float32).mean(axis=2) if img.ndim == 3 else img.astype(np.float32)
    v = g[mask]; lo, mid, hi = np.percentile(v, [4, 50, 96])
    ring = (cv2.dilate(mask.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0) & ~mask
    ground = float(np.median(g[ring])) if ring.sum() > 30 else mid
    dark = ground - lo >= hi - ground
    k = np.ones((15, 15), np.uint8)
    soft = cv2.GaussianBlur(g, (0, 0), 0.8)
    here = cv2.GaussianBlur(cv2.morphologyEx(soft, cv2.MORPH_CLOSE if dark else cv2.MORPH_OPEN, k), (0, 0), 3)          # the ground, light and shade with it
    off = (here - g) if dark else (g - here)
    return (mask | beyond) & (off > max(18.0, 0.45 * float(np.percentile(off[mask], 95)))), dark


def stroke(ink: np.ndarray) -> float:
    """How thick its strokes are, px: their area over their length. A skeleton breaks up on lines two pixels wide."""
    big = cv2.resize(ink.astype(np.float32), None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC) > 0.5
    edge = cv2.findContours(big.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]
    return 2 * float(big.sum()) / max(sum(cv2.arcLength(c, True) for c in edge), 1.0) / 4


def measured(img: np.ndarray, mask: np.ndarray) -> dict | None:
    """What the source's lettering says of its line: {"width", "color"}. Whether the letters are hollow is for the eye: thin
    handwriting shuts in as much ground as an outline does, and a worn outline is full of gaps."""
    ys, xs = np.nonzero(mask)
    if len(ys) < 60:
        return None
    y0, y1, x0, x1 = max(0, ys.min() - 12), ys.max() + 13, max(0, xs.min() - 12), xs.max() + 13
    img, mask = img[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    ink, _ = ink_in(img, mask)
    if ink.sum() < 40:
        return None
    width = stroke(ink)
    px = img[ink].reshape(int(ink.sum()), -1).astype(np.float32); g = px.mean(1)
    return {"width": round(width, 2), "color": [int(v) for v in np.median(px[g <= np.percentile(g, 40)], axis=0)]}


def _paper(img: np.ndarray, use: np.ndarray, seed: int = 3) -> np.ndarray:
    """A sheet of the ground's own grain, pieced from bare places near by, its pieces laid over each other so that no seam shows."""
    P = img.astype(np.float32); u = use.astype(np.float32)
    w = cv2.GaussianBlur(u, (0, 0), 2)
    rest = np.where(use[..., None], P - cv2.GaussianBlur(P * u[..., None], (0, 0), 2) / np.maximum(w, 1e-4)[..., None], 0)
    n = 8; H, W = use.shape; rng = np.random.default_rng(seed)
    ok = cv2.erode(use.astype(np.uint8), np.ones((n, n), np.uint8), anchor=(0, 0), borderValue=0); ys, xs = np.nonzero(ok[:max(1, H - n), :max(1, W - n)])
    out, sq = np.zeros((H + n, W + n, 3), np.float32), np.zeros((H + n, W + n, 1), np.float32)
    if len(ys) >= 20:                                              # the even places: a piece with a line's soft edge in it would sprinkle dark specks over the ground
        g = rest.mean(axis=2); e = cv2.boxFilter(g * g, -1, (n, n), anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)[ys, xs]
        calm = e <= np.percentile(e, 45); ys, xs = ys[calm], xs[calm]
    if len(ys) < 20:
        sd = float(rest[use].std()) if use.any() else 0.0
        return cv2.GaussianBlur(rng.standard_normal((H, W)).astype(np.float32), (0, 0), 0.7)[..., None] * sd * 1.8 * np.ones(3, np.float32)
    win = np.outer(*(np.sin(np.pi * (np.arange(n) + 0.5) / n),) * 2).astype(np.float32)[..., None]
    for y in range(0, H, n // 2):
        for x in range(0, W, n // 2):
            i = rng.integers(len(ys)); out[y:y + n, x:x + n] += win * rest[ys[i]:ys[i] + n, xs[i]:xs[i] + n]; sq[y:y + n, x:x + n] += win ** 2
    return (out / np.sqrt(np.maximum(sq, 1e-4)))[:H, :W]


def passing(img: np.ndarray, mask: np.ndarray, tall: float) -> np.ndarray:
    """Lines of the drawing that run on under the lettering (a board's edge, a shutter's slats): straight, longer than a letter, and in good part outside `mask`."""
    ink, _ = ink_in(img, mask, beyond=True)
    out = np.zeros(mask.shape, np.uint8); H, W = mask.shape
    depth = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
    near = cv2.dilate(ink.astype(np.uint8), np.ones((2, 2), np.uint8)) > 0
    segs = cv2.HoughLinesP(ink.astype(np.uint8) * 255, 1, np.pi / 360, 22, minLineLength=max(18, 1.1 * tall), maxLineGap=5)
    for x0, y0, x1, y1 in ([] if segs is None else np.asarray(segs).reshape(-1, 4)):
        n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        xs, ys = np.linspace(x0, x1, n).round().astype(int), np.linspace(y0, y1, n).round().astype(int)
        inside = mask[ys, xs]; free = ~inside
        if inside.any() and free.sum() >= max(9, 0.35 * tall) and ink[ys, xs][free].mean() > 0.75:
            d = np.array([x1 - x0, y1 - y0], float) / max(n - 1, 1)
            ends = []
            for p, way in ((np.array([x0, y0], float), -d), (np.array([x1, y1], float), d)):      # on to where the line really ends: the search returns it in pieces
                last, miss, left = p, 0, 0.5 * tall                      # not far: a letter's stroke may lie in the same direction
                while miss <= 3 and left > 0:
                    left -= 1
                    p = p + way; x, y = int(round(p[0])), int(round(p[1]))
                    if not (0 <= x < W and 0 <= y < H):
                        break
                    miss = 0 if near[y, x] else miss + 1
                    last = last if miss else p
                ends.append(tuple(int(round(c)) for c in last))
            # a line that ends deep among the letters is one of their strokes, met by a line from outside; one that crosses, or grazes them, is the drawing's
            m_ = int(np.hypot(ends[1][0] - ends[0][0], ends[1][1] - ends[0][1])) + 1
            way = depth[np.linspace(ends[0][1], ends[1][1], m_).round().astype(int), np.linspace(ends[0][0], ends[1][0], m_).round().astype(int)]
            if way.max() <= min(2.5, 0.2 * tall) or max(way[0], way[-1]) == 0:
                cv2.line(out, ends[0], ends[1], 1, 1)
    return (cv2.dilate(out, np.ones((3, 3), np.uint8)) > 0) & ink


def frame(img: np.ndarray, mask: np.ndarray, ink: np.ndarray, tall: float) -> np.ndarray:
    """What of `ink` belongs to the board and not to the lettering on it, though the mask covers it: ink on or beyond the board's drawn edges, and an edge drawn in
    pieces, thin strokes one after another along the text with every letter on the same side of them."""
    from . import surface
    out = np.zeros(ink.shape, bool); ys, xs = np.nonzero(ink)
    if len(xs) < 60:
        return out
    q = surface.order_page(cv2.boxPoints(cv2.minAreaRect(np.argwhere(mask)[:, ::-1].astype(np.float32))))
    long, high = np.hypot(*(q[1] - q[0])), np.hypot(*(q[3] - q[0]))
    if long < 1.8 * high or abs(q[1][0] - q[0][0]) < 0.7 * long:
        return out
    edges = surface.board_edges(img.astype(np.float32).mean(axis=2), mask, q)
    if edges is not None:
        drawn, _ = ink_in(img, mask, beyond=True); Y, X = np.indices(mask.shape)
        for (l, r, x0, x1), side in zip(edges, (-1, 1)):
            past = side * (Y - (l + (r - l) * (X - x0) / (x1 - x0))) > -1.5
            _, lab = cv2.connectedComponents((drawn & past).astype(np.uint8), connectivity=8)       # past the edge, what runs on outside the mask is the drawing's; a letter's own tip does not
            sizes = np.bincount(lab[past & ~mask], minlength=lab.max() + 1); goes_on = sizes >= max(40, 2 * tall); goes_on[0] = False
            out |= goes_on[lab] & ink & past
    along = (q[1] - q[0]) / long; across = np.array([-along[1], along[0]])
    n, lab, st, mid = cv2.connectedComponentsWithStats((ink & ~out).astype(np.uint8), connectivity=8)
    thin, letters = [], np.zeros(ink.shape, bool)
    for i in range(1, n):
        P = np.argwhere(lab == i)[:, ::-1].astype(float)
        if len(P) < 4:
            continue
        val, vec = np.linalg.eigh(np.cov(P.T)); L, W = np.sqrt(12 * np.maximum(val[::-1], 0)); lean = np.degrees(np.arccos(min(1.0, abs(float(vec[:, 1] @ along)))))
        if W <= max(3.0, 0.07 * tall) and L >= 2.5 * W and lean < (20 if L > 0.3 * tall else 35):
            thin.append((i, P, L))
        else:
            letters |= lab == i
    if not thin or not letters.any():
        return out
    ly, lx = np.nonzero(letters); lu, lv = np.stack([lx, ly], 1) @ along, np.stack([lx, ly], 1) @ across
    for side in (-1, 1):
        row = []
        for i, P, L in thin:
            u, v = P @ along, P @ across; near = (lu > u.min() - 0.25 * tall) & (lu < u.max() + 0.25 * tall)
            if near.any() and side * (np.median(v)) > (side * lv[near]).max() - 0.05 * tall:
                row.append((i, L))
        if sum(L for _, L in row) >= (1.1 if len(row) > 2 else 2.2) * tall:                  # one stroke may be a letter's; a row of them is an edge
            out |= np.isin(lab, [i for i, _ in row])
    return out


def lift(img: np.ndarray, mask: np.ndarray, grow: int = 1, keep: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(the page with the ink lines under `mask` gone, what was changed). Only the lines are filled, from the bare ground on both sides of them: the board
    between them stays as it was drawn, with its light and its grain. For lettering drawn in line on a plain or shaded ground."""
    ys, xs = np.nonzero(mask); p = 28
    y0, y1, x0, x1 = max(0, ys.min() - p), ys.max() + p, max(0, xs.min() - p), xs.max() + p
    I, m = img[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    ink, dark = ink_in(I, m)
    parts = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)[2][1:]
    big = sorted(max(w, h) for _, _, w, h, a in parts if a >= 12)
    tall = float(np.median(big[len(big) // 2:])) if big else 20.0
    stays = passing(I, m, tall)
    stays |= frame(I, m, ink & ~stays, tall)
    if keep is not None:
        stays |= keep[y0:y1, x0:x1] & ink
    ink &= ~stays
    k = (cv2.dilate(ink.astype(np.uint8), np.ones((2 * grow + 1,) * 2, np.uint8)) > 0) & (cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~stays
    g = cv2.GaussianBlur(I.astype(np.float32).mean(axis=2), (0, 0), 0.6); inner = m & ~k
    mid = float(np.median(g[inner])) if inner.sum() > 40 else float(np.percentile(g[m], 75 if dark else 25))
    use = ~k & (np.abs(g - mid) < max(22.0, 0.28 * mid))                                          # the board, not the black beside it nor the drawing's lines
    use = cv2.erode(use.astype(np.uint8), np.ones((2, 2), np.uint8)) > 0
    P = I.astype(np.float32); num, den = 0.0, 0.0
    for s in (1.2, 2.5, 5, 12, 30):
        num, den = num + cv2.GaussianBlur(P * use[..., None], (0, 0), s) / s ** 2, den + cv2.GaussianBlur(use.astype(np.float32), (0, 0), s) / s ** 2
    ground = np.where(den[..., None] > 1e-5, num / np.maximum(den, 1e-5)[..., None], np.median(P[use], axis=0) if use.any() else mid)
    a = np.where(k, np.maximum(cv2.GaussianBlur(k.astype(np.float32), (0, 0), 0.6), 0.85), 0)[..., None]
    rim = (cv2.dilate(k.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~k & ~stays       # the colour a compressed picture leaves round a black line
    tint = np.abs((P - P.mean(axis=2, keepdims=True)) - (ground - ground.mean(axis=2, keepdims=True))).max(axis=2)
    a = np.where((rim & (tint > 5))[..., None], 0.8, a)
    out, took = img.copy(), np.zeros(mask.shape, bool)
    out[y0:y1, x0:x1] = np.clip(P * (1 - a) + (ground + _paper(I, use)) * a, 0, 255).round().astype(np.uint8); took[y0:y1, x0:x1] = k
    return out, took


def standing(source: np.ndarray, page: np.ndarray, place: np.ndarray, size: float) -> list:
    """Boxes of the source's ink that still stands inside `place` (where the sign's letters go) and is as tall as a good part of a letter:
    a piece of the old lettering that the mask missed, often the character cut off by whatever stands before the sign, or a line of the drawing."""
    if place.sum() < 60:
        return []
    ink, _ = ink_in(source, place)
    if ink.sum() < 5:
        return []
    g = source.astype(np.float32).mean(axis=2)
    far = abs(float(np.median(g[ink])) - float(np.median(g[place & ~ink]))) if (place & ~ink).any() else 40.0        # on a dark panel ink and ground lie close together
    same = np.abs(source.astype(np.float32) - page.astype(np.float32)).max(axis=2) < min(12.0, 0.3 * far)
    n, _, st, _ = cv2.connectedComponentsWithStats((ink & same).astype(np.uint8), connectivity=8)
    return [[int(x), int(y), int(x + w), int(y + h)] for x, y, w, h, a in st[1:n] if max(w, h) >= 0.4 * size and a >= 0.6 * size]


def cmd_lift(a) -> None:
    img = load_rgb(a.image)
    mask, keep = load_mask(a.mask, img.shape[:2]), load_mask(a.keep, img.shape[:2]) if a.keep else None
    out, took = lift(img, mask, a.grow, keep)
    save_rgb(out, a.out)
    left = int((ink_in(img, mask)[0] & ~took).sum())
    print(f"lifted {int(took.sum())} px of ink lines, the ground between them untouched -> {a.out}."
          + (f" {left} px of ink under the mask were taken for the drawing's (a board's edge, lines that run on) and stay." if left else "")
          + " Look at it at 2x beside the source: a stroke of a letter still standing was outside the mask, or lay in a line of the drawing;"
          " a line of the drawing that went with the letters can be held with --keep MASK")
