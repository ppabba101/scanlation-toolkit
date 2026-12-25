"""How set type glows, fades and shades: the looks of colour comics that a flat fill and an outline cannot give.

A region (or a style) may carry, beside "fill" and "stroke":
  "gradient": ["#0b1c44", "#2f7fd6"]            two or more colours down the block; "gradient_to": "right" runs them across, or a number of degrees
  "glow": {"color": "#59b8ff", "width": 6}      a soft light around the letters; "strength" (1) makes it fainter or denser; a list sets several
  "streak": {"length": 9, "strength": 0.5}       the letters smeared up and down behind themselves, as on a flickering screen ("color" as the fill unless given)
  "shadow": {"color": "#000", "dx": 2, "dy": 3, "blur": 2, "strength": 0.6}
  "weight": 0.5                                 every stroke this much fatter on each side, in pixels: a face between the regular and the bold
  "motion": {"angle": 90, "length": 11}          smeared by speed: 0 sideways, 90 up and down, 45 down to the right; `mt blur` measures it on the source
  "soften": 1.2                                 the letters themselves a little out of focus, in pixels
  "opacity": 0.8                                letters, glow and shadow alike
Sizes are page pixels. Glow and shadow lie under all lettering of the page, so one line's light never veils the next line's letters.
They are drawn only where the original has them: a glow on plain speech is an invention."""
import cv2
import numpy as np
from PIL import Image

from .motion import smear

KEYS = ("weight", "gradient", "glow", "streak", "shadow", "motion", "soften", "opacity")


def wanted(r: dict) -> bool:
    return any(r.get(k) for k in KEYS if k != "opacity") or float(r.get("opacity", 1.0)) < 1.0


def _several(v) -> list:
    return [x for x in (v if isinstance(v, list) else [v]) if x]


def _ramp(colours: list, t: np.ndarray) -> np.ndarray:
    at = np.linspace(0, 1, len(colours))
    return np.stack([np.interp(t, at, [c[k] for c in colours]) for k in range(3)], axis=2)


def _shade(a: np.ndarray, r: dict, colour) -> np.ndarray:
    """The fill takes the gradient; the outline keeps its own colour, and the edge between them is mixed as it was."""
    cols = [colour(c) for c in r["gradient"]]
    ys, xs = np.nonzero(a[..., 3] > 0)
    if len(cols) < 2 or not len(xs):
        return a
    way = r.get("gradient_to", "down")
    deg = {"down": 90.0, "right": 0.0}.get(way) if isinstance(way, str) else float(way)
    ux, uy = np.cos(np.radians(deg if deg is not None else 90.0)), np.sin(np.radians(deg if deg is not None else 90.0))
    y, x = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    p = x * ux + y * uy
    lo, hi = p[ys, xs].min(), p[ys, xs].max()
    ramp = _ramp(cols, np.clip((p - lo) / max(1.0, hi - lo), 0, 1))
    share = np.ones(a.shape[:2])
    stroke = r.get("stroke")
    if stroke and stroke.get("width"):
        s, f = np.array(colour(stroke.get("color", "#fff")), float), np.array(colour(r.get("fill", "#000")), float)
        if np.abs(f - s).max() > 8:
            share = np.clip(((a[..., :3] - s) @ (f - s)) / ((f - s) @ (f - s)), 0, 1)
    out = a.copy()
    out[..., :3] = a[..., :3] * (1 - share[..., None]) + ramp * share[..., None]
    return out


def _fatten(a: np.ndarray, r: dict, by: float, colour) -> np.ndarray:
    """Fractions count: an outline is drawn in whole pixels, and on a page 700 px wide one pixel already makes regular type bold."""
    outline = r.get("stroke") or {}
    c = colour(outline.get("color", "#fff") if outline.get("width") else r.get("fill", "#000"))
    ink, k = a[..., 3], 8                       # grown at eight times the size: grown on the page itself, the rim comes out as a grey haze
    h, w = ink.shape
    big = cv2.resize(ink, (w * k, h * k), interpolation=cv2.INTER_CUBIC).clip(0, 255)
    big = ((big - 128) * k / 2 + 128).clip(0, 255)          # the rim made sharp again before it is moved outwards
    d = 2 * int(round(by * k)) + 1
    grown = cv2.resize(cv2.dilate(big, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))), (w, h), interpolation=cv2.INTER_AREA)
    out = a.copy()
    out[ink == 0, :3] = c[:3]
    out[..., 3] = np.maximum(ink, grown)
    return out


