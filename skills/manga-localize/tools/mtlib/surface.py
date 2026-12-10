"""Lettering that lies ON a surface drawn in perspective: a signboard, a wall, the side of a van,
a banner, a book cover. (The case it was written for: a tall sign seen at an angle, its name stacked down
the board and narrowing with it; level type pasted on such a board looks stuck on.)

The surface is described by a QUAD: the four page points where the corners of the text's own
rectangle land, in the TEXT's frame: top-left, top-right, bottom-right, bottom-left of the
lettering as a reader of it would name them. That one description covers a turn (text running
up a wall), a slant and a true 3D tilt. The text is laid out flat, then projected.

  quad      — measure a quad from the source lettering's mask or from hand-given corners,
              print how strongly it converges, save it, and draw it with a grid for a look
  render    — used by `letter` for any region that has "quad"
"""
from __future__ import annotations

import itertools
import json
import math
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .common import die, load_mask, load_rgb, parse_color, save_rgb, write_json

SS = 3            # the flat text is drawn this many times larger than it lands, then projected


# ---------------------------------------------------------------- geometry

def _area(q) -> float:
    q = np.asarray(q, float)
    x, y = q[:, 0], q[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def _convex(q) -> bool:
    q = np.asarray(q, float)
    s = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        s.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    return all(v > 1e-6 for v in s) or all(v < -1e-6 for v in s)


def _clockwise(q) -> bool:
    """Do the corners run clockwise on the page (y down), as top-left, top-right, bottom-right, bottom-left of
    any upright or turned text do? Anticlockwise corners are a mirror image: the text would be set backwards."""
    q = np.asarray(q, float)
    x, y = q[:, 0], q[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) > 0


def load_quad(q, base_dir: str = "."):
    """A quad given inline ([[x,y]x4]) or as the path of a file written by `mt quad`."""
    if isinstance(q, str):
        p = q if os.path.isabs(q) else os.path.join(base_dir, q)
        if not os.path.isfile(p):
            die(f"quad file not found: {p}")
        q = json.load(open(p))
        q = q.get("quad", q) if isinstance(q, dict) else q
    q = np.asarray(q, float)
    if q.shape != (4, 2):
        die(f"a quad is four [x, y] points (top-left, top-right, bottom-right, bottom-left of the TEXT): got {q.tolist()}")
    if not _convex(q):
        die(f"quad corners are not in order round a convex shape (top-left, top-right, bottom-right, bottom-left): {q.tolist()}")
    if not _clockwise(q):
        die("quad corners run anticlockwise, which would set the text mirrored: give them as top-left, top-right, "
            f"bottom-right, bottom-left of the TEXT (`mt quad --pts` orders any four corners for you): {q.tolist()}")
    return q


def unit_h(quad) -> np.ndarray:
    """Homography taking the unit square (u right, v down) onto the quad."""
    return cv2.getPerspectiveTransform(np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]), np.float32(quad))


def sub_quad(quad, within) -> np.ndarray:
    """The part of a surface a region occupies: within = [u0, v0, u1, v1] in fractions of the
    surface's own width and height. Regions cut from one quad share its perspective exactly."""
    u0, v0, u1, v1 = within
    pts = np.float32([[[u0, v0], [u1, v0], [u1, v1], [u0, v1]]])
    return cv2.perspectiveTransform(pts, unit_h(quad))[0].astype(float)


def flat_size(quad) -> tuple[float, float]:
    """Width and height of the flat rectangle the text is laid out in: the mean of opposite sides."""
    q = np.asarray(quad, float)
    d = lambda a, b: float(np.hypot(*(q[a] - q[b])))
    return (d(0, 1) + d(3, 2)) / 2, (d(0, 3) + d(1, 2)) / 2


