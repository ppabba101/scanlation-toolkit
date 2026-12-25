"""Local, model-free pixel work: tone fills, classical inpainting, and hand
painting (lines, polygons, clone-stamp) for repairing art under lettering."""
from __future__ import annotations

import json

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import ground
from .common import (dilate, die, load_mask, load_rgb, parse_box, parse_color,
                     save_rgb)


def _feather(m: np.ndarray, px: float) -> np.ndarray:
    a = m.astype(np.float32)
    if px > 0:
        a = cv2.GaussianBlur(a, (0, 0), px)
        # keep the core fully opaque; only soften the outside edge
        a = np.maximum(a, m.astype(np.float32))
    return a[..., None]


def cmd_fill(a) -> None:
    """Replace masked pixels with the surrounding tone (per connected blob).

    Right for lettering on a flat ground: white balloon paper, a black burst,
    an even grey. Wrong for lettering over drawn art — use `edit` there.
    """
    img = load_rgb(a.image)
    m = load_mask(a.mask, img.shape[:2])
    import cv2 as _cv2
    from .common import warn_blanket
    warn_blanket(_cv2.cvtColor(img, _cv2.COLOR_RGB2GRAY), m,
                 "A flat fill paints the whole of it one tone: any art or outline inside is lost.")
    if a.grow:
        m = dilate(m, a.grow)
    out = img.astype(np.float32)
    n, labels = cv2.connectedComponents(m.astype(np.uint8), connectivity=8)
    rng = np.random.default_rng(7)
    report = []
    within = load_mask(a.within, img.shape[:2]) if a.within else None      # read once, and kept on the wider look too
    for i in range(1, n):
        blob = labels == i
        if a.color == "auto":
            ring = dilate(blob, a.ring) & ~dilate(m, 2)
            if within is not None:
                ring &= within
            if ring.sum() < 8:
                ring = dilate(blob, a.ring * 2) & ~m
                if within is not None and (ring & within).sum() >= 8:
                    ring &= within                       # the tone is still sampled inside the balloon, not from the art beside it
            if not ring.any():
                die("fill --color auto: an area under the mask has no unmasked pixels near it to take a tone from "
                    "(the mask covers everything around it). Give --color, or a smaller mask.")
            px = img[ring].astype(np.float32)
            lum = px.mean(axis=1)
            # the ground is whichever side of the ring is more common; take its median
            med = np.median(lum)
            sel = px[np.abs(lum - med) <= 40] if len(px) else px
            col = np.median(sel if len(sel) else px, axis=0)
            noise_sd = float(np.std((sel if len(sel) else px).mean(axis=1))) if a.grain else 0.0
        else:
            col = np.array(parse_color(a.color), np.float32)
            noise_sd = 0.0
        patch = np.broadcast_to(col, img.shape).astype(np.float32)
        if a.grain and noise_sd > 0:
            patch = patch + rng.normal(0, min(noise_sd, 6.0), img.shape[:2])[..., None]
        alpha = _feather(blob, a.feather)
        out = out * (1 - alpha) + patch * alpha
        if a.color == "auto" and not a.grain:
            out[ground.speckle(img, col, blob, dilate(blob, 50) & ~m & (True if within is None else within))] = np.round(col)
        report.append((int(blob.sum()), tuple(int(v) for v in col)))
    save_rgb(out.clip(0, 255).astype(np.uint8), a.out)
    tones = sorted({c for _, c in report})
    print(f"filled {int(m.sum())} px in {len(report)} blob(s); tones used: {tones[:6]}{' …' if len(tones) > 6 else ''} -> {a.out}")


def cmd_whiten(a) -> None:
    """Clear scan grain from an area that should be clean white: pale grey dots and faint blotches.

    A cleaned scan can keep grain in its white areas (balloons, faces, white clothing), which upscaling sharpens
    into fine grey dots. This removes, inside the box or mask given, every mark that never gets dark and does
    not touch real ink. Drawn lines, lettering and screentone dots are dark at their centre and are left alone.
    Do NOT run it over a pale screentone or a soft grey wash: that is made of exactly such marks."""
    img = load_rgb(a.image)
    h, w = img.shape[:2]
    if a.mask:
        region = load_mask(a.mask, (h, w))
    elif a.box:
        x0, y0, x1, y1 = parse_box(a.box, (h, w))
        region = np.zeros((h, w), bool)
        region[y0:y1, x0:x1] = True
    else:
        die("whiten needs --box x0,y0,x1,y1 or --mask FILE: name the white area, never the whole page")
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    k = (h / 1170.0) ** 2
    # Per pixel, not per mark: the pale dots sit in a pale haze that joins them to each other and to the nearest
    # drawn line, so as connected marks they count as "part of the ink" and nothing goes (an area
    # that is 18% grey stays 18% grey). Instead: real ink is what gets dark; everything paler than `pale` that
    # is further than a stroke's soft edge from real ink is grain.
    ink = g < a.pale
    if a.speck:                                         # tiny dark specks standing alone are grain too, not ink
        n, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
        tiny = stats[:, cv2.CC_STAT_AREA] <= int(a.speck * k)
        tiny[0] = False
        ink = ink & ~tiny[lab]
    edge = dilate(ink, max(1.0, a.edge * (h / 1170.0)))
    kill = region & ~edge & (g < 250)
    out = img.copy()
    out[kill] = 255
    Image.fromarray(out).save(a.out)
    share = float(kill.sum()) / max(int(region.sum()), 1)
    print(f"whitened {int(kill.sum())} px of pale marks, {share:.1%} of the area -> {a.out}")
    if share > 0.25:
        print("  WARNING: over a quarter of the area changed. If a pale tone was there, it is gone: compare with the source.")


