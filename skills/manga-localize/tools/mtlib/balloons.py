"""Every balloon on a page in one command.

The agent reads the page and writes a short list: for each balloon a rough box
round its text, the source text and the English. This command then does, for
all of them at once, what used to take four or five steps each:

  1. finds the lettering inside the box (dark on light or light on dark),
  2. finds the balloon's interior by flooding outward from the text,
  3. paints the lettering out with the balloon's own tone,
  4. writes the masks and a job file ready for `letter`,
  5. draws ONE preview of the whole page for the agent to check.

It decides nothing silently: anything doubtful is flagged in the table it
prints, and the preview shows exactly what was selected.
"""
from __future__ import annotations

import json
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import dotted, ground, lobes, way
from .common import nz, die, dilate, erode, fill_holes, gray, load_rgb, save_mask, save_rgb, tint, write_json
from . import budget
from .view import LABEL_GAP, _font, ruler_view, save_view


# Small marks cleared beside the text (reading aids, a trailing dot) are flagged only from this share of
# the balloon's own lettering. Nearly every balloon has a dot or two: on a page of eleven balloons all
# eleven were flagged, for 5 to 120 px beside 1,900 to 16,700 px of lettering (6% at the very most),
# and a column where every row is flagged is a column nobody reads. A starting value.
SMALL_MARKS_SHARE = 0.10


def _limit(box, shape, k=1.3):
    H, W = shape
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    return (max(0, int(x0 - k * bw)), max(0, int(y0 - k * bh)), min(W, int(x1 + k * bw)), min(H, int(y1 + k * bh)))


