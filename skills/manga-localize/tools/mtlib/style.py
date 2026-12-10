"""How was the source lettering in a balloon set? Measured from the page, so
the English can be set the same way: as large, as heavy, as close to the
balloon edge, and in a serif face where the source used one.

Japanese type comes in two broad families that matter here:
  gothic / antique — even strokes; English equivalent: a comic sans face
  mincho           — thin horizontals, thick verticals, wedge serifs;
                     English equivalent: a serif face
The measurement is a suggestion. At small sizes a scan cannot always tell the
families apart, so look at a zoom and set "font" yourself when you can see it.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

from .common import dilate, die, gray, load_mask, load_rgb, parse_box

ROLE = {("sans", "regular"): "dialogue", ("sans", "bold"): "shout", ("sans", "heavy"): "heavy",
        ("serif", "regular"): "serif", ("serif", "bold"): "serif-bold", ("serif", "heavy"): "serif-bold"}


def _short_runs(a: np.ndarray, limit: int) -> list[int]:
    out: list[int] = []
    for row in a:
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        length = np.nonzero(d == -1)[0] - np.nonzero(d == 1)[0]
        out.extend(length[length <= limit].tolist())
    return out


def measure_style(g: np.ndarray, mask: np.ndarray) -> dict | None:
    """g: grayscale source page; mask: where the source lettering is (may be dilated)."""
    if mask.sum() < 20:
        return None
    ring = dilate(mask, 8) & ~dilate(mask, 3)
    ground = float(np.median(g[ring])) if ring.sum() > 20 else 255.0
    vals = g[mask]
    t, _ = cv2.threshold(vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    dark_text = ground >= 128
    ink = np.zeros(mask.shape, bool)
    ink[mask] = (vals <= t) if dark_text else (vals > t)
    if ink.sum() < 10:
        return None
    ys, xs = np.nonzero(ink)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    dt = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 3)
    sw = max(1.0, 4.0 * float(dt[ink].mean()) - 2.0)          # mean stroke width, px
    # character size: vertical text sits in columns, and a column is one character wide.
    # Project the ink sideways, measure each column's width, and ignore the narrow columns
    # of small reading-aid characters beside the text.
    prof = ink[bbox[1]:bbox[3], bbox[0]:bbox[2]].sum(axis=0)
    on = prof > 0
    d = np.diff(np.concatenate(([0], on.astype(np.int8), [0])))
    starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    widths = (ends - starts).astype(float)
    inks = np.array([prof[a:b].sum() for a, b in zip(starts, ends)], float)
    keep = widths >= 0.45 * widths.max()
    order = np.argsort(widths[keep])
    cum = np.cumsum(inks[keep][order])
    glyph = float(widths[keep][order][min(int(keep.sum()) - 1, int(np.searchsorted(cum, cum[-1] * 0.5)))])
    # One wide run: the columns touch, the text is a single big mark, or it is HORIZONTAL (a
    # sign, a headline) and then a line is one character high: measure the rows instead.
    # Slanted lettering (a tilted magazine cover) merges both ways and measured its whole
    # bounding box as one 198 px "character": straighten it first. A single vertical column
    # (taller than wide) is left alone: its width is the character.
    if len(widths) == 1:
        def runs(m: np.ndarray) -> np.ndarray:
            pr = m.sum(axis=1) > 0
            dd = np.diff(np.concatenate(([0], pr.astype(np.int8), [0])))
            return (np.nonzero(dd == -1)[0] - np.nonzero(dd == 1)[0]).astype(float)
        def typical(v: np.ndarray) -> float:
            return float(np.median(v[v >= 0.45 * v.max()]))
        crop0 = ink[bbox[1]:bbox[3], bbox[0]:bbox[2]]
        bh0, bw0 = crop0.shape
        rows = runs(crop0)
        if len(rows) == 1 and bh0 > 12 and bw0 > 12:
            pts = np.column_stack(np.nonzero(crop0)[::-1]).astype(np.float32)
            (cx, cy), (rw_, rh_), ang = cv2.minAreaRect(pts)
            ang = ang - 90 if ang > 45 else ang
            # only a LINE of lettering is straightened: one character's own tilted box says nothing
            if 3 <= abs(ang) <= 42 and max(rw_, rh_) >= 2.2 * max(1.0, min(rw_, rh_)):
                M = cv2.getRotationMatrix2D((cx, cy), ang, 1.0)
                side = int(np.hypot(bh0, bw0)) + 4
                M[0, 2] += side / 2 - cx
                M[1, 2] += side / 2 - cy
                rot = cv2.warpAffine(crop0.astype(np.uint8) * 255, M, (side, side), flags=cv2.INTER_LINEAR) > 127
                if rot.any():
                    rys, rxs = np.nonzero(rot)
                    wide = (rxs.max() - rxs.min()) > 1.3 * (rys.max() - rys.min())
                    v = runs(rot) if wide else runs(rot.T)
                    if len(v):
                        glyph = min(glyph, typical(v))
        elif bw0 > 1.3 * bh0 and len(rows):
            glyph = min(glyph, typical(rows))
        if bh0 < glyph:
            glyph = float(bh0)
    glyph = max(glyph, 4.0)
    crop = ink[bbox[1]:bbox[3], bbox[0]:bbox[2]]
    limit = max(3, int(glyph / 2.2))
    hr, vr = _short_runs(crop, limit), _short_runs(crop.T, limit)
    # means, not medians: at page-scan sizes strokes are 1-5 px and medians are too coarse
    t_v = float(np.mean(hr)) if hr else sw      # thickness of vertical strokes (measured across)
    t_h = float(np.mean(vr)) if vr else sw      # thickness of horizontal strokes
    contrast = t_h / max(t_v, 0.5)
    # a scanned stroke cannot measure much under 2 px, so small text reads heavier than it is:
    # take about a pixel of anti-aliasing off before comparing with the character size
    weight = max(0.5, max(sw, t_v) - 1.0) / glyph
    # Family is NOT guessed. Measured on real pages, serif balloons scored 0.81-1.0 on stroke
    # contrast and plain ones 0.76-1.1: the groups overlap at page-scan sizes. Look at a zoom
    # and set the font yourself. Weight is only trustworthy at the heavy end: ordinary dialogue
    # measured 0.06-0.13, bold speech 0.13-0.14, heavy shouts 0.18-0.27.
    family = "sans"
    wclass = "heavy" if weight >= 0.155 else "regular"
    return {"bbox": bbox, "glyph": round(glyph, 1), "stroke": round(sw, 2), "t_vertical": round(t_v, 2),
            "t_horizontal": round(t_h, 2), "contrast": round(contrast, 2), "weight": round(weight, 3),
            "family": family, "weight_class": wclass, "role": ROLE[(family, wclass)],
            "light_on_dark": not dark_text}


def inset(style: dict, shape: np.ndarray) -> dict:
    """How close the source lettering came to the edge of its balloon."""
    ys, xs = np.nonzero(shape)
    sb = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    b = style["bbox"]
    gaps = [b[0] - sb[0], b[1] - sb[1], sb[2] - b[2], sb[3] - b[3]]
    return {"gaps_ltrb": gaps, "margin": float(min(gaps)),
            "fill_w": round((b[2] - b[0]) / max(1, sb[2] - sb[0]), 2), "fill_h": round((b[3] - b[1]) / max(1, sb[3] - sb[1]), 2)}


def cmd_style(a) -> None:
    img = load_rgb(a.image)
    g = gray(img)
    for mp in a.mask:
        st = measure_style(g, load_mask(mp, g.shape))
        name = os.path.basename(mp)
        if st is None:
            print(f"{name}: no lettering found under the mask")
            continue
        line = (f"{name:<16} characters {st['glyph']}px, weight {st['weight']} ({st['weight_class']})"
                + (", light on dark" if st["light_on_dark"] else "")
                + f"   [stroke {st['stroke']}px, contrast {st['contrast']}]")
        print(line)
    print("serif or not is not measured: look at a zoom. Fonts: dialogue, shout (bold), heavy, serif, serif-bold.")
