"""Image-model lettering through any OpenAI-compatible /images/edits endpoint.

The model is used for one thing it is good at: hand-lettering a word in the
style of the page. It is not trusted with anything else. It sees a crop; what
comes back onto the page is decided here, by a composite rule:

  letters (default) — only the model's new lettering strokes, found as
      connected components and taken WHOLE, darkened onto the page. Nothing is
      clipped at the mask edge and nothing lighter than the page is ever
      written, so art behind and around the word keeps its own pixels.
  ink / diff / hull — older rules that replace pixels inside the mask; kept
      for erase-only edits where the model must also rebuild tone.

Endpoint and key come from MT_IMAGE_BASE_URL / MT_IMAGE_API_KEY, falling back
to LLM_BASE_URL / LLM_API_KEY, then OPENAI_BASE_URL / OPENAI_API_KEY. A `.env`
in the working directory or any parent is read if the variables are unset.
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .common import (dilate, die, load_mask, load_rgb, parse_box, parse_ids,
                     save_mask, save_rgb, sha256_file, tint, write_json)

SIZE_MULTIPLE = 16
MIN_PIXELS = 655_360
MAX_PIXELS = 8_294_400
MAX_EDGE = 3840
MAX_ASPECT = 3.0


def _dotenv() -> dict[str, str]:
    """Settings from every `.env` between the working directory and the filesystem root, nearest
    first, then from the folders above this file (the skill, the repository it lives in).

    This used to stop six folders up. A page folder seven deep never reached the repository's
    `.env`; in a harness whose shell does not already carry the gateway settings, every model
    call then went to the public API with whatever key was in the environment and failed
    ("no credits remaining"), and agents concluded the tools post pages to a third party."""
    seen: dict[str, str] = {}

    def take(start: str) -> None:
        d = start
        while True:
            p = os.path.join(d, ".env")
            if os.path.isfile(p):
                for line in open(p):
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        seen.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            nd = os.path.dirname(d)
            if nd == d:
                break
            d = nd

    take(os.getcwd())
    take(os.path.dirname(os.path.abspath(__file__)))
    return seen


def settings() -> None:
    """The MT_* settings of the `.env` files into the environment, where the commands look for their defaults; what the
    environment says already stands. The address and its key stay out: `endpoint` weighs those as pairs."""
    for k, v in _dotenv().items():
        if k.startswith("MT_") and not k.startswith("MT_IMAGE_") and v:
            os.environ.setdefault(k, v)
    if v := _dotenv().get("MT_IMAGE_MODEL"):
        os.environ.setdefault("MT_IMAGE_MODEL", v)


def endpoint() -> tuple[str, str]:
    files = _dotenv()
    env = dict(files)
    env.update(os.environ)
    pairs = (("MT_IMAGE_BASE_URL", "MT_IMAGE_API_KEY"), ("LLM_BASE_URL", "LLM_API_KEY"), ("OPENAI_BASE_URL", "OPENAI_API_KEY"))
    # First choice: a pair that names BOTH an address and a key. A key alone (some harnesses export
    # OPENAI_API_KEY for their own use) must not send calls to the public API when a `.env` names a gateway.
    for src in (os.environ, files, env):
        for b, k in pairs:
            if src.get(b) and src.get(k):
                return src[b].rstrip("/"), src[k]
    for b, k in pairs:
        if env.get(k):
            if not env.get(b):      # a key with no address used to go to the public, paid API with only a warning; spending is never a default
                die(f"{k} is set but {b} is not, so nothing says where model calls may go. Set {b} beside it (your gateway, or "
                    "https://api.openai.com/v1 to use the public API and pay for it), in the environment or in a `.env` above the working folder")
            return env[b].rstrip("/"), env[k]
    die("no image endpoint: set MT_IMAGE_BASE_URL and MT_IMAGE_API_KEY (or LLM_*/OPENAI_*)")
    return "", ""


def request_size(w: int, h: int, target_px: int) -> tuple[int, int]:
    """Smallest legal request size >= target_px that keeps the crop's aspect."""
    if max(w, h) / min(w, h) > MAX_ASPECT:
        die(f"crop {w}x{h} is more elongated than {MAX_ASPECT}:1 — widen the box")
    s = max(1.0, (max(target_px, MIN_PIXELS) / (w * h)) ** 0.5)
    for _ in range(40):
        rw = max(SIZE_MULTIPLE, int(round(w * s / SIZE_MULTIPLE)) * SIZE_MULTIPLE)
        rh = max(SIZE_MULTIPLE, int(round(h * s / SIZE_MULTIPLE)) * SIZE_MULTIPLE)
        if rw * rh >= MIN_PIXELS:
            break
        s *= 1.03
    if rw * rh > MAX_PIXELS or max(rw, rh) > MAX_EDGE:
        die(f"crop {w}x{h} needs {rw}x{rh}, over the model's limits — use a smaller box")
    return rw, rh


def _png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, "PNG")
    return buf.getvalue()


