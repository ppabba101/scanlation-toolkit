"""`restore --model redraw`: the drawing behind erased lettering, drawn again by the image model.

The erasing network (lama.py) carries on tone, a plain ground and single lines well. Where a title or an effect stood on dense line art (rubble,
foliage, hatching, a crowd) it has nothing to carry on from and leaves murk; one agent made fifteen plates by hand on such a page and still handed in
a smear. The image model draws such a place again, but it draws the whole crop again, a shade off and without the grain of the page. So only what
lies under the mask is taken from it, after three things were measured on the part of the crop that should not have changed: its place, its tones and
its sharpness. The ground then meets the page at the edge of the mask, and the page's own grain goes on over it.
"""
from __future__ import annotations

import io
import os

import cv2
import numpy as np
from PIL import Image

from .common import die, dilate

PROMPT = """This is a crop of a drawn comic page. The second picture is the same crop with the places marked in flat magenta that have to be drawn again: lettering stood there, with its soft shadow or glow.

Remove that lettering and its shadow. Where it stood, carry on the drawing behind it in the artist's own hand: the same ink lines, as thick, as black and as rough as those round it, the same hatching, the same ground colour with its grain, so that every line that runs into a marked place comes out on the other side. {behind}Leave everything outside the marked places exactly as it is, in the same place and at the same size. Add no lettering, no new thing and no border."""


def _ground(img: np.ndarray, mask: np.ndarray | None = None, win: int = 15) -> tuple[np.ndarray, np.ndarray]:
    """(the light of the ground at every point, where the ground lies bare): lines are darker than what they are drawn on.
    `mask`: lettering still on the picture, which is not the ground however bright it is."""
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32)
    if mask is not None:
        w = (~dilate(mask, 2)).astype(np.float32)
        g = np.where(w > 0, g, 0)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (win, win))
    soft = cv2.GaussianBlur(g, (0, 0), 1.2)
    if mask is not None:
        soft = soft / np.maximum(cv2.GaussianBlur(w, (0, 0), 1.2), 0.05) * (w > 0)
    top = cv2.GaussianBlur(cv2.morphologyEx(soft.astype(np.float32), cv2.MORPH_CLOSE, k), (0, 0), 3)
    return top, g > top - np.maximum(10, 0.14 * top)


def shadow_reach(img: np.ndarray, mask: np.ndarray, far: int = 40) -> int:
    """How far round the lettering a soft shadow or glow of its own still colours the ground, in px (0: none)."""
    d = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)
    _, bare = _ground(img, mask)
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32)
    # each place against the ground beyond it, not against a mean of the whole picture: the drawing has light of its own
    ref = (d > far * 0.7) & (d < far * 1.4) & bare
    if ref.sum() < 200:
        return 0
    w = cv2.GaussianBlur(ref.astype(np.float32), (0, 0), far / 2)
    beyond = cv2.GaussianBlur(np.where(ref, g, 0).astype(np.float32), (0, 0), far / 2) / np.maximum(w, 1e-4)
    off = (g - beyond) / np.maximum(beyond, 20)
    reach = 0
    for r in range(3, int(far * 0.7), 3):
        band = bare & (d >= r) & (d < r + 3) & (w > 1e-3)
        if band.sum() < 40 or abs(float(np.median(off[band]))) < 0.05:
            break
        reach = r + 3
    return reach


def _curve(res: np.ndarray, page: np.ndarray, same: np.ndarray) -> np.ndarray:
    """The reply in the page's own tones, by the quantiles of the part that should be the same in both."""
    out = res.astype(np.float32)
    q = np.linspace(0, 100, 41)
    for c in range(3):
        a, b = np.percentile(res[..., c][same], q), np.percentile(page[..., c][same], q)
        a = np.maximum.accumulate(a + np.arange(len(a)) * 1e-3)
        out[..., c] = np.interp(out[..., c], a, b)
    return out


def _sharp(res: np.ndarray, page: np.ndarray, same: np.ndarray) -> np.ndarray:
    """The reply as crisp as the page is."""
    def edges(x):
        g = x.astype(np.float32).mean(axis=2)
        return float(np.abs(cv2.Laplacian(g, cv2.CV_32F))[same].mean())
    want, soft = edges(page), cv2.GaussianBlur(res, (0, 0), 1.0)
    tries = [res + k * (res - soft) for k in (0, 0.3, 0.6, 0.9, 1.2)]
    return min(tries, key=lambda t: abs(edges(np.clip(t, 0, 255)) - want))


def _grain(page: np.ndarray, use: np.ndarray, shape, seed: int = 3) -> np.ndarray:
    """A sheet of the page's own paper grain, cut from bare ground."""
    P = page.astype(np.float32)
    rest = P - cv2.GaussianBlur(P, (0, 0), 2)
    n, rng = 12, np.random.default_rng(seed)
    clear = cv2.erode(use.astype(np.uint8), np.ones((n, n), np.uint8), anchor=(0, 0), borderValue=0)
    ys, xs = np.nonzero(clear[: shape[0] - n, : shape[1] - n])
    out = np.zeros((*shape[:2], 3), np.float32)
    if len(xs) < 20:
        return out
    for y in range(0, shape[0], n):
        for x in range(0, shape[1], n):
            i = rng.integers(len(xs))
            part = rest[ys[i]:ys[i] + n, xs[i]:xs[i] + n][: shape[0] - y, : shape[1] - x]
            out[y:y + n, x:x + n] = part
    return out


