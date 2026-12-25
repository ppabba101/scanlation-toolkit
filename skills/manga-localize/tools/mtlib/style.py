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

from .common import bounds, dilate, die, gray, load_mask, load_rgb, parse_box

ROLE = {("sans", "regular"): "dialogue", ("sans", "bold"): "shout", ("sans", "heavy"): "heavy",
        ("serif", "regular"): "serif", ("serif", "bold"): "serif-bold", ("serif", "heavy"): "serif-bold"}


def _short_runs(a: np.ndarray, limit: int) -> list[int]:
    out: list[int] = []
    for row in a:
        d = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
        length = np.nonzero(d == -1)[0] - np.nonzero(d == 1)[0]
        out.extend(length[length <= limit].tolist())
    return out


def measure_style(g: np.ndarray, mask: np.ndarray, text: str = "") -> dict | None:
    """g: grayscale source page; mask: where the source lettering is (may be dilated); text: what it says, where known."""
    b = bounds(mask, 12)                                 # room for the ring its ground is measured on
    if b is None:
        return None
    x0, y0, x1, y1 = b
    st = _measure(g[y0:y1, x0:x1], mask[y0:y1, x0:x1], text)
    if st is not None:
        st["bbox"] = [st["bbox"][0] + x0, st["bbox"][1] + y0, st["bbox"][2] + x0, st["bbox"][3] + y0]
    return st


def _measure(g: np.ndarray, mask: np.ndarray, text: str = "") -> dict | None:
    if mask.sum() < 20:
        return None
    ring = dilate(mask, 8) & ~dilate(mask, 3)
    ground = float(np.median(g[ring])) if ring.sum() > 20 else 255.0
    vals = g[mask]
    t, _ = cv2.threshold(vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    dark_text = ground >= 128
    ink = np.zeros(mask.shape, bool)
    # Letters with a rim, white in a dark outline over a drawing: both differ from the ground, and the rims of
    # neighbours run together, so a whole word measured as one character. The face of a letter lies inside, its rim outside.
    low, high = float(np.median(vals[vals <= t])), float(np.median(vals[vals > t])) if (vals > t).any() else ground
    rimmed = min(abs(low - ground), abs(high - ground)) > 40 and (low < ground < high)
    if rimmed:
        deep = cv2.distanceTransform(np.pad(mask, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1][mask]
        dark_text = float(deep[vals <= t].mean()) > float(deep[vals > t].mean())
        t = (ground + (low if dark_text else high)) / 2         # what shows of the drawing between the strokes is no letter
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
    def runs(m: np.ndarray) -> np.ndarray:
        pr = m.sum(axis=1) > 0
        dd = np.diff(np.concatenate(([0], pr.astype(np.int8), [0])))
        return (np.nonzero(dd == -1)[0] - np.nonzero(dd == 1)[0]).astype(float)

    def typical(v: np.ndarray) -> float:
        return float(np.median(v[v >= 0.45 * v.max()]))

    if len(widths) > 1:
        # Horizontal text with gaps between its words (Korean, a caption in Latin letters): a "column" is then a whole
        # word, or two lines of words, and measured 60 to 200 px for characters of 26. Its lines are much lower than that.
        rows = runs(ink[bbox[1]:bbox[3], bbox[0]:bbox[2]])
        if typical(rows) < glyph / 1.6 and 1.5 * (bbox[2] - bbox[0]) > bbox[3] - bbox[1]:       # taller than that is a vertical column with gaps
            glyph = typical(rows)
    if len(widths) == 1:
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
    # Slanted or crowded handwriting has no gaps to measure by. What it says is known, though, and so many characters
    # on so much ground can only be so large: a figure far above that is a word or a whole line, not a character.
    chars = sum(c.isalnum() for c in text)
    if chars >= 4 and all(ord(c) > 0x2E7F or c.isdigit() for c in text if c.isalnum()):          # Chinese, Japanese, Korean: a character fills a square
        hull = cv2.contourArea(cv2.convexHull(np.column_stack(np.nonzero(ink)[::-1]).astype(np.int32)))
        likely = float(np.sqrt(hull / (1.15 * chars)))
        if glyph > 1.6 * likely:
            glyph = likely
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
            "light_on_dark": not dark_text, "rimmed": bool(rimmed)}


def drawn_stroke(alpha: np.ndarray) -> float:
    """Mean stroke width of typeset letters, from their coverage (0-255). Measured four times larger: small type is only two pixels thick."""
    big = cv2.resize(alpha.astype(np.uint8), None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC) > 127
    if big.sum() < 200:
        return 0.0
    return float(cv2.distanceTransform(np.pad(big, 1).astype(np.uint8), cv2.DIST_L2, 5)[1:-1, 1:-1][big].mean())


PALE = 0.78     # (627 lines of twelve webtoons: half of them have 1.07 times the original's stroke or more; the 3% below this all look pale beside it)


def thickness(like: dict | None) -> float | None:
    return max(like["stroke"], like["t_vertical"]) if like else None


def pale(like: dict | None, ours: float, light: bool | None = None) -> float:
    """The "weight" that would bring typeset letters `ours` px thick near the original's, 0 if they are near enough. `light`: the letters are set light. Not judged is an
    original with a rim that was measured as its letters: black in a white rim over a dark drawing."""
    if not like or like.get("rimmed") or not ours or (light is not None and light != like["light_on_dark"]):
        return 0.0
    theirs = thickness(like)
    return 0.0 if theirs < 3.5 or ours >= PALE * theirs else max(0.2, min(1.5, round((0.95 * theirs - ours) / 2, 1)))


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
        from . import motion
        m = load_mask(mp, g.shape); way = motion.measure(img, m); ys = np.nonzero(m)[0]
        if motion.smeared(way, ys.max() - ys.min() + 1) and way["length"] < 0.6 * st["glyph"]:
            print(f"{'':<16} {motion.words(way)} (look at it at 3x first: an outline or grain can measure like this)")
    print("serif or not is not measured: look at a zoom. Fonts: dialogue, shout (bold), heavy, serif, serif-bold.")
