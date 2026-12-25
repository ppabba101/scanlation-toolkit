"""The colour of drawn lettering: measured on the source, given to the English.

An image model is told "a thin ivory edge" and draws a cream one, where the original's is plain white. Each effect has a light end (a rim,
white paint) and a dark end (ink); an end counts only where it stands clear of the art around it, so that hair behind a letter is not
taken for its ink. The two ends are compared with the source's, and the English can be shifted to them without another drawing."""
from __future__ import annotations

import cv2
import numpy as np

from .common import die, load_mask, load_rgb, save_rgb

CLEAR = 25.0          # how far beyond the art around it an end must lie, in grey levels
OFF = 9.0             # a difference one sees beside the source (Lab distance)
FADE = 14.0           # ink whose two sides differ by more goes from one colour to another
WORDS = {"light": "lightest", "dark": "darkest"}


def grey(a: np.ndarray) -> np.ndarray:
    return a.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)


def lab(c) -> np.ndarray:
    return cv2.cvtColor(np.array([[c]], np.float32) / 255, cv2.COLOR_RGB2LAB)[0, 0]


def around(img: np.ndarray, mask: np.ndarray) -> tuple[float, float, float] | None:
    """The art beside the lettering, as greys: dark end, middle, light end."""
    m = mask.astype(np.uint8); ring = (cv2.dilate(m, np.ones((31, 31), np.uint8)) > 0) & ~(cv2.dilate(m, np.ones((11, 11), np.uint8)) > 0)
    return tuple(float(v) for v in np.percentile(grey(img[ring]), [4, 50, 96])) if ring.sum() > 60 else None


def fades(px: np.ndarray, where: np.ndarray) -> list | None:
    """Ink that goes from one colour to another across the word: the two colours, or None for ink of one colour. `where`: each pixel's place, x and y."""
    if len(px) < 200:
        return None
    best = None
    for way in ((1, 0), (0, 1), (1, 1), (1, -1)):
        along = where @ np.array(way, np.float32); lo, hi = np.percentile(along, [20, 80])
        a, b = np.median(px[along <= lo], axis=0), np.median(px[along >= hi], axis=0); d = float(np.linalg.norm(lab(a) - lab(b)))
        if best is None or d > best[0]:
            best = (d, a, b)
    return [[int(round(v)) for v in c] for c in best[1:]] if best[0] > FADE else None


