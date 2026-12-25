"""Lettering that lies ON a surface drawn in perspective: a signboard, a wall, the side of a van,
a banner, a book cover. (The case it was written for: a tall sign seen at an angle, its name stacked down
the board and narrowing with it; level type pasted on such a board looks stuck on.)

The surface is described by a QUAD: the four page points where the corners of the text's own
rectangle land, in the TEXT's frame: top-left, top-right, bottom-right, bottom-left of the
lettering as a reader of it would name them. That one description covers a turn (text running
up a wall), a slant and a true 3D tilt. The text is laid out flat, then projected.

  quad      — measure a quad from the source lettering's mask or from hand-given corners,
              print how strongly it converges, save it, and draw it with a grid for a look
  render    — used by `letter` for any region that has "quad"
"""
from __future__ import annotations

import itertools
import json
import math
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import typeface
from .common import die, load_mask, load_rgb, parse_color, save_rgb, write_json

SS = 3            # the flat text is drawn this many times larger than it lands, then projected


# ---------------------------------------------------------------- geometry

def _area(q) -> float:
    q = np.asarray(q, float)
    x, y = q[:, 0], q[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _convex(q) -> bool:
    q = np.asarray(q, float)
    s = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        s.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    return all(v > 1e-6 for v in s) or all(v < -1e-6 for v in s)


def _clockwise(q) -> bool:
    """Do the corners run clockwise on the page (y down), as top-left, top-right, bottom-right, bottom-left of
    any upright or turned text do? Anticlockwise corners are a mirror image: the text would be set backwards."""
    q = np.asarray(q, float)
    x, y = q[:, 0], q[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) > 0


def load_quad(q, base_dir: str = "."):
    """A quad given inline ([[x,y]x4]) or as the path of a file written by `mt quad`."""
    if isinstance(q, str):
        p = q if os.path.isabs(q) else os.path.join(base_dir, q)
        if not os.path.isfile(p):
            die(f"quad file not found: {p}")
        q = json.load(open(p))
    if isinstance(q, dict):
        q = q["quad"] if q.get("quad") is not None else [q["top"][0], q["top"][-1], q["bottom"][-1], q["bottom"][0]] if q.get("top") and q.get("bottom") else q
    q = np.asarray(q, float)
    if q.shape != (4, 2):
        die(f"a quad is four [x, y] points (top-left, top-right, bottom-right, bottom-left of the TEXT): got {q.tolist()}")
    if not _convex(q):
        die(f"quad corners are not in order round a convex shape (top-left, top-right, bottom-right, bottom-left): {q.tolist()}")
    if not _clockwise(q):
        die("quad corners run anticlockwise, which would set the text mirrored: give them as top-left, top-right, "
            f"bottom-right, bottom-left of the TEXT (`mt quad --pts` orders any four corners for you): {q.tolist()}")
    return q


def load_edges(q, base_dir: str = "."):
    """(top, bottom) of a surface that BENDS, as two rows of points along the text's own top and bottom, both from its first letter to its last;
    None for a flat one. Given inline as {"top": [...], "bottom": [...]} or in a file from `mt quad --top … --bottom …`."""
    if isinstance(q, str) and q.lower() != "auto":
        p = q if os.path.isabs(q) else os.path.join(base_dir, q)
        q = json.load(open(p)) if os.path.isfile(p) else None
    if not (isinstance(q, dict) and q.get("top") and q.get("bottom")):
        return None
    e = tuple(np.asarray(q[k], float) for k in ("top", "bottom"))
    if any(x.ndim != 2 or x.shape[1] != 2 or len(x) < 2 for x in e):
        die("\"top\" and \"bottom\" of a bent surface are rows of [x, y] points, two or more each, from the text's first letter to its last")
    return e


def _along(pts, n: int) -> np.ndarray:
    """n + 1 points evenly spaced along a hand-read row of points, its corners rounded: paper bends, it does not break."""
    def even(p, k):
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
        t = np.linspace(0, s[-1], k + 1)
        return np.stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])], 1)
    p = even(np.asarray(pts, float), 200)
    r = 12
    ends = np.concatenate([2 * p[0] - p[r:0:-1], p, 2 * p[-1] - p[-2:-r - 2:-1]])      # mirrored through its ends, so that these stay put
    k = np.hanning(2 * r + 3)[1:-1]
    return even(np.stack([np.convolve(ends[:, i], k / k.sum(), "valid") for i in (0, 1)], 1), n)


def _along_exact(p: np.ndarray, n: int) -> np.ndarray:
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    t = np.linspace(0, s[-1], n + 1)
    return np.stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])], 1)


def part_of(edges, within, n: int = 64) -> tuple:
    """The part [u0, v0, u1, v1] of a bent surface, as two rows of n + 1 points."""
    u0, v0, u1, v1 = within
    top, bot = (_along(e, 400) for e in edges)
    t = np.linspace(u0, u1, n + 1) * 400
    row = lambda p: np.stack([np.interp(t, np.arange(401), p[:, i]) for i in (0, 1)], 1)
    a, b = row(top), row(bot)
    return a + (b - a) * v0, a + (b - a) * v1


def _lay_bent(pm: np.ndarray, top: np.ndarray, bot: np.ndarray, S: float, canvas_wh) -> np.ndarray:
    """A flat picture (premultiplied RGBA) laid between two rows of points, column by column."""
    h, w = pm.shape[:2]
    cw, ch = canvas_wh
    n, k = len(top) - 1, 3
    both = np.concatenate([top, bot]) * S
    x0, y0 = np.maximum(0, np.floor(both.min(0)).astype(int) - 2)
    x1, y1 = np.minimum([cw, ch], np.ceil(both.max(0)).astype(int) + 2)
    out = np.zeros((ch, cw, 4), np.float32)
    if x1 <= x0 or y1 <= y0:
        return out
    mx = np.full(((y1 - y0) * k, (x1 - x0) * k), -10, np.float32)
    my = mx.copy()
    at = lambda p: (p * S - [x0, y0]) * k - 0.5
    for i in range(n):
        cell = np.float32([at(top[i]), at(top[i + 1]), at(bot[i + 1]), at(bot[i])])
        a, b = i * w / n, (i + 1) * w / n
        M = cv2.getPerspectiveTransform(cell, np.float32([[a, 0], [b, 0], [b, h], [a, h]]))
        m = np.zeros(mx.shape, np.uint8)
        cv2.fillConvexPoly(m, np.round(cell).astype(np.int32), 1)
        ys, xs = np.nonzero(m)
        if len(xs):
            p = M @ np.stack([xs, ys, np.ones(len(xs))])
            mx[ys, xs], my[ys, xs] = p[0] / p[2], p[1] / p[2]
    big = cv2.remap(pm, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    out[y0:y1, x0:x1] = cv2.resize(big, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    return out


def _lay_flat(pm: np.ndarray, quad: np.ndarray, S: float, canvas_wh) -> np.ndarray:
    """A flat picture laid on four corners, drawn three times as fine as the page and brought down: projected straight onto the page's own pixels,
    letters made narrow or set at a slant came out with a comb of steps along their edges."""
    h, w = pm.shape[:2]
    cw, ch = canvas_wh
    k = 3
    q = quad * S
    x0, y0 = np.maximum(0, np.floor(q.min(0)).astype(int) - 2)
    x1, y1 = np.minimum([cw, ch], np.ceil(q.max(0)).astype(int) + 2)
    out = np.zeros((ch, cw, 4), np.float32)
    if x1 <= x0 or y1 <= y0:
        return out
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32((q - [x0, y0]) * k))
    big = cv2.warpPerspective(pm, M, (int(x1 - x0) * k, int(y1 - y0) * k), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    out[y0:y1, x0:x1] = cv2.resize(big, (int(x1 - x0), int(y1 - y0)), interpolation=cv2.INTER_AREA)
    return out


def unit_h(quad) -> np.ndarray:
    """Homography taking the unit square (u right, v down) onto the quad."""
    return cv2.getPerspectiveTransform(np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]), np.float32(quad))