def finish(layer: Image.Image, at: tuple, canvas: tuple, r: dict, S: float, colour) -> tuple:
    """`layer` is the drawn block, `at` its corner on a canvas of that size. Gives (letters, under), both as large as the canvas;
    `under` (glow and shadow) is None when there is none."""
    page = Image.new("RGBA", canvas, (0, 0, 0, 0))
    ox, oy = at
    page.alpha_composite(layer, (max(0, ox), max(0, oy)), (max(0, -ox), max(0, -oy)))
    box = page.getchannel("A").getbbox()
    if not box:
        return page, None
    glows, shadows, streaks = _several(r.get("glow")), _several(r.get("shadow")), _several(r.get("streak"))
    reach = max([3 * float(g.get("width", 5)) for g in glows] + [float(s.get("length", 9)) for s in streaks] + [3 * float(s.get("blur", 2)) + max(abs(float(s.get("dx", 2))), abs(float(s.get("dy", 2)))) for s in shadows]
                + [3 * float(r.get("soften") or 0) + float((r.get("motion") or {}).get("length", 0))] + [0]) * S + float(r.get("weight") or 0) * S + 2
    x0, y0, x1, y1 = (int(max(0, box[0] - reach)), int(max(0, box[1] - reach)), int(min(canvas[0], box[2] + reach)), int(min(canvas[1], box[3] + reach)))
    a = np.array(page.crop((x0, y0, x1, y1))).astype(np.float32)
    if r.get("weight"):
        a = _fatten(a, r, float(r["weight"]) * S, colour)
    if r.get("gradient"):
        a = _shade(a, r, colour)
    if r.get("soften") or r.get("motion"):
        al, way = a[..., 3:] / 255, r.get("motion") or {}
        pre = smear(np.dstack([a[..., :3] * al, al]), float(way.get("angle", 0)), float(way.get("length", 0)) * S, float(r.get("soften") or 0) * S)
        a = np.dstack([pre[..., :3] / np.maximum(pre[..., 3:], 1e-4), pre[..., 3] * 255]).clip(0, 255)
    ink = a[..., 3] / 255
    dim = float(r.get("opacity", 1.0))
    under = None
    for kind, v in [("shadow", s) for s in shadows] + [("glow", g) for g in glows] + [("streak", s) for s in streaks]:
        if kind == "glow":
            w = float(v.get("width", 5)) * S
            k = int(max(1, round(w * 0.35))) * 2 + 1
            fat = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
            m = cv2.GaussianBlur(fat, (0, 0), max(0.6, w * 0.55)) * float(v.get("strength", 1.0))
            c = colour(v.get("color", "#fff"))
        elif kind == "streak":
            n = int(round(float(v.get("length", 9)) * S))
            tent = 1 - np.abs(np.arange(-n, n + 1)) / (n + 1)
            m = cv2.filter2D(ink, -1, (tent / tent.sum() * 1.8).astype(np.float32)[:, None], borderType=cv2.BORDER_CONSTANT) * float(v.get("strength", 0.5))
            c = colour(v.get("color", r.get("fill", "#fff")))
        else:
            shift = np.float32([[1, 0, float(v.get("dx", 2)) * S], [0, 1, float(v.get("dy", 2)) * S]])
            m = cv2.warpAffine(ink, shift, (ink.shape[1], ink.shape[0]))
            if v.get("blur", 2):
                m = cv2.GaussianBlur(m, (0, 0), float(v.get("blur", 2)) * S)
            m = m * float(v.get("strength", 0.6))
            c = colour(v.get("color", "#000"))
        one = np.dstack([np.full(ink.shape, c[i], np.float32) for i in range(3)] + [np.clip(m, 0, 1) * dim * 255]).round().astype(np.uint8)
        one = Image.fromarray(one, "RGBA")
        under = one if under is None else Image.alpha_composite(under, one)
    a[..., 3] *= dim
    whole = Image.new("RGBA", canvas, (0, 0, 0, 0))
    whole.paste(Image.fromarray(a.round().clip(0, 255).astype(np.uint8), "RGBA"), (x0, y0))
    if under is None:
        return whole, None
    low = Image.new("RGBA", canvas, (0, 0, 0, 0))
    low.paste(under, (x0, y0))
    return whole, low
