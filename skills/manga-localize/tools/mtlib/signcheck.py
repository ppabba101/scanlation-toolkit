"""What a sign's own board and old lettering say of the English on it: does it run as the board's edges do, and does it go on behind an edge that
cuts the original off? Both are asked of the page itself, so they need nothing named in the job."""
from __future__ import annotations

import cv2
import numpy as np

SIDES = ("left", "right", "top", "bottom")


def _gray(img: np.ndarray) -> np.ndarray:
    return img.astype(np.float32).mean(axis=2) if img.ndim == 3 else img.astype(np.float32)


def _grown(quad, by: float, shape) -> np.ndarray:
    m = np.zeros(shape, np.uint8)
    cv2.fillPoly(m, [np.asarray(quad, float).round().astype(np.int32)], 1)
    k = 2 * int(round(by)) + 1
    return cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))) > 0


def old_ink(source: np.ndarray, ground: np.ndarray, quad, reach: float = 0.6) -> np.ndarray:
    """The source's lettering at this place, as what the erasing took away there. Empty when the ground was painted anew, for then everything differs."""
    q = np.asarray(quad, float)
    tall = min(np.hypot(*(q[3] - q[0])), np.hypot(*(q[2] - q[1])), np.hypot(*(q[1] - q[0])), np.hypot(*(q[2] - q[3])))
    near = _grown(q, reach * tall, source.shape[:2])
    off = (np.abs(_gray(source) - _gray(ground)) > 45) & near
    off = cv2.morphologyEx(off.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(off, 8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= max(6, 0.0004 * tall * tall)
    out = keep[lab]
    return out if out.sum() >= 60 and out.sum() < 0.6 * near.sum() else np.zeros_like(out)


def _border(ground: np.ndarray, quad, side: str, far: float) -> int | None:
    """Where the picture ends on that side of the text: the page's edge, or a panel's border, a dark line that runs straight on past the text at both ends.
    Looked for from the middle of the text outwards (a quad may reach behind the border), `far` px past it; the last column (or row) of the picture is given."""
    q = np.asarray(quad, float)
    flat = side in ("left", "right")
    g, u, v = (ground, q[:, 0], q[:, 1]) if flat else (ground.T, q[:, 1], q[:, 0])
    h, w = g.shape
    more = 0.25 * np.ptp(v) + 4
    band = g[max(0, int(v.min() - more)):min(h, int(v.max() + more) + 1)]
    if not len(band):
        return None
    step, start = (-1, int(u.min())) if side in ("left", "top") else (1, int(u.max()))
    dark = (band < 110).mean(axis=0) >= 0.97
    for d in range(-int(0.5 * np.ptp(u)), int(far) + 1):
        x = start + step * d
        if x <= 0 or x >= w - 1:
            return 0 if step < 0 else w - 1
        if dark[x] and dark[x + step]:
            return x - step
    return None


def cut_by(ink: np.ndarray, ground: np.ndarray, letters: np.ndarray, quad, far: float) -> list[dict]:
    """The sides on which a border ends the picture: whether the source's lettering ran into it ("cut"), and whether the English stops clear of it ("short")."""
    ly, lx = np.nonzero(letters)
    q = np.asarray(quad, float)
    tall = float(min(np.hypot(*(q[3] - q[0])), np.hypot(*(q[1] - q[0]))))
    out, g = [], _gray(ground)
    for side in SIDES if len(lx) else ():
        at = _border(g, quad, side, far)
        if at is None:
            continue
        flat, sign = side in ("left", "right"), 1 if side in ("left", "top") else -1
        ys, xs = np.nonzero(ink)
        i, along, l = (xs, ys, lx) if flat else (ys, xs, ly)
        here = (i - at) * sign >= 0                                          # what lies past the border belongs to another picture
        i, along = i[here], along[here]
        if len(i) < 60:
            continue
        touch = np.unique(along[(i - at) * sign <= 2])                       # strokes that go right up to it
        runs = int((np.diff(touch) > 2).sum() + 1) if len(touch) else 0
        share = float(len(touch) / (np.ptp(along) + 1))
        out.append({"side": side, "at": at, "runs": runs, "share": round(share, 3), "gap": int(((l - at) * sign).min()),
                    "cut": bool(runs >= 2 or share >= 0.08), "short": bool(((l - at) * sign).min() > max(3, 0.04 * tall))})
    return out


def lines_near(ground: np.ndarray, quad) -> list[dict]:
    """The long straight lines drawn beside the text's upper and lower side that run nearly as the text does."""
    q = np.asarray(quad, float)
    a, b = (q[0] + q[3]) / 2, (q[1] + q[2]) / 2
    long_ = float(np.hypot(*(b - a))); tall = float(np.hypot(*(q[3] - q[0])) + np.hypot(*(q[2] - q[1]))) / 2
    t = (b - a) / max(long_, 1e-6); n = np.array([-t[1], t[0]])
    pad = int(1.3 * tall) + 6
    x0, y0 = np.maximum(np.floor(q.min(0) - pad), 0).astype(int); x1, y1 = np.ceil(q.max(0) + pad).astype(int)
    g = cv2.GaussianBlur(_gray(ground)[y0:y1, x0:x1], (0, 0), 1.2).clip(0, 255).astype(np.uint8)
    if min(g.shape) < 12:
        return []
    found = cv2.createLineSegmentDetector().detect(g)[0]
    out = []
    ends = [(k, sg, at) for k, sg, side in ((0, -1, "left"), (0, 1, "right"), (1, -1, "top"), (1, 1, "bottom")) if (at := _border(_gray(ground), quad, side, pad)) is not None]
    for s in (found if found is not None else []):
        p = s.reshape(2, 2) + (x0, y0); d = p[1] - p[0]; L = float(np.hypot(*d))
        if d @ t < 0:
            d, p = -d, p[::-1]
        ang = float(np.degrees(np.arctan2(d @ n, d @ t)))
        if L < 0.3 * long_ or abs(ang) > 25:
            continue
        if any((p[:, k].mean() - at) * sg > -3 for k, sg, at in ends):
            continue                                                         # the panel's border, or something in the picture next to it
        off = float((p.mean(0) - (a + b) / 2) @ n)
        out.append({"len": round(L / long_, 2), "lean": round(ang, 1), "off": round(off / tall, 2), "p": p.round().tolist()})
    return out


def leans(ground: np.ndarray, quad) -> list[dict]:
    """For the text's upper and lower side: how far it runs off the drawn edge beside it, in degrees. A side with no edge in sight is held against the
    other's ("beside": False): a board seen at an angle narrows, so more is allowed there."""
    q = np.asarray(quad, float)
    a, b = (q[0] + q[3]) / 2, (q[1] + q[2]) / 2
    base = np.degrees(np.arctan2(*(b - a)[::-1]))
    near, edge, out = lines_near(ground, quad), {}, []
    for name, sg in (("upper", -1), ("lower", 1)):
        c = [l for l in near if 0.3 < l["off"] * sg < 1.6]
        if c:
            close = min(l["off"] * sg for l in c)
            c = [l for l in c if l["off"] * sg <= close + 0.25]
            edge[name] = (float(np.average([l["lean"] for l in c], weights=[l["len"] for l in c])), sum(l["len"] for l in c))
    for name, p, s in (("upper", q[0], q[1]), ("lower", q[3], q[2])):
        own = (np.degrees(np.arctan2(*(s - p)[::-1])) - base + 180) % 360 - 180
        mine, other = edge.get(name), edge.get("lower" if name == "upper" else "upper")
        if mine and mine[1] < 0.6:                                           # a short piece may be anything; it is the board's edge when the long one opposite runs much the same way
            mine = min(mine, (other[0], other[1]), key=lambda e: abs(own - e[0])) if other and other[1] >= 0.6 and abs(mine[0] - other[0]) < 6 else None
            if mine:
                out.append({"side": name, "off": round(float(own - mine[0]), 1), "len": round(other[1], 2), "beside": True})
                continue
        lean = mine or other
        if lean:
            out.append({"side": name, "off": round(float(own - lean[0]), 1), "len": round(lean[1], 2), "beside": bool(mine)})
    return out


def faults(source: np.ndarray, ground: np.ndarray, quad, letters: np.ndarray, clipped: bool = False) -> list[dict]:
    """What a reader would see at once: [{"kind": "stops short" | "off the board", "say"}]. `quad` in the text's own frame, `letters` where English ink lies."""
    q = np.asarray(quad, float)
    tall = float(min(np.hypot(*(q[3] - q[0])), np.hypot(*(q[2] - q[1])), np.hypot(*(q[1] - q[0])), np.hypot(*(q[2] - q[3]))))
    far = 1.4 * tall                                                         # English squeezed into the part in sight is narrower than what it replaces
    out = []
    ink = old_ink(source, ground, quad, reach=1.4)
    own = ink & _grown(q, 0.2 * tall, ink.shape)
    if own.sum() >= 60 and not clipped:
        ys, xs = np.nonzero(own)
        if np.ptp(xs) * np.ptp(ys) >= 0.4 * np.ptp(q[:, 0]) * np.ptp(q[:, 1]):
            sides = [c["side"] for c in cut_by(ink, ground, letters, quad, far) if c["cut"] and c["short"]]
            if sides:
                out.append({"kind": "stops short", "sides": sides,
                            "say": f"the original's lettering is cut off by the border on the {' and '.join(sides)}; the English stops short of it, whole, as if the sign ended there"})
    off = [l for l in leans(ground, quad) if l["len"] >= 0.6 and abs(l["off"]) >= (4 if l["beside"] else 7)]
    if off:
        out.append({"kind": "off the board", "off": {l["side"]: l["off"] for l in off},
                    "say": "its " + " and ".join(f"{l['side']} side runs {abs(l['off']):.0f} deg off the {'drawn edge beside it' if l['beside'] else 'only drawn edge in sight, the one opposite'}" for l in off)})
    return out


HOW = {"stops short": "Give the quad of the whole board, its hidden corners past the border where the board's own edges would meet, break the text into the lines the original has, and"
                      " \"clip\": the part of the picture in sight, so that the letters go on behind the border",
       "off the board": "Lay the quad's sides along the board's drawn edges (`mt quad ... --preview` shows both); a side with no edge in sight runs as the one opposite does"}


def left(page_dir: str) -> list[tuple]:
    """For the group's check: (region, box, words) of every sign on a finished page that still has such a fault."""
    import json
    import os
    try:
        with open(os.path.join(page_dir, "final.png.letter.json"), encoding="utf-8") as f:
            rows = json.load(f).get("regions") or []
    except (OSError, ValueError, AttributeError):
        return []
    return [(r.get("id"), r.get("ink_bbox"), "; ".join(f"{x['say']}. {HOW[x['kind']]}" for x in r["sign_faults"]))
            for r in rows if isinstance(r, dict) and r.get("sign_faults") and r.get("ink_bbox")]
