"""Shared helpers. Everything works in source-page pixel coordinates."""
from __future__ import annotations

import hashlib
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image

NAMED = {"black": (0, 0, 0), "white": (255, 255, 255), "red": (220, 30, 30)}


def die(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(2)


def load_rgb(path: str) -> np.ndarray:
    if not os.path.exists(path):
        die(f"no such image: {path}")
    return np.array(Image.open(path).convert("RGB"))


def _atomic(path: str, write) -> None:
    """Write through a temporary file beside `path` (same extension, so the format is still inferred from it) and
    move it into place: another process reading the file never sees half of it, and a failed write leaves the old
    file as it was."""
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    root, ext = os.path.splitext(path)
    tmp = f"{root}.{os.getpid()}.tmp{ext}"
    try:
        write(tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def save_rgb(arr: np.ndarray, path: str) -> None:
    _atomic(path, lambda tmp: Image.fromarray(np.ascontiguousarray(arr)).save(tmp))


def load_mask(path: str, shape: tuple[int, int] | None = None) -> np.ndarray:
    """Boolean mask, True = selected. Must match the page size when shape is given."""
    if not os.path.exists(path):
        die(f"no such mask: {path}")
    m = np.array(Image.open(path).convert("L")) > 127
    if shape is not None and m.shape != tuple(shape):
        die(f"mask {path} is {m.shape[1]}x{m.shape[0]}, page is {shape[1]}x{shape[0]}")
    return m


def save_mask(m: np.ndarray, path: str) -> None:
    _atomic(path, lambda tmp: Image.fromarray((m.astype(np.uint8) * 255)).save(tmp))


def gray(arr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)


def parse_box(s: str, shape: tuple[int, int] | None = None) -> tuple[int, int, int, int]:
    try:
        x0, y0, x1, y1 = (int(round(float(v))) for v in s.replace(" ", "").split(","))
    except Exception:
        die(f"box must be x0,y0,x1,y1 — got {s!r}")
    if shape is not None:
        h, w = shape[:2]
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 <= x0 or y1 <= y0:
        die(f"empty box {s!r}")
    return x0, y0, x1, y1


def parse_pts(s: str) -> list[tuple[int, int]]:
    out = []
    for part in s.replace(" ", "").split(";"):
        if not part:
            continue
        try:
            x, y = part.split(",")[:2]
            out.append((int(round(float(x))), int(round(float(y)))))
        except ValueError:
            die(f"points are written \"x,y;x,y;...\": could not read {part!r} in {s!r}")
    return out


def parse_ids(s: str | None) -> set[int]:
    if not s:
        return set()
    out: set[int] = set()
    for part in s.split(","):
        part = part.strip()
        try:
            if "-" in part:
                a, b = part.split("-")
                out.update(range(int(a), int(b) + 1))
            elif part:
                out.add(int(part))
        except ValueError:
            die(f"ids are written \"1,3,5-8\": could not read {part!r} in {s!r}")
    return out


def parse_color(s) -> tuple[int, int, int]:
    if isinstance(s, (list, tuple)):
        return tuple(int(v) for v in s[:3])  # type: ignore[return-value]
    s = str(s).strip().lower()
    if s in NAMED:
        return NAMED[s]
    if s.startswith("#") and len(s) == 7:
        return tuple(int(s[i : i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]
    if s.startswith("#") and len(s) == 4:
        return tuple(int(s[i] * 2, 16) for i in (1, 2, 3))  # type: ignore[return-value]
    if "," in s:
        return tuple(int(v) for v in s.split(","))  # type: ignore[return-value]
    die(f"bad colour {s!r}")
    return (0, 0, 0)


def disk(radius: float) -> np.ndarray:
    r = max(1, int(round(radius)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def dilate(m: np.ndarray, px: float) -> np.ndarray:
    if px <= 0:
        return m
    return cv2.dilate(m.astype(np.uint8), disk(px)) > 0


def erode(m: np.ndarray, px: float) -> np.ndarray:
    if px <= 0:
        return m
    return cv2.erode(m.astype(np.uint8), disk(px)) > 0


def fill_holes(m: np.ndarray, max_area: int | None = None) -> np.ndarray:
    """Fill background regions not connected to the image border."""
    inv = (~m).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    h, w = m.shape
    border = set(np.unique(labels[0, :])) | set(np.unique(labels[-1, :]))
    border |= set(np.unique(labels[:, 0])) | set(np.unique(labels[:, -1]))
    out = m.copy()
    for i in range(1, n):
        if i in border:
            continue
        if max_area is not None and stats[i, cv2.CC_STAT_AREA] > max_area:
            continue
        out[labels == i] = True
    return out


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(obj, path: str) -> None:
    def write(tmp: str) -> None:
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
            f.write("\n")
    _atomic(path, write)


def tint(arr: np.ndarray, m: np.ndarray, color=(255, 40, 40), alpha: float = 0.55) -> np.ndarray:
    out = arr.astype(np.float32)
    c = np.array(color, dtype=np.float32)
    out[m] = out[m] * (1 - alpha) + c * alpha
    return out.clip(0, 255).astype(np.uint8)


def blanket_parts(g, mask) -> list:
    """Parts of a mask that cover an area instead of following lettering strokes.

    A box drawn round a line of text and handed to `restore` or `fill` wipes the art inside
    it: the picture comes back as a plain patch with English on top (the "most
    egregious failure"), and the same box declared as lettering hides the damage from
    `check`. How much of a mask is ink does not tell the two apart (hollow letters and dense
    balloon text are mostly not ink either). Shape does: a box, an ellipse or a hand-drawn
    polygon is convex with a smooth edge; a mask that follows strokes, however thick or
    merged, is ragged. Returns [(bbox, area, ink share)] for the blanket parts."""
    import cv2
    import numpy as np
    out = []
    if mask.sum() < 400:
        return out
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in st[i])
        if area < 900 or w < 24 or h < 24:
            continue
        m = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
        if float(cv2.distanceTransform(m, cv2.DIST_L2, 3).max()) < 11:
            continue                                     # no wider than a dilated stroke
        cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        c = max(cs, key=cv2.contourArea)
        hull = cv2.convexHull(c)
        convex = area / max(1.0, cv2.contourArea(hull))
        ragged = cv2.arcLength(c, True) / max(1.0, cv2.arcLength(hull, True))
        if convex >= 0.97 and ragged <= 1.06:
            sub = g[y:y + h, x:x + w]
            ring = cv2.dilate(m, np.ones((9, 9), np.uint8)).astype(bool) & ~m.astype(bool)
            ground = float(np.median(sub[ring])) if ring.sum() > 20 else 255.0
            vals = sub[m.astype(bool)].astype(np.int16)
            ink = float(((vals < ground - 70) if ground >= 128 else (vals > ground + 70)).mean())
            out.append(([x, y, x + w, y + h], area, round(ink, 2)))
    return out


def warn_blanket(g, mask, what: str) -> None:
    for bbox, area, ink in blanket_parts(g, mask):
        print(f"WARNING: the mask covers a solid area {bbox} ({area} px) of which only {round(100 * ink)}% is lettering ink. "
              f"{what} Mask the strokes instead (`ink`, `hollowmask`, or the balloon tool), a few pixels wide.")