def describe(quad) -> dict:
    q = np.asarray(quad, float)
    d = lambda a, b: float(np.hypot(*(q[a] - q[b])))
    top, bot, left, right = d(0, 1), d(3, 2), d(0, 3), d(1, 2)
    ang = lambda a, b: math.degrees(math.atan2(q[b][1] - q[a][1], q[b][0] - q[a][0]))
    w, h = flat_size(q)
    conv = max(top, bot) / max(1e-6, min(top, bot)), max(left, right) / max(1e-6, min(left, right))
    # how far the sides are from parallel: 0 for a rectangle or any plain turn/slant
    fan_v = abs((ang(0, 3) - ang(1, 2) + 180) % 360 - 180)
    fan_h = abs((ang(0, 1) - ang(3, 2) + 180) % 360 - 180)
    return {"flat_wh": [round(w, 1), round(h, 1)], "baseline_angle": round(ang(0, 1), 1),
            "narrowing": [round(conv[0], 3), round(conv[1], 3)], "fan": [round(fan_h, 1), round(fan_v, 1)],
            "in_perspective": bool(max(conv) >= 1.08 or max(fan_h, fan_v) >= 3.0),
            "turned": bool(abs(((ang(0, 1) + 180) % 360) - 180) >= 4.0)}


def _line(p, q):
    a, b = q[1] - p[1], p[0] - q[0]
    return a, b, a * p[0] + b * p[1]


def _meet(l1, l2):
    det = l1[0] * l2[1] - l2[0] * l1[1]
    if abs(det) < 1e-9:
        return None
    return ((l1[2] * l2[1] - l2[2] * l1[1]) / det, (l1[0] * l2[2] - l2[0] * l1[2]) / det)


def enclosing_quad(mask: np.ndarray):
    """Smallest four-sided shape round the lettering whose sides lie along the lettering's own
    outline: for lettering on a tilted surface this follows the surface's vanishing lines far
    better than a box. Corners come back in page order (top-left first, clockwise)."""
    ys, xs = np.nonzero(mask)
    if len(xs) < 8:
        return None
    pts = np.column_stack([xs, ys]).astype(np.float32)
    hull = cv2.convexHull(pts)[:, 0, :].astype(float)
    diag = float(np.hypot(xs.max() - xs.min(), ys.max() - ys.min()))
    eps = 0.004 * diag
    simp = hull
    while len(simp) > 14:
        simp = cv2.approxPolyDP(hull.astype(np.float32).reshape(-1, 1, 2), eps, True)[:, 0, :].astype(float)
        eps *= 1.5
    n = len(simp)
    rect = cv2.boxPoints(cv2.minAreaRect(pts)).astype(float)
    best, best_a = None, None
    if n >= 4:
        lines = [_line(simp[i], simp[(i + 1) % n]) for i in range(n)]
        tol = max(1.5, 0.006 * diag)
        hull_c = hull.astype(np.float32)
        for combo in itertools.combinations(range(n), 4):
            cs = [_meet(lines[combo[i]], lines[combo[(i + 1) % 4]]) for i in range(4)]
            if any(c is None for c in cs):
                continue
            q = np.asarray(cs, float)
            if not _convex(q):
                continue
            a = _area(q)
            if best_a is not None and a >= best_a:
                continue
            if a > 4.0 * _area(rect):
                continue
            cq = q.astype(np.float32).reshape(-1, 1, 2)
            if all(cv2.pointPolygonTest(cq, (float(p[0]), float(p[1])), True) >= -tol for p in hull_c):
                best, best_a = q, a
    q = best if best is not None else rect
    return order_page(q)


def order_page(q) -> np.ndarray:
    """Corners clockwise, starting from the one nearest the top-left of the shape's bounding box."""
    q = np.asarray(q, float)
    c = q.mean(0)
    q = q[np.argsort(np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0]))]      # clockwise on a page (y down)
    tl = np.array([q[:, 0].min(), q[:, 1].min()])
    k = int(np.argmin(((q - tl) ** 2).sum(1)))
    return np.roll(q, -k, axis=0)


