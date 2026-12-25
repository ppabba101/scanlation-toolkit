"""Balloons that run into each other, and one balloon given as two regions.

`balloons` finds each region's interior by flooding outward from its own text. Two speech
balloons drawn touching, with their outlines open where they meet, are one piece of white
paper: the flood from either text runs through the opening into the other lobe, the two
interiors overlap, and English centred in such a shape sits against its neighbour's.

This module looks at every set of regions whose interiors overlap and decides, from the
shape alone, which of two things it is:

  a JOINED balloon  the shape narrows to a neck between the two texts. It is cut across the
                    neck and each region gets its own lobe.
  ONE balloon       there is no neck between the texts: the list gave one balloon two
                    regions. A cut would fall anywhere, so none is invented; each region
                    keeps the part nearest its own lettering and the rows say so.

The neck is found on the distance map of the joined shape (how far each point is from the
outline). Raising a threshold on that map shrinks the shape toward the middle of each lobe;
the level at which the texts first fall into separate pieces is half the width of the neck,
and the pieces are the cores the lobes are grown back from, so the cut lands on the neck
itself. Nothing here calls a model.
"""
from __future__ import annotations

import cv2
import numpy as np

from .common import nz

# Interiors that share less than this are a rounding difference at an outline, not a balloon in common.
SLIVER_PX = 40
SLIVER_SHARE = 0.01
# A neck is a real narrowing: no wider than this share of the narrower lobe it joins. Hand-drawn wobble
# along a single wide balloon measures 0.9 and up; two ovals drawn overlapping measure 0.2 to 0.7.
# A starting value, tried on drawn pages only.
NECK_MAX = 0.75


def _bbox(m: np.ndarray):
    ys, xs = nz(m)
    if not len(ys):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _shared(a: np.ndarray, ba, b: np.ndarray, bb) -> np.ndarray | None:
    """The overlap of two masks, looked for only where their bounding boxes meet."""
    x0, y0, x1, y1 = max(ba[0], bb[0]), max(ba[1], bb[1]), min(ba[2], bb[2]), min(ba[3], bb[3])
    if x1 <= x0 or y1 <= y0:
        return None
    sub = a[y0:y1, x0:x1] & b[y0:y1, x0:x1]
    if not sub.any():
        return None
    out = np.zeros(a.shape, bool)
    out[y0:y1, x0:x1] = sub
    return out


def _reachable(g: np.ndarray, shape: np.ndarray, texts: list[np.ndarray], ground: float, light_on_dark: bool) -> bool:
    """Can every text be reached from the first across the balloon's own paper, without crossing a drawn line?
    A small balloon drawn inside a larger one is a hole the larger one's interior was filled over: the two
    overlap, but an outline stands between them and they are two balloons."""
    own = np.zeros(shape.shape, np.uint8)
    for t in texts:
        own |= t.astype(np.uint8)
    own = cv2.dilate(own, np.ones((5, 5), np.uint8)) > 0
    line = (g > ground + 60) if light_on_dark else (g < ground - 60)
    free = shape & (~line | own)
    _, lab = cv2.connectedComponents(free.astype(np.uint8), connectivity=8)
    first = set(np.unique(lab[texts[0] & free])) - {0}
    return all(first & (set(np.unique(lab[t & free])) - {0}) for t in texts[1:])


def _grow(cores: np.ndarray, shape: np.ndarray) -> np.ndarray:
    """Give every pixel of the shape to the core it is nearest to, measured inside the shape (round a corner,
    never across a gap). `cores` holds 0 for unclaimed and 1..n for the cores."""
    lab = cores.copy()
    n = int(lab.max())
    cross = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    while True:
        todo = shape & (lab == 0)
        if not todo.any():
            break
        grew = False
        for k in range(1, n + 1):
            new = (cv2.dilate((lab == k).astype(np.uint8), cross) > 0) & todo & (lab == 0)
            if new.any():
                lab[new] = k
                grew = True
        if not grew:
            break
    return lab


