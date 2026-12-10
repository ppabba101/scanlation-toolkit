"""Looking tools: the agent's eyes. Every view carries page-pixel rulers so
coordinates read off a view can be typed straight back into other commands."""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .common import load_mask, load_rgb, parse_box, save_rgb, tint

TINTS = [(255, 40, 40), (40, 120, 255), (30, 180, 60), (230, 140, 0), (170, 60, 220)]


def _font(size: int = 11):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _nice_tick(span_px: int, scale: float) -> int:
    # aim for a label roughly every 45 screen pixels
    for t in (5, 10, 20, 25, 50, 100, 200):
        if t * scale >= 45:
            return t
    return 200


def ruler_view(sub: np.ndarray, x0: int, y0: int, scale: float, tick: int | None, lines: bool) -> Image.Image:
    """Upscale `sub` (page region starting at x0,y0) and frame it with rulers."""
    h, w = sub.shape[:2]
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    up = cv2.resize(sub, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))), interpolation=interp)
    tick = tick or _nice_tick(max(w, h), scale)
    ml, mt = 40, 18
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


def cmd_grid(a) -> None:
    img = load_rgb(a.image)
    drawn = 0
    if getattr(a, "boxes", None):
        # Every box of an inventory.json / regions.json / job.json drawn on the page with its id, so
        # whoever wrote the boxes can SEE them before a tool acts on them unchecked: red for what
        # will be lettered, blue for effects left as drawn, grey for anything marked leave or skip.
        import json
        data = json.load(open(a.boxes))
        items = data.get("items") or data.get("regions") or [] if isinstance(data, dict) else data
        img = img.copy()
        import os
        base = os.path.dirname(os.path.abspath(a.boxes))

        def box_of(it):
            """A region's box; for a job.json region, which has a shape instead, the box round that shape."""
            b = it.get("box")
            if b and len(b) == 4:
                return b
            sh = it.get("shape") if isinstance(it.get("shape"), dict) else {}
            for k in ("box", "ellipse"):
                if sh.get(k) and len(sh[k]) == 4:
                    return sh[k]
            if sh.get("poly"):
                xs, ys = [p[0] for p in sh["poly"]], [p[1] for p in sh["poly"]]
                return [min(xs), min(ys), max(xs), max(ys)]
            if sh.get("mask"):
                mp = sh["mask"] if os.path.isabs(sh["mask"]) else os.path.join(base, sh["mask"])
                if os.path.isfile(mp):
                    my, mx = np.nonzero(load_mask(mp, img.shape[:2]))
                    if len(mx):
                        return [int(mx.min()), int(my.min()), int(mx.max()) + 1, int(my.max()) + 1]
            return None

        for it in items:
            b = box_of(it) if isinstance(it, dict) else None
            if not b or len(b) != 4:
                continue
            kind = str(it.get("kind", "")).lower()
            col = (40, 90, 230) if "effect" in kind or "sfx" in kind else (130, 130, 130) if kind in ("leave", "skip") or it.get("skip") else (225, 30, 30)
            x0, y0, x1, y1 = (int(round(v)) for v in b)
            cv2.rectangle(img, (x0, y0), (x1, y1), col, 1)
            label = str(it.get("id", "?"))
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.4, 1)
            ty = y0 - 3 if y0 - th - 4 >= 0 else y1 + th + 3
            cv2.rectangle(img, (x0, ty - th - 2), (x0 + tw + 3, ty + 2), (255, 255, 255), -1)
            cv2.putText(img, label, (x0 + 1, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.4, col, 1, cv2.LINE_AA)
            drawn += 1
    view = ruler_view(img, 0, 0, a.scale, a.step, True)
    view.save(a.out)
    print(f"{a.out}: page {img.shape[1]}x{img.shape[0]}, grid every {a.step}px, shown at {a.scale}x"
          + (f"; {drawn} box(es) drawn (red = to be lettered, blue = effect left as drawn, grey = leave)" if getattr(a, "boxes", None) else ""))


def cmd_crop(a) -> None:
    img = load_rgb(a.image)
    x0, y0, x1, y1 = parse_box(a.box, img.shape)
    for i, mpath in enumerate(a.mask or []):
        img = tint(img, load_mask(mpath, img.shape[:2]), TINTS[i % len(TINTS)], a.alpha)
    scale = a.scale or max(1.0, min(6.0, round(900 / max(x1 - x0, y1 - y0), 1)))
    view = ruler_view(img[y0:y1, x0:x1], x0, y0, scale, a.tick, a.lines)
    view.save(a.out)
    print(f"{a.out}: box {x0},{y0},{x1},{y1} at {scale}x" + (f", {len(a.mask)} mask(s) tinted" if a.mask else ""))


def cmd_sheet(a) -> None:
    """Side-by-side comparison of two or more same-size pages (or one box of them)."""
    ims = [load_rgb(p) for p in a.images]
    if a.box:
        x0, y0, x1, y1 = parse_box(a.box, ims[0].shape)
    else:
        x0, y0, x1, y1 = 0, 0, ims[0].shape[1], ims[0].shape[0]
    panels = []
    for im in ims:
        if im.shape != ims[0].shape:
            im = cv2.resize(im, (ims[0].shape[1], ims[0].shape[0]), interpolation=cv2.INTER_AREA)
        panels.append(np.array(ruler_view(im[y0:y1, x0:x1], x0, y0, a.scale, a.tick, False)))
    gap = np.full((panels[0].shape[0], 8, 3), 255, np.uint8)
    row = panels[0]
    for p in panels[1:]:
        row = np.concatenate([row, gap, p], axis=1)
    save_rgb(row, a.out)
    print(f"{a.out}: {len(ims)} panels, box {x0},{y0},{x1},{y1} at {a.scale}x")
