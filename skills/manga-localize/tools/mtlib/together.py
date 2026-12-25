"""Texts that share one balloon, laid out together.

A balloon made of two overlapping ovals holds two lines of speech. Each used to be fitted by itself into its half: the halves came out at two
sizes, a narrow half stacked its words one a line, and at the seam, where the artist drew no line, the two blocks ran up against each other.
A letterer looks at the whole balloon. So here all its texts are set in one go: one size; each block in the middle of its own half, with the white
round it even; a line may reach a little over the seam where the other block leaves room, because the seam is not drawn; and the blocks
stay far enough apart to be read as two.

Every size from the largest down is tried with every sensible way of breaking each text and every place for it, and the setting that costs least is
taken. The costs are in one unit, roughly "a fault a reader would notice" = 1, and are listed below. Nothing here calls a model.
"""
from __future__ import annotations

import re

import cv2
import numpy as np

from . import balance, linebreak, typeface

EDGE = 0.28              # clear space at the outline, in type sizes: under this a place is not taken
TIGHT = ((0.45, 0.6), (0.7, 0.25))          # and what less than so much of it costs
APART = 0.8              # the least space between two blocks, in type sizes
APART_GOOD = 1.7
SMALLER, WELL_UNDER = 5.0, 60.0              # what a share of the size costs, and its square past a tenth: at 0.95 0.25, at 0.9 0.5, at 0.8 1.6
NARROW = {1.0: 0.0, 0.95: 0.3, 0.9: 0.75}      # 90% is the least letterers allow, and there it begins to show
UNEVEN = 0.42            # for each type size by which the white on one side outdoes the other's, halved
HIGH_LOW = 3.6           # and once more for standing high or low, past the tenth of a size nobody sees: the block slid to where the half is widest, so that
                         # its longest line got a little more room, and up to two and a half sizes off was cheaper than one size step down
FAR_OFF = 6.0            # and its square: in a packed half the price of a smaller size had still won, and a block stood nearly a whole letter low
OFF_MIDDLE = 1.2         # for standing at the rim of its half instead of its middle; a third of the way there costs a ninth of it
OVER = 2.2               # for a block lying wholly in another text's half
SENT = re.compile(r"[.!?\u2026][\"'\u201d\u2019)]*$")


# ---------------------------------------------------------------- the words

class Words:
    """A text as the pieces it may be broken into: its words, and the parts of a word that has a hyphen of its own (WEAK-WILLED)."""

    def __init__(self, text: str, written: str, fpath: str, hyphens=()):
        self.face = typeface.face(fpath)
        self.part, self.glued = [], []                       # glued[i]: piece i follows piece i-1 without a space
        for w in text.split():
            bits = [b for b in re.split(r"(?<=[A-Za-z]{2}-)(?=[A-Za-z]{2})", w) if b]
            for j, b in enumerate(bits):
                self.part.append(b)
                self.glued.append(j > 0)
        self.n = len(self.part)
        self.forced_hyphen = set(hyphens)
        # a name of two words (Sangoro Pond) is better kept on one line; the capitals are read off the text as it was written
        plain, self.name = [b for w in written.split() for b in re.split(r"(?<=[A-Za-z]{2}-)(?=[A-Za-z]{2})", w) if b], set()
        if len(plain) == self.n and any(x[:1].islower() for x in plain):
            cap = [bool(re.match(r"[\"'(]*[A-Z][a-z]", x)) for x in plain]
            for i in range(1, self.n):
                begins = i == 1 or bool(SENT.search(plain[i - 2]))
                if cap[i] and cap[i - 1] and not SENT.search(plain[i - 1]) and not plain[i - 1].endswith(",") and not (begins and len(plain[i - 1]) <= 3):
                    self.name.add(i)
        self._w: dict = {}

    def line(self, a: int, b: int) -> str:
        return "".join(("" if (i == a or self.glued[i]) else " ") + self.part[i] for i in range(a, b))

    def width(self, a: int, b: int) -> float:
        if (a, b) not in self._w:
            self._w[(a, b)] = self.face.units(self.line(a, b))
        return self._w[(a, b)]


