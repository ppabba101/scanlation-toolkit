"""Where a set block of text looks centred in its balloon.

The middle of a balloon's area is not where the eye puts the middle: a bulge on one side, a waist or a tail pulls it away, and a block fitted for
size had been pushed up to where the balloon is widest (a text 80 px too high in a balloon with a waist; another left of the middle in a jagged one).
What is seen is the white left round the block. So once the lines and the size stand, the block slides as one piece to where the white on its left and
right, and above and below it, is most nearly equal. It may come out a little smaller when only that lets it reach the place.

Two things about the area it is given. The area may run out through a gap in the drawn outline into the picture behind (`sealed` closes such gaps
before anything is measured). And where two texts share one balloon the cut between them is not drawn: a text may stand a little over it (`room`),
though it is still balanced in its own part."""
from __future__ import annotations

import os
import sys

import cv2
import numpy as np

from .common import bounds, nz

REACH = 0.32             # how far it may slide, as a share of the balloon's width and height
SCALES = (1.0, 0.95, 0.9)
SMALLER = 9.0            # what a smaller size costs, in type sizes of unevenness: at 0.9 it must gain most of one
STAY = 0.12              # what the way there costs, so that an even balloon leaves the block alone


def _runs(m: np.ndarray, axis: int, back: bool) -> np.ndarray:
    """For every pixel, how many pixels of the mask follow one another from it in one direction, itself included."""
    a = np.moveaxis(m, axis, 0)
    if back:
        a = a[::-1]
    out, run = np.zeros(a.shape, np.int32), np.zeros(a.shape[1], np.int32)
    for i in range(a.shape[0] - 1, -1, -1):
        run = np.where(a[i], run + 1, 0)
        out[i] = run
    return np.moveaxis(out[::-1] if back else out, 0, axis)


def sealed(mask: np.ndarray, page: np.ndarray, at: tuple, size: float) -> np.ndarray:
    """The part of the area round `at` that the drawn lines close off, gaps up to about a letter's height counted as closed. The area itself when
    what is left is too small to be the balloon, or the area had no leak."""
    whole, b = mask, bounds(mask, int(round(0.5 * size)) + 4)
    if b is None:
        return mask
    x0, y0, x1, y1 = b
    mask, page, at = mask[y0:y1, x0:x1], page[y0:y1, x0:x1], (at[0] - x0, at[1] - y0)
    grey = page if page.ndim == 2 else page[..., :3].mean(2)
    white = (mask & (grey > 128)).astype(np.uint8)
    white = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) & mask.astype(np.uint8)       # specks are no outline
    for share in (0.5, 0.35):
        r = max(2, int(round(share * size)))
        disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        core = cv2.erode(cv2.copyMakeBorder(white, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0), disc)[1:-1, 1:-1]
        n, lab = cv2.connectedComponents(core)
        if n < 2:
            continue
        ys, xs = np.nonzero(lab)
        near = int(np.argmin((xs - at[0]) ** 2 + (ys - at[1]) ** 2))
        part = cv2.dilate((lab == lab[ys[near], xs[near]]).astype(np.uint8), disc) & white
        if part.sum() >= 0.3 * mask.sum():
            if part.sum() >= 0.93 * mask.sum():
                return whole
            out = np.zeros(whole.shape, bool)
            out[y0:y1, x0:x1] = part > 0
            return out
    return whole


