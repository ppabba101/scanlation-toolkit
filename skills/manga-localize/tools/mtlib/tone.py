"""Letters that the artist filled with dot tone or hatching inside a drawn outline. One flat grey in their place looks pasted on, so the English is filled
with the same print, sewn together from small pieces of the letters it replaces."""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image


def body(source: np.ndarray, page: np.ndarray, like: np.ndarray):
    """(the inside of the old letters without their outline, outline width, outline colour), or None. The letters are what erasing changed."""
    g = cv2.cvtColor(source, cv2.COLOR_RGB2GRAY).astype(np.float32)
    round_ = cv2.dilate((like > 0).astype(np.uint8), np.ones((21, 21), np.uint8)) > 0       # `like` may hold only the outline: the dots inside belong to it
    d = (np.abs(source.astype(np.float32) - page.astype(np.float32)).sum(2) > 90) & round_
    if d.sum() < 400:
        return None
    k = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))
    whole = cv2.morphologyEx(d.astype(np.uint8), cv2.MORPH_CLOSE, k(7))                   # dots and the paper between them, one shape
    whole = cv2.morphologyEx(whole, cv2.MORPH_OPEN, k(3))
    deep = cv2.distanceTransform(whole, cv2.DIST_L2, 5)
    if deep.max() < 5:
        return None                                                                       # strokes too thin to hold a pattern
    rim = [float(np.median(g[(deep > a) & (deep <= a + 1)])) if ((deep > a) & (deep <= a + 1)).sum() > 30 else 255.0 for a in range(8)]
    inner = float(np.mean(g[deep > min(5.0, deep.max() * 0.6)]))
    wide = next((i for i in range(1, 8) if rim[i] > (min(rim[:3]) + inner) / 2), 0) if min(rim[:3]) < inner - 45 else 0
    inside = deep > wide + 1.0
    if inside.sum() < 300:
        return None
    edge = (deep > 0.5) & (deep <= max(wide, 1)) & (g < min(rim[:3]) + 25)
    return inside, wide, (tuple(int(v) for v in np.median(source[edge], axis=0)) if wide and edge.sum() > 20 else None)


def toned(source: np.ndarray, inside: np.ndarray) -> bool:
    """Is the inside a fine pattern of light and dark, and not one even tone (grain and paper counted as even)?"""
    g = cv2.cvtColor(source, cv2.COLOR_RGB2GRAY).astype(np.float32)
    v = g[inside]
    dark, light = np.percentile(v, 12), np.percentile(v, 88)
    if light - dark < 70:
        return False
    part = float((v < (dark + light) / 2).mean())
    if not 0.12 < part < 0.88:
        return False
    dark_ = ((g < (dark + light) / 2) & inside).astype(np.uint8)
    thick = float(np.percentile(cv2.distanceTransform(dark_, cv2.DIST_L2, 3)[dark_ > 0], 99))
    w = inside.astype(np.float32)
    even = cv2.GaussianBlur(g * w, (0, 0), 2) / np.maximum(cv2.GaussianBlur(w, (0, 0), 2), 1e-3)
    # A print evens out from a step away and has no thick spots. Pen lettering with paper between its strokes does neither: measured on eleven signs,
    # printed ones 0.29 to 0.31 and 1.9 px, pen and brush 0.37 to 0.58 and 2.3 px or more.
    return thick <= 2.1 and float(np.std(even[inside])) < 0.35 * float(np.std(v))


