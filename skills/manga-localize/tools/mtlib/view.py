"""Looking tools: the agent's eyes. Every view carries page-pixel rulers so
coordinates read off a view can be typed straight back into other commands.

Every view is fitted to the view budget (mtlib/budget.py) before anything is drawn on it, so ruler
numbers and labels are at their full size in the picture the model receives, and every command
prints the size and scale of what it wrote."""
from __future__ import annotations

import json
import os

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import budget
from .common import _atomic, load_mask, load_rgb, parse_box, tint

TINTS = [(255, 40, 40), (40, 120, 255), (30, 180, 60), (230, 140, 0), (170, 60, 220)]
RULER_LEFT, RULER_TOP = 40, 18          # where the picture starts inside a ruler view
LABEL_GAP = 36                          # ruler numbers closer together than this (view px) run into each other


def _font(size: int = 11):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _nice_tick(scale: float, at_least: int = 0) -> int:
    # aim for a label roughly every 45 screen pixels
    ticks = (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000)
    for t in ticks:
        if t >= at_least and t * scale >= 45:
            return t
    return ticks[-1]


def ruler_view(sub: np.ndarray, x0: int, y0: int, scale: float, tick: int | None, lines: bool) -> Image.Image:
    """Scale `sub` (page region starting at x0,y0) and frame it with rulers. The rulers are drawn after the
    scaling, so their numbers are the same size whatever the scale; the numbers are page pixels."""
    h, w = sub.shape[:2]
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    up = cv2.resize(sub, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))), interpolation=interp)
    tick = tick or _nice_tick(scale)
    ml, mt = RULER_LEFT, RULER_TOP
    canvas = Image.new("RGB", (up.shape[1] + ml + 2, up.shape[0] + mt + 2), (255, 255, 255))
    canvas.paste(Image.fromarray(up), (ml, mt))
    d = ImageDraw.Draw(canvas, "RGBA")
    f = _font(11)
    first_x = ((x0 + tick - 1) // tick) * tick
    for px in range(first_x, x0 + w + 1, tick):
        sx = ml + (px - x0) * scale
        d.line([(sx, mt - 5), (sx, mt)], fill=(0, 0, 0, 255))
        d.text((sx + 2, 1), str(px), fill=(0, 0, 160, 255), font=f)
        if lines:
            d.line([(sx, mt), (sx, canvas.size[1])], fill=(0, 120, 255, 70))
    first_y = ((y0 + tick - 1) // tick) * tick
    for py in range(first_y, y0 + h + 1, tick):
        sy = mt + (py - y0) * scale
        d.line([(ml - 5, sy), (ml, sy)], fill=(0, 0, 0, 255))
        d.text((2, sy - 6), str(py), fill=(0, 0, 160, 255), font=f)
        if lines:
            d.line([(ml, sy), (canvas.size[0], sy)], fill=(0, 120, 255, 70))
    return canvas


def save_view(view, path: str, f: budget.Fit, more: str | None = None) -> None:
    """Write a view and print its size, its scale against the page and, when the budget made it smaller than was
    asked for, that it did and how to see more. Every picture written for looking at goes through here."""
    im = view if isinstance(view, Image.Image) else Image.fromarray(np.ascontiguousarray(view))
    im = im.convert("RGB")
    _atomic(path, lambda tmp: im.save(tmp))
    for line in budget.lines(path, im.size, f, more):
        print(line)
    if not (f.budget.unlimited or f.budget.allows(*im.size)):
        print(f"  WARNING: this view is {im.size[0]}x{im.size[1]} px, over the view budget {f.budget.text}: a model may "
              f"receive it reduced, with its labels smaller than drawn.")


def region_box(it: dict, base: str, page_shape) -> list | None:
    """A region's box; for a job.json region, which has a shape instead, the box round that shape."""
    b = it.get("box")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        return list(b)
    sh = it.get("shape") if isinstance(it.get("shape"), dict) else {}
    for k in ("box", "ellipse"):
        if sh.get(k) and len(sh[k]) == 4:
            return list(sh[k])
    if sh.get("poly"):
        xs, ys = [p[0] for p in sh["poly"]], [p[1] for p in sh["poly"]]
        return [min(xs), min(ys), max(xs), max(ys)]
    if sh.get("mask"):
        mp = sh["mask"] if os.path.isabs(sh["mask"]) else os.path.join(base, sh["mask"])
        if os.path.isfile(mp):
            my, mx = np.nonzero(load_mask(mp, page_shape[:2]))
            if len(mx):
                return [int(mx.min()), int(my.min()), int(mx.max()) + 1, int(my.max()) + 1]
    return None


def _draw_boxes(view: Image.Image, path: str, page_shape, scale: float) -> tuple[int, int]:
    """Every box of an inventory.json / regions.json / job.json drawn on the view with its id, so whoever wrote
    the boxes can SEE them before a tool acts on them unchecked: red for what will be lettered, blue for sound
    effects (an inventory lists them apart, under `effects`), green for each part of an effect drawn in pieces,
    grey for anything marked leave or skip. Drawn on the scaled view, so the ids are full size. Returns how many
    boxes and how many parts were drawn."""
    data = json.load(open(path))
    items = [(it, False) for it in (data.get("items") or data.get("regions") or [] if isinstance(data, dict) else data)]
    if isinstance(data, dict):                                  # sound effects are not in the `regions` list
        items += [(it, True) for k, v in data.items() if isinstance(v, list) and ("effect" in k.lower() or "sfx" in k.lower()) for it in v]
    base = os.path.dirname(os.path.abspath(path))
    d = ImageDraw.Draw(view)
    f = _font(11)

    def draw(b, label, col, inside=False) -> None:
        x0, y0, x1, y1 = (v * scale for v in b)
        x0, x1, y0, y1 = RULER_LEFT + x0, RULER_LEFT + x1, RULER_TOP + y0, RULER_TOP + y1
        d.rectangle([x0, y0, x1, y1], outline=col, width=1)
        l, t, r, btm = d.textbbox((0, 0), label, font=f)
        tw, th = r - l, btm - t
        ty = y0 + 2 if inside else y0 - th - 4 if y0 - th - 4 >= RULER_TOP else y1 + 2
        d.rectangle([x0, ty, x0 + tw + 4, ty + th + 3], fill=(255, 255, 255))
        d.text((x0 + 2 - l, ty + 1 - t), label, fill=col, font=f)

    def usable(b) -> bool:
        return isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in b)

    drawn = parts = 0
    for it, effect in items:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("kind", "")).lower()
        effect = effect or "effect" in kind or "sfx" in kind
        for n, part in enumerate(it.get("parts") if isinstance(it.get("parts"), list) else [], 1):
            if isinstance(part, dict) and usable(part.get("box")):     # its id inside it: the effect's own id sits above the same corner
                draw(part["box"], str(part.get("id") or f"{it.get('id', '?')}.{n}"), (20, 150, 70), inside=True)
                parts += 1
        b = region_box(it, base, page_shape)                    # after its parts, so an edge they share shows the whole effect's
        if usable(b):
            col = (130, 130, 130) if kind in ("leave", "skip") or it.get("skip") else (40, 90, 230) if effect else (225, 30, 30)
            draw(b, str(it.get("id", "?")), col)
            drawn += 1
    return drawn, parts


