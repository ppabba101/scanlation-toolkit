"""Mask builders. A mask is a page-size 8-bit PNG, white = selected.

Nothing here decides on its own what is lettering and what is art: `ink`
proposes numbered components and the agent picks by looking at the preview.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .common import (die, dilate, erode, fill_holes, gray, load_mask, load_rgb,
                     parse_box, parse_ids, parse_pts, save_mask, tint)
from . import budget
from .view import _font, ruler_view, save_view


def _poly_mask(shape, pts) -> np.ndarray:
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.array(pts, np.int32)], 1)
    return m > 0


def _preview(img, mask, box, comps, out, scale=None, a=None):
    x0, y0, x1, y1 = box
    pad = 12
    h, w = img.shape[:2]
    bx0, by0, bx1, by1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
    fit = budget.fit(a, bx1 - bx0, by1 - by0, scale or max(1.0, min(6.0, round(900 / max(bx1 - bx0, by1 - by0), 1))))
    scale = fit.scale                       # the ids below are drawn on the fitted view, at their full size
    tinted = tint(img, mask)
    view = ruler_view(tinted[by0:by1, bx0:bx1], bx0, by0, scale, None, False)
    d = ImageDraw.Draw(view)
    f = _font(12)
    for c in comps:
        cx = 40 + (c["cx"] - bx0) * scale
        cy = 18 + (c["cy"] - by0) * scale
        col = (0, 110, 0) if c["kept"] else (150, 150, 150)
        d.text((cx - 4, cy - 6), str(c["id"]), fill=col, font=f, stroke_width=2, stroke_fill=(255, 255, 255))
    save_view(view, out, fit)


def cmd_ink(a) -> None:
    """Threshold ink inside a box, number the connected components, keep a subset."""
    img = load_rgb(a.image)
    x0, y0, x1, y1 = box = parse_box(a.box, img.shape)
    g = gray(img)
    sub = g[y0:y1, x0:x1]
    if a.thresh == "otsu":
        t, _ = cv2.threshold(sub, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        t = int(t)
    else:
        t = int(a.thresh)
    ink = (sub < t) if a.polarity == "dark" else (sub > t)
    # a looser threshold for frayed, greyer stroke tips (used by --tips)
    loose = (sub < min(t + 50, 235)) if a.polarity == "dark" else (sub > max(t - 50, 20))
    if a.poly:
        ink &= _poly_mask(img.shape, parse_pts(a.poly))[y0:y1, x0:x1]
    if a.within:
        ink &= load_mask(a.within, img.shape[:2])[y0:y1, x0:x1]
    if a.exclude:
        ink &= ~load_mask(a.exclude, img.shape[:2])[y0:y1, x0:x1]
    if a.min_stroke > 0:
        # keep only ink at least `min_stroke` px thick (drops hairlines, speed
        # lines and screentone dots while keeping brush strokes)
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (a.min_stroke, a.min_stroke))
        core = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, k) > 0
        ink = dilate(core, a.min_stroke / 2 + 1) & ink
    n, labels, stats, cents = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    comps = []
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < a.min_area:
            continue
        cx0, cy0 = int(stats[i, cv2.CC_STAT_LEFT]), int(stats[i, cv2.CC_STAT_TOP])
        cw, ch = int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT])
        touches = cx0 == 0 or cy0 == 0 or cx0 + cw == x1 - x0 or cy0 + ch == y1 - y0
        comps.append({"label": i, "area": area, "bbox": [x0 + cx0, y0 + cy0, x0 + cx0 + cw, y0 + cy0 + ch],
                      "cx": x0 + float(cents[i][0]), "cy": y0 + float(cents[i][1]), "border": touches})
    comps.sort(key=lambda c: (c["bbox"][1] // 8, c["bbox"][0]))
    keep, drop = parse_ids(a.keep_ids), parse_ids(a.drop_ids)
    out = np.zeros(img.shape[:2], bool)
    for idx, c in enumerate(comps, 1):
        c["id"] = idx
        kept = True
        if keep and idx not in keep:
            kept = False
        if idx in drop:
            kept = False
        if a.max_area and c["area"] > a.max_area:
            kept = False
        if a.drop_border and c["border"]:
            kept = False
        c["kept"] = kept
        if kept:
            out[y0:y1, x0:x1] |= labels == c["label"]
    if a.tips:
        # follow thin tips out from the kept strokes through connected ink, a bounded distance
        lim = np.zeros(img.shape[:2], bool)
        lim[y0:y1, x0:x1] = loose
        if a.poly:
            lim &= _poly_mask(img.shape, parse_pts(a.poly))
        if a.within:
            lim &= load_mask(a.within, img.shape[:2])    # the tips stay inside the same limit as the strokes
        if a.exclude:
            lim &= ~load_mask(a.exclude, img.shape[:2])
        k3 = np.ones((3, 3), np.uint8)
        grown = out.copy()
        for _ in range(a.tips):
            grown = ((cv2.dilate(grown.astype(np.uint8), k3) > 0) & lim) | out
        out = grown
    if a.dilate:
        out = dilate(out, a.dilate)
    if a.add:
        for p in a.add:
            out |= load_mask(p, img.shape[:2])
    save_mask(out, a.out)
    print(f"threshold {t} ({a.polarity} ink); {len(comps)} components, {sum(c['kept'] for c in comps)} kept; "
          f"mask {int(out.sum())} px -> {a.out}")
    if not a.quiet:
        for c in comps:
            flag = "keep" if c["kept"] else "drop"
            print(f"  #{c['id']:<3} {flag}  bbox {c['bbox']}  area {c['area']}" + ("  touches-box-edge" if c["border"] else ""))
    if a.preview:
        print(f"preview -> {a.preview} (kept ids green, dropped grey)")
        _preview(img, out, box, comps, a.preview, a=a)


def cmd_flood(a) -> None:
    """Region of similar tone connected to the seed(s): a balloon interior, a
    black burst, a flat panel background. Holes (the lettering) are filled."""
    img = load_rgb(a.image)
    g = gray(img)
    if a.blur:
        g = cv2.GaussianBlur(g, (0, 0), a.blur)
    h, w = g.shape
    acc = np.zeros((h + 2, w + 2), np.uint8)
    seeds = parse_pts(a.seed)
    limit = None
    if a.box:
        limit = np.zeros((h, w), bool)
        bx0, by0, bx1, by1 = parse_box(a.box, img.shape)
        limit[by0:by1, bx0:bx1] = True
        # wall off everything outside the box so the flood cannot leak past it
        acc[1:-1, 1:-1][~limit] = 1
    for sx, sy in seeds:
        if not (0 <= sx < w and 0 <= sy < h):
            die(f"seed {sx},{sy} is outside the page")
        flags = 4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8)
        cv2.floodFill(g.copy(), acc, (sx, sy), 255, a.tol, a.tol, flags)
    region = acc[1:-1, 1:-1] == 255
    if a.close:
        region = cv2.morphologyEx(region.astype(np.uint8), cv2.MORPH_CLOSE,
                                  cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * a.close + 1,) * 2)) > 0
    if not a.keep_holes:
        region = fill_holes(region, a.hole_max)
    if limit is not None:
        region &= limit
    if a.erode:
        region = erode(region, a.erode)
    if a.dilate:
        region = dilate(region, a.dilate)
    area = int(region.sum())
    if area == 0:
        die("flood produced an empty region")
    ys, xs = np.nonzero(region)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    frac = area / (h * w)
    save_mask(region, a.out)
    print(f"flood from {seeds} tol {a.tol}: area {area} px ({frac:.1%} of page), bbox {bbox}, "
          f"mean tone {float(g[region].mean()):.0f} -> {a.out}")
    if a.max_frac and frac > a.max_frac:
        print(f"WARNING: region covers {frac:.1%} of the page — the flood probably leaked through a gap "
              f"in the outline. Lower --tol, add --box, or draw the shape with `shape`.")
    if a.preview:
        print(f"preview -> {a.preview}")
        _preview(img, region, bbox, [], a.preview, a=a)


def cmd_shape(a) -> None:
    """Draw a mask by hand from primitives and/or combine existing masks."""
    if a.like:
        shape = load_rgb(a.like).shape[:2]
    else:
        die("--like PAGE.png is required so the mask matches the page size")
    canvas = Image.new("L", (shape[1], shape[0]), 0)
    d = ImageDraw.Draw(canvas)
    for s in a.rect or []:
        x0, y0, x1, y1 = parse_box(s)
        d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=255)
    for s in a.ellipse or []:
        x0, y0, x1, y1 = parse_box(s)
        d.ellipse([x0, y0, x1 - 1, y1 - 1], fill=255)
    for s in a.poly or []:
        d.polygon(parse_pts(s), fill=255)
    for s in a.brush or []:
        # "width:x,y;x,y;..." — a round-capped polyline, i.e. a brush stroke
        width, pts = s.split(":", 1)
        pts = parse_pts(pts)
        wpx = int(width)
        d.line(pts, fill=255, width=wpx, joint="curve")
        for x, y in pts:
            d.ellipse([x - wpx / 2, y - wpx / 2, x + wpx / 2, y + wpx / 2], fill=255)
    m = np.array(canvas) > 127
    for p in a.add or []:
        m |= load_mask(p, shape)
    for p in a.intersect or []:
        m &= load_mask(p, shape)
    for p in a.sub or []:
        m &= ~load_mask(p, shape)
    if a.dilate:
        m = dilate(m, a.dilate)
    if a.erode:
        m = erode(m, a.erode)
    if a.fill_holes:
        m = fill_holes(m)
    save_mask(m, a.out)
    if m.any():
        ys, xs = np.nonzero(m)
        print(f"mask {int(m.sum())} px, bbox [{xs.min()}, {ys.min()}, {xs.max() + 1}, {ys.max() + 1}] -> {a.out}")
    else:
        print(f"WARNING: empty mask -> {a.out}")
    if a.preview and m.any():
        print(f"preview -> {a.preview}")
        _preview(load_rgb(a.like), m, [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], [], a.preview, a=a)


def cmd_hollowmask(a) -> None:
    """Mask of a hollow effect (white bodies inside a dark outline) from one seed point per body.

    `ink` picks dark strokes and cannot tell an effect's outline from the art it sits on;
    `flood` leaks through the first gap in an outline. Here each seed grows through the white
    of its own body only, small gaps in the outline are closed first, each body is checked for
    a leak on its own, and the outline hugging the bodies is added afterwards."""
    img = load_rgb(a.image)
    g = gray(img)
    h, w = g.shape
    seeds = parse_pts(a.seed)
    limit = np.ones((h, w), bool)
    if a.box:
        limit[:] = False
        bx0, by0, bx1, by1 = parse_box(a.box, img.shape)
        limit[by0:by1, bx0:bx1] = True
    light = (g >= a.thresh) & limit
    # Closing gaps also pinches thin bodies shut, so each seed is first grown with no closing
    # and only re-grown with the gaps closed if that leaked.
    def grow(gap):
        walls = dilate(~light, gap) if gap > 0 else ~light
        return cv2.connectedComponents((~walls).astype(np.uint8), connectivity=4)[1]
    labs = {0.0: grow(0.0)}
    body = np.zeros((h, w), bool)
    leaked = []
    found = 0

    def region_for(sx, sy, gap):
        lab = labs.setdefault(gap, grow(gap)) if gap not in labs else labs[gap]
        for r in range(0, 6):                      # a seed on the line itself: take the nearest white
            win = lab[max(0, sy - r):sy + r + 1, max(0, sx - r):sx + r + 1]
            ids = win[win > 0]
            if ids.size:
                comp = lab == int(np.bincount(ids).argmax())
                return (dilate(comp, gap) if gap > 0 else comp) & light
        return None

    def bad(region):
        ys, xs = np.nonzero(region)
        area = int(region.sum())
        touches = bool(a.box) and (xs.min() <= bx0 or ys.min() <= by0 or xs.max() >= bx1 - 1 or ys.max() >= by1 - 1)
        return area > a.max_area or (touches and area > 0.5 * a.max_area)

    for sx, sy in seeds:
        if not (0 <= sx < w and 0 <= sy < h):
            die(f"seed {sx},{sy} is outside the page")
        region = region_for(sx, sy, 0.0)
        if region is not None and bad(region) and a.gap > 0:
            region = region_for(sx, sy, float(a.gap))
        if region is None or not region.any():
            print(f"  seed {sx},{sy}: not on white (tone {int(g[sy, sx])}); move it into the letter's body or lower --thresh")
            continue
        ys, xs = np.nonzero(region)
        area = int(region.sum())
        if bad(region):
            leaked.append((sx, sy))
            print(f"  seed {sx},{sy}: LEAKED ({area} px, bbox [{xs.min()},{ys.min()},{xs.max()},{ys.max()}]): left out. "
                  f"Raise --gap to close the outline, or draw this body with `shape --poly`")
            continue
        body |= region
        found += 1
        print(f"  seed {sx},{sy}: body {area} px, bbox [{xs.min()},{ys.min()},{xs.max()},{ys.max()}]")
    if not body.any():
        die("no body found from the seeds")
    dark = (g < a.dark) & limit
    cand = dark & dilate(body, a.outline)
    n2, lab2 = cv2.connectedComponents(cand.astype(np.uint8), connectivity=8)
    ids = np.unique(lab2[dilate(body, 2) & cand])
    outline = np.isin(lab2, ids[ids > 0])
    mask = body | outline
    save_mask(mask, a.out)
    if a.body_out:
        save_mask(body, a.body_out)
    ys, xs = np.nonzero(mask)
    print(f"hollow effect: {found} of {len(seeds)} bodies, body {int(body.sum())} px + outline {int(outline.sum())} px, "
          f"bbox [{xs.min()},{ys.min()},{xs.max() + 1},{ys.max() + 1}] -> {a.out}")
    if a.preview:
        x0, y0, x1, y1 = max(0, xs.min() - 30), max(0, ys.min() - 30), min(w, xs.max() + 30), min(h, ys.max() + 30)
        v = tint(tint(img[y0:y1, x0:x1], body[y0:y1, x0:x1], (40, 170, 70), 0.5), outline[y0:y1, x0:x1], (220, 40, 40), 0.6)
        fit = budget.fit(a, x1 - x0, y1 - y0, max(1.0, min(4.0, round(900 / max(x1 - x0, y1 - y0), 1))))
        print(f"preview (bodies green, outline red) -> {a.preview}")
        save_view(ruler_view(v, x0, y0, fit.scale, None, False), a.preview, fit)