def cmd_deyellow(a) -> None:
    """Remove an uneven yellow or cream cast from the PAPER of a colour page.

    A cleaned colour scan is made neutral against one white for the whole page, but old paper is yellower toward
    one edge, so a page can be white on its left and yellow down its right. This fits a smooth surface, one per
    colour channel, to the areas that are plainly paper (bright, and no more coloured than yellowing makes
    paper) and divides it out, so paper is white everywhere and the inks keep their colour.
    Story pages only. NOT covers, title pages or anything with a cream, tan or pale tinted background: that
    background is print, and this would bleach it. It refuses when too little paper shows."""
    img = load_rgb(a.image)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = parse_box(a.box, (h, w)) if a.box else (0, 0, w, h)
    f = img[y0:y1, x0:x1].astype(np.float32)
    lum = f.mean(2)
    top = lum >= np.percentile(lum, 97)
    wref = np.array([np.median(f[..., c][top]) for c in range(3)], np.float32)
    n = f / np.maximum(wref, 1.0)
    r, g, b = n[..., 0], n[..., 1], n[..., 2]
    cand = (r > 0.90) & (g > 0.88) & (b > 0.76) & (r < 1.08) & (np.abs(r - g) < 0.05) & (b <= r + 0.03)
    hh, ww = f.shape[:2]
    # A story page is about half bare paper (0.45 to 0.51 on the pages this was built on); a cover or full-bleed
    # picture shows a fifth or less, and what looks like paper there is mostly a pale printed background.
    if float(cand.mean()) < 0.35:
        die(f"only {cand.mean():.0%} of this area is bare paper: that is a cover, a full-bleed picture or a tinted page, and its pale areas are print. Left alone.")
    if hh < 150 or ww < 150:
        die(f"the area is {ww}x{hh} px: too small to measure a paper cast across it (it needs about 150 px each way). Use a larger --box.")
    grid = max(40, int(round(60 * h / 1400.0)))
    ny, nx = max(6, hh // grid), max(6, ww // grid)     # at least 36 cells: the surface fitted below needs 24 that agree
    ys, xs = np.linspace(0, hh, ny + 1).astype(int), np.linspace(0, ww, nx + 1).astype(int)
    val = np.full((ny, nx, 3), np.nan, np.float32)
    for i in range(ny):
        for j in range(nx):
            c = cand[ys[i]:ys[i + 1], xs[j]:xs[j + 1]]
            if c.mean() >= 0.20:
                val[i, j] = np.median(n[ys[i]:ys[i + 1], xs[j]:xs[j + 1]][c], axis=0)
    ok = ~np.isnan(val[..., 0])
    if ok.sum() < max(20, 0.10 * ok.size) or ok.any(1).sum() < 0.6 * ny or ok.any(0).sum() < 0.6 * nx:
        die("too little bare paper shows across this area to measure its cast (a cover, a full-bleed picture or a tinted page): left alone")
    cy = ((ys[:-1] + ys[1:]) / 2.0 / hh * 2 - 1)[:, None].repeat(nx, 1)
    cx = ((xs[:-1] + xs[1:]) / 2.0 / ww * 2 - 1)[None, :].repeat(ny, 0)

    def basis(x, y):
        return np.stack([x ** i * y ** j for i in range(3) for j in range(3 - i)], axis=-1)

    A, V = basis(cx[ok].astype(np.float64), cy[ok].astype(np.float64)), val[ok].astype(np.float64)
    keep = np.ones(len(V), bool)
    for _ in range(6):
        if keep.sum() < A.shape[1] * 4:
            die("too few paper areas agree on a cast: left alone")
        coef, *_ = np.linalg.lstsq(A[keep], V[keep], rcond=None)
        new_keep = ((V - A @ coef) > -0.035).all(1)     # below the surface in any channel: a pale printed tint, not paper
        if (new_keep == keep).all():
            break
        keep = new_keep
    yy, xx = np.meshgrid(np.linspace(-1, 1, hh), np.linspace(-1, 1, ww), indexing="ij")
    surf = np.clip((basis(xx.ravel(), yy.ravel()) @ coef).reshape(hh, ww, 3), 0.70, 1.10)
    fixed = np.clip(f / (surf * np.maximum(wref, 1.0)) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    out = img.copy()
    out[y0:y1, x0:x1] = fixed
    Image.fromarray(out).save(a.out)
    rng = [float(surf[..., c].max() - surf[..., c].min()) for c in range(3)]
    print(f"paper cast across the area: red {rng[0]:.0%}, green {rng[1]:.0%}, blue {rng[2]:.0%} "
          f"(blue is the yellow); paper found in {ok.mean():.0%} of it -> {a.out}")
    if max(rng) < 0.02:
        print("  NOTE: under 2% in every channel: the paper was already even; nothing visible changed.")
    print("  Look at the result beside the source: paper white all over, every ink the same colour as before.")


def cmd_inpaint(a) -> None:
    """Classical (OpenCV) inpainting: good for thin strokes over smooth tone or
    sparse lines; it smears on screentone and anything structured."""
    img = load_rgb(a.image)
    m = load_mask(a.mask, img.shape[:2])
    if a.grow:
        m = dilate(m, a.grow)
    method = cv2.INPAINT_TELEA if a.method == "telea" else cv2.INPAINT_NS
    out = cv2.inpaint(img, m.astype(np.uint8) * 255, a.radius, method)
    save_rgb(out, a.out)
    print(f"inpainted {int(m.sum())} px ({a.method}, r={a.radius}) -> {a.out}")


def cmd_paint(a) -> None:
    """Apply a list of hand-painting operations from a JSON file.

    [{"op":"line","pts":[[x,y],[x,y],...],"width":2,"color":"#111"},
     {"op":"poly","pts":[...],"fill":"#fff","outline":"#000","width":1},
     {"op":"ellipse","box":[x0,y0,x1,y1],"fill":"#000"},
     {"op":"clone","src":[x0,y0,x1,y1],"dst":[x,y],"mask":"optional.png","feather":1.5},
     {"op":"restore","from":"source.png","mask":"m.png"}]

    Lines are drawn 4x supersampled so they anti-alias like scanned ink.
    `clone` copies a rectangle of the page elsewhere (screentone, hatching).
    `restore` copies pixels back from another same-size image under a mask.
    """
    img = load_rgb(a.image)
    with open(a.ops) as f:
        ops = json.load(f)
    h, w = img.shape[:2]
    S = 4
    ops = list(ops)
    k = 0
    while k < len(ops):                                 # by index: a poly's outline is put in right after it (see below)
        op = ops[k]
        k += 1
        kind = op["op"]
        if kind in ("line", "poly", "ellipse"):
            layer = Image.new("L", (w * S, h * S), 0)
            d = ImageDraw.Draw(layer)
            col = parse_color(op.get("color", op.get("fill", "#000")))
            if kind == "line":
                pts = [(x * S, y * S) for x, y in op["pts"]]
                wd = max(1, int(round(op.get("width", 1.5) * S)))
                d.line(pts, fill=255, width=wd, joint="curve")
                if op.get("round", True):
                    for x, y in pts:
                        d.ellipse([x - wd / 2, y - wd / 2, x + wd / 2, y + wd / 2], fill=255)
            elif kind == "poly":
                d.polygon([(x * S, y * S) for x, y in op["pts"]], fill=255)
            else:
                x0, y0, x1, y1 = op["box"]
                d.ellipse([x0 * S, y0 * S, x1 * S, y1 * S], fill=255)
            alpha = np.array(layer.resize((w, h), Image.LANCZOS), np.float32)[..., None] / 255.0
            alpha *= float(op.get("opacity", 1.0))
            img = (img * (1 - alpha) + np.array(col, np.float32) * alpha).clip(0, 255).astype(np.uint8)
            if kind == "poly" and op.get("outline"):
                # drawn next, not after every later operation (appended to the end it went over whatever followed)
                ops.insert(k, {"op": "line", "pts": op["pts"] + [op["pts"][0]], "width": op.get("width", 1.5),
                               "color": op["outline"]})
        elif kind == "clone":
            x0, y0, x1, y1 = op["src"]
            dx, dy = op["dst"]
            if min(x0, y0, dx, dy) < 0 or x1 <= x0 or y1 <= y0 or x1 > w or y1 > h or dx >= w or dy >= h:
                die(f"clone: src {op['src']} must be a box inside the {w}x{h} page and dst {op['dst']} a point on it")
            patch = img[y0:y1, x0:x1].copy()
            ph, pw = patch.shape[:2]
            region = np.zeros((h, w), bool)
            region[dy:dy + ph, dx:dx + pw] = True
            if op.get("mask"):
                region &= load_mask(op["mask"], (h, w))
            alpha = cv2.GaussianBlur(region.astype(np.float32), (0, 0), op.get("feather", 1.0))[..., None] if op.get("feather", 1.0) > 0 else region.astype(np.float32)[..., None]
            src_full = img.copy()
            src_full[dy:dy + ph, dx:dx + pw] = patch[: h - dy, : w - dx]
            img = (img * (1 - alpha) + src_full * alpha).clip(0, 255).astype(np.uint8)
        elif kind == "restore":
            other = load_rgb(op["from"])
            if other.shape != img.shape:
                die("restore: source image size differs from the page")
            m = load_mask(op["mask"], (h, w))
            img[m] = other[m]
        else:
            die(f"unknown paint op {kind!r}")
    save_rgb(img, a.out)
    print(f"applied {len(ops)} paint op(s) -> {a.out}")