def _word_cost(ws: Words, cuts: list) -> float:
    """What a way of breaking the text costs, whatever balloon it stands in. cuts: [(first piece, past the last)] a line."""
    lines = [ws.line(a, b) for a, b in cuts]
    w = np.array([ws.width(a, b) for a, b in cuts])
    n, c = len(lines), 0.8 * linebreak.rough(lines)
    for (a, b) in cuts[1:]:
        if b - a >= 2 and SENT.search(ws.part[a]) and not SENT.search(ws.part[a - 1]):
            c += 0.25                                        # and its last word carried over to the next: I KNEW / IT. IT'S
        if ws.glued[a]:
            c += 1.6 if a in ws.forced_hyphen else 0.3
        if a in ws.name:
            c += 0.25
    if n >= 3:
        c += 0.55 * max(0.0, sum(b - a == 1 for a, b in cuts) / n - 0.34)        # a column of single words
        dip = np.clip(np.minimum(w[:-2], w[2:]) - w[1:-1], 0, None)              # a short line between two long ones, which a stop beside it excuses
        stop = np.array([bool(SENT.search(x)) for x in lines])
        c += 0.9 * float((dip * np.where(stop[:-2] | stop[1:-1], 0.5, 1.0)).max()) / float(w.max())
    if n >= 2:
        c += 0.45 * (1 - float(w.mean() / w.max())) + 0.02 * n
        c += 0.25 * max(0.0, 0.4 - float(w[-1] / w.max()))
    return c


def _ways(ws: Words, lines: list | None) -> list:
    """The ways of breaking a text worth trying: [(cost, cuts, widths)], a few for each number of lines."""
    if lines:
        cuts, i = [], 0
        for ln in lines:
            k = len([b for w in ln.split() for b in re.split(r"(?<=[A-Za-z]{2}-)(?=[A-Za-z]{2})", w) if b])
            cuts.append((i, i + k))
            i += k
        return [(0.0, cuts, [ws.width(a, b) for a, b in cuts])]
    n, seen = ws.n, {}
    if n <= 9:
        for bits in range(1 << (n - 1)):
            at = [0] + [i for i in range(1, n) if bits >> (i - 1) & 1] + [n]
            seen[tuple(zip(at, at[1:]))] = 0
    else:
        total = ws.width(0, n)
        for L in range(1, min(n, 14) + 1):
            y = (np.arange(L) + 0.5) / L * 2 - 1
            for shape in (np.ones(L), np.sqrt(1 - (0.8 * y) ** 2), np.sqrt(1 - (0.95 * y) ** 2), 1 + 0.25 * y, 1 - 0.25 * y):
                goal = shape * total / shape.sum()
                cost = np.full((L + 1, n + 1), 1e9)
                back = np.zeros((L + 1, n + 1), int)
                cost[0, 0] = 0.0
                for i in range(L):
                    for a in range(i, n):
                        if cost[i, a] >= 1e9:
                            continue
                        for b in range(a + 1, n - (L - i - 1) + 1):
                            w = ws.width(a, b)
                            if w > 1.6 * goal[i] and b > a + 1:
                                break
                            v = cost[i, a] + ((w - goal[i]) / goal.max()) ** 2
                            if b < n and b - a >= 2 and linebreak.hangs(ws.part[b - 2], ws.part[b - 1]):
                                v += 0.05
                            if b - a == 1:
                                v += 0.12 * linebreak.alone(ws.part[a], i, L)
                            if a and (a in ws.name or ws.glued[a]):
                                v += 0.05
                            if v < cost[i + 1, b]:
                                cost[i + 1, b], back[i + 1, b] = v, a
                if cost[L, n] < 1e9:
                    cuts, b = [], n
                    for i in range(L, 0, -1):
                        cuts.append((int(back[i, b]), b))
                        b = int(back[i, b])
                    seen[tuple(reversed(cuts))] = 0
    by: dict = {}
    for cuts in seen:
        if len(cuts) <= 14:
            by.setdefault(len(cuts), []).append((_word_cost(ws, list(cuts)), list(cuts)))
    out = []
    for L, v in by.items():
        for c, cuts in sorted(v, key=lambda z: z[0])[:5 if n <= 9 else 4]:
            out.append((c, cuts, [ws.width(a, b) for a, b in cuts]))
    return sorted(out, key=lambda z: z[0])[:26]