def _find_balloon(g: np.ndarray, box, cut: bool = False, reach: float = 1.3) -> tuple[np.ndarray, np.ndarray, dict]:
    """Interior and text together.

    Ink components wholly inside the (slightly padded) text box are text candidates;
    everything else is wall (outline, art, other balloons). The balloon is the free
    space bounded by the walls, with outline gaps closed progressively; because text
    is never wall, text near the edge can never merge into the outline.
    For a dark burst with light text, the burst body is the dark ground plus the text,
    with thin lines (panel borders, speed lines) cut away by opening.
    """
    from .common import disk
    H, W = g.shape
    x0, y0, x1, y1 = box
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    lx0, ly0, lx1, ly1 = _limit(box, g.shape, reach)
    sub = g[ly0:ly1, lx0:lx1]
    sh, sw = sub.shape
    # the paper's tone is read from a thin ring round the box (and its own edge), not the box
    # itself: a box drawn tight round bold text can be more than half ink
    ring = np.zeros(g.shape, bool)
    ring[max(0, y0 - 4):min(H, y1 + 4), max(0, x0 - 4):min(W, x1 + 4)] = True
    ring[y0 + 3:y1 - 3, x0 + 3:x1 - 3] = False
    ground = float(np.median(g[ring])) if ring.any() else float(np.median(g[y0:y1, x0:x1]))
    # A caption strip hardly wider than its text: the ring already lies on the dark or toned panel round it. What is
    # mostly white inside is neither light lettering on black nor text on tone, so the strip's own paper counts.
    inside = g[y0:y1, x0:x1]
    if ground < 225 and inside.size and float((inside > 235).mean()) > 0.75:
        ground = float(np.median(inside[inside > 235]))
    light_on_dark = ground < 128
    t, _ = cv2.threshold(sub, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    info = {"ground": round(ground), "light_on_dark": light_on_dark}
    ink = (sub > t) if light_on_dark else (sub < t)
    pad = int(6 + 0.08 * max(bw, bh))
    px0, py0 = max(0, x0 - pad - lx0), max(0, y0 - pad - ly0)
    px1, py1 = min(sw, x1 + pad - lx0), min(sh, y1 + pad - ly0)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    bx0, by0, bx1, by1 = x0 - lx0, y0 - ly0, x1 - lx0, y1 - ly0
    cand_ids = []
    in_box = np.bincount(lab[max(0, by0):by1, max(0, bx0):bx1].ravel(), minlength=n)      # counted once for all marks: a toned page has thousands
    for i in range(1, n):
        cx, cy, cw, ch, area = (int(stats[i, k]) for k in (0, 1, 2, 3, 4))
        if area < 3:
            continue
        # most of a character lies inside the box even when the box clips it; a piece of
        # broken outline beside the box lies mostly in the padding
        if in_box[i] < 0.5 * area:
            continue
        # text is real ink, far from the paper's tone; screentone and grey art are not
        # judge by the darkest part of the mark: small anti-aliased type averages grey but still
        # has a dark core; screentone dots and grey art have none
        here = np.s_[cy:cy + ch, cx:cx + cw]
        vals = sub[here][lab[here] == i]
        core_v = float(np.percentile(vals, 90 if light_on_dark else 10))
        if (light_on_dark and core_v < ground + 110) or (not light_on_dark and core_v > ground - 110):
            continue
        if cx > px0 and cy > py0 and cx + cw < px1 and cy + ch < py1:
            fill = area / max(1, cw * ch)
            ring = cw > 0.6 * (px1 - px0) and ch > 0.6 * (py1 - py0) and fill < 0.2
            if not ring:
                cand_ids.append(i)
    cand = np.isin(lab, cand_ids)
    inbox = np.zeros(sub.shape, bool)
    inbox[y0 - ly0:y1 - ly0, x0 - lx0:x1 - lx0] = True
    # nothing inside the text box itself is wall: a character touching the outline is
    # joined to it as one ink component, and would otherwise be kept as "outline"
    core = erode(inbox, 2) if cut else np.zeros(sub.shape, bool)
    edge_core = erode(inbox, 2)
    over = np.bincount(lab[edge_core], minlength=n)
    over[[0, *cand_ids]] = 0
    crossing = int(over[stats[:, cv2.CC_STAT_AREA] >= 3].sum())
    region_sub, how = None, ""
    radii = (2, 3, 5, 8) if light_on_dark else (0, 2, 3, 5, 8)
    for r in radii:
        if light_on_dark:
            body = (sub < min((ground + t) / 2, ground + 40)) | cand    # only near-black counts as burst
            free = cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_OPEN, disk(r)) > 0
            free |= cand
        else:
            # only near-white counts as balloon paper: grey tone outside the outline is wall
            walls = ((sub < max((ground + t) / 2, ground - 30)) | ink) & ~dilate(cand, 2) & ~core
            if r:
                walls = cv2.morphologyEx(walls.astype(np.uint8), cv2.MORPH_CLOSE, disk(r)) > 0
            free = ~walls
        nn, lab2 = cv2.connectedComponents(free.astype(np.uint8), connectivity=4)
        ids, counts = np.unique(lab2[inbox & free], return_counts=True)
        sel = ids != 0
        ids, counts = ids[sel], counts[sel]
        if not len(ids):
            continue
        filled = fill_holes(lab2 == ids[np.argmax(counts)])
        ys, xs = np.nonzero(filled)
        sides = sum([xs.min() <= 1, ys.min() <= 1, xs.max() >= sw - 2, ys.max() >= sh - 2])
        ok = sides < 2 and filled.sum() < 14 * bw * bh
        if not ok and reach > 1.3 and sides == 0 and filled.sum() < 28 * bw * bh:
            # a wider look (the balloon is much larger than its text): accept only a compact
            # closed shape its text fills a fair share of (3.5% and up, as measured on short
            # shouts in big bursts), never the open paper of a whole panel round a loose line
            hull = cv2.convexHull(np.column_stack([xs, ys]).astype(np.int32))
            ok = filled.sum() >= 0.72 * max(1.0, cv2.contourArea(hull))
        if ok:
            region_sub = filled
            how = f"closed outline gaps up to {2 * r}px" if (r >= 3 and not light_on_dark) else ""
            break
    region = np.zeros(g.shape, bool)
    text = np.zeros(g.shape, bool)
    if region_sub is None:
        # Loose text (narration in a margin, an aside on the art): build a local shape from the
        # free space round the text, inside a modest rectangle, stopping at lines and borders,
        # instead of a guessed oval that spills across panel borders.
        mx, my = int(0.25 * bw) + 6, int(0.15 * bh) + 6
        rx0, ry0 = max(0, x0 - mx - lx0), max(0, y0 - my - ly0)
        rx1, ry1 = min(sw, x1 + mx - lx0), min(sh, y1 + my - ly0)
        rect = np.zeros(sub.shape, bool)
        rect[ry0:ry1, rx0:rx1] = True
        walls = ink & ~cand
        free = rect & ~(cv2.morphologyEx(walls.astype(np.uint8), cv2.MORPH_CLOSE, disk(2)) > 0)
        nn, lab3 = cv2.connectedComponents(free.astype(np.uint8), connectivity=4)
        ids, counts = np.unique(lab3[inbox & free], return_counts=True)
        sel = ids != 0
        local = np.zeros(sub.shape, bool)
        if sel.any():
            local = fill_holes(lab3 == ids[sel][np.argmax(counts[sel])])
        local |= inbox                                  # never smaller than the text's own box
        region[ly0:ly1, lx0:lx1] = local
        text[ly0:ly1, lx0:lx1] = cand
        info["shape_note"] = "no closed balloon: shape is the free space round the text (check it)"
        info["fallback"] = True
        return region, text, info
    region[ly0:ly1, lx0:lx1] = region_sub
    if how:
        info["shape_note"] = how
    keep = (ink & core & region_sub)          # with "cut": the in-box part of anything crossing the box edge
    if crossing:
        info["crossing"] = crossing
    stray = 0
    over_art = np.zeros(sub.shape, bool)
    near = dilate(region_sub, 3)              # text in a strip barely taller than itself touches its edges
    for i in cand_ids:
        cx, cy, cw, ch, area = (int(v) for v in stats[i])
        here = np.s_[cy:cy + ch, cx:cx + cw]
        m = lab[here] == i
        frac = float((m & near[here]).sum()) / max(1, area)
        if frac >= 0.6:
            keep[here] |= m
        else:
            stray += area
            over_art[here] |= m
    text[ly0:ly1, lx0:lx1] = keep
    if stray > 40:
        info["stray"] = stray
    if over_art.any():
        # text that runs out of the balloon onto the art: it belongs to this balloon (it is
        # inside the agent's box), so it is erased too, by restoring the art under it
        oa = np.zeros(g.shape, bool)
        oa[ly0:ly1, lx0:lx1] = over_art
        info["over_art"] = oa
    return region, text, info


