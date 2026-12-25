"""Balloons drawn with a dotted or dashed outline (a whisper, a thought, a voice over a phone, a sick person's voice).

A balloon's inside is found by flooding outward from its lettering until ink stops it. A dotted outline stops nothing: the flood runs out between
the dots, the area found is the balloon AND the paper round it, and lines set in that area run over the outline. Closing every gap on the page by the same amount does not help: gaps wide enough to matter also join the lettering to the art.
So the dots are looked for as what they are: a row of small marks of one kind, each following on from the last. The row is joined up into a line,
and the inside is cut along it. Works on an inside already saved, so a finished page can be corrected without finding its balloons again."""
from __future__ import annotations

import cv2
import numpy as np

from .common import nz


def rows(g: np.ndarray, skip: np.ndarray | None = None, unit: float | None = None, least: int = 7) -> np.ndarray:
    """The dotted lines of a page (or crop), joined up: a mask of thin lines. skip: ink that is lettering. unit: the page's height, for the sizes."""
    k = (unit or g.shape[0]) / 2300.0                      # the sizes below were read off pages about 2300 px high
    ink = g < 128
    if skip is not None:
        ink &= ~skip
    n, lab, st, mid = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    P = []                                                 # centre, direction, half length, thickness
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        if area < 4 * k * k or max(w, h) > 34 * k:
            continue
        yy, xx = np.nonzero(lab[y:y + h, x:x + w] == i)
        d = np.column_stack([xx, yy]).astype(float)
        d -= d.mean(0)
        val, vec = np.linalg.eigh(d.T @ d / len(d) + np.eye(2) / 12)
        long, thick = float(np.sqrt(12 * val[1])), float(np.sqrt(12 * val[0]))
        if thick > 9 * k:
            continue
        P.append((mid[i][0], mid[i][1], vec[0, 1], vec[1, 1], long / 2, thick))
    out = np.zeros(g.shape, np.uint8)
    if len(P) < least:
        return out > 0
    A = np.array(P)
    link: list[dict] = [{} for _ in P]
    for i, (cx, cy, dx, dy, hl, th) in enumerate(A):
        v = A[:, :2] - (cx, cy)
        dist = np.hypot(v[:, 0], v[:, 1])
        for j in np.nonzero((dist > 0) & (dist < 48 * k))[0]:
            if dist[j] - hl - A[j, 4] > 26 * k or not 0.4 < th / A[j, 5] < 2.5:
                continue
            u, bend = v[j] / dist[j], 0.0
            for q in (A[i], A[j]):                         # a dash points at the next one; a round dot points nowhere
                if 2 * q[4] > 1.8 * q[5]:
                    bend = max(bend, float(np.degrees(np.arccos(min(1.0, abs(u @ q[2:4]))))))
            if bend < 32:
                link[i][int(j)] = (float(dist[j]) * (1 + bend / 45), u)
    nxt: list[set] = [set() for _ in P]                    # each mark's nearest follower on either side
    for i, l in enumerate(link):
        if not l:
            continue
        a = min(l, key=lambda j: l[j][0])
        nxt[i].add(a)
        back = [j for j in l if l[j][1] @ l[a][1] < -0.75]
        if back:
            nxt[i].add(min(back, key=lambda j: l[j][0]))
    pairs = {(min(i, j), max(i, j)) for i, s in enumerate(nxt) for j in s if i in nxt[j]}   # both must choose each other
    top = list(range(len(P)))

    def root(i):
        while top[i] != i:
            top[i] = top[top[i]]
            i = top[i]
        return i
    for i, j in pairs:
        top[root(i)] = root(j)
    size: dict = {}
    for i in range(len(P)):
        size[root(i)] = size.get(root(i), 0) + 1
    for i, j in pairs:
        if size[root(i)] >= least:
            cv2.line(out, tuple(int(round(z)) for z in A[i, :2]), tuple(int(round(z)) for z in A[j, :2]), 255, max(2, int(round(3 * k))))
    return out > 0


def inside(g: np.ndarray, area: np.ndarray, text: np.ndarray, line: np.ndarray | None = None) -> np.ndarray | None:
    """The part of `area` (a balloon's inside as found) that a dotted outline encloses round the lettering `text`; None when there is no such outline
    or it changes nothing. line: rows() of the page, when it was made already."""
    ys, xs = nz(area)
    if not len(ys) or not text.any():
        return None
    k = g.shape[0] / 2300.0
    p = int(40 * k) + 2
    y0, y1, x0, x1 = max(0, ys.min() - p), min(g.shape[0], ys.max() + p), max(0, xs.min() - p), min(g.shape[1], xs.max() + p)
    a, t = area[y0:y1, x0:x1], text[y0:y1, x0:x1]
    near = cv2.dilate(t.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    ln = line[y0:y1, x0:x1] if line is not None else rows(g[y0:y1, x0:x1], near, g.shape[0])
    if not (ln & a).any():
        return None
    ink = (g[y0:y1, x0:x1] < 128) & ~near
    free = (a & ~ln & ~ink) | (near & a)
    rim = lambda m: m & ~(cv2.erode(np.pad(m, 1).astype(np.uint8), np.ones((3, 3), np.uint8))[1:-1, 1:-1] > 0)
    wide = lambda m, n: cv2.dilate(m.astype(np.uint8), np.ones((n, n), np.uint8)) > 0
    by, was = wide(ln, 9), wide(rim(a) | ink, 9)
    best, mark = None, 0.0
    for r in (3, 7, 12, 18, 25, 32):                       # a dot or two hidden by the art leaves an opening: wider and wider ones are shut
        r = max(1, int(round(r * k)))
        d = cv2.distanceTransform(np.pad(free, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
        n, lab = cv2.connectedComponents((d > r).astype(np.uint8), connectivity=4)
        c = np.bincount(lab[t & (lab > 0)], minlength=n)
        if n < 2 or not c[1:].any():
            break
        core = lab == int(np.argmax(c[1:]) + 1)
        got = (cv2.distanceTransform((~core).astype(np.uint8), cv2.DIST_L2, 5) <= r + 1) & free
        if (got & t).sum() < 0.97 * (t & a).sum():
            break                                          # the lettering itself is being cut: no more
        new = rim(got) & (by | ~was)                       # the edge this cut made: it has to be the dotted line, not a guess across open paper
        dotted = float((new & by).sum()) / max(1, int(new.sum()))
        gy, gx = np.nonzero(got)
        full = float(got.sum()) / max(1.0, cv2.contourArea(cv2.convexHull(np.column_stack([gx, gy]).astype(np.int32))))
        if (new & by).sum() >= 90 * k and dotted >= 0.6 and full >= 0.8 and full + dotted > mark + 0.02:
            best, mark = got, full + dotted
    if best is None or best.sum() > 0.985 * a.sum():
        return None
    out = np.zeros(area.shape, bool)
    out[y0:y1, x0:x1] = best
    return out