def sewn(source: np.ndarray, inside: np.ndarray, want: np.ndarray, seed: int = 7):
    """The pattern of `inside` over the box of `want` (H x W x 3, valid inside that box), or None. Pieces are chosen to agree with what already lies beside them."""
    H, W = inside.shape
    ys, xs = np.nonzero(want)
    if not len(ys):
        return None
    g = cv2.cvtColor(source, cv2.COLOR_RGB2GRAY).astype(np.float32)
    even = cv2.GaussianBlur(g, (0, 0), 2.5)                                               # a bit of outline or a gap between two strokes stands out here, a dot does not
    mid = float(np.median(even[inside]))
    away = np.abs(even - mid)
    tries = []
    for b in (18, 14, 11, 8):
        fits = cv2.erode(inside.astype(np.uint8), np.ones((b, b), np.uint8), anchor=(0, 0), borderValue=0)
        P = np.argwhere(fits > 0)
        if len(P) >= 60:
            tries.append((b, P, cv2.dilate(away, np.ones((b, b), np.uint8), anchor=(0, 0))[P[:, 0], P[:, 1]]))    # with the worst spot of each piece
    if not tries:
        return None
    b, P = next(((b, P[off < most]) for most in (14, 20, 26) for b, P, off in tries if (off < most).sum() >= 60),       # clean before large
                (tries[-1][0], tries[-1][1][np.argsort(tries[-1][2])[:60]]))
    rng = np.random.default_rng(seed)
    P = P[rng.permutation(len(P))[:1500]]
    src = source.astype(np.float32)
    lib = np.stack([src[y:y + b, x:x + b] for y, x in P])
    lap = max(3, b // 3)
    step = b - lap
    y0, x0 = int(ys.min()), int(xs.min())
    h, w = int(ys.max()) + 1 - y0, int(xs.max()) + 1 - x0
    ny, nx = -(-(h - lap) // step) if h > lap else 1, -(-(w - lap) // step) if w > lap else 1
    out = np.zeros((ny * step + lap, nx * step + lap, 3), np.float32)
    near = cv2.dilate(want[y0:y0 + h, x0:x0 + w].astype(np.uint8), np.ones((3, 3), np.uint8))
    for i in range(ny):
        for j in range(nx):
            y, x = i * step, j * step
            if not near[y:y + b, x:x + b].any():
                pick = lib[rng.integers(len(lib))]
            else:
                cost = np.zeros(len(lib), np.float32)
                if i:
                    cost += np.square(lib[:, :lap] - out[y:y + lap, x:x + b]).sum((1, 2, 3))
                if j:
                    cost += np.square(lib[:, :, :lap] - out[y:y + b, x:x + lap]).sum((1, 2, 3))
                best = np.argpartition(cost, min(4, len(lib) - 1))[:4]
                pick = lib[best[rng.integers(len(best))]]
            m = np.ones((b, b), bool)                                                     # cut along the seam where the two pieces differ least
            if i:
                m &= _seam(np.square(pick[:lap] - out[y:y + lap, x:x + b]).sum(2).T, b).T
            if j:
                m &= _seam(np.square(pick[:, :lap] - out[y:y + b, x:x + lap]).sum(2), b)
            out[y:y + b, x:x + b][m] = pick[m]
    field = np.zeros((H, W, 3), np.float32)
    field[y0:y0 + h, x0:x0 + w] = out[:h, :w]
    return field


def filled(layer: Image.Image, field: np.ndarray, fill, stroke) -> Image.Image:
    """The letters with the pattern in place of their flat fill; an outline in another colour stays as it is, and the soft edge between the two too."""
    a = np.array(layer)
    if field.shape[:2] != a.shape[:2]:
        field = cv2.resize(field, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_NEAREST)
    on = a[..., 3] > 0
    c = a[..., :3][on].astype(np.float32)
    if stroke is not None:
        f, k = np.asarray(fill, np.float32), np.asarray(stroke, np.float32)
        if np.abs(f - k).sum() > 30:
            part = np.clip(((c - k) @ (f - k)) / float((f - k) @ (f - k)), 0, 1)[:, None]
            a[..., :3][on] = np.clip(part * field[on] + (1 - part) * k, 0, 255).round().astype(np.uint8)
            return Image.fromarray(a, "RGBA")
    a[..., :3][on] = np.clip(field[on], 0, 255).round().astype(np.uint8)
    return Image.fromarray(a, "RGBA")


def _seam(e: np.ndarray, b: int) -> np.ndarray:
    """b x b: True from the cheapest top-to-bottom path through the overlap `e` (b x lap) on to the right."""
    n, lap = e.shape
    c = e.copy()
    for r in range(1, n):
        up = np.pad(c[r - 1], 1, constant_values=np.inf)
        c[r] += np.minimum(np.minimum(up[:-2], up[1:-1]), up[2:])
    m = np.ones((n, b), bool)
    k = int(np.argmin(c[-1]))
    for r in range(n - 1, -1, -1):
        m[r, :k] = False
        if r:
            lo = max(0, k - 1)
            k = lo + int(np.argmin(c[r - 1, lo:min(lap, k + 2)]))
    return m