def soft_shadow(img: np.ndarray, tone: np.ndarray, paint: np.ndarray, interior: np.ndarray, reach: float = 24) -> np.ndarray:
    """The pale blur, shadow or glow that hangs on the lettering of a balloon: too light to be found as ink, and left behind it reads as a ghost of the source.

    Only on an even ground (a drawn page in digital colour, a well cleaned scan), where anything off the ground's colour is something. What reaches the
    balloon's rim, or runs further from the letters than a shadow does, is shading of the balloon and stays."""
    none = np.zeros(paint.shape, bool)
    inner = erode(interior, 3)
    off = np.abs(img.astype(np.int16) - np.round(tone).astype(np.int16)).max(axis=2)
    away = inner & ~dilate(paint, reach)
    if away.sum() < 50 or (off[away] <= 3).mean() < 0.9:
        return none
    n, lab = cv2.connectedComponents(((off > 4) & inner | paint & interior).astype(np.uint8), connectivity=8)
    if n < 2:
        return none
    ok = np.zeros(n, bool)
    ok[np.unique(lab[paint & interior])] = True
    ok[np.unique(lab[(~paint) & ((inner & ~erode(interior, 4.5)) | ~dilate(paint, reach))])] = False
    ok[0] = False
    return ok[lab] & ~paint


def white_letters(img, box, text) -> np.ndarray | None:
    """A caption in plain white over a picture that is light in one place and dark in another: no one ground to tell the letters from, so half of them were missed, or
    all. What they share is their colour. Returned only when it accounts for clearly more of the box than what was found."""
    x0, y0, x1, y1 = box
    sub = img[y0:y1, x0:x1]
    if min(sub.shape[:2]) < 10 or np.median(sub.min(axis=2)) > 200:                     # on paper there is nothing to see in white
        return None
    pure = sub.min(axis=2) >= 236
    n, lab, st, _ = cv2.connectedComponentsWithStats(pure.astype(np.uint8), connectivity=8)
    h, w = pure.shape
    keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 5 and st[i, cv2.CC_STAT_WIDTH] <= max(1.6 * h, 0.3 * w)]
    m = np.isin(lab, keep)
    if not 0.03 <= m.mean() <= 0.5:
        return None
    wide = lambda a: float(cv2.dilate(a.any(axis=0).astype(np.uint8)[None], np.ones((1, 9), np.uint8)).mean())      # noqa: E731  how much of the box's width it accounts for
    if wide(m) < 0.8 or wide(m) < wide(text[y0:y1, x0:x1]) + 0.1:
        return None
    out = np.zeros(img.shape[:2], bool)
    soft = sub.min(axis=2) >= 170                                                       # the anti-aliased rim of the same strokes
    out[y0:y1, x0:x1] = m | (soft & dilate(m, 1.5))
    return out


def elsewhere(img, box, taken) -> tuple | None:
    """A reader's box with nothing in it: the caption is often a little higher or lower on the same picture. The nearest place where a box of this size holds white
    lettering and no other region is."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    for d in range(max(4, h // 4), 6 * h, max(4, h // 6)):
        for y in (y0 + d, y0 - d):
            for x in (x0, x0 - w // 8, x0 + w // 8):
                b = (max(0, x), y, min(W, x + w), y + h)
                if y < 0 or y + h > H or any(min(b[2], t[2]) > max(b[0], t[0]) and min(b[3], t[3]) > max(b[1], t[1]) for t in taken):
                    continue
                m = white_letters(img, b, np.zeros((H, W), bool))
                if m is None:
                    continue
                top = max(0, y - h - 4)                          # the whole height of the line, not the slice first met
                rows = np.flatnonzero((img[top:y + 2 * h + 4, b[0]:b[2]].min(axis=2) >= 236).mean(axis=1) > 0.01) + top
                run = [r for r in np.split(rows, np.flatnonzero(np.diff(rows) > 4) + 1) if len(r) and r[0] <= y + h and r[-1] >= y]
                if run:
                    best = max(run, key=len)
                    return b[0], max(0, int(best[0]) - 3), b[2], min(H, int(best[-1]) + 4)
    return None


def caption_room(img, box) -> np.ndarray:
    """Where a caption on a picture may stand: its own height, and to both sides as far as the picture goes, since English words want more width than Korean ones."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in box)
    white = (img[y0:y1].min(axis=2) >= 246).mean(axis=0) > 0.8                           # the paper beside the picture
    a, b = x0, x1
    while a > 12 and not white[a - 12] and x0 - a < (x1 - x0):
        a -= 1
    while b < W - 12 and not white[b + 11] and b - x1 < (x1 - x0):
        b += 1
    out = np.zeros((H, W), bool)
    out[max(0, y0 - 6):y1 + 6, max(0, min(a, x0 - 6)):max(b, x1 + 6)] = True
    return out