def settle(fit: dict, widths: list, mask: np.ndarray, margin: float, least: float = 0.0, room: np.ndarray | None = None) -> dict | None:
    """`fit` moved (and at most a tenth smaller) to where it stands evenly, or None when it stands well already. `widths`: the drawn width of each line."""
    ys, xs = nz(mask)
    if len(ys) < 100:
        return None
    x0, y0 = int(xs.min()), int(ys.min())
    k = max(1, int(round(fit["size"] / 14)))                       # worked out on every k-th pixel
    m = mask[y0:ys.max() + 1, x0:xs.max() + 1][::k, ::k]
    m = np.pad(m, 1)
    H, W = m.shape
    left, right = _runs(m, 1, True), _runs(m, 1, False)
    # above and below, only the part wide enough to hold a good share of the text counts: a tail, or the thin end of a part cut from its neighbour, is
    # white that no text could use
    d = int(round(0.6 * fit["block_w"] / k)) | 1
    broad = cv2.morphologyEx(np.pad(m, d).astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d)))[d:-d, d:-d] > 0
    if broad.sum() < 0.4 * m.sum():
        broad = m
    up, down = _runs(broad, 0, True), _runs(broad, 0, False)
    if room is None:
        free = (left, right)
    else:
        q = np.pad((room | mask)[y0:ys.max() + 1, :][::k, :], ((1, 1), (0, 0)))
        free = tuple(_runs(q, 1, b)[:, np.clip((np.arange(W) - 1) * k + x0, 0, mask.shape[1] - 1)] / k for b in (True, False))
    cx, cy = (fit["cx"] - x0) / k + 1, (fit["top"] + fit["block_h"] / 2 - y0) / k + 1
    X = np.unique(np.clip(np.round(np.append(np.arange(-REACH * W, REACH * W + 1), 0) + cx).astype(int), 1, W - 2))
    Y = np.unique(np.clip(np.append(np.arange(-REACH * H, REACH * H + 1), 0) + cy, 1, H - 2))
    gx, gy = (a.ravel() for a in np.meshgrid(X, Y))
    size, mg, best, now = fit["size"] / k, margin / k, None, None

    def cost(scale, gx, gy):
        cap, line, hh = fit["cap_h"] * scale / k, fit["line_h"] * scale / k, fit["block_h"] * scale / k
        ok, L, R = np.ones(len(gx), bool), np.zeros(len(gx)), np.zeros(len(gx))
        n = max(2, int(np.ceil(cap)) + 1)
        for i, w in enumerate(widths):
            half = w * scale / k / 2
            rows = np.floor((gy - hh / 2 + i * line)[:, None] + np.linspace(0, cap, n)[None]).astype(int)
            ok &= (rows.min(1) >= 1) & (rows.max(1) < H - 1)
            rows = np.clip(rows, 0, H - 1)
            a, b = left[rows, gx[:, None]] - half, right[rows, gx[:, None]] - half
            ok &= (free[0][rows, gx[:, None]].min(1) - half >= mg) & (free[1][rows, gx[:, None]].min(1) - half >= mg)
            L += a.mean(1) / len(widths)
            R += b.mean(1) / len(widths)
        # above and below: over the middle of the first and last lines, by the median, so that a tail does not count as room
        T, B = np.zeros(len(gx)), np.zeros(len(gx))
        for w, y, run, out in ((widths[0], gy - hh / 2, up, "T"), (widths[-1], gy + hh / 2, down, "B")):
            cols = np.clip(np.round(gx[:, None] + np.linspace(-0.4, 0.4, 9)[None] * max(widths[0], widths[-1], 0.6 * max(widths)) * scale / k).astype(int), 0, W - 1)
            v = np.median(run[np.clip(np.round(y).astype(int), 0, H - 1)[:, None], cols], axis=1)
            if out == "T":
                T = v
            else:
                B = v
        ok &= (T >= mg) & (B >= mg) if room is None else (T + B >= 2 * mg)
        c = (np.abs(L - R) / 2 + np.abs(T - B) / 2) / size + STAY * np.hypot(gx - cx, gy - cy) / size + SMALLER * (1 - scale)
        return np.where(ok, c, 1e9)
    # (a block may stand with its middle outside its own part, a narrow piece cut from a shared balloon: it is weighed at the part's edge)
    now = float(cost(1.0, np.array([int(np.clip(round(cx), 0, W - 1))]), np.array([cy]))[0])
    for scale in SCALES:
        if scale < 1 and fit["size"] * scale < least:
            break
        c = cost(scale, gx, gy)
        j = int(np.argmin(c))
        if c[j] < 1e8 and (best is None or c[j] < best[0] - 1e-6):
            best = (float(c[j]), scale, int(gx[j]), float(gy[j]))
    if os.environ.get("BALANCE_SHOW"):
        print("balance", [round(v) for v in (fit["cx"], fit["top"], fit["block_w"], fit["block_h"])], "size", round(fit["size"], 1), "margin", round(margin, 1),
              "now", round(now, 2), "best", best and [round(v, 2) for v in best], file=sys.stderr)
    if best is None or best[0] > now - 0.25:
        return None
    _, scale, bx, by = best
    out = {**fit, "cx": int(round((bx - 1) * k + x0)), **{q: fit[q] * scale for q in ("size", "cap_h", "line_h", "block_w", "block_h")}}
    out["top"] = (by - 1) * k + y0 - out["block_h"] / 2
    out["settled"] = [round(out["cx"] - fit["cx"]), round(out["top"] + out["block_h"] / 2 - fit["top"] - fit["block_h"] / 2)]
    return out