def sub_quad(quad, within) -> np.ndarray:
    """The part of a surface a region occupies: within = [u0, v0, u1, v1] in fractions of the
    surface's own width and height. Regions cut from one quad share its perspective exactly."""
    u0, v0, u1, v1 = within
    pts = np.float32([[[u0, v0], [u1, v0], [u1, v1], [u0, v1]]])
    return cv2.perspectiveTransform(pts, unit_h(quad))[0].astype(float)


def flat_size(quad) -> tuple[float, float]:
    """Width and height of the flat rectangle the text is laid out in: the mean of opposite sides."""
    q = np.asarray(quad, float)
    d = lambda a, b: float(np.hypot(*(q[a] - q[b])))
    return (d(0, 1) + d(3, 2)) / 2, (d(0, 3) + d(1, 2)) / 2


def describe(quad) -> dict:
    q = np.asarray(quad, float)
    d = lambda a, b: float(np.hypot(*(q[a] - q[b])))
    top, bot, left, right = d(0, 1), d(3, 2), d(0, 3), d(1, 2)
    ang = lambda a, b: math.degrees(math.atan2(q[b][1] - q[a][1], q[b][0] - q[a][0]))
    w, h = flat_size(q)
    conv = max(top, bot) / max(1e-6, min(top, bot)), max(left, right) / max(1e-6, min(left, right))
    # how far the sides are from parallel: 0 for a rectangle or any plain turn/slant
    fan_v = abs((ang(0, 3) - ang(1, 2) + 180) % 360 - 180)
    fan_h = abs((ang(0, 1) - ang(3, 2) + 180) % 360 - 180)
    return {"flat_wh": [round(w, 1), round(h, 1)], "baseline_angle": round(ang(0, 1), 1),
            "narrowing": [round(conv[0], 3), round(conv[1], 3)], "fan": [round(fan_h, 1), round(fan_v, 1)],
            "in_perspective": bool(max(conv) >= 1.08 or max(fan_h, fan_v) >= 3.0),
            "turned": bool(abs(((ang(0, 1) + 180) % 360) - 180) >= 4.0)}


def leaning(gray: np.ndarray, mask: np.ndarray):
    """(lean on the left, lean on the right) in degrees when the upright strokes of a line of lettering lean opposite ways at its two
    ends, else None. That is what a window or a board leaning away from the reader does to its writing: / on one side, \\ on the
    other. Slanted type leans one way throughout, and level type not at all, so neither is taken for it."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 400:
        return None
    x0, y0, w, h = int(xs.min()), int(ys.min()), int(np.ptp(xs)) + 1, int(np.ptp(ys)) + 1
    g, m = gray[y0:y0 + h, x0:x0 + w].astype(np.float32), mask[y0:y0 + h, x0:x0 + w] > 0
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    mag, ang = np.hypot(gx, gy), (np.degrees(np.arctan2(gy, gx)) + 90) % 180 - 90
    strong = m & (np.abs(ang) < 28)
    if not strong.any():
        return None
    strong &= mag > 0.35 * mag[m].max()
    side = []
    for a, b in ((0.0, 0.35), (0.65, 1.0)):
        k = np.zeros_like(strong)
        k[:, int(a * w):int(b * w)] = strong[:, int(a * w):int(b * w)]
        if k.sum() < 60:
            return None
        n = np.convolve(np.histogram(ang[k], bins=np.arange(-28, 29), weights=mag[k])[0], [1, 2, 3, 2, 1], "same")
        side.append(float(n.argmax()) - 27.5)
    return (round(side[0], 1), round(side[1], 1)) if side[0] * side[1] < 0 and min(map(abs, side)) >= 3 and abs(side[0] - side[1]) >= 8 else None


def _strokes(gray: np.ndarray, where: np.ndarray, tall: float, pad: int = 3, most: float = 38) -> np.ndarray:
    """The straight, more or less upright line pieces in `where`: (x, y, lean in degrees, length) each. Lean 0 = straight up and down, positive = /."""
    ys, xs = np.nonzero(where)
    x0, y0, x1, y1 = max(0, xs.min() - pad), max(0, ys.min() - pad), xs.max() + pad + 1, ys.max() + pad + 1; k = 3 if tall < 70 else 1
    g = cv2.resize(np.clip(gray[y0:y1, x0:x1], 0, 255).astype(np.uint8), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    L = cv2.createLineSegmentDetector().detect(g)[0]
    if L is None:
        return np.zeros((0, 4))
    L = L.reshape(-1, 4) / k + [x0, y0, x0, y0]; d = L[:, 2:] - L[:, :2]; n = np.hypot(*d.T); down = np.where(d[:, 1] < 0, -1, 1)
    a = np.degrees(np.arctan2(-d[:, 0] * down, d[:, 1] * down)); mid = (L[:, :2] + L[:, 2:]) / 2
    at = np.clip(mid.round().astype(int), 0, [where.shape[1] - 1, where.shape[0] - 1])
    ok = (n > 0.2 * tall) & (np.abs(a) < most) & where[at[:, 1], at[:, 0]]
    return np.column_stack([mid, a, n])[ok]


def uprights(gray: np.ndarray, mask: np.ndarray, quad) -> tuple[float, float] | None:
    """How the source's upright strokes lean at the left and at the right end of `quad`, in degrees (0 = straight up and down, positive = /); on a board seen
    at an angle the two differ. Where the board's own end is drawn close beside the text it has its say too: the eye holds the first letter against it.
    None when there are too few such strokes, or they do not agree."""
    q = np.asarray(quad, float)
    if np.degrees(abs(np.arctan2(*(q[1] - q[0])[::-1]))) > 40 or mask.sum() < 300:              # writing that runs steeply: "upright" is not up and down there
        return None
    edges = board_edges(gray, mask, quad)
    tall, x0, wide = float(np.hypot(*(q[3] - q[0]))), q[:, 0].min(), max(1.0, float(np.ptp(q[:, 0])))
    if edges is not None:
        tall = max(tall, 0.8 * float(edges[1][0] - edges[0][0] + edges[1][1] - edges[0][1]) / 2)
    P = _strokes(gray, mask, tall)
    if len(P) < 8:
        return None
    u, a, w = (P[:, 0] - x0) / wide, P[:, 2], P[:, 3].copy(); part = np.clip((u * 4).astype(int), 0, 3)
    have = np.bincount(part, w, 4)
    if (have > 0).sum() < 3:
        return None
    w *= np.minimum(1 / np.maximum(have, 1e-6), 3 / have.max())[part]               # each quarter of the line has its say, however many strokes it holds
    G = np.arange(-38, 38.1, 1.0)
    fit = np.array([[(w * np.exp(-((a - (l + (r - l) * u)) / 6) ** 2)).sum() for r in G] for l in G]) / w.sum() - 0.002 * np.abs(G[:, None] - G[None])
    i, j = np.unravel_index(fit.argmax(), fit.shape)
    if fit[i, j] < 0.5:
        return None
    lean = [float(G[i]), float(G[j])]
    if edges is not None:
        (tl, tr, a0, a1), (bl, br, _, _) = edges; ys, xs = np.nonzero(mask); H, W = mask.shape
        zone = np.zeros(mask.shape, bool); zone[max(0, int(min(tl, tr)) - 5):int(max(bl, br)) + 5, max(0, int(xs.min() - 0.9 * tall)):int(xs.max() + 0.9 * tall)] = True
        E = _strokes(gray, zone, tall, 0); top, bot = (lambda x: tl + (tr - tl) * (x - a0) / (a1 - a0)), (lambda x: bl + (br - bl) * (x - a0) / (a1 - a0))
        for e, side, x in ((0, -1, xs.min()), (1, 1, xs.max())):
            f, off = (E[:, 1] - top(E[:, 0])) / np.maximum(1, bot(E[:, 0]) - top(E[:, 0])), (E[:, 0] - x) * side
            c = E[(off > -0.15 * tall) & (off < 0.8 * tall) & (f > -0.05) & (f < 1.05) & (np.abs(E[:, 2] - lean[e]) < 28) & (E[:, 3] > 0.3 * tall)]
            if len(c):
                lean[e] = (lean[e] + 2 * float(np.average(c[:, 2], weights=c[:, 3]))) / 3
    return round(lean[0], 1), round(lean[1], 1)


def reach(quad, ink: np.ndarray) -> np.ndarray:
    """The quad cut at an end that goes well past where the source's lettering began or ended, so that the board keeps as much room beside the text as it had."""
    q = np.asarray(quad, float); ys, xs = np.nonzero(ink)
    if len(xs) < 60 or not spans(ink, quad):
        return q
    M = cv2.getPerspectiveTransform(q.astype(np.float32), np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]))
    u = cv2.perspectiveTransform(np.float32(np.stack([xs, ys], 1))[:, None], M)[:, 0, 0]
    a, b = np.percentile(u[(u > -0.3) & (u < 1.3)], [0.5, 99.5])
    a, b = (a - 0.01 if 0.025 < a <= 0.15 else 0.0), (b + 0.01 if 0.85 <= b < 0.975 else 1.0)          # an end that is about right is left alone
    if (a, b) == (0.0, 1.0):
        return q
    at = cv2.perspectiveTransform(np.float32([[[a, 0]], [[b, 0]], [[b, 1]], [[a, 1]]]), np.linalg.inv(M))[:, 0]
    return at.astype(float)