def beside(g, interior, text, others, paper, light) -> tuple | None:
    """The box of lettering in the balloon that is nobody's region: a row of marks about as tall as each other, well inside the outline. The clean English that a
    comic prints under a mangled line was covered by the new text, because the whole balloon counted as free."""
    if text.sum() < 12:
        return None
    n, _, st, _ = cv2.connectedComponentsWithStats(text.astype(np.uint8), connectivity=8)
    hs = sorted(int(st[i, cv2.CC_STAT_HEIGHT]) for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 6)
    tall = hs[int(0.8 * (len(hs) - 1))] if hs else 0
    ink = (g > paper + 70) if light else (g < paper - 70)
    left = ink & erode(interior, 5) & ~dilate(text, 3) & ~others
    n, _, st, _ = cv2.connectedComponentsWithStats(left.astype(np.uint8), connectivity=8)
    M = [st[i] for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 6 and 0.2 * tall <= st[i, cv2.CC_STAT_HEIGHT] <= 1.4 * tall and st[i, cv2.CC_STAT_WIDTH] <= 3 * tall]
    if len(M) < 5:
        return None
    mid = [m[1] + m[3] / 2 for m in M]                                       # letters stand in rows; hatching and sweat drops do not
    h = float(np.median([m[3] for m in M]))
    row = max(([m for m, y in zip(M, mid) if abs(y - c) <= 0.6 * h] for c in mid), key=len)
    if len(row) < 5 or len(row) < 0.35 * len(M):
        return None
    return min(m[0] for m in M), min(m[1] for m in M), max(m[0] + m[2] for m in M), max(m[1] + m[3] for m in M)


