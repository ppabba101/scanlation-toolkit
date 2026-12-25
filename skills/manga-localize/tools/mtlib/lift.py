"""lift: take whole hollow letters (light body, dark outline) out of a finished `edit` call and lay them on a clean plate.

`edit --composite shapes` can drop or break outlines where the letters cross lines or tone, and brings back the model's own
redrawing of the art. Here each letter is named by one point inside its body: the body is flooded in the model's picture, the
ink that touches it is followed for no more than an outline's width, and nothing else comes along."""
from __future__ import annotations

import json
import os

import cv2
import numpy as np

from .common import die

F = 4                                                   # worked at 4x, so a one-pixel gap between two letters stays a gap


def letters_alpha(crop: np.ndarray, seeds: list, outline: int) -> tuple:
    """Coverage 0..1 of the letters named by crop-pixel seeds, and each letter's body area and box."""
    h, w = crop.shape[:2]
    g = cv2.cvtColor(cv2.resize(crop, (w * F, h * F), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2GRAY)
    n, lab, st, _ = cv2.connectedComponentsWithStats((g > 128).astype(np.uint8), connectivity=4)
    total, info, seen = np.zeros(g.shape, np.uint8), [], {}
    for i, (x, y) in enumerate(seeds):
        X, Y = int(x * F), int(y * F)
        if not (0 <= X < w * F and 0 <= Y < h * F):
            die(f"seed {i + 1} lies outside the edited box")
        k = int(lab[Y, X])
        if k == 0:                                      # on ink: the nearest light pixel within 6 px
            r = 6 * F
            y0, x0 = max(0, Y - r), max(0, X - r)
            ys, xs = np.nonzero(lab[y0:Y + r, x0:X + r])
            if not len(ys):
                die(f"seed {i + 1} is on ink: give a point inside the letter's body")
            j = int(np.argmin((ys + y0 - Y) ** 2 + (xs + x0 - X) ** 2))
            k = int(lab[y0 + ys[j], x0 + xs[j]])
        if k in seen:
            info.append({"seed": i + 1, "same_body_as": seen[k]})
            continue
        seen[k] = i + 1
        body = (lab == k).astype(np.uint8)
        bx, by, bw, bh, area = (int(v) for v in st[k])
        edge = bx == 0 or by == 0 or bx + bw >= w * F or by + bh >= h * F
        dark, grow = (g <= 150).astype(np.uint8), body.copy()
        for _ in range(outline * F):
            grow = cv2.dilate(grow, np.ones((3, 3), np.uint8)) & (dark | body)
        cs, _ = cv2.findContours(grow, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        m = np.zeros_like(body)
        cv2.drawContours(m, cs, -1, 1, -1)
        total |= cv2.dilate(m, np.ones((F + 1, F + 1), np.uint8))
        info.append({"seed": i + 1, "area": area // (F * F), "box": [bx // F, by // F, (bx + bw) // F, (by + bh) // F], "open": edge or area > 0.25 * w * h * F * F})
    return cv2.resize(total.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA), info


def cmd_lift(a) -> None:
    with open(a.receipt) as f:
        rec = json.load(f)
    rec = rec[-1] if isinstance(rec, list) else rec
    x0, y0, x1, y1 = (int(v) for v in rec["box"])
    base = a.receipt[: -len(".receipt.json")]
    crop = cv2.imread(f"{base}.v{rec.get('variant', 1)}.crop.png")
    page = cv2.imread(a.onto)
    if crop is None or page is None:
        die("the call's picture (TAG.v1.crop.png beside the receipt) or the --onto page cannot be read")
    if crop.shape[:2] != (y1 - y0, x1 - x0):
        crop = cv2.resize(crop, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    try:
        seeds = [tuple(float(v) for v in p.split(",")) for p in a.seeds.split(";") if p.strip()]
        seeds = [(x - x0, y - y0) for x, y in seeds]
    except ValueError:
        die('--seeds takes page points like "1340,960;1402,1030", one inside each letter')
    al, info = letters_alpha(crop, seeds, a.outline)
    for i in info:
        if "area" in i:
            b = i["box"]
            i["box"] = [b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0]
        print("  letter", i)
    bad = [i["seed"] for i in info if i.get("open")]
    if bad:
        die(f"letter(s) {bad}: the flood ran out through a gap in the outline or into the background; move the seed, or call the model again")
    if not a.color:                                     # black and white pages stay free of the model's tint
        crop = cv2.cvtColor(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    out, k = page.copy(), al[..., None]
    out[y0:y1, x0:x1] = np.where(k > 0, np.round(crop * k + page[y0:y1, x0:x1] * (1 - k)), page[y0:y1, x0:x1]).astype(np.uint8)
    cv2.imwrite(a.out, out)
    m = np.zeros(page.shape[:2], np.uint8)
    m[y0:y1, x0:x1] = (al > 0).astype(np.uint8) * 255
    cv2.imwrite(os.path.splitext(a.out)[0] + ".letters.png", m)
    print(f"lifted {len([i for i in info if 'area' in i])} letter(s) -> {a.out}")
