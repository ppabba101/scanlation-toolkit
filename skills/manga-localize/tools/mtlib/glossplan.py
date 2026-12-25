"""Where all the small words of a page go, decided together.

Set one at a time, each beside its own effect on the nearest clear ground, five words in one panel could not be paired with
the five effects round them (a reader: "confusing and not intuitive which goes to next"). A
reader pairs a word with the lettering it is nearest to and level with. So every place is measured against ALL the effects:

  nearest     the word's own effect must be the nearest one by a clear margin (TELL), measured to the strokes, not to boxes
              and no other effect may crowd it from the far side (ROOM)
  level       centred over, under or beside its effect, not at a corner
  this side   not across a panel's border from the body of its effect, also where the effect has broken the border: BONK for a
              kick at the foot of one panel stood among the whispers of the next
  room        off all lettering and off the other words, on quiet ground if there is some

and the sum over the page is made least, so one word gives way where that frees a better place for another.

One look: every word on every page has the same upright face, weight and size. It is a note to the drawn effect, which already makes the noise. For one
evening the size and weight followed the size of the kana, and an agent set a word as a turned, heavy scream of its own: they read as new effects, and
the page looked careless."""
from __future__ import annotations

import cv2
import numpy as np

TELL = 0.5               # own distance / distance to the nearest other effect: above this the pairing is unsure
ROOM = 1.3               # letter heights another effect should keep off a word: two columns touching it on both sides claim it equally
LEAST, MOST = 0.88, 1.0   # of the plain size: all the room there is for a word to differ from the others, where a place is tight
SHRINK = (1.0, 0.88)     # sizes tried where the full one finds no good place
NUDGE = 0.8              # of the size: how far a word whose place the job fixed may shift so that it clears lines and lettering
KEEP = 60                # places kept for each word before they are weighed together


def by_colour(rgb: np.ndarray) -> np.ndarray | None:
    """Lettering that light and dark do not tell from its ground (black on night blue, pink on white): what stands out from the
    colour along the edge of the box. None where nothing does."""
    edge = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    far = np.abs(rgb.astype(np.int16) - np.median(edge, axis=0)).max(axis=2).clip(0, 255).astype(np.uint8)
    cut = max(40.0, cv2.threshold(far, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0])
    a = far > cut
    return a if 0.01 < a.mean() < 0.6 else None