def settle(page: np.ndarray, res: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """What the model drew under `mask`, brought to the page's tones, sharpness, light and grain. All of one size; `res` already lies on the page."""
    same = ~dilate(mask, 4)
    gap = page.astype(np.float32).mean(axis=2) - res.astype(np.float32).mean(axis=2)
    mid = np.median(gap[same]) if same.any() else 0.0
    same &= np.abs(gap - mid) < 45                                    # what the model drew otherwise (a stamp, a lamp) says nothing about tones
    r = _curve(res, page, same) if same.mean() > 0.08 else res.astype(np.float32)
    if same.mean() > 0.08:
        r = _sharp(r, page, same)
    r8 = np.clip(r, 0, 255).astype(np.uint8)
    P = page.astype(np.float32)
    _, bp = _ground(page, mask)
    _, br = _ground(r8)
    ring = dilate(mask, 9) & ~dilate(mask, 1) & bp & br
    if ring.any():                                                    # a thing of another colour at the edge (a stamp, a lamp) is not the ground
        gap = (P - r).mean(axis=2)
        mid = np.median(gap[ring])
        ring &= np.abs(gap - mid) < max(12.0, 3 * 1.48 * float(np.median(np.abs(gap[ring] - mid))))
    if ring.sum() > 30:                                               # the ground meets the page at the edge, and the difference fades inwards
        diff, total, weight = np.where(ring[..., None], P - r, 0).astype(np.float32), 0.0, 0.0
        for s in (3, 7, 16, 40, 100):
            w = cv2.GaussianBlur(ring.astype(np.float32), (0, 0), s)
            v = cv2.GaussianBlur(diff, (0, 0), s)
            k = 1.0 / s ** 1.5                                       # the nearest edge speaks loudest
            total, weight = total + k * v, weight + k * w
        r = r + np.clip(total / np.maximum(weight, 1e-6)[..., None], -60, 60)
    have = float((r - cv2.GaussianBlur(r, (0, 0), 2))[mask & br].std()) if (mask & br).sum() > 50 else 0.0
    flat = bp & ~dilate(mask, 2) & dilate(mask, 60)
    sheet = _grain(page, flat, page.shape)
    want = float(sheet[mask].std()) if mask.any() else 0.0
    if want > have + 0.3:
        r = r + np.where((mask & br)[..., None], sheet * np.sqrt(want ** 2 - have ** 2) / want, 0)
    a = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 1.0)
    a = np.where(mask, np.clip(a * 2 - 0.6, 0, 1), 0)[..., None]     # a soft edge inside the mask; nothing outside it moves
    return np.clip(P * (1 - a) + r * a, 0, 255).round().astype(np.uint8)


def busy(img: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    """(how much of the ground beside the lettering is drawn over with lines, how thick the erased strokes are in px)."""
    near = dilate(mask, 14) & ~dilate(mask, 4)
    _, bare = _ground(img, mask)
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    lines = ~bare | (cv2.Canny(g, 60, 160) > 0)
    thick = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 3)
    return (float(lines[near].mean()) if near.any() else 0.0), 2 * float(np.percentile(thick[mask], 90)) if mask.any() else 0.0


def boxes(mask: np.ndarray) -> list:
    """One crop for lettering that stands together, with the drawing round it in view."""
    H, W = mask.shape
    joined = dilate(mask, 40).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    out = []
    for x, y, w, h, _ in st[1:n]:
        pad = int(np.clip(0.35 * min(w, h), 40, 160))
        out.append((max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)))
    return out


def redraw(img: np.ndarray, mask: np.ndarray, work: str, tag: str = "redraw", behind: str = "", reuse: bool = False, n: int = 1,
           model: str = "", quality: str = "high", timeout: int = 420) -> list:
    """`n` pages with the drawing behind `mask` drawn again."""
    from . import model as M
    os.makedirs(work, exist_ok=True)
    pages = [img.copy() for _ in range(n)]
    prompt = PROMPT.format(behind=behind.strip().rstrip(".") + ". " if behind.strip() else "")
    for i, (x0, y0, x1, y1) in enumerate(boxes(mask)):
        crop, m = img[y0:y1, x0:x1], mask[y0:y1, x0:x1]
        ch, cw = m.shape
        rw, rh = M.request_size(cw, ch, 1_000_000)
        up = cv2.resize(crop, (rw, rh), interpolation=cv2.INTER_LANCZOS4)
        mu = cv2.resize(m.astype(np.uint8), (rw, rh), interpolation=cv2.INTER_NEAREST) > 0
        marked = up.copy()
        marked[mu] = (255, 0, 255)
        hole = np.dstack([up, np.where(mu, 0, 255).astype(np.uint8)])
        for v in range(n):
            path = os.path.join(work, f"{tag}.{i + 1}.v{v + 1}.raw.png")
            if reuse:
                if not os.path.exists(path):
                    die(f"--reuse: there is no saved reply at {path}")
                raw = open(path, "rb").read()
            else:
                raw = M.call_edit(model or os.environ.get("MT_IMAGE_MODEL") or "gpt-image-2.6-flare", prompt, [M._png(up), M._png(marked)], M._png(hole), f"{rw}x{rh}", quality, timeout=timeout)
                with open(path, "wb") as fh:
                    fh.write(raw)
            res = cv2.resize(np.array(Image.open(io.BytesIO(raw)).convert("RGB")), (cw, ch), interpolation=cv2.INTER_AREA)
            still = ~dilate(m, 6)
            if still.mean() > 0.08:
                res, note = M._align(res, crop, still)
            else:
                note = "not lined up: too little of the drawing round it is in view"
            pages[v][y0:y1, x0:x1] = settle(crop, res, m)
            print(f"redrew {int(m.sum())} px in {x0},{y0},{x1},{y1} (picture {v + 1}); {note}")
    return pages