# ---------------------------------------------------------------- the balloon

def _small(share: float) -> float:
    return SMALLER * (1 - share) + WELL_UNDER * max(0.0, 0.9 - share) ** 2


class Paper:
    """The shared balloon at a reduced size: where lettering may stand, how far each point is from the outline, and each text's half."""

    def __init__(self, halves: list, page: np.ndarray | None, size: float):
        whole = np.any(halves, axis=0)
        whole = cv2.morphologyEx(whole.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
        ys, xs = np.nonzero(whole)
        k = self.k = max(1, int(round(size / 13.0)))
        self.x0, self.y0 = int(xs.min()), int(ys.min())
        cut = (slice(self.y0, int(ys.max()) + 1), slice(self.x0, int(xs.max()) + 1))
        free = whole[cut]
        if page is not None:                                 # lines the artist drew inside the shape are kept clear of too
            g = page[cut] if page.ndim == 2 else page[cut][..., :3].mean(2)
            ground = float(np.median(g[free]))
            ink = (np.abs(g - ground) > 90) & free
            if ink.any():
                n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
                keep = np.nonzero(st[:, cv2.CC_STAT_AREA] >= max(12, 0.03 * size * size))[0]
                free = free & ~np.isin(lab, keep[keep > 0])
        far = cv2.distanceTransform(np.pad(free, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1]
        self.far = np.pad(far[::k, ::k], 1)
        self.H, self.W = self.far.shape
        self.room: dict = {}
        self.bound = 1.0
        self.half = []
        for h in halves:
            m = np.pad((h[cut] & free)[::k, ::k], 1)
            d = 2 * max(1, int(round(0.5 * size / k))) + 1    # (tails and burst spikes are white no text could use)
            broad = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))) > 0
            if broad.sum() < 0.5 * m.sum():
                broad = m
            yy, xx = np.nonzero(broad)
            if not len(yy):
                raise ValueError("a half is too small")
            self.half.append({**{q: balance._runs(broad, ax, back).astype(np.float32) for q, ax, back in (("left", 1, True), ("right", 1, False), ("up", 0, True), ("down", 0, False))},
                              "c": (float(xx.mean()), float(yy.mean())), "box": (int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1)})

    def rooms(self, edge: float, rows: int) -> np.ndarray:
        """For each cell, how wide to either side a line may be whose capitals take `rows` rows from it down, `edge` px clear of every outline."""
        key = (round(edge, 1), rows)
        if key not in self.room:
            m = self.far >= edge
            r = np.minimum(balance._runs(m, 1, True), balance._runs(m, 1, False)).astype(np.float32)
            pad = np.concatenate([r, np.zeros((rows, self.W), np.float32)])
            self.room[key] = np.lib.stride_tricks.sliding_window_view(pad, rows, axis=0)[: self.H].min(-1) - 0.5
        return self.room[key]

    def cost(self, i: int, size: float, widths: np.ndarray, cap: float, line: float, gx: np.ndarray, gy: np.ndarray, edge: float) -> np.ndarray:
        """What each place costs for a block in half i (1e9 where it may not stand). widths, cap, line, size, edge in page pixels; places in cells."""
        k, h, n = self.k, self.half[i], len(widths)
        half, sz = widths / k / 2, size / k
        tall = (cap + (n - 1) * line) / k
        top = gy[:, None] - tall / 2 + np.arange(n)[None] * line / k
        rows = max(1, int(np.ceil(cap / k)) + 1)
        t = np.floor(top).astype(int)
        cx = np.round(gx).astype(int)
        ok = (t[:, 0] >= 0) & (t[:, -1] + rows <= self.H) & (cx >= 0) & (cx < self.W)
        t, cx = np.clip(t, 0, self.H - 1), np.clip(cx, 0, self.W - 1)[:, None]
        ok &= (self.rooms(edge, rows)[t, cx] >= half).all(1)
        if not ok.any():
            return np.full(len(gx), 1e9)
        out = np.zeros(len(gx))
        for share, price in TIGHT:
            if share * size > edge:
                out += price * (1 - (self.rooms(share * size, rows)[t, cx] >= half).mean(1)) ** 0.5
        mid = np.clip(t + rows // 2, 0, self.H - 1)
        a, b = h["left"][mid, cx] - half, h["right"][mid, cx] - half
        out += self.bound * OVER * np.clip((np.clip(-a, 0, 2 * half) + np.clip(-b, 0, 2 * half)).sum(1) / (2 * half.sum()) - 0.02, 0, None)
        reach = max(half[0], half[-1], 0.6 * half.max()) * 0.8
        cols = np.clip(np.round(gx[:, None] + np.linspace(-1, 1, 7)[None] * reach).astype(int), 0, self.W - 1)
        T = np.median(h["up"][np.clip(np.round(top[:, :1]).astype(int), 0, self.H - 1), cols], axis=1)
        B = np.median(h["down"][np.clip(np.round(top[:, :1] + tall).astype(int), 0, self.H - 1), cols], axis=1)
        out += (UNEVEN if self.bound == 1.0 else 0.5 * UNEVEN) * (np.abs(a.mean(1) - b.mean(1)) / 2 + np.abs(T - B) / 2) / sz
        if self.bound == 1.0:
            u = np.clip(np.abs(T - B) / 2 / sz - 0.1, 0, None)
            out += HIGH_LOW * u + FAR_OFF * u ** 2
        # and not far from the middle of its half, which the white alone does not say where the outline is ragged
        dx, dy = gx - h["c"][0], gy - h["c"][1]
        out += OFF_MIDDLE * ((2 * dx / (h["box"][2] - h["box"][0])) ** 2 + (2 * dy / (h["box"][3] - h["box"][1])) ** 2) + 0.05 * (dx ** 2 + dy ** 2) / sz ** 2
        return np.where(ok, out, 1e9)


def _between(A: dict, B: dict, order: float) -> np.ndarray:
    """What standing in one balloon costs, for every pair of places of two blocks: too little space between them, and the lower half's block
    starting above the other's, so that they are read the wrong way round. Lengths in type sizes; lines a block has not are nan."""
    dx = np.abs(A["x"][:, None, None, None] - B["x"][None, :, None, None]) - A["half"][:, None, :, None] - B["half"][None, :, None, :]
    dy = np.abs(A["mid"][:, None, :, None] - B["mid"][None, :, None, :]) - (A["cap"] + B["cap"]) / 2
    gap = np.where((dx > 0) & (dy > 0), np.hypot(dx, dy), np.maximum(dx, dy / 0.9))
    gap = np.nanmin(gap, axis=(2, 3))
    c = 2.2 * np.clip(APART_GOOD - gap, 0, None) ** 2 / (APART_GOOD - APART) ** 2
    d = A["mid"][:, 0][:, None] - B["mid"][:, 0][None]
    return np.where(gap < APART, 1e9, c + 0.6 * np.clip(d if order <= 0 else -d, 0, 1))


def layout(texts: list, halves: list, page: np.ndarray | None, seam: bool = True) -> dict | None:
    """Set several texts in one balloon. texts: [{"text", "written", "fpath", "most" (largest size), "goal" (the size it should have), "least", "spacing",
    "stroke", "lines", "margin", "hyphens", "sx", "at" (the middle of the lettering it replaces)}]; halves: each text's part of the balloon, page-sized masks; seam: the parts are the balloon's own
    (two ovals run together) and not merely the white nearer to one Japanese text than to the other, which binds much less.
    Returns {"fits": [a fit for each text, as letter._fit_core gives], "cost", "size", "sx"} or None."""
    from .letter import font_at
    goal = np.array([min(float(t.get("goal") or t["most"]), float(t["most"])) for t in texts])
    share = goal / goal.max()                                # 1 for all when they are the same kind of lettering
    top = float(goal.max())
    least = max(float(t["least"]) / s for t, s in zip(texts, share))
    paper = Paper(halves, page, float(goal.min()))
    paper.bound = 1.0 if seam else 0.3
    if not seam:                                             # no halves are drawn: each text keeps by the place its Japanese had
        for h, t in zip(paper.half, texts):
            if t.get("at"):
                h["c"] = ((t["at"][0] - paper.x0) / paper.k + 1, (t["at"][1] - paper.y0) / paper.k + 1)
    k, N = paper.k, len(texts)
    ws = [Words(t["text"], t.get("written") or t["text"], t["fpath"], t.get("hyphens", ())) for t in texts]
    ways = [[(c, cuts, np.array(u)) for c, cuts, u in _ways(w, t.get("lines"))] for w, t in zip(ws, texts)]
    best = None

    def measure(i, s, sx):
        t, size = texts[i], s * share[i]
        box = font_at(t["fpath"], size).getbbox("H", anchor="ls")
        return size, float(box[3] - box[1]), size * t["spacing"], (t.get("sx") or sx) * size, max(EDGE * size, float(t.get("margin") or 0)) + float(t.get("stroke") or 0)

    def candidates(i, m, tries, spots, most, base):
        """The cheapest (way, place) choices of text i: {"cost", "x", "y", "way"} and its lines for `_between`."""
        size, cap, line, wide, edge = m
        got, cheapest = [], 1e9
        for wi in tries:
            tc, _, units = ways[i][wi]
            if tc > cheapest + 1.2:
                break
            gx, gy = spots
            c = tc + paper.cost(i, size, units * wide, cap, line, gx, gy, edge)
            j = np.argsort(c)[:20 if len(tries) > 1 else most]
            j = j[c[j] < 1e8]
            if len(j):
                cheapest = min(cheapest, float(c[j[0]]))
                got.append((c[j], gx[j], gy[j], np.full(len(j), wi)))
        if not got:
            return None
        c, x, y, w = (np.concatenate(q) for q in zip(*got))
        j = np.argsort(c)[:most]
        c, x, y, w = c[j], x[j], y[j], w[j]
        L = max(len(ways[i][q][2]) for q in w)
        sz = s / k
        halfs, mids = np.full((len(j), L), np.nan), np.full((len(j), L), np.nan)
        for q in np.unique(w):
            u, r = ways[i][q][2], w == q
            n = len(u)
            halfs[r, :n] = u * wide / 2 / k / sz
            mids[r, :n] = (y[r][:, None] + (np.arange(n) - (n - 1) / 2)[None] * line / k) / sz
        return {"cost": c, "px": x, "py": y, "way": w, "x": x / sz, "half": halfs, "mid": mids, "cap": cap / k / sz}

    def choose(sets):
        """The cheapest choice of one candidate a text: (cost, which)."""
        pair = {(a, b): _between(sets[a], sets[b], paper.half[a]["c"][1] - paper.half[b]["c"][1]) for a in range(N) for b in range(a + 1, N)}
        if N == 2:
            total = sets[0]["cost"][:, None] + sets[1]["cost"][None] + pair[(0, 1)]
            j = np.unravel_index(int(np.argmin(total)), total.shape)
            return float(total[j]), j
        got = None                                           # three and more: improved one at a time, from a few starts
        for start in range(4):
            j = [min(start * 6, len(c["cost"]) - 1) for c in sets]
            for _ in range(8):
                was = list(j)
                for a in range(N):
                    c = sets[a]["cost"] + sum(pair[(a, b)][:, j[b]] if a < b else pair[(b, a)][j[b], :] for b in range(N) if b != a)
                    j[a] = int(np.argmin(c))
                if j == was:
                    break
            v = sum(sets[a]["cost"][j[a]] for a in range(N)) + sum(p[j[a], j[b]] for (a, b), p in pair.items())
            if got is None or v < got[0]:
                got = (float(v), tuple(j))
        return got

    s = top
    while s >= least - 1e-6:
        for sx, narrow in NARROW.items():
            if sx != 1.0 and all(t.get("sx") for t in texts):
                continue
            base = (_small(s / top) + narrow) * N
            if best is not None and base >= best["cost"]:
                break
            sets, ms = [], [measure(i, s, sx) for i in range(N)]
            for i in range(N):
                x1, y1, x2, y2 = paper.half[i]["box"]
                step = max(1.0, 0.3 * ms[i][0] / k)
                (cx, cy), rx, ry = paper.half[i]["c"], 0.3 * (x2 - x1), 0.36 * (y2 - y1)
                a, b = np.meshgrid(cx + np.arange(-int(rx / step), int(rx / step) + 1) * step, cy + np.arange(-int(ry / step), int(ry / step) + 1) * step)
                c = candidates(i, ms[i], range(len(ways[i])), (a.ravel(), b.ravel()), 110, base)
                if c is None or (best is not None and base + c["cost"][0] >= best["cost"]):
                    sets = None
                    break
                sets.append(c)
            if not sets:
                continue
            got = choose(sets)
            if got[0] < 1e8 and (best is None or base + got[0] < best["cost"]):
                best = {"cost": base + got[0], "s": s, "sx": sx, "ms": ms, "at": [(float(c["px"][j]), float(c["py"][j]), int(c["way"][j])) for c, j in zip(sets, got[1])]}
        if best is not None and _small(s / top) * N >= best["cost"]:
            break
        s = min(s - 0.5, s * 0.97)
    if best is None:
        return None
    s, sets = best["s"], []                                  # the places once more, finely, round the ones found
    for i in range(N):
        x, y, w = best["at"][i]
        r = max(1.0, 0.3 * best["ms"][i][0] / k)
        a, b = np.meshgrid(x + np.linspace(-r, r, 11), y + np.linspace(-r, r, 11))
        sets.append(candidates(i, best["ms"][i], [w], (a.ravel(), b.ravel()), 121, 0.0))
    if all(sets):
        got = choose(sets)
        if got[0] < 1e8:
            best["at"] = [(float(c["px"][j]), float(c["py"][j]), int(c["way"][j])) for c, j in zip(sets, got[1])]
    fits = []
    for i, t in enumerate(texts):
        size, cap, line, wide, _ = best["ms"][i]
        x, y, w = best["at"][i]
        _, cuts, units = ways[i][w]
        tall = cap + (len(cuts) - 1) * line
        fit = {"score": -best["cost"], "lines": [ws[i].line(a, b) for a, b in cuts], "top": float((y - 1) * k + paper.y0 - tall / 2), "size": float(size), "cap_h": cap,
               "line_h": float(line), "cx": int(round((x - 1) * k + paper.x0)), "slack": 0.0, "off": 0.0,
               "block_w": float(units.max() * wide + 2 * float(t.get("stroke") or 0)), "block_h": float(tall)}
        if (t.get("sx") or best["sx"]) != 1.0:
            fit["sx"] = float(t.get("sx") or best["sx"])
        fits.append(fit)
    return {"fits": fits, "cost": round(best["cost"], 2), "size": float(s), "sx": best["sx"]}