def band(ink: np.ndarray, quad) -> tuple | None:
    """Where along the quad's own height the lettering in `ink` lies, at its left and at its right end: ((top, bottom), (top, bottom)), 0 the quad's top, 1 its bottom."""
    q = np.asarray(quad, float)
    ys, xs = np.nonzero(ink)
    if len(xs) < 60:
        return None
    M = cv2.getPerspectiveTransform(q.astype(np.float32), np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]))
    u, v = cv2.perspectiveTransform(np.float32(np.stack([xs, ys], 1))[:, None], M)[:, 0].T
    ok = (np.abs(v - 0.5) < 1.5) & (u > -0.1) & (u < 1.1); u, v = u[ok], v[ok]
    if len(u) < 60:
        return None
    a, b = np.percentile(u, [1, 99]); at, tops, bots = [], [], []
    for lo, hi in zip(np.linspace(a, b, 6)[:-1], np.linspace(a, b, 6)[1:]):      # fifths of the line; a straight edge through them
        k = (u >= lo) & (u < hi)
        if k.sum() >= 12:
            t, d = np.percentile(v[k], [3, 97]); at.append((lo + hi) / 2); tops.append(t); bots.append(d)
    if len(at) < 3:
        return None
    # one character may stand lower or shorter than the rest: the middle of all slopes between fifths, not the best fit
    def edge(y):
        i, j = np.triu_indices(len(at), 1); x, y = np.array(at), np.array(y)
        m = float(np.median((y[j] - y[i]) / (x[j] - x[i]))); c = float(np.median(y - m * x)); return c, c + m
    (tl, tr), (bl, br) = edge(tops), edge(bots)
    return (tl, bl), (tr, br)


def centred(quad, ink: np.ndarray) -> tuple[np.ndarray, tuple] | None:
    """The quad moved, at each end, so that its middle runs along the middle of the source's lettering; its height stays, unless it is taller than the source's band."""
    got = band(ink, quad) if spans(ink, quad) else None
    if got is None:
        return None
    q = np.asarray(quad, float); off = tuple((a + b) / 2 - 0.5 for a, b in got)
    if max(map(abs, off)) < 0.05 or max(map(abs, off)) > 0.6:
        return None
    out = q.copy()
    for (i, j), d in zip(((0, 3), (1, 2)), off):
        out[i], out[j] = q[i] + d * (q[j] - q[i]), q[j] + d * (q[j] - q[i])
    return out, tuple(round(100 * d) for d in off)


def spans(ink: np.ndarray, quad) -> bool:
    """Whether the lettering in `ink` runs along most of the quad. Of a sign half hidden behind something, the part in sight says too little of the whole."""
    q = np.asarray(quad, float); ys, xs = np.nonzero(ink)
    if len(xs) < 60:
        return False
    a, b = (q[0] + q[3]) / 2, (q[1] + q[2]) / 2
    u = ((xs - a[0]) * (b - a)[0] + (ys - a[1]) * (b - a)[1]) / max(1.0, float((b - a) @ (b - a)))
    return bool(np.ptp(np.percentile(u, [1, 99])) > 0.7)


def levels(quad) -> tuple[float, float]:
    """How the top and the bottom of a quad rise, in degrees (positive = up to the right)."""
    q = np.asarray(quad, float)
    return tuple(round(float(np.degrees(np.arctan2(-(b[1] - a[1]), b[0] - a[0]))), 1) for a, b in ((q[0], q[1]), (q[3], q[2])))


