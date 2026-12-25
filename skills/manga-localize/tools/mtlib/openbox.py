"""Caption boxes that overlap with no line between them, each centred in the box the reader sees.

Two boxes drawn one over the corner of the other are one piece of white paper. Their regions are cut apart somewhere in the
overlap, and each text used to be centred in what the cut left it: the upper one stood 32 px too high in its drawn box and the
lower one 41 px too low. Here the open side of each region is followed over
the paper to the line the artist drew, the text is centred between the drawn lines, and the two blocks are pushed apart again
only if less than a line's pitch is left between them. Sizes and breaks are not touched."""
from __future__ import annotations

import cv2
import numpy as np

STRAIGHT = 0.97          # share of its bounding box a region fills to count as a drawn box
LINE = 0.35              # share of a row that is dark where a box's edge is drawn


def _edge(gray: np.ndarray, x0: int, x1: int, y: int, step: int, most: int):
    """From row y outward over blank paper to the drawn line: its row, or None when art or the end of the reach comes first."""
    for k in range(1, most + 1):
        r = y + step * k
        if not 0 <= r < gray.shape[0]:
            return None
        dark = float((gray[max(0, r - 3):r + 4, x0:x1] < 120).any(0).mean())      # seven rows: a drawn line is seldom quite level
        if dark >= LINE:
            return r
        if dark > 0.1 and float((gray[max(0, r + min(step, 0) * 12):r + max(step, 0) * 12 + 1, x0:x1] < 120).any(0).mean()) < LINE:
            return None                                      # art or tone, and no line just beyond it
    return None


def boxes(gray: np.ndarray, masks: dict) -> dict:
    """{id: (top, bottom)} of the drawn box, for each region whose open side runs into another region's paper."""
    out, B = {}, {}
    for i, m in masks.items():
        ys, xs = np.nonzero(m)
        if len(ys) and len(ys) >= STRAIGHT * (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1):
            B[i] = tuple(int(v) for v in (xs.min(), ys.min(), xs.max(), ys.max()))
    for i, (x0, y0, x1, y1) in B.items():
        pad = max(3, (x1 - x0) // 30)
        top, bottom = (_edge(gray, x0 + pad, x1 - pad, y, s, y1 - y0) for y, s in ((y0, -1), (y1, 1)))
        lo, hi = (y0 if top is None else top), (y1 if bottom is None else bottom)
        near = max(12, (y1 - y0) // 20)                      # further out than the ordinary gap between a mask and its line
        for j, (a0, b0, a1, b1) in B.items():
            across = min(x1, a1) - max(x0, a0)
            if j == i or across < 0.1 * min(x1 - x0, a1 - a0):
                continue
            if (y0 - lo > near and b0 < y0 and b1 > lo) or (hi - y1 > near and b1 > y1 and b0 < hi):
                out[i] = (lo, hi)
    return out


def shifts(drawn: dict, fits: dict, masks: dict) -> dict:
    """{id: px down} for every region in `drawn`; `fits` holds each one's fit (top, block_h, line_h) at page scale."""
    at = {i: (drawn[i][0] + drawn[i][1]) / 2 for i in drawn if fits.get(i)}
    span = {i: np.nonzero(masks[i].any(0))[0][[0, -1]] for i in at}
    order = sorted(at, key=lambda i: at[i])
    for a, b in zip(order, order[1:]):
        if min(span[a][1], span[b][1]) <= max(span[a][0], span[b][0]):
            continue
        need = max(fits[a]["line_h"], fits[b]["line_h"])
        gap = (at[b] - fits[b]["block_h"] / 2) - (at[a] + fits[a]["block_h"] / 2)
        if gap < need:
            at[a] -= (need - gap) / 2
            at[b] += (need - gap) / 2
    return {i: at[i] - (fits[i]["top"] + fits[i]["block_h"] / 2) for i in at}