def turn(q, quarter_turns: int) -> np.ndarray:
    """Name a different corner top-left: for text that runs up (1) or down (3) a surface, or upside down (2)."""
    return np.roll(np.asarray(q, float), -(quarter_turns % 4), axis=0)


def inset(q, frac: float) -> np.ndarray:
    return sub_quad(q, [frac, frac, 1 - frac, 1 - frac])


# ---------------------------------------------------------------- flat layout

def _glyph(ch: str, font, fill, stroke_w: int, stroke_fill):
    """One character, cropped to its ink (stroke included)."""
    pad = int(font.size * 0.5 + stroke_w * 2 + 6)
    im = Image.new("RGBA", (int(font.getlength(ch) + 2 * pad), int(font.size * 1.6 + 2 * pad)), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((pad, pad + font.size), ch, font=font, fill=fill + (255,), anchor="ls",
                            stroke_width=stroke_w, stroke_fill=(stroke_fill + (255,)) if stroke_fill else None)
    bb = im.getbbox()
    return im.crop(bb) if bb else None


def _flat_stack(text: str, font_path: str, font_at, w: int, h: int, r: dict, fill, stroke):
    """One letter per row down the rectangle, every letter as tall as its row, all widened or
    narrowed by one common factor so the widest fills the width: stacked sign lettering."""
    chars = [c for c in text if c != "\n"]
    rows = [c for c in chars]                                  # a space is a short empty row
    n_let = sum(1 for c in rows if c.strip())
    if not n_let:
        return Image.new("RGBA", (w, h), (0, 0, 0, 0)), {}
    gap = float(r.get("gap", 0.10))                            # space between letters, as a fraction of a letter's height
    space = float(r.get("space", 0.55))
    n_sp = sum(1 for c in rows if not c.strip())
    cell = h / (n_let + gap * (len(rows) - 1) + space * n_sp)
    font = font_at(font_path, 240)
    sw = int(round((stroke or {}).get("width", 0) * 240 / max(cell, 1)))
    sf = parse_color(stroke.get("color", "#fff")) if stroke else None
    glyphs = [(_glyph(c, font, fill, sw, sf) if c.strip() else None) for c in rows]
    live = [g for g in glyphs if g is not None]
    if not live:                                               # nothing but spaces: an empty layer, not a crash
        return Image.new("RGBA", (w, h), (0, 0, 0, 0)), {}
    sy = [cell / g.size[1] for g in live]
    widest = max(g.size[0] * s for g, s in zip(live, sy))
    k = w / widest                                             # extra widening beyond a letter's own proportions
    lo, hi = float(r.get("min_stretch", 0.5)), float(r.get("max_stretch", 2.2))
    shrink = 1.0
    if k < lo:                                                 # column too narrow for letters this tall: shorter letters, same proportions
        shrink = k / lo
        k = lo
    k = min(k, hi)
    cell_h = cell * shrink
    pitch = cell * (1 + gap)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    y = (h - (n_let * cell + (len(rows) - 1) * gap * cell + space * n_sp * cell)) / 2
    for c, g in zip(rows, glyphs):
        if g is None:
            y += cell * (space + gap)
            continue
        gw = max(1, int(round(g.size[0] * (cell_h / g.size[1]) * k)))
        gh = max(1, int(round(cell_h)))
        gi = g.resize((gw, gh), Image.LANCZOS)
        x = {"left": 0, "right": w - gw}.get(r.get("align", "center"), (w - gw) / 2)
        out.alpha_composite(gi, (int(round(max(0, x))), int(round(y + (cell - cell_h) / 2))))
        y += pitch
    wid = max(g.size[0] * (cell_h / g.size[1]) * k for g in live)
    return out, {"letter_h": cell_h, "widen": round(k, 2), "rows": len(rows), "fill": (round(min(1.0, wid / w), 2), round(shrink, 2))}


def _flat_lines(lines: list[str], font_path: str, font_at, w: int, h: int, r: dict, fill, stroke):
    """Lines of text filling the rectangle: as large as fits; with "stretch", made to fill it both ways.
    The outline width in `stroke` is in flat pixels."""
    ref = 200
    ls = float(r.get("line_spacing", 1.08))
    sw = int(round((stroke or {}).get("width", 0)))
    sf = parse_color(stroke.get("color", "#fff")) if stroke else None
    track = float(r.get("tracking", 0))                       # extra space between letters, as a fraction of the size
    al = r.get("align", "center")

    def draw(size_px: float, sw_: int):
        f = font_at(font_path, size_px)
        tr = track * size_px
        widths = [sum(f.getlength(c) for c in ln) + tr * max(0, len(ln) - 1) for ln in lines]
        pad = int(size_px * 0.5 + sw_ * 2 + 6)
        a2, d2 = f.getmetrics()
        im = Image.new("RGBA", (int(max(widths) + 2 * pad), int(a2 + d2 + size_px * ls * (len(lines) - 1) + 2 * pad)), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        for i, ln in enumerate(lines):
            base = pad + a2 + i * size_px * ls
            x = {"left": pad, "right": im.size[0] - pad - widths[i]}.get(al, (im.size[0] - widths[i]) / 2)
            if tr:
                for c in ln:
                    dr.text((x, base), c, font=f, fill=fill + (255,), anchor="ls", stroke_width=sw_, stroke_fill=(sf + (255,)) if sf else None)
                    x += f.getlength(c) + tr
            else:
                dr.text((x, base), ln, font=f, fill=fill + (255,), anchor="ls", stroke_width=sw_, stroke_fill=(sf + (255,)) if sf else None)
        bb = im.getbbox()
        return im.crop(bb) if bb else im

    probe = draw(ref, 0)
    k = min((w - 2 * sw) / probe.size[0], (h - 2 * sw) / probe.size[1])
    size = max(4.0, ref * k)
    if r.get("max_size_flat"):
        size = min(size, float(r["max_size_flat"]))
    block = draw(size, sw)
    k2 = min(w / block.size[0], h / block.size[1], 1.0)        # rounding can leave it a pixel over
    if k2 < 1.0:
        block = block.resize((max(1, int(block.size[0] * k2)), max(1, int(block.size[1] * k2))), Image.LANCZOS)
    widen, sy = 1.0, 1.0
    if r.get("stretch"):
        hi = float(r.get("max_stretch", 2.2))
        sx, sy = w / block.size[0], h / block.size[1]
        if sx >= sy:
            sx = min(sx, sy * hi)
        else:
            sy = min(sy, sx * hi)
        widen = sx / sy
        block = block.resize((max(1, int(round(block.size[0] * sx))), max(1, int(round(block.size[1] * sy)))), Image.LANCZOS)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = {"left": 0, "right": w - block.size[0]}.get(al, (w - block.size[0]) / 2)
    y = {"top": 0, "bottom": h - block.size[1]}.get(r.get("valign", "middle"), (h - block.size[1]) / 2)
    out.alpha_composite(block, (int(round(max(0, x))), int(round(max(0, y)))))
    cap = font_at(font_path, ref).getbbox("H", anchor="ls")
    return out, {"letter_h": (cap[3] - cap[1]) * size / ref * k2 * sy, "widen": round(widen, 2), "rows": len(lines),
                 "fill": (round(min(1.0, block.size[0] / w), 2), round(min(1.0, block.size[1] / h), 2))}


def render(r: dict, font_path: str, font_at, S: float, canvas_wh: tuple[int, int], base_dir: str):
    """The region's lettering as a page-sized RGBA layer lying on its quad. Returns (layer, info)."""
    quad = load_quad(r["quad"], base_dir)
    if r.get("within"):
        quad = sub_quad(quad, r["within"])
    m = float(r.get("surface_margin", 0.04))
    if m > 0:
        quad = inset(quad, m)
    fw, fh = flat_size(quad)
    if fw < 4 or fh < 4:
        die(f"region {r.get('id')}: its quad is {fw:.0f} x {fh:.0f} px, too small to letter")
    W, H = max(8, int(round(fw * S * SS))), max(8, int(round(fh * S * SS)))
    text = r["text"].upper() if r.get("caps", True) else r["text"]
    fill = parse_color(r.get("fill", "#111"))
    stroke = dict(r["stroke"]) if r.get("stroke") else None
    if stroke:
        stroke["width"] = stroke.get("width", 0) * S * SS
    n_let = sum(1 for c in text if c.strip())
    tall = fh >= 2.2 * fw
    stack = r.get("stack")
    auto = False
    if stack is None and tall and "\n" not in text and not r.get("lines") and n_let <= 12:
        stack, auto = True, True          # a short name on a tall board is stacked, as such boards are lettered
    if stack:
        flat, info = _flat_stack(text.replace("\n", ""), font_path, font_at, W, H, r, fill, stroke)
    else:
        lines = r.get("lines") or text.split("\n")
        if r.get("caps", True):
            lines = [ln.upper() for ln in lines]
        flat, info = _flat_lines(lines, font_path, font_at, W, H, r, fill, stroke)
    # project: premultiplied alpha, or the warp leaves a dark fringe round the letters
    arr = np.asarray(flat).astype(np.float32)
    al = arr[..., 3:4] / 255.0
    pm = np.concatenate([arr[..., :3] * al, arr[..., 3:4]], axis=-1)
    Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), np.float32(quad * S))
    cw, ch = canvas_wh
    warped = cv2.warpPerspective(pm, Hm, (cw, ch), flags=cv2.INTER_AREA if SS > 1 else cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    a2 = warped[..., 3:4]
    rgb = np.where(a2 > 0, warped[..., :3] / np.maximum(a2 / 255.0, 1e-6), 0)
    op = float(r.get("opacity", 1.0))
    layer = Image.fromarray(np.concatenate([np.clip(rgb, 0, 255), np.clip(a2 * op, 0, 255)], axis=-1).astype(np.uint8), "RGBA")
    d = describe(quad)
    info = {**info, "stacked": bool(stack), "auto_stacked": auto, "tall_unstacked": bool(tall and not stack), **d, "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in quad],
            "letter_h": round(info.get("letter_h", 0) / (S * SS), 1)}
    return layer, info


def quad_mask(quad, shape_hw) -> np.ndarray:
    m = np.zeros(shape_hw[:2], np.uint8)
    cv2.fillConvexPoly(m, np.round(np.asarray(quad)).astype(np.int32), 255)
    return m > 0


# ---------------------------------------------------------------- the `quad` command

def cmd_quad(a) -> None:
    img = load_rgb(a.image)
    Hh, Ww = img.shape[:2]
    if a.pts:
        pts = [tuple(float(v) for v in p.split(",")) for p in a.pts.replace(" ", "").split(";") if p]
        if len(pts) != 4:
            die("--pts needs four points: \"x,y;x,y;x,y;x,y\"")
        q = np.asarray(pts, float)
        if not a.as_given:
            q = order_page(q)                  # any order in: clockwise from the top-left out
        if not _convex(q):
            die("--pts do not make a convex four-sided shape" + (" in the order given (top-left, top-right, bottom-right, bottom-left of the text)" if a.as_given else "")
                + ": read the four corners of the surface again")
        if a.as_given and not _clockwise(q):
            die("--pts in the order given run anticlockwise, which would set the text mirrored: "
                "give top-left, top-right, bottom-right, bottom-left of the text")
        how = "the corners given"
    elif a.mask:
        m = np.zeros((Hh, Ww), bool)
        for p in a.mask:
            m |= load_mask(p, (Hh, Ww))
        q = enclosing_quad(m)
        if q is None:
            die("the mask is empty")
        how = "the outline of the masked lettering"
    else:
        die("quad needs --mask (the source lettering) or --pts (four corners read off the surface)")
    if a.turn:
        q = turn(q, a.turn // 90)
    if a.inset:
        q = inset(q, a.inset)
    d = describe(q)
    out = {"quad": [[round(float(x), 1), round(float(y), 1)] for x, y in q], **d, "from": how}
    if a.out:
        write_json(out, a.out)
    names = ["top-left", "top-right", "bottom-right", "bottom-left"]
    print(f"quad from {how}" + (f", turned {a.turn}" if a.turn else "") + (f", inset {a.inset}" if a.inset else "") + (f" -> {a.out}" if a.out else ""))
    for nm, (x, y) in zip(names, q):
        print(f"  {nm:<13} {x:7.1f}, {y:7.1f}")
    print(f"  flat size {d['flat_wh'][0]:.0f} x {d['flat_wh'][1]:.0f} px; the text's baseline runs at {d['baseline_angle']} deg"
          f"; top and bottom edges differ {d['narrowing'][0]:.2f}x in length, left and right {d['narrowing'][1]:.2f}x; opposite sides are {max(d['fan']):.1f} deg off parallel")
    if d["in_perspective"]:
        print("  -> IN PERSPECTIVE: letter this with \"quad\" (level or merely rotated type will look pasted on).")
    elif d["turned"]:
        print("  -> turned but flat: \"quad\" works, and so does plain \"rotate\".")
    else:
        print("  -> level and flat: ordinary lettering is fine here; a quad is not needed.")
    if a.preview:
        x0, y0 = max(0, int(q[:, 0].min() - 60)), max(0, int(q[:, 1].min() - 60))
        x1, y1 = min(Ww, int(q[:, 0].max() + 60)), min(Hh, int(q[:, 1].max() + 60))
        from . import budget
        from .view import save_view
        fit = budget.fit(a, x1 - x0, y1 - y0, float(a.scale), frame=(0, 0))
        sc = fit.scale                                              # the grid and corner names are drawn after this scaling
        sub = cv2.resize(img[y0:y1, x0:x1], None, fx=sc, fy=sc, interpolation=cv2.INTER_LANCZOS4 if sc > 1 else cv2.INTER_AREA)
        im = Image.fromarray(sub).convert("RGBA")
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)
        Hu = unit_h(q)
        tp = lambda u, v: tuple(((cv2.perspectiveTransform(np.float32([[[u, v]]]), Hu)[0][0] - (x0, y0)) * sc).tolist())
        for i in range(0, 9):
            t = i / 8
            edge = i in (0, 8)
            dr.line([tp(t, 0), tp(t, 1)], fill=(255, 0, 160, 255 if edge else 110), width=2 if edge else 1)
            dr.line([tp(0, t), tp(1, t)], fill=(255, 0, 160, 255 if edge else 110), width=2 if edge else 1)
        for nm, (u, v) in zip(("TL", "TR", "BR", "BL"), ((0, 0), (1, 0), (1, 1), (0, 1))):
            px, py = tp(u, v)
            dr.ellipse([px - 5, py - 5, px + 5, py + 5], fill=(0, 120, 255, 255))
            dr.text((px + 7, py - 6), nm, fill=(0, 90, 255, 255))
        a0, a1 = tp(0.5, 0.12), tp(0.5, 0.88)                     # the way the text reads DOWN its own rectangle
        dr.line([a0, a1], fill=(0, 160, 60, 220), width=2)
        dr.ellipse([a1[0] - 5, a1[1] - 5, a1[0] + 5, a1[1] + 5], fill=(0, 160, 60, 255))
        im.alpha_composite(ov)
        save_view(im, a.preview, fit, more="The grid is drawn on the reduced picture and is still exact. For the surface's "
                                           "own detail, look at it with `mt crop IMAGE --box x0,y0,x1,y1`.")
        print(f"  preview {a.preview}: the pink grid must lie ON the surface (its lines along the surface's own edges); "
              f"TL is where the first letter's top-left goes, the green line runs from the text's top to its bottom (dot).")