def board_edges(gray: np.ndarray, mask: np.ndarray, quad) -> tuple | None:
    """The drawn lines nearest above and below the lettering that run its whole length (a board's frame, a shutter's box), each as (y at the text's left end, y at its right end)."""
    q = np.asarray(quad, float); ys, xs = np.nonzero(mask)
    base = np.mean([np.arctan2(*(q[1] - q[0])[::-1]), np.arctan2(*(q[2] - q[3])[::-1])])
    if abs(np.degrees(base)) > 40 or len(xs) < 100:
        return None
    x0, x1 = int(xs.min()), int(xs.max()) + 1; w, tall = x1 - x0, float(np.hypot(*(q[3] - q[0])))
    if w < 40:
        return None
    y0, y1 = max(0, int(ys.min() - 1.6 * tall)), min(gray.shape[0], int(ys.max() + 1.6 * tall))
    g = cv2.GaussianBlur(gray[y0:y1, x0:x1].astype(np.float32), (0, 0), 0.8)
    n = np.array([-np.sin(base), np.cos(base)])
    d = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0) * n[0] + cv2.Sobel(g, cv2.CV_32F, 0, 1) * n[1])
    letters = cv2.dilate(mask[y0:y1, x0:x1].astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    d[letters] = 0
    strong = (d > max(40.0, 0.25 * float(np.percentile(d, 99)))).astype(np.float32)
    strong = cv2.dilate(strong, np.ones((2, 1), np.uint8)); strong[letters] = 0
    H, W = strong.shape; xx = np.arange(W); free = (~letters).astype(np.float32)
    found = []
    for a in np.arange(np.degrees(base) - 9, np.degrees(base) + 9.01, 0.25):
        M = np.float32([[1, 0, 0], [np.tan(np.radians(a)), 1, -np.tan(np.radians(a)) * W / 2]])                # output row r, column x looks at x, r + slope (x - middle)
        lay = lambda im: cv2.warpAffine(im, M, (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=0)
        s, f, e = lay(strong), lay(free), lay(d)
        seen = f.sum(1); share = np.where(seen > 0.45 * W, s.sum(1) / np.maximum(seen, 1), 0)
        thirds = np.min([np.where(f[:, i].sum(1) > 0.25 * f[:, i].shape[1], s[:, i].sum(1) / np.maximum(f[:, i].sum(1), 1), 1) for i in np.array_split(xx, 3)], axis=0)
        up, down = np.percentile(ys - y0 - (xs - x0 - W / 2) * np.tan(np.radians(a)), [2, 98])                # the lettering's reach across this slope: no edge of the board runs through it
        for r in np.nonzero((share > 0.72) & (thirds > 0.45))[0]:
            if r < up + 0.08 * tall or r > down - 0.08 * tall:
                found.append((float(r), float(a), float(e[r].sum() / max(seen[r], 1)) * float(share[r]) ** 2, -1 if r < (up + down) / 2 else 1))
    out = []
    for side in (-1, 1):
        k = [x for x in found if x[3] == side]
        if not k:
            return None
        near = max(x[0] for x in k) if side < 0 else min(x[0] for x in k)
        r, a, *_ = max((x for x in k if abs(x[0] - near) <= max(3.0, 0.08 * tall)), key=lambda x: x[2])
        out.append((y0 + r - np.tan(np.radians(a)) * W / 2, y0 + r + np.tan(np.radians(a)) * W / 2, x0, x1))
    return tuple(out)


def on_board(gray: np.ndarray, mask: np.ndarray, ink: np.ndarray, quad) -> np.ndarray | None:
    """`quad` laid so that its top and bottom run as the drawn board does at their height: as large a part of the way from the board's upper edge to its lower one
    at the right as at the left. The part is the one the source's own lettering takes. None when the board has no two edges along the text, or they cannot be right."""
    got = board_edges(gray, mask, quad) if spans(ink, quad) else None
    if got is None:
        return None
    (tl, tr, x0, x1), (bl, br, _, _) = got
    q = np.asarray(quad, float); ys, xs = np.nonzero(ink)
    top, bot = (lambda x: tl + (tr - tl) * (x - x0) / (x1 - x0)), (lambda x: bl + (br - bl) * (x - x0) / (x1 - x0))
    if min(bl - tl, br - tr) < 8:
        return None
    f = (ys - top(xs)) / (bot(xs) - top(xs)); u = (xs - x0) / (x1 - x0)
    parts = [f[(u >= a) & (u < a + 0.25)] for a in (0, 0.25, 0.5, 0.75) if ((u >= a) & (u < a + 0.25)).sum() >= 12]
    if len(parts) < 3:
        return None
    t, d = (float(np.percentile([np.percentile(x, p) for x in parts], among)) for p, among in ((3, 15), (97, 85)))        # as far as most of the characters reach
    if not (0 <= t < d <= 1.02) or d - t < 0.15:
        return None
    t, d = max(t, 0.09), min(d, 0.91)                           # characters may touch the frame here and there; a line of letters set against it looks slipped
    out = q.copy()
    lines = [_line((x0, tl + p * (bl - tl)), (x1, tr + p * (br - tr))) for p in (t, d)]
    for i, j, l in ((0, 3, 0), (3, 0, 1), (1, 2, 0), (2, 1, 1)):
        c = _meet(_line(q[i], q[j]), lines[l])
        if c is None:
            return None
        out[i] = c
    return out


def sides(quad) -> tuple[float, float]:
    """The lean of a quad's left and right side, in the sense of `uprights`."""
    q = np.asarray(quad, float)
    return tuple(round(float(np.degrees(np.arctan2(-(b[0] - a[0]), b[1] - a[1]))), 1) for a, b in ((q[0], q[3]), (q[1], q[2])))


def with_sides(quad, lean) -> np.ndarray:
    """The quad with its left and right side leaning so, turned about their middles; top and bottom stay on their lines."""
    q = np.asarray(quad, float)
    top, bot, out = _line(q[0], q[1]), _line(q[3], q[2]), q.copy()
    for (i, j), d in zip(((0, 3), (1, 2)), lean):
        mid = (q[i] + q[j]) / 2
        up = _line(mid, mid + np.array([-np.sin(np.radians(d)), np.cos(np.radians(d))]))
        a, b = _meet(up, top), _meet(up, bot)
        if a is None or b is None:
            return q
        out[i], out[j] = a, b
    return out


def _line(p, q):
    a, b = q[1] - p[1], p[0] - q[0]
    return a, b, a * p[0] + b * p[1]


def _meet(l1, l2):
    det = l1[0] * l2[1] - l2[0] * l1[1]
    if abs(det) < 1e-9:
        return None
    return ((l1[2] * l2[1] - l2[2] * l1[1]) / det, (l1[0] * l2[2] - l2[0] * l1[2]) / det)


def enclosing_quad(mask: np.ndarray):
    """Smallest four-sided shape round the lettering whose sides lie along the lettering's own
    outline: for lettering on a tilted surface this follows the surface's vanishing lines far
    better than a box. Corners come back in page order (top-left first, clockwise)."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 8:
        return None
    pts = np.column_stack([xs, ys]).astype(np.float32)
    hull = cv2.convexHull(pts)[:, 0, :].astype(float)
    diag = float(np.hypot(xs.max() - xs.min(), ys.max() - ys.min()))
    eps = 0.004 * diag
    simp = hull
    while len(simp) > 14:
        simp = cv2.approxPolyDP(hull.astype(np.float32).reshape(-1, 1, 2), eps, True)[:, 0, :].astype(float)
        eps *= 1.5
    n = len(simp)
    rect = cv2.boxPoints(cv2.minAreaRect(pts)).astype(float)
    best, best_a = None, None
    if n >= 4:
        lines = [_line(simp[i], simp[(i + 1) % n]) for i in range(n)]
        tol = max(1.5, 0.006 * diag)
        hull_c = hull.astype(np.float32)
        for combo in itertools.combinations(range(n), 4):
            cs = [_meet(lines[combo[i]], lines[combo[(i + 1) % 4]]) for i in range(4)]
            if any(c is None for c in cs):
                continue
            q = np.asarray(cs, float)
            if not _convex(q):
                continue
            a = _area(q)
            if best_a is not None and a >= best_a:
                continue
            if a > 4.0 * _area(rect):
                continue
            cq = q.astype(np.float32).reshape(-1, 1, 2)
            if all(cv2.pointPolygonTest(cq, (float(p[0]), float(p[1])), True) >= -tol for p in hull_c):
                best, best_a = q, a
    q = best if best is not None else rect
    return order_page(q)


def _least(f, sim: np.ndarray, rounds: int) -> tuple:
    """The lowest point of `f` near a first simplex (Nelder and Mead's walk): (where, how low)."""
    sim = np.asarray(sim, float)
    v = np.array([f(x) for x in sim])
    for _ in range(rounds):
        o = np.argsort(v)
        sim, v = sim[o], v[o]
        if v[-1] - v[0] < 0.02 and np.abs(sim - sim[0]).max() < 0.2:
            break
        mid = sim[:-1].mean(0)
        at = lambda k: mid + k * (sim[-1] - mid)
        x = at(-1.0)
        fx = f(x)
        if fx < v[0]:
            y = at(-2.0)
            fy = f(y)
            x, fx = (y, fy) if fy < fx else (x, fx)
        elif fx >= v[-2]:
            x = at(-0.5) if fx < v[-1] else at(0.5)
            fx = f(x)
            if fx >= v[-1]:
                sim[1:] = sim[0] + 0.5 * (sim[1:] - sim[0])
                v[1:] = [f(z) for z in sim[1:]]
                continue
        sim[-1], v[-1] = x, fx
    k = int(np.argmin(v))
    return sim[k], float(v[k])


def bend(mask: np.ndarray, toward) -> dict | None:
    """The curve one long line of source lettering runs along, when it bends: {"mid", "top", "bottom"}, each a row of 65 points from its first letter to its
    last. `toward` is the way the text reads (a vector). None when the line is straight, too short to tell, or a block of several lines.

    The curve is the one that, taken out, leaves the line thinnest; a straight line fitted the same way is what it has to beat. Reading the bend off the corners
    of a box round the letters works for a gentle arch only: an S has the box of a slanted line, and a steep arch the box of a wedge."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 200:
        return None
    pts = np.column_stack([xs, ys]).astype(float)
    toward = np.asarray(toward, float) / max(1e-9, float(np.hypot(*toward)))
    pick = pts[np.random.default_rng(3).choice(len(pts), min(len(pts), 5000), replace=False)]

    def fit(ax):
        nor = np.array([-ax[1], ax[0]])                             # down the letters, y running down the page
        at = pts.mean(0)
        X, Y = (pick - at) @ ax, (pick - at) @ nor
        lo, hi = float(X.min()), float(X.max())
        half = (hi - lo) / 2
        t = (X - (lo + hi) / 2) / max(half, 1e-6)
        slope = lambda c, t_: np.polyval(np.polyder(np.r_[c, 0]), t_) / half

        def sides(c):                                               # its two edges, measured square to the curve
            r = (Y - np.polyval(np.r_[c, 0], t)) / np.sqrt(1 + slope(c, t) ** 2)
            return r, np.percentile(r, [1, 99])

        def thick(c):
            r, a = sides(c)
            return float(a[1] - a[0]) + 0.15 * float(r.std())

        U = np.linspace(-1, 1, 50)
        ribbon = lambda c: thick(c) * float(np.mean(np.sqrt(1 + slope(c, U) ** 2)))        # times its length: else a wild curve would look thin everywhere
        _, flat_h = _least(ribbon, np.array([[0.0], [0.1 * half]]), 60)
        best = None
        first = np.polyfit(t, Y, 4)[:4]                             # t^4 … t, without the constant
        for c0 in (first, np.zeros(4)):
            for _ in range(2):
                c0, v = _least(ribbon, np.vstack([c0, c0 + np.eye(4) * max(4.0, 0.12 * half)]), 220)
            if best is None or v < best[1]:
                best = c0, v
        return (best[0], thick(best[0]), float(sides(best[0])[1].mean())), (flat_h, best[1]), at, nor, (lo + hi) / 2, half

    box = cv2.boxPoints(cv2.minAreaRect(pts.astype(np.float32))).astype(float)
    sides = [box[1] - box[0], box[2] - box[1]]
    long = max(sides, key=lambda v: float(np.hypot(*v)))
    if float(np.hypot(*long)) < 1.6 * min(float(np.hypot(*v)) for v in sides):
        return None
    ax = long / np.hypot(*long)
    if abs(float(ax @ toward)) < 0.5:                               # the letters stand one under another: nothing to follow
        return None
    ax = ax if float(ax @ toward) > 0 else -ax
    (c, thin, aside), (flat_h, area), at, nor, mid, half = fit(ax)
    c = np.r_[c, 0]
    T = np.linspace(-1, 1, 65)
    curve = lambda t_: at + np.outer(mid + t_ * half, ax) + np.outer(np.polyval(c, t_), nor)
    row = curve(np.linspace(-1, 1, 400))
    tan = np.gradient(row, axis=0)
    row = _along_exact(row + aside * np.stack([-tan[:, 1], tan[:, 0]], 1) / np.hypot(*tan.T)[:, None], 64)      # through the middle of the letters
    # laid flat along the curve: how the letters fill it, and how they lean
    tan = np.gradient(row, axis=0)
    tan /= np.hypot(*tan.T)[:, None]
    down = np.stack([-tan[:, 1], tan[:, 0]], 1)
    length = float(np.hypot(*np.diff(row, axis=0).T).sum())
    reach = max(6.0, 0.75 * thin)
    if length > 20000 or thin < 3 or length > 80 * thin:
        return None
    k = 40 / thin
    W, H = int(length * k), int(2 * reach * k)
    U = np.linspace(0, 64, max(W, 2))
    P = np.stack([np.interp(U, np.arange(65), row[:, i]) for i in (0, 1)], 1)
    D = np.stack([np.interp(U, np.arange(65), down[:, i]) for i in (0, 1)], 1)
    V = np.linspace(-reach, reach, max(H, 2))
    G = P[None] + V[:, None, None] * D[None]
    flat = cv2.remap(mask.astype(np.uint8) * 255, G[..., 0].astype(np.float32), G[..., 1].astype(np.float32), cv2.INTER_LINEAR) > 100
    span, got = max(4, int(1.2 * 40)), []
    for x in range(0, flat.shape[1] - span + 1, max(1, span // 4)):
        rr = np.nonzero(flat[:, x:x + span].any(1))[0]
        if len(rr):
            got.append((x + span / 2, V[rr[0]], V[rr[-1]]))
    if len(got) < 5:
        return None
    g = np.array(got)
    tall = float(np.median(g[:, 2] - g[:, 1]))
    chord = row[0] + np.linspace(0, 1, 65)[:, None] * (row[-1] - row[0])
    away = (row - chord) @ np.array([-(row[-1] - row[0])[1], (row[-1] - row[0])[0]]) / max(1e-6, float(np.hypot(*(row[-1] - row[0]))))
    bow = float(np.ptp(away))
    full = float(np.mean((g[:, 2] - g[:, 1]) > 0.55 * tall))
    inside = np.nonzero(flat.sum(1) > 0.02 * flat.shape[1])[0]
    split = len(inside) and float(np.mean(~(flat.sum(1) > 0.02 * flat.shape[1])[inside[0]:inside[-1] + 1])) > 0.05          # an empty row right through: two lines
    if length < 4 * tall or bow < 0.15 * tall or flat_h < 1.04 * area or full < 0.8 or split:
        return None
    # both edges must follow it: a tail under one letter, or a tall letter at one end, moves one edge only
    way = np.interp(g[:, 0] / flat.shape[1], np.linspace(0, 1, 65), away)
    for i in (1, 2):
        if np.ptp(way) > 1e-6 and np.polyfit(way, g[:, i], 1)[0] < -0.4:
            return None
    if float(flat[np.nonzero(flat.any(1))[0]].mean()) > 0.8:         # a filled shape, not strokes
        return None
    # the lean of the letters: upright strokes stand clearest when it is taken out
    lean = np.arange(-54, 55, 3)
    hh = flat.shape[0]

    def leaning_of(img):
        clear = []
        for d in lean:
            M = np.float32([[1, -np.tan(np.radians(d)), np.tan(np.radians(d)) * hh / 2], [0, 1, 0]])
            col = cv2.warpAffine(img.astype(np.float32), M, (img.shape[1], hh)).sum(0)
            clear.append(float((np.diff(col) ** 2).sum()))
        b = int(np.argmax(clear))
        return float(lean[b]) if clear[b] > 1.25 * clear[len(lean) // 2] else 0.0
    halves = [leaning_of(x) for x in (flat[:, :flat.shape[1] // 2], flat[:, flat.shape[1] // 2:])]
    d = leaning_of(flat)
    sh = np.tan(np.radians(d)) if max(abs(d - x) for x in halves) <= 15 else 0.0      # letters that lean one way throughout, not each along its own place
    side = lambda i, q: np.polyval(np.polyfit(g[:, 0] / max(1, flat.shape[1]), g[:, i], 1), np.linspace(0, 1, 65)) if len(g) >= 8 else np.full(65, float(np.percentile(g[:, i], q)))
    top, bot = side(1, 15), side(2, 85)
    # where the line begins and ends: along its lean, since the corners of leaning letters reach further along the curve than the line does
    vy, ux = np.nonzero(flat)
    ends = np.percentile(ux / k - V[vy] * sh, [0.3, 99.7]) * 64 / max(length, 1e-6)
    u = np.linspace(max(-8.0, ends[0]), min(72.0, ends[1]), 65)

    def edge(v):                                                    # the curve goes on straight where a leaning edge passes its end
        w_, n = u + v * sh * 64 / length, np.arange(65)
        p = np.stack([np.interp(w_, n, row[:, i]) for i in (0, 1)], 1)
        e = lambda i: np.stack([np.interp(w_, n, x[:, i]) for x in (tan, down)], 1)
        p += np.stack([e(0)[:, 0], e(1)[:, 0]], 1) * ((np.minimum(w_, 0) + np.maximum(w_ - 64, 0)) * length / 64)[:, None]
        return p + np.stack([e(0)[:, 1], e(1)[:, 1]], 1) * v[:, None]
    return {"mid": row, "top": edge(top), "bottom": edge(bot), "lean": float(np.degrees(np.arctan(sh)))}


def bent_edges(mask: np.ndarray, quad, own: bool = False, turns: int = 0):
    """The top and bottom of the source's line as they run on the page when it bends; None when it does not. `quad` is in the text's own frame (its first corner
    where the text begins). `own`: the quad came from the lettering itself, so the line's own edges are used; else the quad's edges, bent as the line is.
    `turns`: the quarter turns already in `quad`."""
    q = np.asarray(quad, float)
    if own and (q[1] - q[0]) @ (q[2] - q[3]) < 0.5 * np.hypot(*(q[1] - q[0])) * np.hypot(*(q[2] - q[3])):
        # round a steep arch the four-sided outline is a wedge whose top and bottom point apart: take the plain turned box
        ys, xs = np.nonzero(mask)
        box = order_page(cv2.boxPoints(cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))).astype(float))
        q = turn(box, turns)
    got = bend(mask, (q[1] - q[0]) + (q[2] - q[3]))
    if got is None:
        return None
    if own:
        return got["top"], got["bottom"]
    around = quad_mask(sub_quad(q, [-0.1, -0.6, 1.1, 1.6]), mask.shape) > 0
    if float((mask & around).sum()) < 0.85 * float(mask.sum()):      # the mask holds more than this line
        return None
    t = np.linspace(0, 1, 65)[:, None]
    row = got["mid"]
    off = row - (row[0] + t * (row[-1] - row[0]))
    return q[0] + t * (q[1] - q[0]) + off, q[3] + t * (q[2] - q[3]) + off


def printed(source: np.ndarray, page: np.ndarray, like: np.ndarray, size: float):
    """The colour the source lettering has at every place of its surface (H x W x 3), light, shade and grain with it, and its middle colour. English in one flat
    colour looks laid over a drawn thing; the letters it replaces were paper or paint in the same light as the rest. The letters are the pixels that erasing changed.
    None when there is too little to read. A surface in one even tone gives that tone."""
    d = np.abs(source.astype(np.float32) - page.astype(np.float32)).sum(2) * like
    if not (d > 60).any():
        return None
    near = max(3, int(size / 2)) | 1
    core = (d > 60) & (d > 0.7 * cv2.dilate(d, np.ones((near, near), np.uint8)))      # each letter's own middle, not the soft edge
    if core.sum() < 80:
        return None
    mid = np.median(source[core], axis=0)
    core &= np.abs(source.astype(np.float32) - mid).sum(2) < 300
    if core.sum() < 80:
        return None
    sig, w = max(3.0, size / 3), core.astype(np.float32)
    blur = lambda a, s: cv2.GaussianBlur(a, (0, 0), s)
    src = source.astype(np.float32) * w[..., None]
    wide, near = max(sig * 4, 12.0), 0.02
    base = (blur(src, wide) + 1e-4 * mid) / (blur(w, wide) + 1e-4)[..., None]                 # far from any letter: the trend, then the middle colour
    field = (blur(src, sig) + near * base) / (blur(w, sig) + near)[..., None]
    grain = np.clip(float(np.median(np.abs((source.astype(np.float32) - field).mean(2)[core]))) * 0.9, 0, 9)
    if grain > 1.5:
        n = blur(np.random.default_rng(7).normal(size=core.shape).astype(np.float32), 0.8)
        field = field + (n / max(1e-6, float(n.std())) * grain)[..., None]
    return np.clip(field, 0, 255), mid


def coloured(layer: Image.Image, field: np.ndarray, S: float) -> Image.Image:
    """The drawn letters in the colours of `printed`."""
    a = np.array(layer)
    f = cv2.resize(field, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_LINEAR) if S != 1.0 else field
    on = a[..., 3] > 0
    a[..., :3][on] = f[on].round().astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def clipped(layer: Image.Image, clip, shape_hw: tuple[int, int], base_dir: str = ".") -> Image.Image:
    """The letters only where `clip` lies: a mask file, a box [x0, y0, x1, y1] or the points of an outline, in page pixels."""
    H, W = shape_hw
    if isinstance(clip, str):
        m = load_mask(clip if os.path.isabs(clip) else os.path.join(base_dir, clip), (H, W)).astype(np.uint8)
    else:
        p = np.asarray(clip, float)
        if p.shape == (4,):
            p = np.array([[p[0], p[1]], [p[2] - 1, p[1]], [p[2] - 1, p[3] - 1], [p[0], p[3] - 1]])
        if p.ndim != 2 or p.shape[1] != 2 or len(p) < 3:
            die('"clip" is a mask file, a box [x0, y0, x1, y1] or a list of at least three points [x, y]')
        m = np.zeros((H, W), np.uint8)
        cv2.fillPoly(m, [p.round().astype(np.int32)], 1)
    a = np.array(layer)
    m = cv2.resize(m * 255, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
    a[..., 3] = (a[..., 3] * m).round().astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def order_page(q) -> np.ndarray:
    """Corners clockwise, starting from the one nearest the top-left of the shape's bounding box."""
    q = np.asarray(q, float)
    c = q.mean(0)
    q = q[np.argsort(np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]))]      # clockwise on a page (y down)
    tl = np.array([q[:, 0].min(), q[:, 1].min()])
    k = int(np.argmin(((q - tl) ** 2).sum(1)))
    return np.roll(q, -k, axis=0)


def turn(q, quarter_turns: int) -> np.ndarray:
    """Name a different corner top-left: for text that runs up (1) or down (3) a surface, or upside down (2)."""
    return np.roll(np.asarray(q, float), -(quarter_turns % 4), axis=0)


def inset(q, by: float) -> np.ndarray:
    """The surface less a margin: below 0.5 a share of it, from there on pixels. (A margin of 1, meant as a pixel, was taken as the whole surface: the shape came
    out inside out and a headline lying upside down in the drawing, measured rightly, was set the right way up.)"""
    if by < 0:
        die(f"a surface margin is not negative: {by:g}")
    if by < 0.5:
        return sub_quad(q, [by, by, 1 - by, 1 - by])
    w, h = flat_size(q)
    x, y = min(0.25, by / w), min(0.25, by / h)
    return sub_quad(q, [x, y, 1 - x, 1 - y])


# ---------------------------------------------------------------- flat layout

def _glyph(ch: str, font, fill, stroke_w: int, stroke_fill):
    """One character, cropped to its ink (stroke included)."""
    pad = int(font.size * 0.5 + stroke_w * 2 + 6)
    im = Image.new("RGBA", (int(font.getlength(ch) + 2 * pad), int(font.size * 1.6 + 2 * pad)), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad, pad + font.size), ch, font=font, fill=fill + (255,), anchor="ls",
                            stroke_width=stroke_w, stroke_fill=(stroke_fill + (255,)) if stroke_fill else None)
    bb = im.getbbox()
    return im.crop(bb) if bb else None