def cmd_grid(a) -> None:
    img = load_rgb(a.image)
    h, w = img.shape[:2]
    f = budget.fit(a, w, h, a.scale)
    step = a.step if a.step * f.scale >= LABEL_GAP else _nice_tick(f.scale, a.step)
    view = ruler_view(img, 0, 0, f.scale, step, True)
    drawn, parts = _draw_boxes(view, a.boxes, img.shape, f.scale) if getattr(a, "boxes", None) else (0, 0)
    print(f"{a.out}: page {w}x{h}, grid every {step}px"
          + (f" (asked for {a.step}: its numbers would run together at this scale)" if step != a.step else "")
          + f", shown at {budget.scale_text(f.scale)}"
          + (f"; {drawn} box(es) drawn" + (f" and {parts} part(s) of effects" if parts else "")
             + " (red = to be lettered, blue = sound effect, green = one part of an effect, grey = leave)" if getattr(a, "boxes", None) else ""))
    save_view(view, a.out, f)


TURN_MARGIN = 18                        # white border of a turned view, where the corner coordinates are written


def turned_view(img: np.ndarray, box, angle: float, scale: float) -> tuple[Image.Image, list]:
    """The box turned `angle` degrees clockwise about its centre, so lettering drawn at that angle counter-clockwise
    (the angle a region's "rotate" would set it at) reads level. The picture is the upright rectangle that holds the
    turned box, so the page around the box fills its corners; the box is outlined and each of its corners is
    labelled with its page coordinates. Returns the view and where the four corners landed in it."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    rad = np.deg2rad(angle)
    c, s = abs(np.cos(rad)), abs(np.sin(rad))
    cw, ch = w * c + h * s, w * s + h * c                       # the turned box's own bounding rectangle, page px
    centre = ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    def matrix(k: float):
        m = cv2.getRotationMatrix2D(centre, -angle, k)          # OpenCV counts counter-clockwise as positive
        m[0, 2] += cw * k / 2 - centre[0]
        m[1, 2] += ch * k / 2 - centre[1]
        return m

    k = max(scale, 1.0)                                         # turn at full detail, reduce afterwards
    size = (max(1, int(round(cw * k))), max(1, int(round(ch * k))))
    out = cv2.warpAffine(img, matrix(k), size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(225, 225, 225))
    if scale < 1:
        out = cv2.resize(out, (max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))), interpolation=cv2.INTER_AREA)
    mg = TURN_MARGIN
    canvas = Image.new("RGB", (out.shape[1] + 2 * mg, out.shape[0] + 2 * mg), (255, 255, 255))
    canvas.paste(Image.fromarray(out), (mg, mg))
    m = matrix(scale)
    corners = [(float(m[0, 0] * px + m[0, 1] * py + m[0, 2]) + mg, float(m[1, 0] * px + m[1, 1] * py + m[1, 2]) + mg)
               for px, py in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    d = ImageDraw.Draw(canvas)
    d.line(corners + corners[:1], fill=(0, 90, 220), width=1)
    f = _font(11)
    for (vx, vy), (px, py) in zip(corners, ((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
        label = f"{px},{py}"
        tw = d.textlength(label, font=f)
        tx = min(max(2, vx - tw / 2), canvas.size[0] - tw - 2)
        ty = min(max(1, vy - 14 if vy < canvas.size[1] / 2 else vy + 2), canvas.size[1] - 14)
        d.text((tx, ty), label, fill=(0, 0, 160), font=f, stroke_width=2, stroke_fill=(255, 255, 255))
    return canvas, corners


def cmd_crop(a) -> None:
    img = load_rgb(a.image)
    x0, y0, x1, y1 = parse_box(a.box, img.shape)
    for i, mpath in enumerate(a.mask or []):
        img = tint(img, load_mask(mpath, img.shape[:2]), TINTS[i % len(TINTS)], a.alpha)
    turn = float(getattr(a, "rotate", 0) or 0) % 360
    if turn:
        rad = np.deg2rad(turn)
        cw = (x1 - x0) * abs(np.cos(rad)) + (y1 - y0) * abs(np.sin(rad))
        ch = (x1 - x0) * abs(np.sin(rad)) + (y1 - y0) * abs(np.cos(rad))
        want = a.scale or max(1.0, min(6.0, round(900 / max(cw, ch), 1)))
        f = budget.fit(a, cw, ch, want, frame=(2 * TURN_MARGIN, 2 * TURN_MARGIN))
        view, _ = turned_view(img, (x0, y0, x1, y1), turn, f.scale)
        print(f"{a.out}: box {x0},{y0},{x1},{y1} turned {turn:g} degrees clockwise at {budget.scale_text(f.scale)}"
              + (f", {len(a.mask)} mask(s) tinted" if a.mask else "")
              + f": lettering that climbs {turn:g} degrees counter-clockwise on the page (a region's \"rotate\": {turn:g}) reads level here")
        save_view(view, a.out, f)
        print("  A turned view has no rulers" + (" (--tick and --lines are ignored)" if a.tick or a.lines else "")
              + ": the blue outline is the box and its corners are labelled in page pixels; grey is off the page. "
                "Read the lettering here, and take coordinates from the same crop without --rotate.")
        return
    want = a.scale or max(1.0, min(6.0, round(900 / max(x1 - x0, y1 - y0), 1)))
    f = budget.fit(a, x1 - x0, y1 - y0, want)
    view = ruler_view(img[y0:y1, x0:x1], x0, y0, f.scale, a.tick, a.lines)
    print(f"{a.out}: box {x0},{y0},{x1},{y1} at {budget.scale_text(f.scale)}" + (f", {len(a.mask)} mask(s) tinted" if a.mask else ""))
    save_view(view, a.out, f)


def cmd_sheet(a) -> None:
    """Side-by-side comparison of two or more same-size pages (or one box of them)."""
    ims = [load_rgb(p) for p in a.images]
    if a.box:
        x0, y0, x1, y1 = parse_box(a.box, ims[0].shape)
    else:
        x0, y0, x1, y1 = 0, 0, ims[0].shape[1], ims[0].shape[0]
    gap_px = 8
    f = budget.fit(a, x1 - x0, y1 - y0, a.scale, across=len(ims), gap=gap_px)
    panels = []
    for im in ims:
        if im.shape != ims[0].shape:
            im = cv2.resize(im, (ims[0].shape[1], ims[0].shape[0]), interpolation=cv2.INTER_AREA)
        panels.append(np.array(ruler_view(im[y0:y1, x0:x1], x0, y0, f.scale, a.tick, False)))
    gap = np.full((panels[0].shape[0], gap_px, 3), 255, np.uint8)
    row = panels[0]
    for p in panels[1:]:
        row = np.concatenate([row, gap, p], axis=1)
    print(f"{a.out}: {len(ims)} panels, box {x0},{y0},{x1},{y1} at {budget.scale_text(f.scale)}")
    at = max(1.0, f.want)                 # the hint names a crop at the scale asked for, and never at less than 1x
    side = int(f.budget.square_at_full_size() / at) if not f.budget.unlimited else 0
    save_view(row, a.out, f, more=f"All {len(ims)} panels share one picture. To see more, give a smaller --box "
                                   f"(each panel then shows more of it), or compare fewer pages; for one area up close, "
                                   f"`mt crop` each page with the same --box (up to about {side}x{side} page px at {budget.scale_text(at)}).")
