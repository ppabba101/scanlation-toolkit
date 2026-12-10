"""probe: what is at a page point, in numbers, and the point shown back on a view.

`flood` and `hollowmask` grow from seed points and `edit --keep-at / --drop-at` pick components by a point. A point
read off a reduced view can be a few pixels out, and until now that was found only after the command had run: a
flood that selected the outline instead of the paper, a seed "not on white", a pick that kept the wrong stroke.
This answers the question first, in text, which is exact where a picture is approximate: the grey level at the
point, whether that is ink or paper, how far the nearest stroke is, and which of the given masks hold it. With
`--out` it also writes a small ruler crop with each point drawn as a numbered cross-hair.
"""
from __future__ import annotations

import os

import cv2
import numpy as np
from PIL import ImageDraw

from . import budget
from .common import die, gray, load_mask, load_rgb, parse_pts, tint, write_json
from .view import RULER_LEFT, RULER_TOP, TINTS, _font, ruler_view, save_view

CLOSE = 3            # a seed nearer than this to a stroke is one misread pixel from being on it


def _distance_to(sel: np.ndarray) -> np.ndarray | None:
    """For every pixel, how far the nearest selected pixel is; None when nothing is selected."""
    if not sel.any():
        return None
    return cv2.distanceTransform((~sel).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)     # exact: the 5x5 estimate is 2% short


def cmd_probe(a) -> None:
    img = load_rgb(a.image)
    g = gray(img)
    h, w = g.shape
    pts = parse_pts(a.at)
    if not pts:
        die('--at needs at least one point: "x,y" or "x,y;x,y"')
    for x, y in pts:
        if not (0 <= x < w and 0 <= y < h):
            die(f"point {x},{y} is outside the {w}x{h} page: x runs 0..{w - 1} and y 0..{h - 1}")
    ink = g < a.dark
    to_ink, to_paper = _distance_to(ink), _distance_to(~ink)
    masks = [(p, load_mask(p, g.shape)) for p in a.mask or []]
    mask_dist = [_distance_to(m) for _, m in masks]
    if not ink.any():
        print(f"note: nothing on the page is darker than {a.dark}; every point reads as paper (lower or raise --dark)")
    rows = []
    print(f"{len(pts)} point(s) on {a.image}; ink = darker than {a.dark}")
    for n, (x, y) in enumerate(pts, 1):
        level = int(g[y, x])
        patch = g[max(0, y - 2):y + 3, max(0, x - 2):x + 3]
        on_ink = bool(ink[y, x])
        row = {"n": n, "at": [x, y], "grey": level, "ink": on_ink, "around": [int(patch.min()), int(patch.max())], "masks": {}}
        if on_ink:
            d = float(to_paper[y, x]) if to_paper is not None else None
            row["nearest_paper_px"] = None if d is None else round(d, 1)
            where = "the whole page is ink" if d is None else f"nearest paper {d:.0f} px away"
            advice = "ON INK: a flood or hollowmask seed here selects the stroke, not the area inside it"
        else:
            d = float(to_ink[y, x]) if to_ink is not None else None
            row["nearest_ink_px"] = None if d is None else round(d, 1)
            where = "no ink on the page" if d is None else f"nearest dark stroke {d:.0f} px away"
            advice = (f"within {CLOSE} px of a stroke: move the point toward the middle of the area before using it as a seed"
                      if d is not None and d < CLOSE else "")
        edge = patch.max() - patch.min() > 60
        print(f"  {n}  at {x},{y}: grey {level} ({'ink' if on_ink else 'paper'}), 5x5 round it {patch.min()}-{patch.max()}"
              + (" (on an edge)" if edge else "") + f"; {where}" + (f"   <-- {advice}" if advice else ""))
        for (path, m), dist in zip(masks, mask_dist):
            inside = bool(m[y, x])
            away = None if inside or dist is None else round(float(dist[y, x]), 1)
            row["masks"][path] = {"inside": inside, "distance_px": away}
            print(f"       {path}: " + ("INSIDE" if inside else "outside" + (", the mask is empty" if dist is None else f", {away:.0f} px from it")))
        rows.append(row)
    if a.out:
        r = max(8, int(a.radius))
        x0, y0 = max(0, min(p[0] for p in pts) - r), max(0, min(p[1] for p in pts) - r)
        x1, y1 = min(w, max(p[0] for p in pts) + r + 1), min(h, max(p[1] for p in pts) + r + 1)
        shown = img
        for i, (_, m) in enumerate(masks):
            shown = tint(shown, m, TINTS[i % len(TINTS)], 0.45)
        fit = budget.fit(a, x1 - x0, y1 - y0, max(1.0, min(6.0, round(700 / max(x1 - x0, y1 - y0), 1))))
        s = fit.scale
        view = ruler_view(shown[y0:y1, x0:x1], x0, y0, s, None, False)
        d = ImageDraw.Draw(view)
        f = _font(12)
        for n, (x, y) in enumerate(pts, 1):                 # drawn on the fitted view; the centre is left open so the pixel shows
            cx, cy = RULER_LEFT + (x - x0 + 0.5) * s, RULER_TOP + (y - y0 + 0.5) * s
            for col, wd in (((255, 255, 255), 3), ((220, 0, 170), 1)):
                d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], outline=col, width=wd)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    d.line([(cx + dx * 4, cy + dy * 4), (cx + dx * 15, cy + dy * 15)], fill=col, width=wd)
            d.text((cx + 11, cy - 22), str(n), fill=(170, 0, 130), font=f, stroke_width=2, stroke_fill=(255, 255, 255))
        print(f"{a.out}: the point(s) drawn as numbered cross-hairs on box {x0},{y0},{x1},{y1}"
              + (f", {len(masks)} mask(s) tinted" if masks else ""))
        save_view(view, a.out, fit, more="The points are far apart for one picture: probe them one at a time, or lower --radius.")
    if a.json:
        write_json({"image": os.path.abspath(a.image), "dark": a.dark, "points": rows}, a.json)
