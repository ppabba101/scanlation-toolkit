"""What lies under a piece of lettering: one even colour, a smooth run of colour (a painted sky, a glow, a tinted balloon), or drawing.

The network that restores drawings leaves its own texture on a smooth ground: a tint, a faint ghost of the letters. There the colour only has to
be carried on from the rim, which is arithmetic (a membrane stretched over the gap) and leaves nothing to see. So `restore` and `balloons` ask here
first, place by place, and the network gets what is really drawn."""
from __future__ import annotations

import cv2
import numpy as np

from .common import dilate

EDGE = 12.0           # a pixel that stands out this much from its surroundings (0-255) is drawing, not grain
SHARE = 0.004         # and this share of the rim may do so: a stray speck, no line that runs under the letters


def _mean(img: np.ndarray, where: np.ndarray, sigma: float) -> np.ndarray:
    """A blur that takes only the pixels in `where` into account."""
    w = where.astype(np.float32)
    n = cv2.GaussianBlur(w, (0, 0), sigma)
    return cv2.GaussianBlur(img.astype(np.float32) * w[..., None], (0, 0), sigma) / np.maximum(n, 1e-4)[..., None]


def kind(img: np.ndarray, ring: np.ndarray) -> str:
    """"even", "smooth" or "drawn", by the bare pixels round the lettering."""
    if ring.sum() < 60:
        return "drawn"
    ys, xs = np.nonzero(ring)
    b = np.s_[max(0, ys.min() - 8):ys.max() + 9, max(0, xs.min() - 8):xs.max() + 9]
    im, r = img[b].astype(np.float32), ring[b]
    off = np.abs(im - _mean(im, r, 4.0)).max(axis=2)[r]
    if (off > EDGE).mean() > SHARE:
        return "drawn"
    lo, hi = np.percentile(im[r], [2, 98], axis=0)
    return "even" if (hi - lo).max() <= (16 if lo.min() > 225 else 8) else "smooth"      # white paper in a JPEG is never quite one white


def membrane(img: np.ndarray, mask: np.ndarray, passes: int = 60) -> np.ndarray:
    """The masked pixels as the smoothest surface that meets their rim, coarse to fine. The rim is read through a small blur, so that its grain is not drawn
    out into streaks; the same grain is laid over the result."""
    ys, xs = np.nonzero(mask)
    b = np.s_[max(0, ys.min() - 24):ys.max() + 25, max(0, xs.min() - 24):xs.max() + 25]
    im, m = img[b].astype(np.float32), mask[b]
    ok = ~m
    base = np.where(m[..., None], 0, _mean(im, ok, 2.0))
    levels = [(base, ok.astype(np.float32))]
    while min(levels[-1][1].shape) > 4 and len(levels) < 9:
        a, w = levels[-1]
        size = ((w.shape[1] + 1) // 2, (w.shape[0] + 1) // 2)
        n = cv2.resize(w, size, interpolation=cv2.INTER_AREA)
        s = cv2.resize(a * w[..., None], size, interpolation=cv2.INTER_AREA)
        levels.append((s / np.maximum(n, 1e-6)[..., None], n))
    a, w = levels[-1]
    u = np.where((w > 0)[..., None], a, a[w > 0].mean(axis=0) if (w > 0).any() else 0).astype(np.float32)
    k = np.array([[0, .25, 0], [.25, 0, .25], [0, .25, 0]], np.float32)
    for a, w in reversed(levels):
        u = cv2.resize(u, (w.shape[1], w.shape[0]), interpolation=cv2.INTER_LINEAR)
        hole = (w <= 0)[..., None]
        u = np.where(hole, u, a)
        for _ in range(passes):
            u = np.where(hole, cv2.filter2D(u, -1, k, borderType=cv2.BORDER_REPLICATE), a)
    near = dilate(m, 14) & ~dilate(m, 2)
    sd = float(np.std((im - _mean(im, ok, 2.0))[near])) if near.any() else 0.0
    if sd > 0.6:
        u = u + np.random.default_rng(7).normal(0, min(sd, 4.0), m.shape)[..., None]
    out = img.copy()
    out[b] = np.where(m[..., None], np.clip(np.rint(u), 0, 255), img[b]).astype(np.uint8)
    return out


def carry_on(img: np.ndarray, mask: np.ndarray, reach: int = 9) -> tuple[np.ndarray, np.ndarray, int]:
    """(page, what is left to restore, places done). Letters that stand close together are one place: a line that runs between two of them must count for both."""
    out, left, done = img, mask.copy(), 0
    if not mask.any():
        return out, left, 0
    n, lab = cv2.connectedComponents(dilate(mask, reach).astype(np.uint8), connectivity=8)
    for i in range(1, n):
        ys, xs = np.nonzero(lab == i)
        b = np.s_[max(0, ys.min() - 20):ys.max() + 21, max(0, xs.min() - 20):xs.max() + 21]
        blob = (lab[b] == i) & mask[b]
        ring = dilate(blob, reach) & ~dilate(mask[b], 2)
        if kind(img[b], ring) == "drawn":
            continue
        piece = out[b].copy()
        full = mask[b]                                       # a neighbour's letters are no ground to read the colour from
        got = membrane(piece, full)
        piece[blob] = got[blob]
        out = out.copy() if out is img else out
        out[b] = piece
        left[b] &= ~blob
        done += 1
    return out, left, done


def speckle(img: np.ndarray, tone: np.ndarray, paint: np.ndarray, where: np.ndarray, reach: int = 16, faint: int = 14) -> np.ndarray:
    """The grain that a compressed picture (JPEG, WebP) has round its lettering: a few shades off the ground, up to two blocks away from the ink. Fill only the
    letters and it stays behind as a faint outline of the source, which shows on a bright or a high-contrast screen.

    Only where the ground is one even colour, so paper with a grain, a tone or a gradient is left alone, and never beside anything drawn, whose soft edge is as
    pale. `paint` is what is filled, `where` the ground it may touch (the balloon's inside)."""
    off = np.abs(img.astype(np.int16) - np.round(tone).astype(np.int16)).max(axis=2)
    near = dilate(paint, reach)
    away = where & ~near & (off <= faint)
    if away.sum() < 200 or (off[away] <= 1).mean() < 0.97:
        return np.zeros(paint.shape, bool)
    return near & where & ~paint & (off > 0) & (off <= faint) & ~dilate((off > faint) & ~paint, 3)