def strokes(dark: np.ndarray, boxes: dict, rgb: np.ndarray | None = None) -> tuple:
    """({id: points (x, y) on the effect's own strokes}, all their strokes as a mask). A stroke in two boxes belongs to the
    one whose middle it is nearer to, in shares of the box. Thin strokes count: a laugh is drawn with nothing else."""
    pts: dict = {i: [] for i in boxes}
    ink = np.zeros(dark.shape, bool)
    for i, (x0, y0, x1, y1) in boxes.items():
        a = dark[y0:y1, x0:x1]
        own = by_colour(rgb[y0:y1, x0:x1]) if rgb is not None and a.size and min(a.mean(), 1 - a.mean()) < 0.02 else None
        a = (own if own is not None else ~a if a.mean() > 0.6 else a).astype(np.uint8)              # light lettering on a dark ground
        n, lab, st, mid = cv2.connectedComponentsWithStats(a, connectivity=4)
        if n > 1 and max((st[k][2] >= 0.95 * (x1 - x0)) and (st[k][3] >= 0.6 * (y1 - y0)) for k in range(1, n)):      # tone or art run into one piece
            a = cv2.morphologyEx(a, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            n, lab, st, mid = cv2.connectedComponentsWithStats(a, connectivity=4)
        for k in range(1, n):
            if max(st[k][2], st[k][3]) < 14 or st[k][4] < 30:           # tone dots
                continue
            c = (mid[k][0] + x0, mid[k][1] + y0)

            def off(b):
                return max(abs(c[0] - (b[0] + b[2]) / 2) / (b[2] - b[0]), abs(c[1] - (b[1] + b[3]) / 2) / (b[3] - b[1]))
            ys, xs = np.nonzero(lab == k)
            ink[ys + y0, xs + x0] = True
            if min(boxes, key=lambda j: off(boxes[j]) - (1e-6 if j == i else 0)) != i:
                continue
            step = max(1, len(xs) // 40)
            pts[i].append(np.stack([xs[::step] + x0, ys[::step] + y0], 1))
        if not pts[i]:
            gx, gy = np.meshgrid(np.linspace(x0, x1, 6), np.linspace(y0, y1, 6))
            pts[i].append(np.stack([gx.ravel(), gy.ravel()], 1))
    return {i: np.concatenate(p).astype(np.float32) for i, p in pts.items()}, ink


RULED = 0.6              # share of a border's length that must be a drawn rule with clean paper along one side


def ruled(dark: np.ndarray, line) -> float:
    """The share of a line that is a drawn rule: dark, with a clean strip along one side. A real border comes to 0.8 and more, also where
    a balloon lies over part of it; an edge pieced together through lettering, a face or a coat mostly to less than half (the
    straight edge of a cloth passed for a border, and every good place for the word lay "beyond" it)."""
    x0, y0, x1, y1 = (float(v) for v in line)
    H, W = dark.shape
    t = H / 2400.0
    s = np.linspace(0, 1, max(2, int(np.hypot(x1 - x0, y1 - y0))))
    upright = abs(y1 - y0) > abs(x1 - x0)
    c = int(12 * t) + 4
    o = np.arange(-c, c + 1)
    X = np.clip(((x0 + s * (x1 - x0))[:, None] + (o if upright else 0)).astype(int), 0, W - 1)
    Y = np.clip(((y0 + s * (y1 - y0))[:, None] + (0 if upright else o)).astype(int), 0, H - 1)
    v, skip, strip = dark[Y, X], int(t), max(2, int(6 * t))
    one = ~v[:, max(0, c - 3 - skip - strip):c - 3 - skip].any(1)
    two = ~v[:, c + 4 + skip:c + 4 + skip + strip].any(1)
    return float((v[:, c - 3:c + 4].any(1) & (one | two)).mean())


def borders(dark: np.ndarray) -> np.ndarray:
    """The panels' borders as line pieces (n, 4), slanted ones too, bridged where lettering broke them. A border is a long
    straight edge with solid dark on one side and clean paper (the gutter) on the other: hatching and speed lines, which are
    long and straight as well, are too thin for the one or stand too close for the other."""
    H, W = dark.shape
    t = H / 2400.0
    ink, air = max(3, round(4 * t)), max(5, round(7 * t))
    out = []
    for upright in (False, True):
        d = (dark.T if upright else dark).astype(np.uint8)              # look for level lines in d
        z = np.pad(d, ((air, air), (0, 0)), constant_values=0).cumsum(0, dtype=np.int32)

        def band(a, b):                                                 # dark pixels in rows y+a .. y+b-1
            n = d.shape[0]
            return z[np.arange(n) + air + b - 1] - z[np.arange(n) + air + a - 1]
        e = ((band(0, ink) == ink) & (band(-air + 1, 0) == 0)) | ((band(-ink + 1, 1) == ink) & (band(1, air) == 0))
        L = cv2.HoughLinesP(e.astype(np.uint8) * 255, 1, np.pi / 720, int(0.06 * W), minLineLength=int(0.12 * W), maxLineGap=int(0.05 * W))
        for x0, y0, x1, y1 in ([] if L is None else L.reshape(-1, 4)):
            if abs(y1 - y0) <= 0.4 * abs(x1 - x0):
                line = (y0, x0, y1, x1) if upright else (x0, y0, x1, y1)
                if ruled(dark, line) >= RULED:
                    out.append(line)
    return np.array(out, np.float32).reshape(-1, 4)


def crosses(c: np.ndarray, m: np.ndarray, L: np.ndarray) -> np.ndarray:
    """For each centre in c: does the way to m cross one of the lines?"""
    if not len(L):
        return np.zeros(len(c), bool)
    A, B = L[:, :2], L[:, 2:]

    def side(p, q, r):
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
    C = c[:, None, :]
    s1, s2 = side(A[None], B[None], C), side(A, B, m[None])[None]
    s3, s4 = side(C, np.broadcast_to(m, C.shape), A[None]), side(C, np.broadcast_to(m, C.shape), B[None])
    return ((s1 * s2 < 0) & (s3 * s4 < 0)).any(1)


def away(X, Y, w, h, P):
    """Distance from each w x h rectangle at (X, Y) to the nearest of the points."""
    out = np.full(len(X), 1e9, np.float32)
    for k in range(0, len(P), 64):
        px, py = P[k:k + 64, 0][None], P[k:k + 64, 1][None]
        dx = np.maximum(0, np.maximum(X[:, None] - px, px - (X[:, None] + w)))
        dy = np.maximum(0, np.maximum(Y[:, None] - py, py - (Y[:, None] + h)))
        out = np.minimum(out, np.hypot(dx, dy).min(1))
    return out


def astride(X, Y, w, h, L) -> np.ndarray:
    """Does a border run through the rectangle?"""
    if not len(L):
        return np.zeros(len(X), bool)
    n = 60
    t = np.linspace(0, 1, n)[:, None, None]
    p = (L[None, :, :2] * (1 - t) + L[None, :, 2:] * t).reshape(-1, 2)
    out = np.zeros(len(X), bool)
    for k in range(0, len(p), 256):
        q = p[k:k + 256]
        out |= ((q[:, 0][None] > X[:, None]) & (q[:, 0][None] < X[:, None] + w) & (q[:, 1][None] > Y[:, None]) & (q[:, 1][None] < Y[:, None] + h)).any(1)
    return out


def even(size: float, plain: float) -> float:
    """The size a word gets when the job asks for one of its own: near the size all of them have."""
    return float(np.clip(size, LEAST * plain, MOST * plain))


def plan(items: list, dark: np.ndarray, unclear, blocked: np.ndarray, outside: dict, measure, rgb: np.ndarray | None = None) -> dict:
    """items: [{"id", "box", "ja", "size" (the plain size), "exact" (a size the job asked for: kept as it is), "ways": [lines, ...], "at": [cx, cy] or None}]. `unclear(x0, y0, x1, y1)` is the share of
    ground under a rectangle that is not quiet, `blocked` the pixels no word may touch, `outside[id]` those beyond its panel,
    `measure(lines, size)` a block's (w, h). -> {id: {"at", "size", "lines", "tell", "moved"}}."""
    H, W = dark.shape
    boxes = {t["id"]: t["box"] for t in items}
    (P, ink), L = strokes(dark, boxes, rgb), borders(dark)
    want = {t["id"]: t["size"] for t in items}
    tries = {t["id"]: [t["size"]] if t.get("exact") else list(dict.fromkeys(round(t["size"] * q) for q in SHRINK)) for t in items}
    k = 2 * int(round(0.15 * min(t["size"] for t in items))) + 1
    tight = blocked | (cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    blocked = blocked | (cv2.dilate(ink.astype(np.uint8), np.ones((k, k), np.uint8)) > 0)
    Z = np.pad(dark, ((1, 0), (1, 0))).cumsum(0, dtype=np.int64).cumsum(1)

    def share(x0, y0, x1, y1):
        x0, x1 = np.clip(x0, 0, W), np.clip(x1, 0, W)
        y0, y1 = np.clip(y0, 0, H), np.clip(y1, 0, H)
        return (Z[y1, x1] - Z[y0, x1] - Z[y1, x0] + Z[y0, x0]) / np.maximum(1, (x1 - x0) * (y1 - y0))

    def margin(X, Y, w, h):
        """Nothing is drawn between here and the page's edge: the blank rim of the page, where a word belongs to no other panel.
        (to the left or right, above or below): past a level border only the second counts, since a panel can run open to the page's side."""
        a, b = np.zeros_like(X), np.zeros_like(Y)
        return (np.minimum(share(a, Y, X + w, Y + h), share(X, Y, a + W, Y + h)) < 0.002, np.minimum(share(X, b, X + w, Y + h), share(X, Y, X + w, b + H)) < 0.002)

    level = np.abs(L[:, 3] - L[:, 1]) <= np.abs(L[:, 2] - L[:, 0])

    def far_side(C, middle, over, rim, full):
        """What it costs to stand across a border from one's effect."""
        beside, above = rim
        return np.maximum.reduce([np.where(beside, 0.5, full) * crosses(C, middle, L[~level]), np.where(above, 0.5, full) * crosses(C, middle, L[level]),
                                  np.where(beside | above, 0.5, full) * over])
    options: dict = {}
    for t in items:
        i, box = t["id"], t["box"]
        own, others = P[i], [P[j] for j in P if j != i]
        put = None
        if t.get("fixed"):                                              # the agent's own word on it: the others make way
            for size in tries[i]:                                       # the usual size if that fits where it was put, give or take NUDGE
                w, h = measure(t["ways"][0], size)
                x, y = t["at"][0] - w / 2, t["at"][1] - h / 2
                if t.get("exact"):
                    put = (x, y, w, h, size)
                    break
                n = np.linspace(-NUDGE * size, NUDGE * size, 9)
                dx, dy = (v.ravel() for v in np.meshgrid(n, n))
                X, Y = np.clip(x + dx, 0, W - w - 1).astype(int), np.clip(y + dy, 0, H - h - 1).astype(int)
                free = np.array([not tight[b:b + int(h) + 1, a:a + int(w) + 1].any() for a, b in zip(X, Y)], bool) & ~astride(X, Y, w, h, L)
                if free.any():
                    worse = np.hypot(dx, dy) / size + 6.0 * np.maximum(0, unclear(X, Y, X + int(w), Y + int(h)) - 0.02) + 100.0 * ~free
                    b = int(np.argmin(worse))
                    put = (float(X[b]), float(Y[b]), w, h, size)
                    break
        if put is not None:                                             # (a place without room for a readable word is weighed like any other)
            x, y, w, h, size = put
            options[i] = [(0.0, (x, y, x + w, y + h), size, t["ways"][0], 0.0)]
            continue
        others = np.concatenate(others) if others else np.zeros((0, 2), np.float32)
        middle = own.mean(0)
        # an effect that itself breaks the border may have its word out there; one that stays inside may hardly
        broke = bool(crosses(own, middle, L).mean() > 0.12)
        bx = [int(v) for v in box]
        night = float(share(np.array([bx[0]]), np.array([bx[1]]), np.array([bx[2]]), np.array([bx[3]]))[0]) > 0.4
        rows = []
        for n_way, lines in enumerate(t["ways"]):
            for size in tries[i]:
                w, h = measure(lines, size)
                pad, far, step = max(4.0, 0.2 * size), 2.2 * size, max(3, int(size // 5))
                gx, gy = np.meshgrid(np.arange(max(2, box[0] - far - w), min(W - w - 2, box[2] + far), step),
                                     np.arange(max(2, box[1] - far - h), min(H - h - 2, box[3] + far), step))
                X, Y = gx.ravel().astype(np.float32), gy.ravel().astype(np.float32)
                held = np.zeros(len(X), bool)
                if t.get("at") is not None:
                    X, Y = np.append(X, t["at"][0] - w / 2), np.append(Y, t["at"][1] - h / 2)
                    held = np.append(held, True)
                d = away(X, Y, w, h, own)
                o = away(X, Y, w, h, others) if len(others) else np.full(len(X), 1e9, np.float32)
                ok = (d >= pad) & (d <= far) & (o >= pad) & (X >= 0) & (Y >= 0) & (X + w < W) & (Y + h < H)
                X, Y, d, o, held = X[ok], Y[ok], d[ok], o[ok], held[ok]
                if not len(X):
                    continue
                xi, yi = X.astype(int), Y.astype(int)
                hit = np.array([blocked[b:b + int(h), a:a + int(w)].any() for a, b in zip(xi, yi)], bool)
                X, Y, d, o, held, xi, yi = X[~hit], Y[~hit], d[~hit], o[~hit], held[~hit], xi[~hit], yi[~hit]
                if not len(X):
                    continue
                C = np.stack([X + w / 2, Y + h / 2], 1)
                u = unclear(xi, yi, xi + int(w), yi + int(h))
                bw, bh = box[2] - box[0], box[3] - box[1]
                # level: how far off the effect's middle line, over/under or beside, whichever it is nearer to being
                slid = np.minimum(np.abs(C[:, 0] - (box[0] + box[2]) / 2) / (0.5 * (bw + w)), np.abs(C[:, 1] - (box[1] + box[3]) / 2) / (0.5 * (bh + h)))
                tell = d / np.maximum(o, 1.0)
                over = np.array([outside[i][b:b + int(h), a:a + int(w)].any() for a, b in zip(xi, yi)], bool) if outside.get(i) is not None else np.zeros(len(X), bool)
                cost = (d / size + 0.8 * slid + 5.0 * np.maximum(0, tell - 0.25) + 3.0 * (tell > TELL) + 4.0 * np.maximum(0, 1 - o / (ROOM * size)) + 6.0 * np.maximum(0, u - 0.02)
                        + far_side(C, middle, over, margin(xi, yi, int(w), int(h)), 3.5 if broke else 5.0)
                        # solid black is quiet ground too, but beside an effect on white paper it is somebody's hair or coat
                        + (0.0 if night else 2.5) * (share(xi, yi, xi + int(w), yi + int(h)) > 0.5)
                        + 4.0 * astride(xi, yi, int(w), int(h), L) + 4.0 * (1 - size / want[i]) + 0.15 * n_way - 1.5 * held)
                near = {}
                for k in np.argsort(cost):                              # one place per small cell, so the kept ones differ
                    cell = (int(C[k, 0] // (0.6 * size)), int(C[k, 1] // (0.6 * size)))
                    if cell not in near:
                        near[cell] = k
                    if len(near) >= KEEP:
                        break
                rows += [(float(cost[k]), (float(X[k]), float(Y[k]), float(X[k] + w), float(Y[k] + h)), size, lines, float(tell[k])) for k in near.values()]
        rows.sort(key=lambda r: r[0])
        if rows:
            options[i] = rows[:2 * KEEP]
    size_of = want
    beam = [(0.0, {})]
    for i in sorted(options, key=lambda i: len(options[i])):
        grown = []
        for cost, got in beam:
            for r in options[i]:
                extra = 0.0
                for q in got.values():
                    a, b = r[1], q[1]
                    gap = np.hypot(max(0, a[0] - b[2], b[0] - a[2]), max(0, a[1] - b[3], b[1] - a[3])) / size_of[i]
                    if gap < 0.35:
                        extra = None
                        break
                    extra += 0.8 * max(0.0, 1.0 - gap)
                if extra is not None:
                    grown.append((cost + r[0] + extra, {**got, i: r}))
        if grown:
            beam = sorted(grown, key=lambda g: g[0])[:80]
    best = beam[0][1]
    return {i: {"at": [(r[1][0] + r[1][2]) / 2, (r[1][1] + r[1][3]) / 2], "size": r[2], "want": want[i], "lines": r[3], "tell": round(r[4], 2),
                "choices": _choices(i, best, options[i], size_of[i])} for i, r in best.items()}


SPARE = 6.0              # how much worse by the figures a second place may be and still be shown to somebody who can see the drawing


def _choices(i, best: dict, rows: list, size: float, most: int = 4) -> list:
    """The place chosen and up to three others that are really elsewhere, free of the page's other words: for a reader to pick from."""
    def mid(r):
        return (r[1][0] + r[1][2]) / 2, (r[1][1] + r[1][3]) / 2
    got = [best[i]]
    for r in rows:
        if len(got) == most or r[0] > rows[0][0] + SPARE:
            break
        w, h = r[1][2] - r[1][0], r[1][3] - r[1][1]
        if any(abs(mid(r)[0] - mid(q)[0]) < 0.6 * w and abs(mid(r)[1] - mid(q)[1]) < 1.3 * h for q in got):
            continue
        if any(np.hypot(max(0, r[1][0] - q[1][2], q[1][0] - r[1][2]), max(0, r[1][1] - q[1][3], q[1][1] - r[1][3])) < 0.35 * size for j, q in best.items() if j != i):
            continue
        got.append(r)
    return [{"at": list(mid(r)), "size": r[2], "lines": r[3], "box": [int(v) for v in r[1]]} for r in got]