def _cut(shape: np.ndarray, seeds: dict) -> dict | None:
    """Cut a shape once, at the narrowest crossing between the texts in it.

    `seeds` maps a region id to its text mask. Returns None when no level of the distance map puts the
    texts in separate pieces, or when the crossing is no real narrowing; otherwise the sides, each a
    (mask, ids) pair, with the neck's width and middle."""
    d = cv2.distanceTransform(shape.astype(np.uint8), cv2.DIST_L2, 5)
    at = {}
    for k, t in seeds.items():
        ys, xs = nz(t & shape)
        if not len(ys):
            return None
        i = int(np.argmax(d[ys, xs]))
        at[k] = (int(ys[i]), int(xs[i]))                 # the lettering's deepest point in the shape
    top = min(float(d[p]) for p in at.values()) - 0.5

    def pieces(t):
        _, lab = cv2.connectedComponents((d > t).astype(np.uint8), connectivity=8)
        return lab, {k: int(lab[p]) for k, p in at.items()}

    if top <= 0 or len(set(pieces(top)[1].values())) < 2:
        return None
    lo, hi = 0.0, top                                    # at lo the texts are in one piece, at hi in two or more
    while hi - lo > 0.5:
        mid = (lo + hi) / 2
        if len(set(pieces(mid)[1].values())) < 2:
            lo = mid
        else:
            hi = mid
    lab, of = pieces(hi)
    names = sorted(set(of.values()))
    cores = np.zeros(shape.shape, np.int32)
    for n_, name in enumerate(names, 1):
        cores[lab == name] = n_
    lobe_r = min(float(d[cores == n_].max()) for n_ in range(1, len(names) + 1))
    if hi > NECK_MAX * lobe_r:
        return None
    grown = _grow(cores, shape)
    sides = [(grown == n_, [k for k in seeds if of[k] == name]) for n_, name in enumerate(names, 1)]
    # the cut is where the first side meets any other; its middle is where the distance map is highest on it
    first = sides[0][0]
    edge = first & (cv2.dilate((shape & ~first).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    ys, xs = np.nonzero(edge)
    mid_i = int(np.argmax(d[ys, xs])) if len(ys) else 0
    middle = (int(xs[mid_i]), int(ys[mid_i])) if len(ys) else (0, 0)
    return {"sides": sides, "neck_px": int(round(2 * hi)), "lobe_px": int(round(2 * lobe_r)), "at": middle}


# The seam between two balloons drawn overlapping runs from one inward corner of the joined outline to the other. An outline's
# inwardness at a point is the share of a disc round it that lies inside the shape, less one half: 0 on a straight edge, below 0
# on a round one, 0.1 to 0.4 in the corner where two ovals meet.
SEAM_IN = 0.15           # inwardness of the two ends together from which a chord is a seam
SEAM_ONE = 0.13          # or of the better end alone, when the chord is also clearly shorter than the lobes are wide
SEAM_WRONG = 0.3         # the most of a source text that may lie over the seam (columns of Japanese interlock)


def inwardness(shape: np.ndarray, r: int) -> np.ndarray:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)).astype(np.float32)
    return cv2.filter2D(shape.astype(np.float32), -1, k / k.sum(), borderType=cv2.BORDER_CONSTANT) - 0.5


