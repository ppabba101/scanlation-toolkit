"""Motion blur on lettering: measured on the source, given to the English.

A letter smeared by speed is soft where its edge lies across the movement and sharp where it lies along it. So the softness of
every piece of edge is measured together with the way that piece faces, and the direction and length of the smear follow from both.
The letters are drawn sharp and smeared here: an image model asked for "motion blur" draws brush streaks instead."""
from __future__ import annotations

import cv2
import numpy as np

from .common import die, load_mask, load_rgb, save_rgb

REACH = 26            # how far from an edge its fade is followed, px
LEAST = 5.0           # a smear shorter than this is the softness every edge of a scan has


def cover(img: np.ndarray, plate: np.ndarray | None, mask: np.ndarray) -> np.ndarray:
    """How much of each pixel is lettering, 0 to 1: its distance from the ground, as a share of the letters' own."""
    a = img.astype(np.float32)
    if plate is None:
        ring = (cv2.dilate(mask.astype(np.uint8), np.ones((41, 41), np.uint8)) > 0) & ~(cv2.dilate(mask.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
        ground = np.median(a[ring], axis=0) if ring.sum() > 50 else np.array([255.0] * 3)
        d = np.abs(a - ground).max(axis=2)
    else:
        d = np.abs(a - plate.astype(np.float32)).max(axis=2)
    ink = d[mask]                                              # the mask may be a loose outline, mostly bare ground: only what stands out counts
    top = np.percentile(ink[ink > 0.5 * np.percentile(ink, 98)], 60) if mask.any() and ink.max() > 0 else 255.0
    return np.clip(d / max(top, 1.0), 0, 1)


def edges(al: np.ndarray, near: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For pieces of edge all round the letters: the way each faces (radians), and how wide its fade is (standard deviation, px)."""
    s = cv2.GaussianBlur(al, (0, 0), 1.5)
    gx, gy = cv2.Sobel(s, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(s, cv2.CV_32F, 0, 1, ksize=3)
    line = cv2.morphologyEx((s > 0.5).astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((2, 2), np.uint8)) > 0
    ys, xs = np.nonzero(line & near & (np.hypot(gx, gy) > 0.02))
    if len(ys) > 6000:
        k = np.linspace(0, len(ys) - 1, 6000).astype(int); ys, xs = ys[k], xs[k]
    if len(ys) < 40:
        return np.zeros(0), np.zeros(0)
    n = np.hypot(gx[ys, xs], gy[ys, xs]); ux, uy = -gx[ys, xs] / n, -gy[ys, xs] / n             # outwards
    t = np.arange(-REACH, REACH + 0.5, 0.5, dtype=np.float32)
    P = cv2.remap(al, (xs[:, None] + ux[:, None] * t).astype(np.float32), (ys[:, None] + uy[:, None] * t).astype(np.float32), cv2.INTER_LINEAR, borderValue=0)
    mid = len(t) // 2
    inside = np.maximum.accumulate(P[:, mid::-1], axis=1)[:, ::-1]; outside = np.minimum.accumulate(P[:, mid:], axis=1)       # one edge only: the next stroke is not part of the fade
    f = np.concatenate([inside[:, :-1], outside], axis=1); lo, hi = f[:, -1:], f[:, :1]
    ok = (hi - lo)[:, 0] > 0.6
    w = np.clip(-np.diff(f, axis=1), 0, None); m = (t[1:] + t[:-1]) / 2; tot = np.maximum(w.sum(1), 1e-3)
    c = (w * m).sum(1) / tot; sd = np.sqrt((w * (m - c[:, None]) ** 2).sum(1) / tot)
    return np.arctan2(uy, ux)[ok], sd[ok]


def measure(img: np.ndarray, mask: np.ndarray, plate: np.ndarray | None = None) -> dict | None:
    """{"angle", "length", "soften"} of the smear on the lettering under `mask`; angle in degrees, 0 = sideways, 90 = up and down."""
    ys, xs = np.nonzero(mask)
    if len(ys) < 40:
        return None
    p = REACH + 24; y0, y1, x0, x1 = max(0, ys.min() - p), ys.max() + p, max(0, xs.min() - p), xs.max() + p
    m = mask[y0:y1, x0:x1]; al = cover(img[y0:y1, x0:x1], None if plate is None else plate[y0:y1, x0:x1], m)
    near = cv2.dilate(m.astype(np.uint8), np.ones((2 * 8 + 1,) * 2, np.uint8)) > 0
    phi, sd = edges(al, near)
    if len(phi) < 40:
        return None
    way = np.round(np.degrees(phi) % 180 / 15).astype(int) % 12; have = [k for k in range(12) if (way == k).sum() >= 6]
    if len(have) < 4:
        return None
    med = np.array([np.median(sd[way == k]) for k in have]); num = np.sqrt([(way == k).sum() for k in have]); at = np.radians(np.array(have) * 15.0)
    best = None
    for deg in range(0, 180, 5):
        g = np.cos(at - np.radians(deg)) ** 2; A = np.stack([np.ones(len(g)), g], 1) * num[:, None]
        (s2, l2), *_ = np.linalg.lstsq(A, med ** 2 * num, rcond=None); s2, l2 = max(s2, 0.0), max(l2, 0.0)
        r = float((((s2 + l2 * g) - med ** 2) ** 2 * num ** 2).sum())
        if best is None or r < best[0]: best = (r, deg, s2, l2)
    r, deg, s2, l2 = best
    y = med ** 2; all_ = float(((y - (y * num ** 2).sum() / (num ** 2).sum()) ** 2 * num ** 2).sum())
    return {"angle": int(deg), "length": round(float(np.sqrt(12 * l2)), 1), "soften": round(float(np.sqrt(s2)), 2), "sure": round(max(0.0, 1 - r / max(all_, 1e-6)), 2)}


def kernel(angle: float, length: float) -> np.ndarray:
    n = int(np.ceil(length / 2)) + 1; k = np.zeros((2 * n + 1, 2 * n + 1), np.float32); c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    for t in np.linspace(-length / 2, length / 2, max(3, int(length * 8))):
        x, y = n + t * c, n + t * s; i, j = int(np.floor(x)), int(np.floor(y)); u, v = x - i, y - j
        for a, b, w in ((i, j, (1 - u) * (1 - v)), (i + 1, j, u * (1 - v)), (i, j + 1, (1 - u) * v), (i + 1, j + 1, u * v)):
            if a <= 2 * n and b <= 2 * n: k[b, a] += w
    return k / k.sum()


def smear(pre: np.ndarray, angle: float = 0.0, length: float = 0.0, soften: float = 0.0) -> np.ndarray:
    """`pre`: letters with their colour already multiplied by their cover, any number of channels."""
    if length >= 1: pre = cv2.filter2D(pre, -1, kernel(angle, length), borderType=cv2.BORDER_CONSTANT)
    return cv2.GaussianBlur(pre, (0, 0), soften, borderType=cv2.BORDER_CONSTANT) if soften >= 0.3 else pre


def apply(page: np.ndarray, plate: np.ndarray, letters: np.ndarray, angle: float, length: float, soften: float = 0.0) -> np.ndarray:
    """The drawn letters under `letters` lifted off the clean plate, smeared, and laid back on it. Everything else stays to the pixel."""
    ys, xs = np.nonzero(letters); p = int(length + 3 * soften) + 8; H, W = letters.shape
    y0, y1, x0, x1 = max(0, ys.min() - p), min(H, ys.max() + p), max(0, xs.min() - p), min(W, xs.max() + p)
    I, P = page[y0:y1, x0:x1].astype(np.float32), plate[y0:y1, x0:x1].astype(np.float32)
    ours = cv2.dilate(letters[y0:y1, x0:x1].astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    d = np.abs(I - P).max(axis=2) * ours
    a = cv2.GaussianBlur(cv2.morphologyEx((d > 40).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 0.6)
    solid = (cv2.erode((a > 0.5).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0).astype(np.float32)        # a rim pixel is half ground: it takes the colour beside it
    near = cv2.GaussianBlur(I * solid[..., None], (0, 0), 1.5) / np.maximum(cv2.GaussianBlur(solid, (0, 0), 1.5), 1e-4)[..., None]
    F = np.where(solid[..., None] > 0, I, np.where(cv2.GaussianBlur(solid, (0, 0), 1.5)[..., None] > 1e-3, near, I))
    q = smear(np.dstack([F * a[..., None], a]), angle, length, soften)
    out = page.copy(); out[y0:y1, x0:x1] = (P * (1 - q[..., 3:]) + q[..., :3]).round().clip(0, 255).astype(np.uint8)
    return out


def smeared(q: dict | None, tall: float) -> bool:
    """Is this a smear one can see, and not grain, an outline or a loose mask? `tall`: the lettering's height, px."""
    return bool(q) and q["length"] >= LEAST and q["sure"] >= 0.75 and q["length"] <= 0.35 * tall


def words(q: dict) -> str:
    a = q["angle"]
    way = "sideways" if a < 15 or a > 165 else ("up and down" if 75 <= a <= 105 else f"along a line {a} degrees below the horizontal to the right" if a < 75 else f"along a line {180 - a} degrees above the horizontal to the right")
    return f'smeared {way} over about {q["length"]:.0f} px: "motion": {{"angle": {a}, "length": {q["length"]:g}}}'


def missing(want: dict, have: dict | None) -> float:
    """How long a smear the English still needs, where it has some of its own already."""
    if not have or have["sure"] < 0.6:
        return want["length"]
    along = np.cos(np.radians(want["angle"] - have["angle"])) ** 2
    return float(np.sqrt(max(0.0, want["length"] ** 2 - along * have["length"] ** 2)))


def left_sharp(d: str) -> list:
    """Effects of a page folder that `mt sfxstyle --json` measured and whose smear is still missing on the finished page: [(name, box, words, command)]."""
    import glob, json, os
    out, page = [], os.path.join(d, "final.png")
    for f in sorted(glob.glob(os.path.join(d, "**", "*.json"), recursive=True)):
        try:
            with open(f, encoding="utf-8") as fh:
                j = json.load(fh)
            of = j["of"]
            if not any(str(x).startswith("SHARPER") for x in j["faults"]):
                continue
            src, now = load_rgb(os.path.join(d, "source.png")), load_rgb(page)
            glyph, letters = load_mask(of["glyph"], src.shape[:2]), load_mask(of["letters"], now.shape[:2])
        except (OSError, ValueError, KeyError, TypeError, SystemExit):
            continue
        ys, xs = np.nonzero(glyph)
        way = measure(src, glyph)
        if not len(ys) or not smeared(way, float(ys.max() - ys.min() + 1)) or missing(way, measure(now, letters)) <= 0.6 * way["length"]:
            continue
        g, w = (os.path.relpath(of[k], d) for k in ("glyph", "letters"))
        out.append((os.path.basename(f).split(".")[0], [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], words(way),
                    f"./mt blur source.png --mask {g} --page final.png --letters {w} --out final.png"))
    return out


def cmd_blur(a) -> None:
    src = load_rgb(a.image); mask = load_mask(a.mask, src.shape[:2]); q = measure(src, mask)
    ys = np.nonzero(mask)[0]; tall = float(ys.max() - ys.min() + 1) if len(ys) else 0.0
    if a.angle is not None or a.length is not None:
        if a.angle is None or a.length is None:
            die("--angle and --length go together")
        q = {"angle": a.angle, "length": a.length, "soften": 0.0, "sure": 1.0}
    elif not q:
        print("too little lettering under the mask to measure"); return
    else:
        print(("the source is " if smeared(q, tall) else "no smear that is sure; at most ") + words(q) + f'  (sureness {q["sure"]:.0%}, softness of its sharp edges {q["soften"]:g} px)')
        print("Look at it at 3x: edges that lie across the movement fade out, edges along it stay sharp. An outline, a glow or grain is not a smear.")
        print("Where the smear runs along the original's own slanted strokes it hardly shows there; letters that stand at another slant would wear it as a halo, so lean them the same way first, or leave it out and say so.")
    if not a.page:
        return
    if not a.out or not (a.plate or a.letters):
        die("to smear the English give --page (the finished page), --letters (the new word's mask) or --plate (the same page without the word), and --out")
    page = load_rgb(a.page)
    if a.plate:
        plate = load_rgb(a.plate)
    else:                                                         # the ground behind the word, made here: the eraser runs on this computer and costs nothing
        from .lama import lama_inpaint
        off = cv2.dilate(load_mask(a.letters, page.shape[:2]).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
        plate = np.where(off[..., None], lama_inpaint(page, off), page).astype(np.uint8)
    if not page.shape == plate.shape == src.shape:
        die("the source, the page and the plate must be the same size")
    d = np.abs(page.astype(np.int16) - plate).max(axis=2) > 24
    if a.letters:
        d &= cv2.dilate(load_mask(a.letters, d.shape).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    else:
        y0, y1, x0, x1 = ys.min(), ys.max(), *np.percentile(np.nonzero(mask)[1], [0, 100]).astype(int); p = int(0.35 * max(y1 - y0, x1 - x0))
        near = np.zeros(d.shape, bool); near[max(0, y0 - p):y1 + p, max(0, x0 - p):x1 + p] = True; d &= near
    if d.sum() < 40:
        die("the page and the plate are the same there: no letters to smear")
    n = missing(q, measure(page, d, plate))
    if n < 2:
        print("the English is smeared as much already; nothing written"); return
    out = apply(page, plate, d, q["angle"], n, 0.4); save_rgb(out, a.out); r = measure(out, d, plate)
    print(f"smeared the English by {n:.0f} px at {q['angle']} degrees" + (f"; it now measures {r['length']:g} px at {r['angle']}" if r else "") + f" -> {a.out}. Look at it at 2x beside the source")