def room_beside(interior, text, stays) -> np.ndarray:
    """The part of the balloon on the text's side of the lettering that stays; the whole of it where neither is clearly above, below or beside the other."""
    ys, xs = np.nonzero(text)
    x0, y0, x1, y1 = stays
    cut = interior.copy()
    if y0 >= ys.max() - 1:
        cut[(ys.max() + 1 + y0) // 2:] = False
    elif y1 <= ys.min() + 1:
        cut[:(ys.min() + y1) // 2 + 1] = False
    elif x0 >= xs.max() - 1:
        cut[:, (xs.max() + 1 + x0) // 2:] = False
    elif x1 <= xs.min() + 1:
        cut[:, :(xs.min() + x1) // 2 + 1] = False
    return cut


def cmd_balloons(a) -> None:
    img = load_rgb(a.image)
    g = gray(img)
    H, W = g.shape
    with open(a.regions) as f:
        regions = json.load(f)
    # Faults in the list that would otherwise surface as an OpenCV error or as one region's masks silently
    # written over another's.
    if not isinstance(regions, list) or not all(isinstance(r, dict) for r in regions):
        die(f"{a.regions} must be a list of regions, each an object with id, box, ja and text")
    seen_ids: set = set()
    for r in regions:
        rid = r.get("id")
        if not rid:
            die(f"a region in {a.regions} has no id")
        if rid in seen_ids:
            die(f"region id {rid!r} is used twice in {a.regions}: each region's masks are named after its id")
        seen_ids.add(rid)
        if r.get("box"):
            try:
                bx0, by0, bx1, by1 = (int(v) for v in r["box"])
            except (TypeError, ValueError):
                die(f"region {rid}: box must be four numbers x0,y0,x1,y1, not {r['box']!r}")
            if min(bx1, W) - max(bx0, 0) < 2 or min(by1, H) - max(by0, 0) < 2:
                die(f"region {rid}: box {r['box']} is empty or lies outside the {W}x{H} page (it is x0,y0,x1,y1 with x1 > x0 and y1 > y0)")
    base = os.path.dirname(os.path.abspath(a.job))
    try:                                                        # the masks go beside the job file, which names them relative to itself;
        mdir = os.path.relpath(os.path.join(base, "masks"))     # what is printed is that folder as it is typed from here
    except ValueError:                                          # (another drive)
        mdir = os.path.join(base, "masks")
    os.makedirs(os.path.join(base, "masks"), exist_ok=True)
    os.makedirs(os.path.join(base, "work"), exist_ok=True)
    out = img.astype(np.float32)
    rel = os.path.relpath(os.path.realpath(a.image), os.path.realpath(base))
    job = {"source": rel if not rel.startswith("..") else os.path.realpath(a.image),
           "defaults": {"font": "dialogue", "min_size": 7, "fill": "#111", "line_spacing": 1.14, "margin": 5, "caps": True},
           "regions": []}
    if os.path.exists(a.job) and not a.fresh:
        old = json.load(open(a.job))
        for k in ("scene", "sfx", "fonts"):
            if k in old:
                job[k] = old[k]
        # regions added to the job by hand (loose lines, signs, effects set in type) are not in
        # regions.json: a re-run must not throw them away
        ids = {r.get("id") for r in regions}
        kept_old = [r for r in old.get("regions", []) if r.get("id") not in ids]
    else:
        kept_old = []
    import re as _re
    DOTS = r"[\s…‥・.。、,!?！？ー〜~\-―─]+"
    found: dict = {}
    for r in regions:
        if not r.get("box") or not r.get("text") or (r.get("ja") and not _re.sub(DOTS, "", r["ja"])):
            continue
        bx = [int(v) for v in r["box"]]
        bx = (max(0, bx[0]), max(0, bx[1]), min(W, bx[2]), min(H, bx[3]))
        interior, text, info = _find_balloon(g, bx, cut=bool(r.get("cut")))
        if info.get("fallback"):
            # The search looks 1.3 boxes round the text. A balloon much larger than its text
            # (a short shout in a big burst, one word in a wide cloud) runs out of that window
            # and was taken for loose text, then set tiny. Look wider before giving up.
            for reach in (2.6, 4.5, 7.0):
                i2, t2, inf2 = _find_balloon(g, bx, cut=bool(r.get("cut")), reach=reach)
                if not inf2.get("fallback"):
                    interior, text, info = i2, t2, inf2
                    info["shape_note"] = (info["shape_note"] + "; " if info.get("shape_note") else "") + f"balloon found on a wider look ({reach}x the text box)"
                    break
        if text.sum() < 12:
            # Dark red on black or yellow on white is all but gone in grey: look where the colours still part.
            for one in (img.max(axis=2), img.min(axis=2)):
                i2, t2, inf2 = _find_balloon(one, bx, cut=bool(r.get("cut")))
                if t2.sum() > max(11, text.sum()):
                    interior, text, info = i2, t2, inf2
                    info["shape_note"] = (info["shape_note"] + "; " if info.get("shape_note") else "") + "coloured lettering, found by its colour: hardly to be seen in grey"
        white, moved = white_letters(img, bx, text), None
        if white is None and text.sum() < 12:
            moved = elsewhere(img, bx, [x["box"] for x in regions if x is not r and x.get("box")])
            if moved:
                bx, white = moved, white_letters(img, moved, text)
        if white is None and info.get("light_on_dark") and not info.get("fallback") and interior.sum() > 5 * (bx[2] - bx[0]) * (bx[3] - bx[1]) \
                and ground.kind(img, dilate(text, 9) & ~dilate(text, 4) & interior) != "even":
            more = white_letters(img, bx, np.zeros_like(text))          # the "balloon" is the whole picture
            white = text if more is None else text | more
        if white is not None:
            free, text = caption_room(img, bx), white
            interior = free
            info = {**info, "fallback": True, "light_on_dark": True, "crossing": 0, "stray": 0, "over_art": None, "shape_note": "white letters over a picture" + (f"; its box was wrong, the lettering is at {list(map(int, bx))}" if moved else "")}
        found[r["id"]] = [interior, text, info]
    # Regions whose interiors overlap. Two balloons drawn touching, open where they meet, are one piece
    # of paper: each region's flood ran through the opening into the other lobe, and English centred in
    # such a shape sits against its neighbour's. They are cut at the neck (lobes.py). One balloon the
    # list gave two regions has no neck: each keeps the part nearest its own lettering, and says so.
    joins, join_marks = lobes.split_shared(g, found)
    for k, mk in join_marks.items():
        if mk.get("shares_balloon_with"):
            note = (f"in ONE balloon with {', '.join(mk['shares_balloon_with'])}, no neck between them: if it is one balloon, "
                    f"give it one region; as listed, each was given the part nearest its own lettering")
            found[k][2]["shape_note"] = (found[k][2]["shape_note"] + "; " if found[k][2].get("shape_note") else "") + note
    for k, v in found.items():
        if k in join_marks or v[2].get("fallback") or v[2].get("light_on_dark"):
            continue
        two = lobes.two_texts(v[0], v[1])
        if two:
            note = (f"its Japanese stands in BOTH HALVES of a two-part balloon, {two['boxes'][0]} and {two['boxes'][1]}: where these are two texts, or a sentence "
                    f"with a pause between, list each as a region of its own and `letter` sets them together, each in its half")
            v[2]["shape_note"] = (v[2]["shape_note"] + "; " if v[2].get("shape_note") else "") + note
    # A dotted or dashed outline does not stop the search, which then took the paper outside for balloon.
    for k, v in found.items():
        z = None if v[2].get("light_on_dark") else dotted.inside(g, v[0], v[1])
        if z is not None:
            v[2]["shape_note"] = (v[2]["shape_note"] + "; " if v[2].get("shape_note") else "") + f"dotted outline: the inside was cut along it ({int(v[0].sum())} to {int(z.sum())} px)"
            v[0] = z
    letters = {k: dilate(v[1], 2) for k, v in found.items()}
    others = {k: np.any([m for j, m in letters.items() if j != k], axis=0) if len(letters) > 1 else np.zeros((H, W), bool) for k in letters}
    all_text = np.zeros((H, W), bool)
    over_art_all = np.zeros((H, W), bool)
    edges = np.zeros((H, W), bool)
    labels, rows = [], []
    for r in regions:
        rid = r["id"]
        if not r.get("box"):
            die(f"region {rid} has no box")
        x0, y0, x1, y1 = (int(v) for v in r["box"])
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        entry = {k: v for k, v in r.items() if k not in ("box", "joined_with", "shares_balloon_with", "marks_cleared_px")}
        entry.update(join_marks.get(rid, {}))     # lobes of a joined balloon name each other, for the steps after this one
        import re as _re
        if r.get("text") and r.get("ja") and not _re.sub(r"[\s…‥・.。、,!?！？ー〜~\-―─]+", "", r["ja"]):
            r = {**r, "text": ""}                 # the source is only dots and marks: nothing to translate
            entry["text"] = ""
            entry["note"] = "left as drawn (dots and marks only)"
        if not r.get("text"):                     # punctuation-only or left as drawn
            entry.setdefault("note", "left as drawn")
            job["regions"].append(entry)
            rows.append((rid, "left as drawn", ""))
            continue
        interior, text, info = found[rid]
        flags = []
        if text.sum() < 12:
            flags.append("NO LETTERING FOUND: check the box")
        if info.get("shape_note"):
            flags.append(info["shape_note"])
        if info.get("crossing", 0) > 80 and not r.get("cut"):
            flags.append(f"{info['crossing']} px of ink inside the box belong to marks running out of it (an outline inside "
                         f"the box, or text touching the outline). If text was left in the preview: tighten the box to the "
                         f"text, then add \"cut\": true")
        elif r.get("cut") and info.get("crossing", 0) > 80:
            flags.append(f"cut: {info['crossing']} px crossing the box edge were cleared inside it; check no outline was lost")
        if info.get("stray"):
            flags.append(f"{info['stray']} px of text run outside the balloon onto the art: restored with LaMa, check it")
        if info.get("over_art") is not None:
            over_art_all |= info["over_art"]
        ring_px = interior & ~dilate(text, 4)
        # toned ground = many mid-grey pixels round the text (screentone, shading); dark ink from
        # other text or the outline is not tone, so it is left out of the measure
        gv = g[ring_px].astype(int) if ring_px.sum() else np.array([255])
        grey_frac = float(((gv < info["ground"] - 25) & (gv > info["ground"] - 130)).mean())
        # also toned: the paper itself is not near-white (text printed on screentone), or the
        # fill tone sampled round the text comes out grey (the shape found runs into art)
        fill_tone = float(np.median(g[ring_px])) if ring_px.sum() > 20 else info["ground"]
        toned = (not info["light_on_dark"]) and ((ring_px.sum() > 50 and grey_frac > 0.18)
                                                 or info["ground"] < 225 or fill_tone < 225)
        # The pixels close round the letters say more than that: a tinted balloon or a black one in one even colour wants the flat fill, and pale
        # letters over a picture (a caption on a photo, a title on a painted sky) do not. Those were painted over in one dark tone.
        under = ground.kind(img, dilate(text, 9) & ~dilate(text, 4) & interior & ~others.get(rid, text))
        if under == "even":
            toned = False
        elif info["light_on_dark"] or under == "smooth":
            toned = True
        if toned:
            flags.append("the ground is a smooth run of colour: carried on under the letters" if under == "smooth" else
                         "ground is toned or drawn: erased with LaMa instead of a flat fill; check it")
        # Reading aids and dots the box missed. A box drawn round the main columns leaves the
        # small characters beside them (ruby), a trailing dot, a dash; they stay on the page as
        # leftover Japanese. Inside a white balloon, any small dark mark close to the removed
        # text and well clear of the outline is lettering too.
        swept = 0
        own_px = int(text.sum())                 # the lettering found in the box, before anything beside it is added
        if text.sum() >= 12 and not info.get("fallback") and not info["light_on_dark"] and info["ground"] >= 225:
            nt, labt, stt, _ = cv2.connectedComponentsWithStats(text.astype(np.uint8), connectivity=8)
            hs = sorted(int(stt[i, cv2.CC_STAT_HEIGHT]) for i in range(1, nt) if stt[i, cv2.CC_STAT_AREA] >= 6)
            glyph = float(hs[len(hs) // 2]) if hs else 10.0
            # "close" means touching distance: a reading aid sits a pixel or two from its
            # column, a trailing dot under its last character. An arrow in a diagram or a
            # sweat drop a character-height away is drawing and is left alone.
            zone = dilate(text, 0.45 * glyph)
            left = erode(interior, 2.5) & zone & (g < info["ground"] - 90) & ~dilate(text, 1.5)
            if left.any():
                nl, labl, stl, _ = cv2.connectedComponentsWithStats(left.astype(np.uint8), connectivity=8)
                whole_n, whole = cv2.connectedComponents((erode(interior, 2.5) & (g < info["ground"] - 90) & ~dilate(text, 1.5)).astype(np.uint8), connectivity=8)
                for i in range(1, nl):
                    # judge the whole mark, not the part of it that falls inside the zone
                    wid = int(np.bincount(whole[labl == i]).argmax())
                    wm = whole == wid
                    wys, wxs = nz(wm)
                    if wm.sum() <= 0.3 * glyph * glyph and max(wxs.max() - wxs.min(), wys.max() - wys.min()) + 1 <= 0.62 * glyph:   # a reading aid is half a character; an arrow's shaft is not
                        if not (text & wm).all():
                            swept += int((wm & ~text).sum())
                        text |= wm
            # A wider sweep for strokes a too-tight box missed was tried here (any mark within a
            # character of the text, drawn with the same pen) and removed: on a reviewed page it
            # took the arrows of a diagram. Tight boxes are dealt with before this tool (the read
            # brief) and after it (`mt check`, the second reader).
            if swept:
                entry["marks_cleared_px"] = swept        # the exact count stays in the job for anyone who wants it
                if swept >= SMALL_MARKS_SHARE * own_px:
                    flags.append(f"also cleared {swept} px of small marks beside the text, {swept / max(1, own_px):.0%} of the lettering "
                                 f"itself (reading aids, dots): check nothing drawn was taken")
        info["ink_px"] = int(text.sum())
        stays = None if info.get("fallback") or toned else beside(g, interior, text, others.get(rid, text), info["ground"], info["light_on_dark"])
        if stays:
            interior, box = room_beside(interior, text, stays), [int(v) for v in stays]
            flags.append(f"other lettering stays in this balloon at {box} (English the artist printed?): the text is set in the part where the "
                         f"{way.language()} stood; if it has to go too, list it as a region")
        tmask = dilate(text, 2.0)
        grow = 3.0 if info["light_on_dark"] else 1.5
        if toned and info["light_on_dark"]:
            grow += 4.0                      # pale letters on a picture nearly always have a soft dark shadow, and what is left of it becomes a smear
        paint = dilate(tmask, grow)
        ring = interior & ~dilate(tmask, grow + 2)
        tone = np.median(img[ring], axis=0) if ring.sum() > 20 else np.array([info["ground"]] * 3, float)
        if toned:
            over_art_all |= paint            # restored with LaMa below, like text over art
            all_text |= dilate(paint, 2)
            edges |= interior & ~erode(interior, 1.5)
            labels.append((rid, (x0 + x1) / 2, y0))
            save_mask(tmask, os.path.join(base, "masks", f"{rid}.text.png"))
            save_mask(interior, os.path.join(base, "masks", f"{rid}.int.png"))
            entry["shape"] = {"mask": f"masks/{rid}.int.png"}
            entry["like"] = f"masks/{rid}.text.png"
            if info.get("fallback"):              # a loose line stays where the Japanese was
                entry.setdefault("center_on", f"masks/{rid}.text.png")
                entry["loose"] = True
            if r.get("drawn"):                    # hand-drawn lettering is never font-set, on tone as on white
                entry["skip"] = True
                entry["note"] = "hand-drawn: letter with edit, hull masks/" + rid + ".int.png"
            job["regions"].append(entry)
            rows.append((rid, f"text {info['ink_px']} px; interior {int(interior.sum())} px", "; ".join(flags)))
            continue
        shadow = soft_shadow(img, tone, paint, interior)
        if shadow.sum() >= 0.1 * own_px and shadow.sum() >= 30:
            paint |= dilate(shadow, 1.5) & interior
            flags.append(f"the lettering has a soft shadow or blur ({int(shadow.sum())} px), cleared with it: give the English the same "
                         f"(\"streak\", \"shadow\" or \"glow\" on the region), and compare at 3x")
        if r.get("cut"):
            # Text that touched the outline was cut out of it. A flat fill there leaves a bite
            # in the balloon's line; let LaMa carry the line across the gap instead.
            rim = dilate(interior, 3.5) & ~erode(interior, 3.5)
            bite = paint & rim
            if bite.sum() > 8:
                over_art_all |= dilate(bite, 2)
                flags.append(f"cut: {int(bite.sum())} px where text met the outline are restored with LaMa so the line stays whole; check it")
        alpha = cv2.GaussianBlur(paint.astype(np.float32), (0, 0), 0.7)
        alpha = np.maximum(alpha, paint.astype(np.float32))
        alpha = np.where(alpha < 0.03, 0.0, alpha)[..., None]   # no faint tail past the declared area
        grain = ground.speckle(img, tone, paint, erode(interior, 3))
        out = out * (1 - alpha) + tone.astype(np.float32) * alpha
        out[grain] = np.round(tone)
        all_text |= grain
        save_mask(tmask, os.path.join(base, "masks", f"{rid}.text.png"))
        save_mask(interior, os.path.join(base, "masks", f"{rid}.int.png"))
        entry["shape"] = {"mask": f"masks/{rid}.int.png"}
        entry["like"] = f"masks/{rid}.text.png"
        if info.get("fallback"):                  # a loose line stays where the Japanese was
            entry.setdefault("center_on", f"masks/{rid}.text.png")
            entry["loose"] = True
        if r.get("drawn"):
            # hand-drawn lettering: cleaned here, drawn back by the image model (edit), never font-set
            entry["skip"] = True
            entry["note"] = "hand-drawn: letter with edit, hull masks/" + rid + ".int.png"
        job["regions"].append(entry)
        all_text |= dilate(paint, 2)          # the declared area includes the feathered rim
        edges |= interior & ~erode(interior, 1.5)
        labels.append((rid, (x0 + x1) / 2, y0))
        rows.append((rid, f"text {info['ink_px']} px{', light on dark' if info['light_on_dark'] else ''}; "
                          f"interior {int(interior.sum())} px", "; ".join(flags)))
    out8 = out.round().clip(0, 255).astype(np.uint8)
    if over_art_all.any():
        from .lama import lama_inpaint
        oam = dilate(over_art_all, 2.5)
        out8 = lama_inpaint(out8, oam)
        all_text |= dilate(oam, 1)
        print(f"text over art: {int(oam.sum())} px restored with LaMa")
    save_rgb(out8, a.out)
    save_mask(all_text, os.path.join(base, "masks", "balloons.text.png"))
    if kept_old:
        job["regions"].extend(kept_old)
        print(f"kept {len(kept_old)} region(s) already in the job that regions.json does not list: {[r.get('id') for r in kept_old]}")
    write_json(job, a.job)
    for rid, what, flag in rows:
        print(f"  {rid:<6} {what}" + (f"   <-- {flag}" if flag else ""))
    cuts = lobes.lines(joins)
    for line in cuts:
        print(line)
    nflag = sum(1 for _, _, f in rows if f)
    print(f"{len(rows)} balloon(s), {nflag} flagged{f', {len(cuts)} joined balloon cut(s)' if cuts else ''}; cleaned page -> {a.out}; job -> {a.job}; "
          f"{mdir}/<id>.text.png and {mdir}/<id>.int.png written")
    if a.letter:
        import argparse
        from . import letter as _letter
        stem = a.letter[:-4] if a.letter.endswith(".png") else a.letter
        for sc, outp in ((1.0, a.letter), (2.0, f"{stem}@2x.png")):
            _letter.cmd_letter(argparse.Namespace(image=a.out, job=a.job, out=outp, scale=sc, only=None, dry_run=False,
                                                  layer_out=os.path.join(base, "work", "letters.png") if sc == 1.0 else None,
                                                  report=None, debug=None))
    if a.preview:
        fit = budget.fit(a, img.shape[1], img.shape[0], a.preview_scale)
        ps = fit.scale
        vis = tint(img, all_text, (255, 40, 40), 0.55)
        vis[dilate(edges, 0.5 / ps) if ps < 0.8 else edges] = (255, 0, 170)       # a 1 px outline fades when the page is reduced
        view = ruler_view(vis, 0, 0, ps, 50 if 50 * ps >= LABEL_GAP else None, False)
        d = ImageDraw.Draw(view)
        f = _font(13)
        for rid, cx, top in labels:                       # ids are drawn on the fitted view, at their full size
            d.text((40 + cx * ps - 8, 18 + top * ps - 15), rid, fill=(0, 90, 200), font=f,
                   stroke_width=2, stroke_fill=(255, 255, 255))
        print(f"preview (red = lettering to be painted out, magenta = balloon interior) -> {a.preview}")
        save_view(view, a.preview, fit, more="To see one balloon up close: `mt crop <the cleaned page> --box x0,y0,x1,y1 "
                                             f"--mask {mdir}/<id>.text.png --mask {mdir}/<id>.int.png`.")