def _flat_stack(text: str, font_path: str, font_at, w: int, h: int, r: dict, fill, stroke):
    """One letter per row down the rectangle, every letter as tall as its row, all widened or
    narrowed by one common factor so the widest fills the width: stacked sign lettering."""
    chars = [c for c in text if c != "\n"]
    rows = [c for c in chars]                                  # a space is a short empty row
    n_let = sum(1 for c in rows if c.strip())
    if not n_let:
        return Image.new("RGBA", (w, h), (0, 0, 0, 0)), {}
    gap = float(r.get("gap", 0.10))                            # space between letters, as a fraction of a letter's height
    space = float(r.get("space", 0.55))
    n_sp = sum(1 for c in rows if not c.strip())
    cell = h / (n_let + gap * (len(rows) - 1) + space * n_sp)
    font = font_at(font_path, 240)
    sw = int(round((stroke or {}).get("width", 0) * 240 / max(cell, 1)))
    sf = parse_color(stroke.get("color", "#fff")) if stroke else None
    glyphs = [(_glyph(c, font, fill, sw, sf) if c.strip() else None) for c in rows]
    live = [g for g in glyphs if g is not None]
    if not live:                                               # nothing but spaces: an empty layer, not a crash
        return Image.new("RGBA", (w, h), (0, 0, 0, 0)), {}
    sy = [cell / g.size[1] for g in live]
    widest = max(g.size[0] * s for g, s in zip(live, sy))
    k = w / widest                                             # extra widening beyond a letter's own proportions
    lo, hi = float(r.get("min_stretch", 0.5)), float(r.get("max_stretch", 2.2))
    shrink = 1.0
    if k < lo:                                                 # column too narrow for letters this tall: shorter letters, same proportions
        shrink = k / lo
        k = lo
    k = min(k, hi)
    cell_h = cell * shrink
    pitch = cell * (1 + gap)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    y = (h - (n_let * cell + (len(rows) - 1) * gap * cell + space * n_sp * cell)) / 2
    for c, g in zip(rows, glyphs):
        if g is None:
            y += cell * (space + gap)
            continue
        gw = max(1, int(round(g.size[0] * (cell_h / g.size[1]) * k)))
        gh = max(1, int(round(cell_h)))
        gi = g.resize((gw, gh), Image.LANCZOS)
        x = {"left": 0, "right": w - gw}.get(r.get("align", "center"), (w - gw) / 2)
        out.alpha_composite(gi, (int(round(max(0, x))), int(round(y + (cell - cell_h) / 2))))
        y += pitch
    wid = max(g.size[0] * (cell_h / g.size[1]) * k for g in live)
    return out, {"letter_h": cell_h, "widen": round(k, 2), "rows": len(rows), "fill": (round(min(1.0, wid / w), 2), round(shrink, 2))}