def _seam(shape: np.ndarray, seeds: dict) -> dict | None:
    """Cut a shape once along the straight seam between two overlapping balloons in it: the chord from one inward corner of the
    outline to another that keeps every text on one side. Returns None when no chord ends in such corners; otherwise as `_cut`,
    with "seam": [[x, y], [x, y]]."""
    area = float(shape.sum())
    if area < 400 or len(seeds) < 2:
        return None
    f = max(1.0, (area / 40000.0) ** 0.5)                 # worked out on a balloon about 200 px across
    h, w = shape.shape
    small = cv2.resize(shape.astype(np.uint8), (max(8, int(w / f)), max(8, int(h / f))), interpolation=cv2.INTER_AREA if f > 1 else cv2.INTER_NEAREST) > 0
    small = np.pad(small, 3)
    D = float(small.sum()) ** 0.5
    # tails, burst spikes and nicks are not lobes: they are smoothed away before corners are looked for
    r0 = max(1, int(round(0.03 * D)))
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r0 + 1, 2 * r0 + 1))
    even = cv2.morphologyEx(cv2.morphologyEx(small.astype(np.uint8), cv2.MORPH_OPEN, disc), cv2.MORPH_CLOSE, disc) > 0
    n, lab, st, _ = cv2.connectedComponentsWithStats(even.astype(np.uint8), connectivity=4)
    if n < 2:
        return None
    even = lab == 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    cs, _ = cv2.findContours(even.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=len)[:, 0, :]
    if len(c) < 40:
        return None
    inw = (inwardness(even, max(3, int(round(0.09 * D)))) + inwardness(even, max(4, int(round(0.15 * D))))) / 2
    v = inw[c[:, 1], c[:, 0]]
    step = max(1, len(c) // 220)
    # the ends that may be corners: local peaks of inwardness, and a coarse sample of the rest for the far end of a one-corner seam
    wide = max(2, len(c) // 60)
    ring = np.concatenate([v[-wide:], v, v[:wide]])
    peak = np.array([v[i] >= ring[i:i + 2 * wide + 1].max() - 1e-9 for i in range(len(c))]) & (v > 0.03)
    ends = np.unique(np.concatenate([np.nonzero(peak)[0], np.arange(0, len(c), step)]))
    P, V = c[ends].astype(float), v[ends]
    corner = np.nonzero(V > 0.05)[0]
    if not len(corner):
        return None
    pts = {}
    for k_, t in seeds.items():
        ys, xs = np.nonzero(t & shape)
        if not len(ys):
            return None
        pick = np.linspace(0, len(ys) - 1, min(160, len(ys))).astype(int)
        pts[k_] = np.column_stack([xs[pick] / f + 3, ys[pick] / f + 3])
    ids = list(seeds)
    best = None
    far = np.arange(len(P))
    for i in corner:
        a = P[i]
        b = P[far]
        d = b - a
        L = np.hypot(d[:, 0], d[:, 1])
        ok = (L > 0.12 * D) & ((V[far] <= V[i]))          # each pair once, from its deeper end
        if not ok.any():
            continue
        t_ = np.linspace(0.06, 0.94, 24)
        xs = np.clip(np.round(a[0] + d[:, :1] * t_).astype(int), 0, even.shape[1] - 1)
        ys = np.clip(np.round(a[1] + d[:, 1:] * t_).astype(int), 0, even.shape[0] - 1)
        ok &= small[ys, xs].mean(1) > 0.95                # inside the balloon all the way
        # and carried on past its ends it leaves the balloon: a chord across a dent of the rim parts nothing
        past = np.concatenate([-np.linspace(0.06, 0.6, 14), np.linspace(0.06, 0.6, 14)])
        reach = past[None] * D / np.maximum(L, 1)[:, None] + (past > 0)[None]
        xs = np.round(a[0] + d[:, :1] * reach).astype(int)
        ys = np.round(a[1] + d[:, 1:] * reach).astype(int)
        within = (xs >= 0) & (ys >= 0) & (xs < even.shape[1]) & (ys < even.shape[0])
        out = (even[np.clip(ys, 0, even.shape[0] - 1), np.clip(xs, 0, even.shape[1] - 1)] & within).mean(1)
        ok &= out < 0.3
        left = np.stack([((d[:, :1] * (pts[k_][:, 1] - a[1]) - d[:, 1:] * (pts[k_][:, 0] - a[0])) > 0).mean(1) for k_ in ids])
        wrong = np.minimum(left, 1 - left).max(0)
        side = left > 0.5
        ok &= side.any(0) & ~side.all(0) & (wrong <= SEAM_WRONG)
        both = np.clip(V[i], None, 0.3) + np.clip(V[far], -0.1, 0.3)
        cost = L / D - 1.6 * both + 2.0 * wrong + 1.5 * out
        cost = np.where(ok, cost, 1e9)
        j = int(np.argmin(cost))
        if cost[j] < 1e8 and (best is None or cost[j] < best[0]):
            best = (float(cost[j]), a, b[j], float(V[i]), float(V[far[j]]), float(L[j]), side[:, j], float(wrong[j]))
    if best is None:
        return None
    _, a, b, va, vb, L, side, wrong = best
    a, b = ((q - 3) * f for q in (a, b))
    yy, xx = np.mgrid[0:h, 0:w]
    u = (b - a) / max(1.0, float(np.hypot(*(b - a))))
    on = (u[0] * (yy - a[1]) - u[1] * (xx - a[0])) > 0
    # what the seam parts, and no more: a spike of one lobe that reaches past the endless line stays with its own lobe
    along = (xx - a[0]) * u[0] + (yy - a[1]) * u[1]
    wall = (np.abs(u[0] * (yy - a[1]) - u[1] * (xx - a[0])) <= 1.0) & (along > -0.08 * L * f - 3) & (along < 1.08 * L * f + 3)
    _, lab = cv2.connectedComponents((shape & ~wall).astype(np.uint8), connectivity=4)
    cores = np.zeros(shape.shape, np.int32)
    for half, name in ((on, 1), (~on, 2)):
        count = np.bincount(lab[shape & ~wall & half], minlength=1)
        count[0] = 0
        if not count.any():
            return None
        cores[lab == int(count.argmax())] = name
    if not (cores == 1).any() or not (cores == 2).any():
        return None                                       # the two halves hang together round the seam: it parts nothing
    grown = _grow(cores, shape)
    sides = [(grown == 1, [k_ for k_, s_ in zip(ids, side) if s_]), (grown == 2, [k_ for k_, s_ in zip(ids, side) if not s_])]
    if ids[0] in sides[1][1]:                                # told in the order the texts are read
        sides.reverse()
    # how wide each lobe is along the seam's own direction: a seam is a waist when it is shorter than both
    span = []
    for m, _ in sides:
        ys, xs = np.nonzero(m)
        if len(ys) < 0.06 * area:
            return None
        q = xs * u[0] + ys * u[1]
        span.append(float(np.percentile(q, 99) - np.percentile(q, 1)))
    length = L * f
    if not ((va + vb >= SEAM_IN and vb > 0.04) or (va >= SEAM_ONE and vb > -0.04 and length <= 0.8 * min(span))):
        return None
    mid = (a + b) / 2
    return {"sides": sides, "neck_px": int(round(length)), "lobe_px": int(round(min(span))), "at": (int(mid[0]), int(mid[1])),
            "seam": [[int(round(q[0])), int(round(q[1]))] for q in (a, b)], "corners": [round(va, 2), round(vb, 2)], "over": round(wrong, 3)}


def _nearest_text(shape: np.ndarray, own: dict, texts: dict) -> dict:
    """No neck to cut at: each region keeps the part of its own interior nearest its own lettering."""
    ids = list(texts)
    dists = np.stack([cv2.distanceTransform((~texts[k]).astype(np.uint8), cv2.DIST_L2, 3) for k in ids])
    nearest = dists.argmin(axis=0)
    out = {}
    for n_, k in enumerate(ids):
        part = shape & own[k] & (nearest == n_)          # a region's part never grows past its own shape
        _, labp = cv2.connectedComponents(part.astype(np.uint8), connectivity=4)
        hit = labp[texts[k] & part]
        if (hit > 0).any():
            part = labp == int(np.bincount(hit[hit > 0]).argmax())
        out[k] = part
    return out


def halves(shapes: list, texts: list) -> tuple[list, bool]:
    """Each text's part of the balloon it shares, from the shapes a job already holds: the shapes joined, then parted at the seam. Returns
    (the parts, whether there was a seam). Without one the shapes stand, a pixel claimed twice going to the text nearest to it."""
    whole = np.any(shapes, axis=0)
    whole = cv2.morphologyEx(whole.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)) > 0
    x0, y0, x1, y1 = _bbox(whole)
    crop = (slice(max(0, y0 - 2), y1 + 2), slice(max(0, x0 - 2), x1 + 2))
    out = [np.zeros(whole.shape, bool) for _ in shapes]

    def part(m, ids) -> bool:
        if len(ids) == 1:
            out[ids[0]][crop] = m
            return True
        got = _seam(m, {i: texts[i][crop] for i in ids})
        return bool(got) and all([part(q, k) for q, k in got["sides"]])

    if all(t.any() for t in texts) and part(whole[crop], list(range(len(shapes)))):
        return out, True
    if sum(int(m.sum()) for m in shapes) <= 1.03 * int(whole.sum()) or not all(t.any() for t in texts):
        return list(shapes), False
    near = np.stack([cv2.distanceTransform((~t).astype(np.uint8), cv2.DIST_L2, 3) for t in texts]).argmin(0)
    return [m & (near == i) for i, m in enumerate(shapes)], False


def split_shared(g: np.ndarray, found: dict) -> tuple[list[dict], dict]:
    """Sort out every set of regions whose interiors overlap. `found[id]` is [interior, text, info] as
    `_find_balloon` returns them; the interiors are replaced in place. Returns the findings, one per cut
    made and one per balloon that was given several regions:

      {"kind": "joined", "sides": [[ids], [ids]], "overlap_px", "overlap_wh", "neck_px", "lobe_px", "at": [x, y]}
      {"kind": "one_balloon", "ids": [ids]}

    and what each region's job entry should carry: {id: {"joined_with": [ids]}} for the other lobes of its
    joined balloon, {id: {"shares_balloon_with": [ids]}} for regions left in the same balloon as it.

    A region for which no balloon was found (a short line in a small lobe: the joined shape is too large
    beside its text to be taken for its balloon) is looked at too when its lettering lies inside another
    region's interior. If a neck parts the two it gets its lobe; if none does it is left as it was.
    """
    lettered = [k for k, v in found.items() if v[1].any()]
    ids = [k for k in lettered if not found[k][2].get("fallback") and found[k][0].any()]
    lost = [k for k in lettered if found[k][2].get("fallback")]
    boxes = {k: _bbox(found[k][0]) for k in ids}
    area = {k: int(found[k][0].sum()) for k in ids}
    group_of = {k: k for k in ids + lost}

    def root(k):
        while group_of[k] != k:
            k = group_of[k]
        return k

    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if found[a][2]["light_on_dark"] != found[b][2]["light_on_dark"]:
                continue                                  # a dark burst and a white balloon are never one balloon
            sh = _shared(found[a][0], boxes[a], found[b][0], boxes[b])
            if sh is None or int(sh.sum()) < max(SLIVER_PX, SLIVER_SHARE * min(area[a], area[b])):
                continue
            group_of[root(b)] = root(a)
    for f in lost:
        t = found[f][1]
        for a in ids:
            if found[a][2]["light_on_dark"] == found[f][2]["light_on_dark"] and int((t & found[a][0]).sum()) >= 0.9 * int(t.sum()):
                group_of[root(f)] = root(a)
    groups: dict = {}
    for k in ids + lost:
        groups.setdefault(root(k), []).append(k)
    order = list(found)
    findings: list[dict] = []
    marks: dict = {}
    for grp in groups.values():
        if len(grp) < 2:
            continue
        grp.sort(key=order.index)
        # a region with no balloon of its own brings its lettering to the group, not a shape
        own = {k: (found[k][0].copy() if k in ids else np.zeros(g.shape, bool)) for k in grp}
        texts = {k: found[k][1] for k in grp}
        union = np.zeros(g.shape, bool)
        for k in grp:
            union |= own[k]
        dark = bool(found[grp[0]][2]["light_on_dark"])
        grounds = [float(found[k][2]["ground"]) for k in grp]
        ground = max(grounds) if dark else min(grounds)
        # work in the group's own rectangle: the maps are the size of a balloon, not of the page
        x0, y0, x1, y1 = _bbox(union)
        x0, y0, x1, y1 = max(0, x0 - 2), max(0, y0 - 2), min(g.shape[1], x1 + 2), min(g.shape[0], y1 + 2)
        crop = (slice(y0, y1), slice(x0, x1))
        if not _reachable(g[crop], union[crop], [texts[k][crop] for k in grp], ground, dark):
            continue                                      # an outline stands between them: separate balloons, left alone

        def put(k, part):
            full = np.zeros(g.shape, bool)
            full[crop] = part
            found[k][0] = full
            if k in lost:                                 # it has a balloon after all: its lobe
                found[k][2].pop("fallback", None)
                found[k][2].pop("shape_note", None)

        def together(ks):
            m = np.zeros(g.shape, bool)
            for k in ks:
                m |= own[k]
            return m

        def sort_out(shape, members) -> list[list[str]]:
            """Cut `shape` (in the group's rectangle) at necks until each piece holds one balloon. Returns
            the regions of each piece."""
            if len(members) == 1:
                put(members[0], shape)
                return [list(members)]
            marks_ = {k: texts[k][crop] for k in members}
            cut = _seam(shape, marks_) or _cut(shape, marks_)
            if cut is None:
                known = [k for k in members if k in ids]
                if len(known) == 1 and shape is not whole:
                    put(known[0], shape)
                elif len(known) > 1:
                    parts = _nearest_text(shape, {k: own[k][crop] for k in known}, {k: texts[k][crop] for k in known})
                    for k, part in parts.items():
                        put(k, part)
                    findings.append({"kind": "one_balloon", "ids": known})
                return [known]
            sides = cut["sides"]
            near = [cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0 for m, _ in sides]
            for i, (_, ki) in enumerate(sides):
                for j in range(i + 1, len(sides)):
                    mj, kj = sides[j]
                    touch = near[i] & mj
                    if not touch.any():
                        continue                          # (three lobes cut at one level: only neighbours share a cut)
                    over = together(ki) & together(kj)
                    ob = _bbox(over) or (0, 0, 0, 0)
                    at = cut["at"] if len(sides) == 2 else tuple(int(v) for v in np.argwhere(touch).mean(axis=0)[::-1])
                    findings.append({"kind": "joined", "sides": [list(ki), list(kj)], "overlap_px": int(over.sum()),
                                     "overlap_wh": [ob[2] - ob[0], ob[3] - ob[1]], "neck_px": cut["neck_px"],
                                     "lobe_px": cut["lobe_px"], "at": [int(at[0]) + x0, int(at[1]) + y0],
                                     **({"seam": [[q[0] + x0, q[1] + y0] for q in cut["seam"]]} if cut.get("seam") else {}),
                                     "no_balloon_of_its_own": [k for k in list(ki) + list(kj) if k in lost]})
            leaves = []
            for mask, ks in sides:
                leaves += sort_out(mask, ks)
            return leaves

        whole = union[crop]
        leaves = sort_out(whole, list(grp))
        for leaf in leaves:
            for k in leaf:
                others = [x for lf in leaves if lf is not leaf for x in lf]
                if others:
                    marks.setdefault(k, {})["joined_with"] = sorted(others, key=order.index)
                if len(leaf) > 1:
                    marks.setdefault(k, {})["shares_balloon_with"] = [x for x in leaf if x != k]
    return findings, marks


def lines(findings: list[dict]) -> list[str]:
    """One plain line for the table per cut made."""
    out = []
    for f in findings:
        if f["kind"] != "joined":
            continue
        a, b = (" ".join(s) for s in f["sides"])
        w, h = f["overlap_wh"]
        lost = f.get("no_balloon_of_its_own") or []
        how = (f"their interiors ran into each other ({f['overlap_px']} px shared, {w}x{h} px across)" if f["overlap_px"] else
               f"no balloon was found for {' '.join(lost)} alone and its lettering lies inside the other's interior")
        out.append(f"  {a} + {b}   JOINED BALLOON: {how}. "
                   + (f"Cut along the seam between its two inward corners, {f['seam'][0]} to {f['seam'][1]}: " if f.get("seam") else
                      f"Cut at the neck, {f['neck_px']} px wide against lobes {f['lobe_px']} px wide, near ({f['at'][0]},{f['at'][1]}): ")
                   + "each region has its own half, and `letter` sets the halves together, at one size, each in the middle of its own.")
    return out


def two_texts(shape: np.ndarray, text: np.ndarray) -> dict | None:
    """Was ONE region given the lettering of both halves of a two-part balloon? Its columns are parted at their widest gap, sideways or down, and the
    parts kept only when the balloon has a seam that runs between them. Returns {"boxes": [first, second], "seam"} or None. A question for whoever
    reads the page, not a verdict: one sentence may run through both halves."""
    b = _bbox(text)
    if b is None or not shape.any():
        return None
    x0, y0, x1, y1 = _bbox(shape | text)
    s_, t = shape[y0:y1, x0:x1], text[y0:y1, x0:x1] & shape[y0:y1, x0:x1]
    if t.sum() < 60:
        return None
    cols = np.diff(np.flatnonzero(np.diff(np.concatenate(([0], t.any(0).astype(np.int8), [0])))))[::2]
    char = float(np.median(cols[cols >= 0.45 * cols.max()]))              # a column of Japanese is one character wide
    best = None
    for axis in (0, 1):                                      # parted sideways (between columns), then down
        on = np.nonzero(t.any(axis))[0]
        gap = np.diff(on)
        for j in np.argsort(-gap)[:3]:
            if gap[j] < 4:
                break
            at = int(on[j]) + 1
            one, two = t.copy(), t.copy()
            if axis == 0:
                one[:, at:], two[:, :at] = False, False
            else:
                one[at:], two[:at] = False, False
            if min(one.sum(), two.sum()) < 0.12 * t.sum():
                continue
            # a second text starts lower or higher than the first; the columns of one text start level. Parted downwards, each part is a block of its
            # own and not the end of a column.
            a_, b_ = _bbox(one), _bbox(two)
            if (abs(a_[1] - b_[1]) < 0.5 * char) if axis == 0 else (gap[j] < 0.8 * char and min(a_[2] - a_[0], b_[2] - b_[0]) < 1.6 * char):
                continue
            got = _seam(s_, {"1": one, "2": two})
            if got is None or sum(got.get("corners") or (0, 0)) < 2 * SEAM_IN or min(got.get("corners") or (0,)) < 0.08:
                continue
            side = {ks[0]: m for m, ks in got["sides"]}
            over = max(float((one & ~side["1"]).sum()) / one.sum(), float((two & ~side["2"]).sum()) / two.sum())
            if over <= 0.06 and (best is None or over < best[0]):
                boxes = [[v[0] + x0, v[1] + y0, v[2] + x0, v[3] + y0] for v in (_bbox(one), _bbox(two))]
                boxes = boxes[::-1] if axis == 0 else boxes          # read from the right
                best = (over, boxes, [[p_[0] + x0, p_[1] + y0] for p_ in got["seam"]])
    return {"boxes": best[1], "seam": best[2]} if best else None