def _multipart(fields: list[tuple[str, str]], files: list[tuple[str, str, bytes]]) -> tuple[bytes, str]:
    boundary = "----mt" + uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in fields:
        out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n".encode())
        out.write(v.encode("utf-8"))
        out.write(b"\r\n")
    for name, filename, data in files:
        out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
                  f"Content-Type: image/png\r\n\r\n".encode())
        out.write(data)
        out.write(b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


def _ledger(model: str, size: str, quality: str, n_images: int, masked: bool, seconds: float, usage) -> None:
    """One line per paid image call, so a run's image cost can be added up afterwards (the call itself returns
    only the picture). File: $MT_USAGE_LOG, else work/image-calls.jsonl under the current folder. Never fatal."""
    try:
        path = os.environ.get("MT_USAGE_LOG") or os.path.join("work", "image-calls.jsonl")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a") as fh:
            fh.write(json.dumps({"t": int(time.time()), "model": model, "size": size, "quality": quality, "images_in": n_images,
                                 "mask": masked, "seconds": round(seconds, 1), "usage": usage}) + "\n")
    except Exception:  # noqa: BLE001
        pass


class _Paid(Exception):
    """The edit was made and charged, but its image could not be fetched: asking again would pay twice."""


def _download(url: str, tries: int = 4) -> bytes:
    """Fetch a finished image by its address. Only the download is repeated, never the edit that made it."""
    last = ""
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            if k < tries - 1:
                time.sleep(3 * (k + 1))
    raise _Paid(f"the model made the image but it could not be downloaded from {url[:120]} ({last}). "
                "The call was charged; it was not repeated.")


def call_edit(model: str, prompt: str, images: list[bytes], mask: bytes | None, size: str, quality: str,
              timeout: int = 600, retries: int = 2) -> bytes:
    base, key = endpoint()
    fields = [("model", model), ("prompt", prompt), ("size", size), ("n", "1")]
    if quality:
        fields.append(("quality", quality))
    name = "image[]" if len(images) > 1 else "image"
    files = [(name, f"image{i}.png", b) for i, b in enumerate(images)]
    if mask is not None:
        files.append(("mask", "mask.png", mask))
    last = ""
    for attempt in range(retries + 1):
        body, ctype = _multipart(fields, files)
        req = urllib.request.Request(f"{base}/images/edits", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": ctype})
        try:
            t0 = time.time()
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = json.loads(r.read())
            _ledger(model, size, quality, len(images), mask is not None, time.time() - t0, payload.get("usage"))
            item = payload["data"][0]
            if item.get("b64_json"):
                return base64.b64decode(item["b64_json"])
            if item.get("url"):
                return _download(item["url"])
            last = f"no image in reply: {str(payload)[:300]}"
        except _Paid as e:
            die(f"image edit ({model}): {e}")
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read()[:400].decode('utf-8', 'replace')}"
            if e.code in (400, 401, 403, 404):
                break
        except Exception as e:  # timeout, reset
            last = f"{type(e).__name__}: {e}"
        if attempt < retries:
            time.sleep(8 * (attempt + 1))
    die(f"image edit failed ({model}): {last}")
    return b""


def _align(result: np.ndarray, ref: np.ndarray, stable: np.ndarray) -> tuple[np.ndarray, str]:
    """Register the model's crop onto the original using pixels it was told not
    to change. Image models redraw the whole crop and drift by a pixel or two."""
    try:
        g1 = cv2.cvtColor(ref, cv2.COLOR_RGB2GRAY).astype(np.float32)
        g2 = cv2.cvtColor(result, cv2.COLOR_RGB2GRAY).astype(np.float32)
        warp = np.eye(2, 3, dtype=np.float32)
        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
        cc, warp = cv2.findTransformECC(g1, g2, warp, cv2.MOTION_AFFINE, crit, stable.astype(np.uint8) * 255, 5)
        dx, dy = float(warp[0, 2]), float(warp[1, 2])
        sx, sy = float(warp[0, 0]), float(warp[1, 1])
        if abs(dx) > 12 or abs(dy) > 12 or abs(sx - 1) > 0.04 or abs(sy - 1) > 0.04:
            return result, f"skipped (implausible warp dx={dx:.1f} dy={dy:.1f})"
        fixed = cv2.warpAffine(result, warp, (ref.shape[1], ref.shape[0]),
                               flags=cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        return fixed, f"ecc={cc:.3f} dx={dx:+.2f} dy={dy:+.2f} sx={sx:.4f} sy={sy:.4f}"
    except cv2.error as e:
        return result, f"failed ({str(e).splitlines()[-1][:60]})"


def letter_components(result: np.ndarray, plate: np.ndarray, seed: np.ndarray, p: dict):
    """New lettering in the model's reply, as numbered connected components.

    A pixel is new ink when the reply is dark there AND clearly darker than the
    page it will be drawn on (so art already on the page is never 'lettering').
    Components start from strokes at least `stroke` px thick and then follow
    attached thinner ink — frayed brush tips — for up to `reach` px, so a thin
    line the model happened to redraw nearby is not dragged in with a letter.
    """
    g = cv2.cvtColor(result, cv2.COLOR_RGB2GRAY).astype(np.int16)
    b = cv2.cvtColor(plate, cv2.COLOR_RGB2GRAY).astype(np.int16)
    if p["polarity"] == "dark":
        ink = (g < p["thresh"]) & (g < b - p["darker"])
        loose = (g < min(250, p["thresh"] + 70)) & (g < b - p["darker"] // 2)
    else:
        ink = (g > p["thresh"]) & (g > b + p["darker"])
        loose = (g > max(5, p["thresh"] - 70)) & (g > b + p["darker"] // 2)
    if p.get("exclude") is not None:
        ink &= ~p["exclude"]
        loose &= ~p["exclude"]
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (p["stroke"], p["stroke"]))
    core = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, k) > 0
    grown = core.copy()
    k3 = np.ones((3, 3), np.uint8)
    for _ in range(int(p["reach"])):
        nxt = (cv2.dilate(grown.astype(np.uint8), k3) > 0) & loose
        nxt |= core
        if (nxt == grown).all():
            break
        grown = nxt
    n, labels, stats, cents = cv2.connectedComponentsWithStats(grown.astype(np.uint8), connectivity=8)
    comps = []
    h, w = grown.shape
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if area < p["min_area"]:
            continue
        x, y, cw, ch = (int(stats[i, j]) for j in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        m = labels == i
        comps.append({"label": i, "area": area, "bbox": [x, y, x + cw, y + ch], "cx": float(cents[i][0]),
                      "cy": float(cents[i][1]), "seeded": bool((m & seed).any()),
                      "in_seed": int((m & seed).sum()), "edge": x == 0 or y == 0 or x + cw == w or y + ch == h})
    comps.sort(key=lambda c: (c["bbox"][1] // 8, c["bbox"][0]))
    for idx, c in enumerate(comps, 1):
        c["id"] = idx
    return labels, comps


def _ids_at(comps: list, lab: np.ndarray, pts, x0: int, y0: int) -> set[int]:
    """Component ids picked by a point on the page. Ids renumber whenever the plate, the mask
    or an --exclude changes; a point on the letter does not."""
    out: set[int] = set()
    h, w = lab.shape
    for px, py in pts or []:
        cx, cy = px - x0, py - y0
        hit = None
        if 0 <= cx < w and 0 <= cy < h:
            for c in comps:
                if lab[cy, cx] == c["label"]:
                    hit = c
                    break
        if hit is None:                       # nearest component within a few pixels
            best = 9.0
            for c in comps:
                bx0, by0, bx1, by1 = c["bbox"]
                d = max(bx0 - cx, 0, cx - bx1) + max(by0 - cy, 0, cy - by1)
                if d < best:
                    best, hit = d, c
        if hit is not None and "id" in hit:
            out.add(hit["id"])
        else:
            print(f"  note: no component at or near {px},{py}")
    return out


def composite_letters(page: np.ndarray, result_crop: np.ndarray, box, seed_full: np.ndarray, p: dict,
                      keep: set[int], drop: set[int]):
    x0, y0, x1, y1 = box
    plate = page[y0:y1, x0:x1]
    if p.get("exclude_full") is not None:
        p = {**p, "exclude": p["exclude_full"][y0:y1, x0:x1]}
    labels, comps = letter_components(result_crop, plate, seed_full[y0:y1, x0:x1], p)
    keep = set(keep) | _ids_at(comps, labels, p.get("keep_at"), x0, y0)
    drop = set(drop) | _ids_at(comps, labels, p.get("drop_at"), x0, y0)
    kept = np.zeros(plate.shape[:2], bool)
    for c in comps:
        c["kept"] = (c["id"] in keep) if keep else (c["seeded"] and c["id"] not in drop)
        if c["id"] in drop:
            c["kept"] = False
        if c["kept"]:
            kept |= labels == c["label"]
    region = dilate(kept, p["edge"])
    if p["polarity"] == "dark":
        blend = np.minimum(plate, result_crop)
    else:
        blend = np.maximum(plate, result_crop)
    alpha = region.astype(np.float32)
    if p["feather"] > 0:
        alpha = np.maximum(alpha, cv2.GaussianBlur(alpha, (0, 0), p["feather"]) * dilate(region, 2))
    a3 = alpha[..., None]
    out_crop = (plate * (1 - a3) + blend * a3).round().clip(0, 255).astype(np.uint8)
    # Hollow lettering: an outlined letter with a white body. Darkening alone carries the outline
    # across and leaves the body see-through wherever there is tone or art behind it. Inside each
    # shape the kept strokes enclose, take the model's pixels where it painted the body lighter
    # than the page. A counter the model left as background is not lighter, so it is untouched.
    fill_px = 0
    if p.get("fill", True) and p["polarity"] == "dark":
        # Close small gaps in the outlines first (a hollow letter's outline is rarely perfectly
        # closed), then take every pixel the model painted white inside the closed silhouette.
        # A counter the model left as tone or art is not white, so it keeps the page's pixels;
        # over white paper, painting white changes nothing.
        from .common import disk, fill_holes
        closed = cv2.morphologyEx(kept.astype(np.uint8), cv2.MORPH_CLOSE, disk(2)) > 0
        sil = fill_holes(closed)
        gr = cv2.cvtColor(result_crop, cv2.COLOR_RGB2GRAY)
        body = sil & ~dilate(kept, 1) & (gr >= 200)
        body = cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
        if p.get("exclude") is not None:
            body &= ~p["exclude"]
        if body.any():
            nb, labb, statsb, _ = cv2.connectedComponentsWithStats(body.astype(np.uint8), connectivity=4)
            for i in range(1, nb):
                if statsb[i, cv2.CC_STAT_AREA] < 12:
                    body[labb == i] = False
            out_crop[body] = result_crop[body]
            region = region | body
            fill_px = int(body.sum())
    halo_px = 0
    if p["halo"] > 0:
        # a light outline the model drew round the letters so they read over dark art
        ring = dilate(region, p["halo"]) & ~region
        gr = cv2.cvtColor(result_crop, cv2.COLOR_RGB2GRAY).astype(np.int16)
        gp = cv2.cvtColor(plate, cv2.COLOR_RGB2GRAY).astype(np.int16)
        lift = ring & ((gr > gp + 40) if p["polarity"] == "dark" else (gr < gp - 40))
        out_crop[lift] = result_crop[lift]
        region = region | lift                          # these pixels changed too: they belong to the lettering mask
        halo_px = int(lift.sum())
    out = page.copy()
    out[y0:y1, x0:x1] = out_crop
    full = np.zeros(page.shape[:2], bool)
    full[y0:y1, x0:x1] = region
    for c in comps:  # report in page coordinates
        c["bbox"] = [c["bbox"][0] + x0, c["bbox"][1] + y0, c["bbox"][2] + x0, c["bbox"][3] + y0]
        c["cx"] += x0
        c["cy"] += y0
    return out, full, comps, halo_px + fill_px


def outline_reach(body: np.ndarray, dark: np.ndarray, most: int = 14) -> int | None:
    """How wide the outline round these bodies is, in px, or None when it has no even edge (frayed brushwork, or black ground that runs
    on). Read from the rings round the bodies: an outline is dark all along, and one step past its edge only the art behind is."""
    off = cv2.distanceTransform((~body).astype(np.uint8), cv2.DIST_L2, 5)
    f = []
    for k in range(most + 5):
        ring = (off > k) & (off <= k + 1)
        if ring.sum() < 40:
            return None
        f.append(float(dark[ring].mean()))
    top = max(f[1:4])
    for k in range(2, most):
        ground = float(np.median(f[k + 2:k + 5]))
        if top - ground >= 0.35 and f[k] < (top + ground) / 2:
            return k if f[max(1, k - 2)] - f[min(k + 1, len(f) - 1)] >= 0.6 * (top - ground) else None      # it ends within three pixels
    return None


def weld(body: np.ndarray, dark: np.ndarray) -> np.ndarray:
    """The fine lines a model draws where two slabs of ONE letter meet, as a mask to paint white. Asked for letters "built from
    flat slabs" it draws every slab with its own edge, and an O comes back as a ring of tiles. What parts two letters is a line as
    thick as the outline; a joint is much finer than that and runs across the whole stroke (two letters that touch at a corner do so
    over a short piece only). Where the outline is
    itself a hairline the two cannot be told apart and nothing is closed."""
    E = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))
    gaps = (cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_CLOSE, E(5)) > 0) & ~body
    out = np.zeros_like(body)
    if not gaps.any():
        return out
    off = cv2.distanceTransform((~body).astype(np.uint8), cv2.DIST_L2, 5)
    clear, line = ~dilate(gaps, 4), 0                           # how thick this lettering's outline is: how far out from a body it stays dark
    while line < 8:
        ring = (off > line) & (off <= line + 1) & clear
        if ring.sum() < 20 or dark[ring].mean() < 0.5:
            break
        line += 1
    if line < 3:
        return out
    n, lab, st, _ = cv2.connectedComponentsWithStats(gaps.astype(np.uint8), connectivity=8)
    _, slab = cv2.connectedComponents(body.astype(np.uint8), connectivity=4)
    deep = cv2.distanceTransform(body.astype(np.uint8), cv2.DIST_L2, 5)
    fine = coarse = 0.0
    for i in range(1, n):
        x, y, w, h = (int(v) for v in st[i][:4])
        if max(w, h) < 6:
            continue
        near = (slice(max(0, y - 4), y + h + 4), slice(max(0, x - 4), x + w + 4))
        c, here = lab[near] == i, slab[near]
        ks = [k for k in np.unique(here[dilate(c, 2)]) if k]
        # each stretch of the line by the two slabs it runs between: where two letters touch, a joint often runs into the touch
        away = np.stack([cv2.distanceTransform((here != k).astype(np.uint8), cv2.DIST_L2, 5) for k in ks] or [np.zeros(c.shape, np.float32)])
        rank = np.argsort(away, 0)
        one, two = rank[0], rank[1] if len(ks) > 1 else rank[0]
        pair = np.where(c, np.minimum(one, two) * len(ks) + np.maximum(one, two) + 1, 0)
        for q in np.unique(pair[c]):
            m = pair == q
            ys, xs = np.nonzero(m)
            long = float(np.hypot(np.ptp(ys) + 1, np.ptp(xs) + 1))
            half = [float(deep[slab == ks[j]].max()) for j in divmod(int(q) - 1, len(ks))] if ks else [0.0]
            if long < 6 or min(half) < 7 or (len(set(half)) > 1 and long < 1.5 * min(half)):
                continue                                        # thin pen strokes, or a touch: shorter than most of the stroke's width
            wide = float((off[near][m] > 1.5).mean())           # none in a line of one or two pixels, a third in one of three
            if wide > 0.45:
                continue
            fine, coarse = (fine + long, coarse) if wide <= 0.2 else (fine, coarse + long)
            out[near] |= m
    if fine <= 2 * coarse or fine < 4 * line:                   # drawn as planks on purpose, each with a real outline: all stay
        return np.zeros_like(body)
    if out.any():                                               # and the nick each joint leaves in the letter's edge
        more = cv2.morphologyEx((body | out).astype(np.uint8), cv2.MORPH_CLOSE, E(7)) > 0
        out |= more & dilate(out, 2) & ~body
    return out


def composite_hollow(page: np.ndarray, result_crop: np.ndarray, box, hull_full: np.ndarray, src_crop: np.ndarray,
                     p: dict, keep: set[int], drop: set[int]):
    """Hollow lettering (white body inside a dark outline), found body-first.

    `composite_letters` looks for ink that is darker than the page, which works on paper and
    fails over screentone or dark art: there the outline is no darker than what is behind it,
    the strokes come out in fragments, no silhouette closes, and the white bodies stay
    see-through. Here the search starts from what cannot be confused with art: areas the model
    painted white, inside the hull, ringed by dark. Those are the letter bodies. The outline is
    then the model's dark pixels hugging a body. Bodies are painted opaque white, so nothing
    shows through a letter; nothing else of the model's picture is taken.
    """
    x0, y0, x1, y1 = box
    H, W = page.shape[:2]
    plate = page[y0:y1, x0:x1]
    mod = cv2.cvtColor(result_crop, cv2.COLOR_RGB2GRAY)
    gp = cv2.cvtColor(plate, cv2.COLOR_RGB2GRAY)
    gs = cv2.cvtColor(src_crop, cv2.COLOR_RGB2GRAY)
    h, w = mod.shape
    hull_d = dilate(hull_full[y0:y1, x0:x1], 4)
    dark = mod < p["dark"]
    white = (mod >= p["white"]).astype(np.uint8)
    excl = p["exclude_full"][y0:y1, x0:x1] if p.get("exclude_full") is not None else None
    if excl is not None:
        white[excl] = 0
    n, lab, st, cen = cv2.connectedComponentsWithStats(white, connectivity=4)
    comps = []
    for i in range(1, n):
        bx, by, bw, bh, ar = (int(v) for v in st[i])
        if ar < p["min_area"]:
            continue
        c = lab == i
        inh = float((c & hull_d).sum()) / ar
        if inh < 0.2:
            continue
        ring = dilate(c, 2) & ~c
        fr = float((ring & dark).sum()) / max(1, int(ring.sum()))
        # Over white paper a patch of paper enclosed by art lines and one side of a letter is
        # also "white ringed by dark". A letter body's ring is NEW ink; that patch's ring is
        # mostly lines already on the page. (Over tone or art the page is no guide: there the
        # model painting white is itself the evidence.)
        on_paper = float(gp[c].mean()) >= 225
        dring = ring & dark
        new_ring = float((dring & (gp >= 150)).sum()) / max(1, int(dring.sum()))
        # the model also redraws neighbouring source lettering it was not asked to change: a
        # white body the SOURCE already had, inside an outline the source already had
        copied = float((gs[c] >= 185).mean()) >= 0.7 and float((dring & (gs < 120)).sum()) / max(1, int(dring.sum())) >= 0.6
        # touching the crop edge is a cut word unless that edge is the page edge
        edge = (bx == 0 and x0 > 0) or (by == 0 and y0 > 0) or (bx + bw == w and x1 < W) or (by + bh == h and y1 < H)
        thick = float(cv2.distanceTransform(c.astype(np.uint8), cv2.DIST_L2, 3).max())
        comps.append({"label": i, "area": ar, "bbox": [bx, by, bx + bw, by + bh], "cx": float(cen[i][0]), "cy": float(cen[i][1]),
                      "seeded": inh >= 0.3, "ringed": round(fr, 2), "edge": edge, "thick": thick,
                      "enclosed_paper": on_paper and new_ring < 0.7, "copied": copied})
    comps.sort(key=lambda c: (c["bbox"][1] // 8, c["bbox"][0]))
    # a letter's body is about as thick as the other letters' bodies: a white sliver between
    # two dark strokes (a highlight, a speed line the model redrew) is far thinner
    good = sorted((c for c in comps if c["seeded"] and c["ringed"] >= p["ring"] and not c["edge"] and not c["enclosed_paper"]
                   and not c["copied"]), key=lambda c: c["thick"])
    typical = 0.0
    if good:
        cum, half = 0, sum(c["area"] for c in good) / 2
        for c in good:
            cum += c["area"]
            if cum >= half:
                typical = c["thick"]
                break
    body = np.zeros((h, w), bool)
    for idx, c in enumerate(comps, 1):
        c["id"] = idx
    keep = set(keep) | _ids_at(comps, lab, p.get("keep_at"), x0, y0)
    drop = set(drop) | _ids_at(comps, lab, p.get("drop_at"), x0, y0)
    for idx, c in enumerate(comps, 1):
        bw_, bh_ = c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]
        # long and thin against the other bodies; a small speck is part of a letter, not a sliver
        c["sliver"] = c["thick"] < 0.45 * typical and c["area"] >= 60 and max(bw_, bh_) >= 10 * max(c["thick"], 1.0)
        c["kept"] = (idx in keep) if keep else (c["seeded"] and c["ringed"] >= p["ring"] and not c["edge"]
                                                and not c["sliver"] and not c["enclosed_paper"] and not c["copied"] and idx not in drop)
        if idx in drop:
            c["kept"] = False
    # a speck is part of a letter only when it sits against one (the notch of an E); a row of
    # small white squares away from the letters is a window, a keyboard, a grille
    big = np.zeros((h, w), bool)
    for c in comps:
        if c["kept"] and c["area"] >= 60:
            big |= lab == c["label"]
    near_big = dilate(big, 5)
    for c in comps:
        if c["kept"] and c["area"] < 60 and c["id"] not in keep:
            if not (near_big & (lab == c["label"])).any():
                c["kept"] = False
                c["stray"] = True
    for c in comps:
        if c["kept"]:
            body |= lab == c["label"]
    if p.get("weld", True):
        joints = weld(body, dark)
        if excl is not None:
            joints &= ~excl
        body |= joints
        p["welded"] = int(joints.sum())
    # outline: the model's dark pixels round a body. Within 4 px of a body anything dark counts;
    # further out (to `band`) only ink that is NEW, so a neighbour's old strokes are never taken.
    src_dark = cv2.cvtColor(src_crop, cv2.COLOR_RGB2GRAY) < 120
    cand = dark & (dilate(body, 4) | (dilate(body, p["band"]) & ~src_dark))
    # An even outline is taken at its own width, whatever was behind it. Cut at 4 px over old ink and at `band` elsewhere, a
    # smooth 6 px line came out torn along its edge, and a heavier one thin.
    reach = outline_reach(body, dark) if p.get("even", True) else None
    if reach:
        cand = dark & (cv2.distanceTransform((~body).astype(np.uint8), cv2.DIST_L2, 5) <= reach + 0.5)
        p["reach"] = reach
    if excl is not None:
        cand &= ~excl
    n2, lab2 = cv2.connectedComponents(cand.astype(np.uint8), connectivity=8)
    ids = np.unique(lab2[dilate(body, 2) & cand])
    outline = np.isin(lab2, ids[ids > 0])
    no, labo, sto, _ = cv2.connectedComponentsWithStats(outline.astype(np.uint8), connectivity=8)
    for i in range(1, no):
        if sto[i, cv2.CC_STAT_AREA] < 40:
            outline[labo == i] = False            # stray specks are not outline
    if p.get("clip_full") is not None:            # the page or panel edge the source effect is cut by
        cl = p["clip_full"][y0:y1, x0:x1]
        body &= ~cl
        outline &= ~cl
    # pinholes inside a body (anti-aliasing, a grey pixel) are body
    nh, labh, sth, _ = cv2.connectedComponentsWithStats((~body).astype(np.uint8), connectivity=4)
    for i in range(1, nh):
        bx, by, bw, bh, ar = (int(v) for v in sth[i])
        if ar < 40 and bx > 0 and by > 0 and bx + bw < w and by + bh < h:
            body[labh == i] = True
            outline[labh == i] = False
    crop = plate.copy()
    m3 = np.stack([mod] * 3, -1)
    heavy = np.zeros_like(body)
    if p.get("thicken"):
        nb = cv2.erode(body.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * p["thicken"] + 1,) * 2)) > 0
        heavy |= dilate(body, 1) & ~nb
        body = nb
    if p.get("fatten"):
        heavy |= dilate(body | outline | heavy, p["fatten"]) & ~body
    restyle = p.get("body", "white") != "white"
    if restyle:
        # The source's letters are not white-bodied: a dot-tone body, or solid black, inside a
        # black line with a white edge. The model is asked for plain hollow letters (it draws
        # those reliably) and the shapes are re-inked here: white edge outward (so counters
        # stay open), a line, and the body filled with tone sampled from the source or black.
        def k(r):
            n = int(round(2 * r)) + 1
            return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n))
        # from the bodies alone: over dark art the "outline" found above is the art itself
        sil = cv2.dilate(cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_CLOSE, k(1)), k(0.5))
        up = cv2.resize(sil.astype(np.float32), None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
        up = (cv2.GaussianBlur(up, (0, 0), 1.6) > 0.5).astype(np.uint8)
        down = lambda m: cv2.resize(m.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA)[..., None]
        a_h = down(cv2.dilate(up, k(p["edge_white"] * 4))) if p["edge_white"] > 0 else down(up)
        a_o = down(up)
        a_b = down(cv2.erode(up, k(p["line"] * 4)))
        if p["body"] == "tone":
            tile = p["tone_tile"]
            tile = np.block([[tile, tile[:, ::-1]], [tile[::-1], tile[::-1, ::-1]]])
            fill = np.tile(tile, (h // tile.shape[0] + 1, w // tile.shape[1] + 1))[:h, :w].astype(np.float32)[..., None]
        else:
            fill = 10.0
        cf = crop.astype(np.float32)
        cf = cf * (1 - a_h) + 255 * a_h
        cf = cf * (1 - a_o) + 10 * a_o
        cf = cf * (1 - a_b) + fill * a_b
        crop = cf.round().clip(0, 255).astype(np.uint8)
        outline = a_h[..., 0] > 0.5
        body = a_b[..., 0] > 0.5
    elif heavy.any():
        # small effects come back with one-pixel, stair-stepped outlines: redraw the shapes
        # with a rounded edge (mask upsampled 4x, smoothed, averaged back down)
        def smooth(m):
            up = cv2.resize(m.astype(np.float32), None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
            up = (cv2.GaussianBlur(up, (0, 0), 2.2) > 0.5).astype(np.float32)
            return np.clip(cv2.resize(up, (m.shape[1], m.shape[0]), interpolation=cv2.INTER_AREA), 0, 1)
        outline = outline | heavy
        ab = smooth(body)
        ao = np.clip(smooth(body | outline) - ab, 0, 1)[..., None]
        ab = ab[..., None]
        cf = crop.astype(np.float32)
        cf = cf * (1 - ab) + 255 * ab
        cf = cf * (1 - ao) + 12 * ao
        crop = cf.round().clip(0, 255).astype(np.uint8)
    else:
        soft = dilate(outline, 1)
        crop[soft] = np.minimum(crop[soft], m3[soft])
        crop[body] = 255
        edge_px = dilate(body, 1) & ~body & ~outline & dilate(outline, 1)
        crop[edge_px] = m3[edge_px]
    out = page.copy()
    out[y0:y1, x0:x1] = crop
    full = np.zeros((H, W), bool)
    full[y0:y1, x0:x1] = body | outline
    for c in comps:
        c["bbox"] = [c["bbox"][0] + x0, c["bbox"][1] + y0, c["bbox"][2] + x0, c["bbox"][3] + y0]
        c["cx"] += x0
        c["cy"] += y0
    return out, full, comps, int(body.sum())


def composite_shapes(page: np.ndarray, result_crop: np.ndarray, box, hull_full: np.ndarray, p: dict,
                     keep: set[int], drop: set[int]):
    """Lettering taken as whole shapes: line, body and edge together, exactly as the model drew them.

    For effects whose letters are not plain ink: bodies filled with dot tone, a white edge
    round a black line, letters on a black ground. `letters` takes only ink darker than the
    page and `hollow` only white bodies, so neither can carry a tone-filled letter across.
    Here a shape is whatever differs from the page once fine dot patterns are averaged out,
    hangs together, and sits on the hull. Its holes are filled, so the whole letter comes over.
    Only use it on a restored plate: art the model redrew differently under the old lettering,
    if it touches a letter, comes with it.
    """
    from .common import fill_holes
    x0, y0, x1, y1 = box
    H, W = page.shape[:2]
    plate = page[y0:y1, x0:x1]
    gr = cv2.GaussianBlur(cv2.cvtColor(result_crop, cv2.COLOR_RGB2GRAY), (0, 0), 1.6).astype(np.int16)
    gp = cv2.GaussianBlur(cv2.cvtColor(plate, cv2.COLOR_RGB2GRAY), (0, 0), 1.6).astype(np.int16)
    hull = hull_full[y0:y1, x0:x1]
    changed = (np.abs(gr - gp) > p["diff"]) & dilate(hull, p["reach"])
    if p.get("exclude_full") is not None:
        changed &= ~p["exclude_full"][y0:y1, x0:x1]
    changed = cv2.morphologyEx(changed.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    changed = cv2.morphologyEx(changed, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) > 0
    sil = fill_holes(changed)
    n, lab, st, cen = cv2.connectedComponentsWithStats(sil.astype(np.uint8), connectivity=8)
    h, w = sil.shape
    comps = []
    for i in range(1, n):
        bx, by, bw, bh, ar = (int(v) for v in st[i])
        if ar < p["min_area"]:
            continue
        c = lab == i
        inh = float((c & hull).sum()) / ar
        edge = (bx == 0 and x0 > 0) or (by == 0 and y0 > 0) or (bx + bw == w and x1 < W) or (by + bh == h and y1 < H)
        comps.append({"label": i, "area": ar, "bbox": [bx, by, bx + bw, by + bh], "cx": float(cen[i][0]), "cy": float(cen[i][1]),
                      "seeded": inh >= 0.25, "edge": edge})
    comps.sort(key=lambda c: (c["bbox"][1] // 8, c["bbox"][0]))
    kept = np.zeros((h, w), bool)
    for idx, c in enumerate(comps, 1):
        c["id"] = idx
    keep = set(keep) | _ids_at(comps, lab, p.get("keep_at"), x0, y0)
    drop = set(drop) | _ids_at(comps, lab, p.get("drop_at"), x0, y0)
    for idx, c in enumerate(comps, 1):
        c["kept"] = (idx in keep) if keep else (c["seeded"] and idx not in drop)
        if idx in drop:
            c["kept"] = False
        if c["kept"]:
            kept |= lab == c["label"]
    if p.get("clip_full") is not None:
        kept &= ~p["clip_full"][y0:y1, x0:x1]
    alpha = cv2.GaussianBlur(dilate(kept, 1).astype(np.float32), (0, 0), 0.7)[..., None]
    out = page.copy()
    out[y0:y1, x0:x1] = (plate * (1 - alpha) + result_crop * alpha).round().clip(0, 255).astype(np.uint8)
    full = np.zeros((H, W), bool)
    full[y0:y1, x0:x1] = kept
    for c in comps:
        c["bbox"] = [c["bbox"][0] + x0, c["bbox"][1] + y0, c["bbox"][2] + x0, c["bbox"][3] + y0]
        c["cx"] += x0
        c["cy"] += y0
    return out, full, comps, 0


def _letters_preview(result_crop, labels_mask_full, comps, box, path, a=None):
    from . import budget
    from .view import _font, ruler_view, save_view
    x0, y0, x1, y1 = box
    fit = budget.fit(a, x1 - x0, y1 - y0, max(1.0, min(6.0, round(900 / max(x1 - x0, y1 - y0), 1))))
    scale = fit.scale
    view = ruler_view(tint(result_crop, labels_mask_full[y0:y1, x0:x1], (40, 170, 70), 0.45), x0, y0, scale, None, False)
    d = ImageDraw.Draw(view)
    f = _font(13)
    for c in comps:
        col = (0, 110, 0) if c["kept"] else (200, 30, 30)
        d.text((40 + (c["cx"] - x0) * scale - 4, 18 + (c["cy"] - y0) * scale - 6), str(c["id"]), fill=col, font=f,
               stroke_width=2, stroke_fill=(255, 255, 255))
    save_view(view, path, fit)


def composite(page: np.ndarray, result_crop: np.ndarray, box, editable: np.ndarray, mode: str,
              must: np.ndarray | None, diff_thresh: int, diff_grow: int, feather: float,
              ink: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Pixel-replacing rules (see module docstring). Clipped to `editable`."""
    x0, y0, x1, y1 = box
    orig = page[y0:y1, x0:x1]
    ed = editable[y0:y1, x0:x1]
    if mode == "hull":
        take = ed.copy()
    elif mode == "ink":
        g = cv2.cvtColor(result_crop, cv2.COLOR_RGB2GRAY)
        dark = (g < ink["thresh"]) if ink["polarity"] == "dark" else (g > ink["thresh"])
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ink["stroke"], ink["stroke"]))
        core = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, k) > 0
        letters = dark & dilate(core, ink["reach"])
        take = dilate(letters, diff_grow) & ed
        if must is not None:
            take |= must[y0:y1, x0:x1] & ed
    else:
        d = np.abs(result_crop.astype(np.int16) - orig.astype(np.int16)).max(axis=2)
        changed = d > diff_thresh
        changed = cv2.morphologyEx(changed.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
        take = dilate(changed, diff_grow) & ed
        if must is not None:
            take |= must[y0:y1, x0:x1] & ed
    alpha = take.astype(np.float32)
    if feather > 0:
        soft = cv2.GaussianBlur(alpha, (0, 0), feather)
        alpha = np.where(ed, np.maximum(alpha, soft), 0.0)  # never bleed outside editable
    out = page.copy()
    a3 = alpha[..., None]
    out[y0:y1, x0:x1] = (orig * (1 - a3) + result_crop * a3).round().clip(0, 255).astype(np.uint8)
    full = np.zeros(page.shape[:2], bool)
    full[y0:y1, x0:x1] = alpha > 0
    return out, full


def composite_changed(page: np.ndarray, crop: np.ndarray, result_crop: np.ndarray, box, editable: np.ndarray,
                      low: float = 5, high: float = 16, seed: float = 40, exact: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """For colour art: everything the model changed, whole, with its soft edge, and nothing else.

    The other rules take what lies under a mask or what is darker than the page. A glowing, graded letter is neither, and English letters do not stand
    where the source's strokes stood: cut out along those, a good CRASH! came back in slices. Here the model's picture is compared with what it was shown.
    A place that differs plainly inside the mask pulls in all the change that hangs together with it (removed source strokes, new letters, their glow),
    also past the mask's edge. `exact` is for two pictures that are equal wherever nothing was drawn (over.py): no grain to allow for, so the cut is close. Grain and compression noise are smoothed before comparing, so the art between and around the letters stays the page's own."""
    x0, y0, x1, y1 = box
    soft = lambda a, sigma: cv2.GaussianBlur(a, (0, 0), sigma)  # noqa: E731
    orig, res = crop.astype(np.float32), result_crop.astype(np.float32)
    ed = editable[y0:y1, x0:x1]
    if (~ed).mean() > 0.05:                                       # the model's small drift in colour, measured where it had nothing to do
        res = np.clip(res - np.median((soft(res, 6) - soft(orig, 6))[~ed], axis=0), 0, 255)
    # a redrawn outline sits up to a pixel beside the old one: only what no neighbour of the place explains is a change
    was, now, near = soft(orig, 0.6 if exact else 1.6), soft(res, 0.6 if exact else 1.6), np.ones((3, 3), np.uint8)
    beyond = np.maximum(now - cv2.dilate(was, near), cv2.erode(was, near) - now).clip(0).max(axis=2)
    apart = np.abs(now - was).max(axis=2)
    d = np.where(dilate(beyond > low, 3), apart, 0)
    n, lab = cv2.connectedComponents((d > low).astype(np.uint8))
    keep = np.zeros(n, bool)
    keep[np.unique(lab[(beyond > seed) & ed])] = True
    keep[0] = False
    region = keep[lab]
    region &= dilate(region & (beyond > high), 14)                   # a glow ends near its letter; redrawn grain and cloth farther off hang on by a thread
    body = cv2.morphologyEx(((d > high) & region).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 1) if exact else (5, 5), np.uint8)).astype(np.float32)
    alpha = np.maximum(soft((np.clip((d - low) / (high - low), 0, 1) * region).astype(np.float32), 0.5 if exact else 1.2), body)
    if not exact:                                                 # the last, faint reach of the old word's glow: left behind, it is a shadow of that word on an even ground
        rim = dilate(region & (beyond > high), 9)
        alpha = np.maximum(alpha, soft((np.clip((apart - 1.5) / 5, 0, 1) * rim).astype(np.float32), 1.2) * rim)
    alpha[alpha < 0.02] = 0
    if not exact:                                                 # the model gives an even ground back a shade off, not everywhere alike: take the shade from the untouched page close by
        still = (~dilate(alpha > 0, 2) & (apart < 16)).astype(np.float32)
        shade = np.zeros_like(res)
        for reach in (60, 18):                                    # the middle of a large word has untouched page only far off; near one, the near counts
            weight = soft(still, reach)
            here = soft((orig - res) * still[..., None], reach) / np.maximum(weight, 1e-3)[..., None]
            shade += (here - shade) * np.clip(weight / 0.1, 0, 1)[..., None]
        res = np.clip(res + np.clip(shade, -14, 14), 0, 255)
        now = soft(res, 1.6)
    out = page.copy()
    a3 = alpha[..., None]
    new = (page[y0:y1, x0:x1] * (1 - a3) + res * a3).round().clip(0, 255).astype(np.uint8)
    # bare paper and plain black: the model returns them a step or two off, and the old word shows as a ghost. The page's own colour goes there
    touched = dilate(alpha > 0, 7)
    for c in [] if exact else flat_grounds(crop):
        plain = touched & (np.abs(now - c).max(axis=2) <= 5)
        new[plain] = c.astype(np.uint8)
        alpha[plain] = 1
    out[y0:y1, x0:x1] = new
    full = np.zeros(page.shape[:2], bool)
    full[y0:y1, x0:x1] = alpha > 0
    return out, full


def flat_grounds(crop: np.ndarray, share: float = 0.03) -> list:
    """Colours that cover at least that share of the crop in areas without any grain, as paper, gutters and plain black do."""
    k = np.ones((7, 7), np.uint8)
    even = (cv2.dilate(crop, k) == cv2.erode(crop, k)).all(axis=2)
    if even.mean() < share:
        return []
    cols, n = np.unique(crop[even].reshape(-1, 3), axis=0, return_counts=True)
    return [c.astype(np.float32) for c, m in zip(cols, n) if m >= share * even.size]


def footprint(mask: np.ndarray):
    ys, xs = np.nonzero(mask)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None


def grow_to_source(page: np.ndarray, out: np.ndarray, letters: np.ndarray, target, max_scale: float, keep_out: np.ndarray | None = None):
    """The image model tends to draw the English smaller than the effect it replaces. Lift
    the lettering that was composited (everything `out` changed, plus the letters mask),
    enlarge it until its longest side is the source's, and set it down again on the page.
    Returns (out, letters, scale, note); scale 1.0 means nothing was done."""
    lb = footprint(letters)
    if lb is None or target is None:
        return out, letters, 1.0, "nothing to measure"
    lw, lh = lb[2] - lb[0], lb[3] - lb[1]
    tw, th = target[2] - target[0], target[3] - target[1]
    want = max(tw, th) / max(lw, lh)
    # never past the source on its short side by much: a wide English word replacing a tall
    # column is as long as it will get
    want = min(want, 1.15 * tw / lw, 1.15 * th / lh) if min(tw / lw, th / lh) < want else want
    s = min(max_scale, want)
    if s < 1.08:
        return out, letters, 1.0, "close enough"
    H, W = page.shape[:2]
    changed = (np.abs(out.astype(np.int16) - page.astype(np.int16)).max(axis=2) > 6) & dilate(letters, 6)
    lay = dilate(letters, 1) | changed
    b = footprint(lay)
    pad = 3
    bx0, by0, bx1, by1 = max(0, b[0] - pad), max(0, b[1] - pad), min(W, b[2] + pad), min(H, b[3] + pad)
    rgb = out[by0:by1, bx0:bx1]
    al = cv2.GaussianBlur(lay[by0:by1, bx0:bx1].astype(np.float32), (0, 0), 0.6)
    nw, nh = int(round((bx1 - bx0) * s)), int(round((by1 - by0) * s))
    rgb2 = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_CUBIC)
    al2 = np.clip(cv2.resize(al, (nw, nh), interpolation=cv2.INTER_CUBIC), 0, 1)
    m2 = cv2.resize(letters[by0:by1, bx0:bx1].astype(np.uint8) * 255, (nw, nh), interpolation=cv2.INTER_LINEAR) > 127
    # where: the model's own centre, moved only as far as needed to sit inside the source's
    # footprint on each axis (or centred on it where the English is larger)
    def place(c, size, t0, t1, limit):
        lo, hi = t0 + size / 2, t1 - size / 2
        c = (t0 + t1) / 2 if lo > hi else min(max(c, lo), hi)
        return int(round(min(max(c - size / 2, 0), limit - size)))
    lcx, lcy = (lb[0] + lb[2]) / 2, (lb[1] + lb[3]) / 2
    # the lettering's own box inside the layer, scaled
    ox, oy = (lb[0] - bx0) * s, (lb[1] - by0) * s
    px = place(lcx, lw * s, target[0], target[2], W) - int(round(ox))
    py = place(lcy, lh * s, target[1], target[3], H) - int(round(oy))
    px, py = min(max(px, 0), W - nw), min(max(py, 0), H - nh)
    if nw > W or nh > H:
        return out, letters, 1.0, "would not fit on the page"
    new = page.copy()
    a = al2[..., None]
    if keep_out is not None:
        a = a * (~keep_out[py:py + nh, px:px + nw])[..., None]
        m2 = m2 & ~keep_out[py:py + nh, px:px + nw]
    new[py:py + nh, px:px + nw] = (new[py:py + nh, px:px + nw] * (1 - a) + rgb2 * a).round().clip(0, 255).astype(np.uint8)
    full = np.zeros((H, W), bool)
    full[py:py + nh, px:px + nw] = m2
    return new, full, s, f"{lw}x{lh} -> {int(round(lw * s))}x{int(round(lh * s))}"


_TAIL = (r"(leg|stroke|tail|foot|arm|end|stem|bar)s? of (the )?(final|last|end|closing)[^.;]{0,60}(stretch|extend|taper|needle|trail|sweep|long|run|elongat|point)"
         r"|(final|last) (letter|[a-z])\b[^.;]{0,50}(stretch|extend|trail|long thin|needle|elongat|drawn out|long taper)"
         r"|(ends?|ending|finish\w*|trail\w*) (in|into|with|off) (a|one) (long|thin|tapering|needle|sharp)[^.;]{0,40}(tail|needle|spike|wedge)"
         r"|long (thin |tapering |tapered )*(tail|spike|wedge)")
_NOT = r"\b(no|not|never|without|avoid|nor)\b[^.;]{0,60}$"


def asks_for_tail(prompt: str) -> str | None:
    """The words of an effect prompt that ask for a long tail on the English, or None.

    A page shipped two CHEERs whose last R ran on into the long stroke of the Japanese below it: the stroke had been
    erased, and the prompt asked for it back ("the leg of the final R stretches into a long thin needle point where the
    wedge ended"), to cover the source's ground. On other pages a tail is the best thing on the page: there the
    letters fill the length and the last one only ends in a point. So this warns; `readback` judges. Only the requirements
    are read: before them a prompt describes the source, whose strokes do have tails."""
    import re
    i = prompt.lower().find("requirements")
    if i < 0:
        return None
    s = prompt[i:]
    for m in re.finditer(_TAIL, s, re.I):
        if not re.search(_NOT, s[max(0, m.start() - 80):m.start()], re.I) and "remove" not in s[max(0, m.start() - 60):m.start()].lower() \
                and "erase" not in s[max(0, m.start() - 60):m.start()].lower():
            return m.group(0)
    return None


def wants_white_bodies(prompt: str) -> bool:
    import re
    return bool(re.search(r"hollow|white inside|paper[- ]white|white bod|bodies (are |left )?white|inside(s are| is)? (plain |paper |solid |opaque )*white|white (blade|fill)", prompt, re.I))


def fill_see_through(page, out, letters, result_crop, box, hull, src_crop, a, lp, drop):
    """(out, letters, px repaired). White-bodied letters set with `letters` over tone or dark art, made opaque.

    `letters` fills a body only where the outline closes, and over art it does not (2026-12-21: 1 hollow effect in 7 had
    been set this way). `composite_hollow` finds the same letters from their white bodies; where its bodies are white and
    the page as lettered is not, its pixels are taken. Nothing is changed when the bodies already are white."""
    hp = {"white": a.white, "dark": a.ink_thresh, "ring": a.ring, "band": 6, "min_area": max(a.min_area, 60), "thicken": 0, "fatten": 0,
          "exclude_full": lp.get("exclude_full"), "clip_full": None, "keep_at": None, "drop_at": lp["drop_at"], "body": "white",
          "edge_white": a.white_edge, "line": a.line}
    h_out, h_letters, _, _ = composite_hollow(page, result_crop, box, hull, src_crop, hp, set(), set())
    g = lambda m: cv2.cvtColor(m, cv2.COLOR_RGB2GRAY)
    white = h_letters & (g(h_out) >= 225)
    bad = white & (g(out) < 190)
    n = int(bad.sum())
    if n < 150 or n < 0.04 * int(white.sum()):
        return out, letters, 0
    out = out.copy()
    out[h_letters] = h_out[h_letters]
    return out, letters | h_letters, n


def _is_box(text: str) -> bool:
    parts = str(text).split(",")
    return len(parts) == 4 and all(p.strip().lstrip("-").replace(".", "", 1).isdigit() for p in parts)


def asks_for_blur(prompt: str) -> bool:
    """Does it ask for smeared letters? "no blur", "do not blur" and the blurred ground behind them do not count."""
    import re
    return any(not re.search(r"\b(no|not|without|never|don't|keep|preserve|leave)\b[^.;]*$", prompt[:m.start()].lower())
               for m in re.finditer(r"(?i)\b(motion|speed|brushed motion)[- ]?(blur|shadow|smear)|\b(blurred|smeared) (letters|lettering|strokes|edges)|\bdark outline, softness\b", prompt))


def cmd_edit(a) -> None:
    src = load_rgb(a.image)                       # what the model sees
    page = load_rgb(a.onto) if a.onto else src    # what the result is drawn on
    if page.shape != src.shape:
        die("--onto must be the same size as the image")
    H, W = page.shape[:2]
    box = parse_box(a.box, page.shape)
    x0, y0, x1, y1 = box
    if not os.path.exists(a.mask) and _is_box(a.mask):       # a plain box will do for --composite changed
        editable = np.zeros((H, W), bool)
        mx0, my0, mx1, my1 = parse_box(a.mask, page.shape)
        editable[my0:my1, mx0:mx1] = True
    else:
        editable = load_mask(a.mask, (H, W))
    if not editable[y0:y1, x0:x1].any():
        die("the mask has no pixels inside --box")
    outside = editable.copy()
    outside[y0:y1, x0:x1] = False
    if outside.any():
        die("the mask extends outside --box; widen the box so the model sees all of it")
    must = load_mask(a.must, (H, W)) if a.must else None
    prompt = open(a.prompt_file).read().strip() if a.prompt_file else a.prompt
    looked = None
    if getattr(a, "look", None):
        from . import looks
        looked = looks.reference(a.look, os.path.dirname(os.path.abspath(a.image)))
        prompt = (prompt or "") + looked[1]
    if not prompt:
        die("give --prompt or --prompt-file")
    # the two prompt faults that cost the most pages, caught before the call is paid for
    low = prompt.lower()
    if a.composite in ("letters", "hollow", "shapes") and not a.reuse:
        tail = asks_for_tail(prompt)
        if tail:
            print(f"NOTE: the prompt asks for a tail on the English: \"{tail}\". It works only one way (looked at on 11 pages): the LETTERS run "
                  "the whole length of the source's stroke, each a step smaller than the one before, and the last one merely ENDS in a sharp point no "
                  "longer than its own body. Letters bunched at the top with a bare spike below them read as leftover Japanese. Say so in the prompt; "
                  "`readback` prints TAIL when it came back the wrong way.")
        if "measured on the original" not in low and "sound effect" in low:      # asides and signs have no stroke mask to measure
            print("WARNING: the prompt has no measured style sentence. Run `mt sfxdescribe` on this effect and paste what it "
                  "prints; prompts that only name a look come back heavier, rounder or with the wrong fill.")
        import re as _re
        if a.onto and os.path.realpath(a.onto) != os.path.realpath(a.image) and _re.search(
                r"\b(in|into|inside|within|on) the (cleared|empty|blank)( white)? (area|space|spot|balloon)", low):
            print("WARNING: the prompt speaks of a cleared area, but the model is shown the uncleaned image "
                  f"({os.path.basename(a.image)}). It will write beside the Japanese. Say \"replace\" and where, or send the cleaned plate.")
    if not a.reuse and asks_for_blur(prompt):
        print("NOTE: the prompt asks for a blur or a smear. An image model answers that with a soft edge all round or with brush streaks, never with letters "
              "smeared one way. Ask for crisp letters, then `mt blur` gives them the original's smear, measured, in three seconds.")
    cw, ch = x1 - x0, y1 - y0
    rw, rh = request_size(cw, ch, a.target_px)
    crop = src[y0:y1, x0:x1]
    crop_up = cv2.resize(crop, (rw, rh), interpolation=cv2.INTER_LANCZOS4)
    mask_up = cv2.resize(dilate(editable[y0:y1, x0:x1], a.mask_grow).astype(np.uint8) * 255, (rw, rh),
                         interpolation=cv2.INTER_NEAREST)
    rgba = np.dstack([crop_up, np.where(mask_up > 127, 0, 255).astype(np.uint8)])  # transparent = editable
    images = [_png(crop_up)]
    for ref in [*(a.ref or []), *([looked[0]] if looked else [])]:
        r = load_rgb(ref)
        if a.ref_box and not (looked and ref == looked[0]):
            rx0, ry0, rx1, ry1 = parse_box(a.ref_box, r.shape)
            r = cv2.resize(r[ry0:ry1, rx0:rx1], (rw, rh), interpolation=cv2.INTER_LANCZOS4)
        images.append(_png(r))
    os.makedirs(a.work, exist_ok=True)
    tag = a.tag
    if os.sep in tag or "/" in tag or tag in ("", ".", ".."):
        die(f"--tag {tag!r} must be a plain name: it becomes part of file names under --work")
    if a.reuse:
        # A reused reply is a picture of ONE crop. With another --box it would be pasted over the wrong place.
        try:
            with open(os.path.join(a.work, f"{tag}.receipt.json")) as fh:
                was = json.load(fh)[0]
            if list(was.get("box") or box) != list(box) or was.get("request_size", f"{rw}x{rh}") != f"{rw}x{rh}":
                die(f"--reuse: the saved reply for tag {tag!r} was made for --box {','.join(map(str, was.get('box')))}, not "
                    f"{','.join(map(str, box))}. Reuse it with that box, or drop --reuse to ask the model again (a paid call).")
        except (OSError, ValueError, IndexError, AttributeError, TypeError):
            pass
    Image.fromarray(crop_up).save(os.path.join(a.work, f"{tag}.input.png"))
    Image.fromarray(rgba).save(os.path.join(a.work, f"{tag}.mask.png"))
    lp = {"polarity": a.ink_polarity, "thresh": a.ink_thresh, "stroke": a.ink_stroke, "reach": a.ink_reach if a.ink_reach is not None else (16 if a.composite == "letters" else 7),
          "darker": a.darker, "edge": a.edge, "feather": a.feather, "halo": a.halo, "min_area": a.min_area,
          "fill": not a.no_fill}
    if a.exclude:
        ex = np.zeros((H, W), bool)
        for path in a.exclude:
            ex |= load_mask(path, (H, W))
        lp["exclude_full"] = ex
    keep, drop = parse_ids(a.keep_ids), parse_ids(a.drop_ids)
    from .common import parse_pts
    lp["keep_at"] = parse_pts(a.keep_at) if a.keep_at else None
    lp["drop_at"] = parse_pts(a.drop_at) if a.drop_at else None
    receipts = []
    for i in range(1, a.n + 1):
        raw_path = os.path.join(a.work, f"{tag}.v{i}.raw.png")
        t0 = time.time()
        if a.reuse:
            if not os.path.exists(raw_path):
                die(f"--reuse: there is no saved reply at {raw_path}, so nothing can be reused and NO paid call was made. "
                    "Check --tag and --work (and --n), or drop --reuse to ask the model.")
            with open(raw_path, "rb") as fh:
                raw = fh.read()
            source = "reused"
        else:
            raw = call_edit(a.model, prompt, images, None if a.no_mask else _png(rgba), f"{rw}x{rh}", a.quality,
                            timeout=a.timeout)
            with open(raw_path, "wb") as fh:
                fh.write(raw)
            source = "model"
        res = np.array(Image.open(io.BytesIO(raw)).convert("RGB"))
        got = (res.shape[1], res.shape[0])
        res_small = cv2.resize(res, (cw, ch), interpolation=cv2.INTER_AREA)
        note = "off"
        if not a.no_align:
            stable = ~dilate(editable[y0:y1, x0:x1], 6)
            if stable.mean() > 0.08:
                res_small, note = _align(res_small, crop, stable)
            else:
                note = "skipped (too little unmasked context in the box)"
        out_path = a.out if a.n == 1 else "%s.v%d%s" % (*os.path.splitext(a.out)[:1], i, os.path.splitext(a.out)[1])
        save_rgb(res_small, os.path.join(a.work, f"{tag}.v{i}.crop.png"))
        rec = {"tag": tag, "variant": i, "model": a.model, "quality": a.quality, "source": source, "box": list(box),
               "request_size": f"{rw}x{rh}", "returned_size": f"{got[0]}x{got[1]}", "align": note,
               "composite": a.composite, "input_sha256": sha256_file(a.image), "prompt": prompt, "out": out_path}
        head = f"[{tag} v{i}] {a.model} {rw}x{rh} -> returned {got[0]}x{got[1]} in {round(time.time() - t0, 1)}s ({source}); align {note}"
        if a.composite in ("letters", "hollow", "shapes"):
            if a.composite == "shapes":
                sp = {"diff": a.diff_thresh, "reach": 14, "min_area": max(a.min_area, 30), "exclude_full": lp.get("exclude_full"),
                      "keep_at": lp["keep_at"], "drop_at": lp["drop_at"],
                      "clip_full": load_mask(a.clip, (H, W)) if a.clip else None}
                out, letters, comps, halo_px = composite_shapes(page, res_small, box, editable, sp, keep, drop)
            elif a.composite == "hollow":
                hp = {"white": a.white, "dark": a.ink_thresh, "ring": a.ring, "band": 6, "min_area": max(a.min_area, 14),
                      "thicken": a.thicken, "fatten": a.fatten, "exclude_full": lp.get("exclude_full"),
                      "clip_full": load_mask(a.clip, (H, W)) if a.clip else None,
                      "keep_at": lp["keep_at"], "drop_at": lp["drop_at"],
                      "body": a.body, "edge_white": a.white_edge, "line": a.line}
                if a.body == "tone":
                    if not a.tone_box:
                        die("--body tone needs --tone-box: a patch of flat dot tone in the source to fill the letters with")
                    tx0, ty0, tx1, ty1 = parse_box(a.tone_box, src.shape)
                    hp["tone_tile"] = cv2.cvtColor(src[ty0:ty1, tx0:tx1], cv2.COLOR_RGB2GRAY)
                hp["weld"] = not a.no_weld
                out, letters, comps, halo_px = composite_hollow(page, res_small, box, editable, crop, hp, keep, drop)
                rec["outline_px"] = hp.get("reach")
                if hp.get("welded"):
                    rec["welded_px"] = hp["welded"]
                    print(f"  JOINTS CLOSED: {hp['welded']} px of fine lines inside the letters, where the model drew each slab with an edge of its own, were painted "
                          "white. If a line that parts two letters went with them, --no-weld leaves them all.")
            else:
                out, letters, comps, halo_px = composite_letters(page, res_small, box, editable, lp, keep, drop)
                if wants_white_bodies(prompt) and not a.no_fill:
                    out, letters, seen = fill_see_through(page, out, letters, res_small, box, editable, crop, a, lp, drop)
                    rec["see_through_px"] = seen
                    if seen:
                        print(f"  SEE-THROUGH REPAIRED: the prompt asks for white letters, and {seen} px of their bodies had the art or tone behind showing "
                              "through (over tone or dark art an outline breaks up and `letters` cannot fill it). They were taken from the "
                              "model's picture as `--composite hollow` does. Look at the preview; for a hollow effect over art use `--composite hollow`.")
            # footprint: the English should cover about what the source effect covered
            fp_line = ""
            lb = footprint(letters)
            if lb is not None:
                tgt = footprint(load_mask(a.grow_to, (H, W))) if a.grow_to else None
                if tgt:
                    span_l, span_r = max(lb[2] - lb[0], lb[3] - lb[1]), max(tgt[2] - tgt[0], tgt[3] - tgt[1])
                    fp_line = (f"  footprint: English {lb[2] - lb[0]}x{lb[3] - lb[1]} px against the source effect's "
                               f"{tgt[2] - tgt[0]}x{tgt[3] - tgt[1]} ({span_l / span_r:.0%} of its longest side)")
                    if a.composite == "hollow" and a.body == "tone":
                        fp_line += "; not grown (a tone body would change its dot pitch): ask the model for it larger" if span_l < 0.9 * span_r else ""
                    else:
                        clipm = load_mask(a.clip, (H, W)) if a.clip else None
                        if lp.get("exclude_full") is not None:
                            clipm = lp["exclude_full"] if clipm is None else (clipm | lp["exclude_full"])
                        out, letters, sc, gnote = grow_to_source(page, out, letters, tgt, a.grow_max, clipm)
                        fp_line += f"; grown {sc:.2f}x ({gnote})" if sc > 1 else f"; not grown ({gnote})"
                        rec["grown"] = sc
            letters_path = os.path.join(a.work, f"{tag}.v{i}.letters.png") if a.n > 1 else os.path.join(a.work, f"{tag}.letters.png")
            save_mask(letters, letters_path)
            prev = letters_path.replace(".letters.png", ".letters.preview.png")
            _letters_preview(res_small, letters, comps, box, prev, a)
            kept = [c for c in comps if c["kept"]]
            over = int((letters & ~editable).sum())
            runs_off = [c["id"] for c in kept if c["edge"]]
            rec.update({"letters_px": int(letters.sum()), "components": [{k: c[k] for k in ("id", "bbox", "area", "seeded", "kept")} for c in comps],
                        "letters_outside_hull_px": over, "halo_px": halo_px, "letters_mask": letters_path})
            print(f"{head}\n  lettering: {len(kept)} of {len(comps)} component(s) kept, {int(letters.sum())} px; "
                  f"{over} px lie outside the hull (kept whole, not clipped)" + ((f"; opaque white body: {halo_px} px" if a.composite == "hollow" else f"; white body/outline carried over: {halo_px} px") if halo_px else ""))
            for c in comps:
                print(f"    #{c['id']:<3} {'keep' if c['kept'] else 'drop'}  bbox {c['bbox']}  area {c['area']}"
                      + ("" if c["seeded"] else "  (starts outside the hull)") + (f"  dark ring {c['ringed']}" if "ringed" in c else "") + ("  (thin sliver, not a letter body)" if c.get("sliver") else "") + ("  (paper enclosed by lines already on the page)" if c.get("enclosed_paper") else "") + ("  (source lettering the model redrew)" if c.get("copied") else "") + ("  (speck away from any letter)" if c.get("stray") else "")
                      + ("  RUNS OFF THE CROP" if c["edge"] and c["kept"] else ""))
            if fp_line:
                print(fp_line)
            if runs_off:
                print(f"  WARNING: component(s) {runs_off} touch the crop edge — the word is cut by --box; widen it and re-run")
            if not kept:
                print("  WARNING: no lettering found inside the hull — look at the raw reply")
            print(f"  preview (kept green, dropped red) -> {prev}\n  letters mask -> {letters_path}\n  -> {out_path}")
        else:
            if a.composite == "changed":
                out, taken = composite_changed(page, crop, res_small, box, editable)
                edge = np.abs(out[y0:y1, x0:x1].astype(np.int16) - page[y0:y1, x0:x1]).max(axis=2) > 40
                edge[2:-2, 2:-2] = False
                if not taken.any():
                    print("  WARNING: the model changed nothing inside the mask: look at the raw reply")
                elif edge.any():
                    print("  WARNING: the change reaches the edge of --box: the word may be cut there. Widen the box and run again")
            else:
                out, taken = composite(page, res_small, box, editable, a.composite, must, a.diff_thresh, a.diff_grow,
                                       a.feather, lp)
            changed_outside = int((np.abs(out.astype(np.int16) - page.astype(np.int16)).max(axis=2) > 0)[~editable].sum())
            rec.update({"pixels_taken": int(taken.sum()), "editable_pixels": int(editable.sum()),
                        "changed_outside_mask": changed_outside})
            print(f"{head}; took {rec['pixels_taken']}/{rec['editable_pixels']} editable px; "
                  f"changed outside mask: {changed_outside} -> {out_path}")
        save_rgb(out, out_path)
        rec["seconds"] = round(time.time() - t0, 1)
        receipts.append(rec)
    write_json(receipts, os.path.join(a.work, f"{tag}.receipt.json"))