def _flat_lines(lines: list[str], font_path: str, font_at, w: int, h: int, r: dict, fill, stroke):
    """Lines of text filling the rectangle: as large as fits; with "stretch", made to fill it both ways.
    The outline width in `stroke` is in flat pixels."""
    ref = 200
    ls = float(r.get("line_spacing", 1.08))
    sw = int(round((stroke or {}).get("width", 0)))
    sf = parse_color(stroke.get("color", "#fff")) if stroke else None
    track = float(r.get("tracking", 0))                       # extra space between letters, as a fraction of the size
    al = r.get("align", "center")
    face = typeface.face(font_path)

    def draw(size_px: float, sw_: int):
        f = font_at(font_path, size_px)
        tr = track * size_px
        widths = [face.width(ln, size_px, tr) for ln in lines]
        pad = int(size_px * 0.5 + sw_ * 2 + 6)
        a2, d2 = f.getmetrics()
        im = Image.new("RGBA", (int(max(widths) + 2 * pad), int(a2 + d2 + size_px * ls * (len(lines) - 1) + 2 * pad)), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        for i, ln in enumerate(lines):
            base = pad + a2 + i * size_px * ls
            x = {"left": pad, "right": im.size[0] - pad - widths[i]}.get(al, (im.size[0] - widths[i]) / 2)
            typeface.draw_run(dr, x, base, ln, f, fill, sw_, sf, tr)     # the face's own kerning, as in a balloon
        bb = im.getbbox()
        return im.crop(bb) if bb else im

    probe = draw(ref, 0)
    k = min((w - 2 * sw) / probe.size[0], (h - 2 * sw) / probe.size[1])
    size = max(4.0, ref * k)
    if r.get("max_size_flat"):
        size = min(size, float(r["max_size_flat"]))
    block = draw(size, sw)
    k2 = min(w / block.size[0], h / block.size[1], 1.0)        # rounding can leave it a pixel over
    if k2 < 1.0:
        block = block.resize((max(1, int(block.size[0] * k2)), max(1, int(block.size[1] * k2))), Image.LANCZOS)
    widen, sy = 1.0, 1.0
    if r.get("stretch"):
        hi = float(r.get("max_stretch", 2.2))
        sx, sy = w / block.size[0], h / block.size[1]
        if sx >= sy:
            sx = min(sx, sy * hi)
        else:
            sy = min(sy, sx * hi)
        widen = sx / sy
        block = block.resize((max(1, int(round(block.size[0] * sx))), max(1, int(round(block.size[1] * sy)))), Image.LANCZOS)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = {"left": 0, "right": w - block.size[0]}.get(al, (w - block.size[0]) / 2)
    y = {"top": 0, "bottom": h - block.size[1]}.get(r.get("valign", "middle"), (h - block.size[1]) / 2)
    out.alpha_composite(block, (int(round(max(0, x))), int(round(max(0, y)))))
    cap = font_at(font_path, ref).getbbox("H", anchor="ls")
    return out, {"letter_h": (cap[3] - cap[1]) * size / ref * k2 * sy, "widen": round(widen, 2), "rows": len(lines),
                 "fill": (round(min(1.0, block.size[0] / w), 2), round(min(1.0, block.size[1] / h), 2))}


def render(r: dict, font_path: str, font_at, S: float, canvas_wh: tuple[int, int], base_dir: str):
    """The region's lettering as a page-sized RGBA layer lying on its quad. Returns (layer, info)."""
    quad = load_quad(r["quad"], base_dir)
    if r.get("within"):
        quad = sub_quad(quad, r["within"])
    m = float(r.get("surface_margin", 0.04))
    if m > 0:
        quad = inset(quad, m)
    fw, fh = flat_size(quad)
    bent = None
    if r.get("_edges") is not None:                             # the same part of the surface, along its bend
        u0, v0, u1, v1 = r.get("within") or (0, 0, 1, 1)
        long = lambda p: float(np.hypot(*np.diff(p, axis=0).T).sum())
        a, b = part_of(r["_edges"], [u0, v0, u1, v1])
        px = lambda size: m if m < 0.5 else min(0.25, m / max(1.0, size))
        mu, mv = px((long(a) + long(b)) / 2) * (u1 - u0), px(float(np.hypot(*(b - a).T).mean())) * (v1 - v0)
        a, b = bent = part_of(r["_edges"], [u0 + mu, v0 + mv, u1 - mu, v1 - mv])
        fw, fh = (long(a) + long(b)) / 2, float(np.hypot(*(b - a).T).mean())
    if fw < 4 or fh < 4:
        die(f"region {r.get('id')}: its quad is {fw:.0f} x {fh:.0f} px, too small to letter")
    W, H = max(8, int(round(fw * S * SS))), max(8, int(round(fh * S * SS)))
    def caps(t: str) -> str:               # as in a balloon: upper-cased, the plain-stroke I inside words where the face has one
        if not r.get("caps", True):
            return t
        return typeface.set_caps(t, font_path, r.get("_acronyms", typeface.ACRONYMS), bool(r.get("plain_i", True)))

    text = caps(r["text"])
    fill = parse_color(r.get("fill", "#111"))
    stroke = dict(r["stroke"]) if r.get("stroke") else None
    if stroke:
        stroke["width"] = stroke.get("width", 0) * S * SS
    hollow = r.get("hollow")                                    # an ink line round the bare board (inked.py): drawn from the plain letters, below
    if hollow:
        hollow = dict(hollow) if isinstance(hollow, dict) else {}
        fill, stroke, pen = parse_color("#000"), None, float(hollow.get("width") or 2.0) * S * SS
        edge = int(np.ceil(pen)) + 1                              # the line runs outside the letter: room for it
        W, H = max(8, W - 2 * edge), max(8, H - 2 * edge)
        r = {"tracking": 0.09, **r}                              # two lines stand between neighbours: letters set close run together
    n_let = sum(1 for c in text if c.strip())
    tall = fh >= 2.2 * fw
    stack = r.get("stack")
    auto = False
    if stack is None and tall and "\n" not in text and not r.get("lines") and n_let <= 12:
        stack, auto = True, True          # a short name on a tall board is stacked, as such boards are lettered
    if stack:
        flat, info = _flat_stack(text.replace("\n", ""), font_path, font_at, W, H, r, fill, stroke)
    else:
        lines = caps("\n".join(r["lines"])).split("\n") if r.get("lines") else text.split("\n")
        flat, info = _flat_lines(lines, font_path, font_at, W, H, r, fill, stroke)
    if hollow:
        from . import inked
        a = inked.line(np.pad(np.asarray(flat)[..., 3] > 127, edge), pen, float(hollow.get("rough", 0.5)), sum(map(ord, text)))
        ink = np.empty((*a.shape, 4), np.uint8)
        ink[..., :3], ink[..., 3] = parse_color(hollow.get("color") or "#111"), (a * 255).round().astype(np.uint8)
        flat = Image.fromarray(ink, "RGBA")
    if r.get("mirror"):                      # writing seen from behind: laid out as usual, turned over, then projected
        flat = flat.transpose(Image.FLIP_LEFT_RIGHT)
    # project: premultiplied alpha, or the warp leaves a dark fringe round the letters
    arr = np.asarray(flat).astype(np.float32)
    al = arr[..., 3:4] / 255.0
    pm = np.concatenate([arr[..., :3] * al, arr[..., 3:4]], axis=-1)
    cw, ch = canvas_wh
    warped = _lay_bent(pm, *bent, S, (cw, ch)) if bent else _lay_flat(pm, np.asarray(quad, float), S, (cw, ch))
    a2 = warped[..., 3:4]
    rgb = np.where(a2 > 0, warped[..., :3] / np.maximum(a2 / 255.0, 1e-6), 0)
    op = float(r.get("opacity", 1.0))
    layer = Image.fromarray(np.concatenate([np.clip(rgb, 0, 255), np.clip(a2 * op, 0, 255)], axis=-1).astype(np.uint8), "RGBA")
    d = describe(quad)
    info = {**info, "stacked": bool(stack), "auto_stacked": auto, "tall_unstacked": bool(tall and not stack), **d, "bent": bool(bent), "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in quad],
            "letter_h": round(info.get("letter_h", 0) / (S * SS), 1)}
    return layer, info


def quad_mask(quad, shape_hw) -> np.ndarray:
    m = np.zeros(shape_hw[:2], np.uint8)
    cv2.fillConvexPoly(m, np.round(np.asarray(quad)).astype(np.int32), 255)
    return m > 0


# ---------------------------------------------------------------- the `quad` command

def cmd_quad(a) -> None:
    img = load_rgb(a.image)
    Hh, Ww = img.shape[:2]
    edges = None
    if a.top or a.bottom:
        if not (a.top and a.bottom):
            die("a bent surface needs both edges: --top and --bottom, each from the text's first letter to its last")
        edges = {k: [[float(v) for v in p.split(",")] for p in getattr(a, k).replace(" ", "").split(";") if p] for k in ("top", "bottom")}
        load_edges(edges)
        if a.turn or a.inset:
            die("--turn and --inset are for a flat surface: read the two edges as the text's own top and bottom, from its first letter")
        q = load_quad(edges)
        how = "the two edges given"
    elif a.pts:
        pts = [tuple(float(v) for v in p.split(",")) for p in a.pts.replace(" ", "").split(";") if p]
        if len(pts) != 4:
            die("--pts needs four points: \"x,y;x,y;x,y;x,y\"")
        q = np.asarray(pts, float)
        if not a.as_given:
            q = order_page(q)                  # any order in: clockwise from the top-left out
        if not _convex(q):
            die("--pts do not make a convex four-sided shape" + (" in the order given (top-left, top-right, bottom-right, bottom-left of the text)" if a.as_given else "")
                + ": read the four corners of the surface again")
        if a.as_given and not _clockwise(q):
            die("--pts in the order given run anticlockwise, which would set the text mirrored: "
                "give top-left, top-right, bottom-right, bottom-left of the text")
        how = "the corners given"
    elif a.mask:
        m = np.zeros((Hh, Ww), bool)
        for p in a.mask:
            m |= load_mask(p, (Hh, Ww))
        q = enclosing_quad(m)
        if q is None:
            die("the mask is empty")
        how = "the outline of the masked lettering"
    else:
        die("quad needs --mask (the source lettering) or --pts (four corners read off the surface)")
    if a.turn:
        q = turn(q, a.turn // 90)
    if a.inset:
        q = inset(q, a.inset)
    d = describe(q)
    out = {"quad": [[round(float(x), 1), round(float(y), 1)] for x, y in q], **d, "from": how, **(edges or {})}
    if a.out:
        write_json(out, a.out)
    names = ["top-left", "top-right", "bottom-right", "bottom-left"]
    print(f"quad from {how}" + (f", turned {a.turn}" if a.turn else "") + (f", inset {a.inset}" if a.inset else "") + (f" -> {a.out}" if a.out else ""))
    for nm, (x, y) in zip(names, q):
        print(f"  {nm:<13} {x:7.1f}, {y:7.1f}")
    print(f"  flat size {d['flat_wh'][0]:.0f} x {d['flat_wh'][1]:.0f} px; the text's baseline runs at {d['baseline_angle']} deg"
          f"; top and bottom edges differ {d['narrowing'][0]:.2f}x in length, left and right {d['narrowing'][1]:.2f}x; opposite sides are {max(d['fan']):.1f} deg off parallel")
    if edges:
        print("  -> BENT: the letters follow the two edges.")
    elif d["in_perspective"]:
        print("  -> IN PERSPECTIVE: letter this with \"quad\" (level or merely rotated type will look pasted on).")
    elif d["turned"]:
        print("  -> turned but flat: \"quad\" works, and so does plain \"rotate\".")
    else:
        print("  -> level and flat: ordinary lettering is fine here; a quad is not needed.")
    if abs(d["baseline_angle"]) > 100:
        print("  -> the English will stand ON ITS HEAD, as these corners say. Right if the source's letters do too; look at the source turned over.")
    elif not a.as_given and not a.turn:
        print("  the English will stand upright. Paper dropped on the ground or held by somebody facing away may carry its letters upside down: if the source's do, add --turn 180.")
    if a.preview:
        x0, y0 = max(0, int(q[:, 0].min() - 60)), max(0, int(q[:, 1].min() - 60))
        x1, y1 = min(Ww, int(q[:, 0].max() + 60)), min(Hh, int(q[:, 1].max() + 60))
        from . import budget
        from .view import save_view
        fit = budget.fit(a, x1 - x0, y1 - y0, float(a.scale), frame=(0, 0))
        sc = fit.scale                                              # the grid and corner names are drawn after this scaling
        sub = cv2.resize(img[y0:y1, x0:x1], None, fx=sc, fy=sc, interpolation=cv2.INTER_LANCZOS4 if sc > 1 else cv2.INTER_AREA)
        im = Image.fromarray(sub).convert("RGBA")
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)
        Hu = unit_h(q)
        rows = part_of(load_edges(edges), [0, 0, 1, 1], 40) if edges else None
        on = lambda u, v: rows[0][round(u * 40)] * (1 - v) + rows[1][round(u * 40)] * v if rows else cv2.perspectiveTransform(np.float32([[[u, v]]]), Hu)[0][0]
        tp = lambda u, v: tuple(((on(u, v) - (x0, y0)) * sc).tolist())
        for i in range(0, 9):
            t = i / 8
            edge = i in (0, 8)
            dr.line([tp(t, 0), tp(t, 1)], fill=(255, 0, 160, 255 if edge else 110), width=2 if edge else 1)
            dr.line([tp(k / 40, t) for k in range(41)], fill=(255, 0, 160, 255 if edge else 110), width=2 if edge else 1)
        for nm, (u, v) in zip(("TL", "TR", "BR", "BL"), ((0, 0), (1, 0), (1, 1), (0, 1))):
            px, py = tp(u, v)
            dr.ellipse([px - 5, py - 5, px + 5, py + 5], fill=(0, 120, 255, 255))
            dr.text((px + 7, py - 6), nm, fill=(0, 90, 255, 255))
        a0, a1 = tp(0.5, 0.12), tp(0.5, 0.88)                     # the way the text reads DOWN its own rectangle
        dr.line([a0, a1], fill=(0, 160, 60, 220), width=2)
        dr.ellipse([a1[0] - 5, a1[1] - 5, a1[0] + 5, a1[1] + 5], fill=(0, 160, 60, 255))
        im.alpha_composite(ov)
        save_view(im, a.preview, fit, more="The grid is drawn on the reduced picture and is still exact. For the surface's "
                                           "own detail, look at it with `mt crop IMAGE --box x0,y0,x1,y1`.")
        print(f"  preview {a.preview}: the pink grid must lie ON the surface (its lines along the surface's own edges); "
              f"TL is where the first letter's top-left goes, the green line runs from the text's top to its bottom (dot).")