def measure(img: np.ndarray, mask: np.ndarray) -> dict:
    """{"light": [r, g, b], "dark": [r, g, b]}, each only where it can be told from the art; "fades" where the ink itself goes from one colour to another."""
    near = around(img, mask); out: dict = {}
    if near is None or mask.sum() < 40:
        return out
    px = img[cv2.dilate(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0].astype(np.float32); g = grey(px)
    for end, beyond in (("light", g > near[2] + CLEAR), ("dark", g < near[0] - CLEAR)):
        if beyond.sum() < max(30, 0.02 * len(g)):
            continue
        q = px[beyond]; h = g[beyond]
        far = h >= np.percentile(h, 75) if end == "light" else h <= np.percentile(h, 25)
        out[end] = [int(round(v)) for v in np.median(q[far], axis=0)]
    if "dark" in out:                                          # the body of the strokes, away from their soft edges
        core = (cv2.erode(mask.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (grey(img) < near[1] - CLEAR)
        ys, xs = np.nonzero(core); way = fades(img[core].astype(np.float32), np.stack([xs, ys], 1).astype(np.float32))
        if way:
            out["fades"] = way
    return out


def apart(want: dict, have: dict) -> dict:
    """{end: distance} for the ends both were measured at."""
    return {e: round(float(np.linalg.norm(lab(want[e]) - lab(have[e]))), 1) for e in ("light", "dark") if e in want and e in have}


def shift(page: np.ndarray, letters: np.ndarray, want: dict, have: dict) -> np.ndarray:
    """The English moved to the source's colours, each pixel as far as it is rim or ink. Nothing outside the letters changes."""
    near = around(page, letters); out = page.astype(np.float32); g = grey(page)
    if near is None:
        return page
    soft = cv2.GaussianBlur(cv2.dilate(letters.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32), (0, 0), 0.7)
    for e in apart(want, have):
        far = float(grey(np.array(have[e], np.float32))); w = np.clip((g - near[1]) / (far - near[1] if abs(far - near[1]) > 1 else 1.0), 0, 1) * soft
        out += w[..., None] * (np.array(want[e], np.float32) - np.array(have[e], np.float32))
    return out.round().clip(0, 255).astype(np.uint8)


def said(c) -> str:
    """A colour for a person and for an image model: its code, and a plain word where it has no tint."""
    v = lab(c); flat = float(np.hypot(v[1], v[2])) < 4
    return "#%02x%02x%02x" % tuple(int(x) for x in c) + (" (pure white)" if flat and v[0] > 97 else " (pure black)" if flat and v[0] < 6 else " (a grey without any tint)" if flat else "")


def words(q: dict) -> str:
    """For the drawing request."""
    out = []
    if "light" in q: out.append(f"its light parts (rim, highlights) are {said(q['light'])}")
    if "fades" in q: out.append(f"its ink goes from {said(q['fades'][0])} on one side to {said(q['fades'][1])} on the other, {said(q['dark'])} at its darkest")
    elif "dark" in q: out.append(f"its ink is {said(q['dark'])}")
    return "; ".join(out)


def off(want: dict, have: dict) -> list:
    """The ends whose colour a reader would see to be another one. Ink that fades from one colour to another is left to the eye."""
    return [e for e, d in apart(want, have).items() if d >= OFF and not (e == "dark" and ("fades" in want or "fades" in have))]


def differs(want: dict, have: dict) -> str:
    return " and ".join(f"its {WORDS[e]} parts are {said(have[e])}, the original's {said(want[e])}" for e in off(want, have))


def left_off(d: str) -> list:
    """Effects of a page folder that `mt sfxstyle --json` measured and whose colour is still off on the finished page: [(name, box, words, command)]."""
    import glob, json, os
    out = []
    for f in sorted(glob.glob(os.path.join(d, "**", "*.json"), recursive=True)):
        try:
            with open(f, encoding="utf-8") as fh:
                j = json.load(fh)
            of = j["of"]
            if not any(str(x).startswith("COLOUR OFF") for x in j["faults"]):
                continue
            src, now = load_rgb(os.path.join(d, "source.png")), load_rgb(os.path.join(d, "final.png"))
            glyph, letters = load_mask(of["glyph"], src.shape[:2]), load_mask(of["letters"], now.shape[:2])
        except (OSError, ValueError, KeyError, TypeError, SystemExit):
            continue
        want, have = measure(src, glyph), measure(now, letters)
        if not off(want, have):
            continue
        ys, xs = np.nonzero(letters); g, w = (os.path.relpath(of[k], d) for k in ("glyph", "letters"))
        out.append((os.path.basename(f).split(".")[0], [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], differs(want, have),
                    f"./mt recolour source.png --mask {g} --page final.png --letters {w} --out final.png"))
    return out


def cmd_recolour(a) -> None:
    src = load_rgb(a.image); want = measure(src, load_mask(a.mask, src.shape[:2]))
    print("the original: " + (words(want) or "nothing that stands clear of the art around it; judge its colour at 3x"))
    if not a.page:
        return
    if not (a.letters and a.out):
        die("to shift the English give --page (the finished page), --letters (the new word's mask) and --out")
    page = load_rgb(a.page); letters = load_mask(a.letters, page.shape[:2]); have = measure(page, letters)
    print("the English:  " + (words(have) or "nothing that stands clear of the art around it"))
    ends = off(want, have)
    if "fades" in want or "fades" in have:
        print("the ink fades from one colour to another: that is not shifted here. Compare it at 2x; if it is wrong, ask for the two colours and their places in the drawing request")
    if not ends:
        print("no difference to shift; nothing written"); return
    out = shift(page, letters, {e: want[e] for e in ends}, have); save_rgb(out, a.out)
    print(f"shifted the {' and the '.join(WORDS[e] for e in ends)} parts; now " + words(measure(out, letters)) + f" -> {a.out}. Look at it at 2x beside the source")
