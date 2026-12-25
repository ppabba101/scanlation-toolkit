#!/usr/bin/env python3
"""Self-test for lettering on a surface in perspective (`mt quad`, a region's "quad").

Builds made-up boards on a blank page, letters them through the real `mt letter`, and checks by
measurement that the lettering lands on its surface: the right corners, the right direction, the
warnings that should fire. Run it after changing mtlib/surface.py or the surface branch of letter.py:

    python selftest_surface.py [--keep DIR]
"""
import json
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mtlib import surface  # noqa: E402

MT = [sys.executable, os.path.join(HERE, "mt.py")]
W, H = 1400, 2000
BOARDS = {   # corners in page order: top-left, top-right, bottom-right, bottom-left
    "pillar": [[980, 90], [1290, 150], [1250, 1180], [1010, 1230]],        # tall, narrows downward
    "wall": [[90, 1420], [820, 1500], [820, 1650], [90, 1700]],            # long, recedes to the right
    "post": [[180, 250], [300, 270], [300, 1050], [180, 1010]],            # tall, leaning
    "roof": [[420, 300], [860, 240], [900, 420], [400, 520]],              # wide, tilted both ways
}
fails = []


def check(ok: bool, what: str) -> None:
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        fails.append(what)


def corner_err(a, b) -> float:
    a, b = surface.order_page(a), surface.order_page(b)
    diag = float(np.hypot(*(a.max(0) - a.min(0)))) or 1.0
    return float(np.mean(np.hypot(*(a - b).T))) / diag


def letter(d: str, regions: list, name: str):
    job = os.path.join(d, name + ".json")
    json.dump({"source": "source.png", "defaults": {"min_size": 12}, "regions": regions}, open(job, "w"))
    out, layer, rep = (os.path.join(d, f"{name}{e}") for e in (".png", ".layer.png", ".report.json"))
    p = subprocess.run(MT + ["letter", os.path.join(d, "plate.png"), "--job", job, "--out", out, "--layer-out", layer, "--report", rep],
                       capture_output=True, text=True, cwd=d)
    if p.returncode != 0:
        print(p.stdout, p.stderr)
        raise SystemExit("mt letter failed")
    return p.stdout, np.array(Image.open(layer))[..., 3] > 0, {r["id"]: r for r in json.load(open(rep))}


def main() -> None:
    keep = sys.argv[sys.argv.index("--keep") + 1] if "--keep" in sys.argv else None
    d = keep or tempfile.mkdtemp(prefix="mt-surface-")
    os.makedirs(d, exist_ok=True)
    rng = np.random.default_rng(3)
    page = np.full((H, W, 3), 255, np.uint8)
    for q in BOARDS.values():
        m = np.zeros((H, W), np.uint8)
        cv2.fillConvexPoly(m, np.int32(q), 255)
        tex = np.clip(232 + rng.normal(0, 8, (H, W)), 0, 255).astype(np.uint8)
        page[m > 0] = np.stack([tex] * 3, -1)[m > 0]
        cv2.polylines(page, [np.int32(q)], True, (20, 20, 20), 3)
    plate = page.copy()
    # stand-in "source lettering" on the pillar: five blocks down part of the board, in its perspective
    part = [0.2, 0.06, 0.8, 0.715]
    truth = surface.sub_quad(BOARDS["pillar"], part)
    Hm = surface.unit_h(BOARDS["pillar"])
    mask = np.zeros((H, W), np.uint8)
    for i in range(5):
        v0 = 0.06 + i * 0.135
        blk = cv2.perspectiveTransform(np.float32([[[0.2, v0], [0.8, v0], [0.8, v0 + 0.115], [0.2, v0 + 0.115]]]), Hm)[0]
        cv2.fillConvexPoly(mask, np.int32(blk), 255)
    page[mask > 0] = (15, 15, 15)
    Image.fromarray(page).save(os.path.join(d, "source.png"))
    Image.fromarray(plate).save(os.path.join(d, "plate.png"))
    Image.fromarray(mask).save(os.path.join(d, "pillar.text.png"))

    print("1. corners read off the source lettering")
    q = surface.enclosing_quad(mask > 0)
    check(corner_err(q, truth) < 0.02, f"enclosing quad matches the lettering's true place (off {corner_err(q, truth):.1%})")
    dsc = surface.describe(q)
    check(dsc["in_perspective"], "it is recognised as in perspective")
    check(not surface.describe([[100, 100], [400, 100], [400, 300], [100, 300]])["in_perspective"], "a level rectangle is not")
    rot = cv2.boxPoints(((500, 500), (300, 120), 25.0))
    dr = surface.describe(surface.order_page(rot))
    check(dr["turned"] and not dr["in_perspective"], "a rotated rectangle is turned, not in perspective")

    print("2. \"quad\": \"auto\": the English takes the source lettering's place")
    out, ink, rep = letter(d, [{"id": "a", "text": "KUROHAMA", "quad": "auto", "like": "pillar.text.png", "font": "serif-bold"}], "auto")
    e = corner_err(surface.enclosing_quad(ink), truth)
    check(e < 0.06, f"stacked name fills the place, corner to corner (off {e:.1%})")
    check(rep["a"]["stack"] and rep["a"]["surface"]["auto_stacked"], "a short word on a tall surface is stacked without being told")
    check("NOT WHERE" not in out, "no misplacement warning")

    print("3. several lines on one board share its perspective (\"within\")")
    regs = [{"id": "n", "text": "KUROHAMA", "quad": BOARDS["pillar"], "within": [0.14, 0.04, 0.86, 0.74], "stack": True, "font": "serif-bold"},
            {"id": "s", "text": "Academy", "caps": False, "quad": BOARDS["pillar"], "within": [0.14, 0.80, 0.86, 0.88], "font": "sign"}]
    out, ink, rep = letter(d, regs, "within")
    for r in regs:
        want = surface.quad_mask(surface.sub_quad(BOARDS["pillar"], r["within"]), (H, W))
        bb = rep[r["id"]]["ink_bbox"]
        own = np.zeros((H, W), bool)
        own[bb[1]:bb[3] + 1, bb[0]:bb[2] + 1] = ink[bb[1]:bb[3] + 1, bb[0]:bb[2] + 1]
        check(float((own & ~cv2.dilate(want.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)).sum()) / max(1, own.sum()) < 0.01,
              f"region {r['id']} stays inside its part of the board")
    top_a, bot_a = surface.describe(BOARDS["pillar"])["baseline_angle"], surface.describe(surface.sub_quad(BOARDS["pillar"], [0, 0.99, 1, 1]))["baseline_angle"]
    an, as_ = rep["n"]["surface"]["baseline_angle"], rep["s"]["surface"]["baseline_angle"]
    lo_, hi_ = min(top_a, bot_a) - 0.5, max(top_a, bot_a) + 0.5
    check(lo_ <= an <= hi_ and lo_ <= as_ <= hi_ and abs(an - top_a) < abs(as_ - top_a),
          f"each line runs between the board's top edge ({top_a} deg) and bottom edge ({bot_a} deg): {an} and {as_}")

    print("4. receding lettering narrows with the wall")
    out, ink, rep = letter(d, [{"id": "w", "text": "NORTH GATE\nDELIVERIES", "quad": BOARDS["wall"], "font": "heavy-condensed", "stretch": True, "surface_margin": 0.08}], "wall")
    xs = np.nonzero(ink.any(0))[0]
    lo, hi = xs.min(), xs.max()
    third = (hi - lo) // 3
    hl = np.ptp(np.nonzero(ink[:, lo:lo + third].any(1))[0])
    hr = np.ptp(np.nonzero(ink[:, hi - third:hi].any(1))[0])
    check(hl > 1.3 * hr, f"near end taller than far end ({hl}px vs {hr}px)")
    fw, fh = rep["w"]["surface"]["fill"]
    check(fw > 0.9 and fh > 0.9, f"stretched to fill its place ({fw:.0%} x {fh:.0%})")

    print("5. direction: \"turn\" runs the text down or up a surface")
    for t, first_end in ((90, "top"), (270, "bottom")):
        out, ink, rep = letter(d, [{"id": "p", "text": "I", "quad": BOARDS["post"], "turn": t, "font": "sign", "align": "left", "surface_margin": 0.1}], f"turn{t}")
        ys = np.nonzero(ink.any(1))[0]
        mid = (BOARDS["post"][0][1] + BOARDS["post"][3][1]) / 2
        check((ys.mean() < mid) == (first_end == "top"), f"turn {t}: the text starts at the {first_end} of the post")

    over = surface.turn(np.asarray(BOARDS["wall"], float), 2)                # a paper lying upside down in the drawing
    for m in (0, 0.04, 1, 3):
        q = surface.inset(over, m) if m else over
        check(abs(surface.describe(q)["baseline_angle"]) > 100, f"a margin of {m} leaves upside-down text upside down")

    x_ = np.arange(300, 1101, 100)
    top = [[int(x), int(900 - 150 * np.sin((x - 300) / 800 * np.pi))] for x in x_]            # a strip that arches
    bent = {"top": top, "bottom": [[x, y + 90] for x, y in top]}
    for name, q in (("as drawn", bent), ("on its head", {"top": bent["bottom"][::-1], "bottom": bent["top"][::-1]})):
        out, ink, rep = letter(d, [{"id": "a", "text": "HIIIIIIIIIIIIIIIIIIII", "quad": q, "font": "sign", "stretch": True, "max_stretch": 9, "surface_margin": 6}], "bent" + name[:2])
        band = np.zeros(ink.shape, np.uint8)
        cv2.fillPoly(band, [np.array(bent["top"] + bent["bottom"][::-1], np.int32)], 1)
        check(rep["a"]["surface"]["bent"] and float((ink & (band == 0)).sum()) / max(1, ink.sum()) < 0.01, f"bent strip {name}: the letters stay between its edges")
        mid, end = (np.nonzero(ink[:, a:b].any(1))[0].mean() for a, b in ((660, 740), (320, 400)))
        check(end - mid > 80, f"bent strip {name}: the line arches with it ({end - mid:.0f}px)")

    like = np.zeros(ink.shape, np.uint8)                                        # source letters along the arch, and along a straight strip
    level = np.zeros(ink.shape, np.uint8)
    for x in range(310, 1080, 45):
        y = int(900 - 150 * np.sin((x + 15 - 300) / 800 * np.pi))
        cv2.rectangle(like, (x, y + 15), (x + 30, y + 72), 255, 5)
        cv2.rectangle(level, (x, 900), (x + 30, 957), 255, 5)
    Image.fromarray(like).save(os.path.join(d, "arch.png"))
    Image.fromarray(level).save(os.path.join(d, "level.png"))
    for mask, want in (("arch.png", True), ("level.png", False)):
        out, ink, rep = letter(d, [{"id": "a", "text": "HIIIIIIIIIIIIIIIIIIII", "quad": "auto", "like": mask, "font": "sign", "stretch": True, "max_stretch": 9}], "found" + mask[:2])
        mid, end = (np.nonzero(ink[:, a:b].any(1))[0].mean() for a, b in ((660, 740), (330, 400)))
        check(rep["a"]["surface"]["bent"] == want and (end - mid > 80) == want, f"{mask}: a bend is read off the source's own letters: {want} ({end - mid:.0f}px)")

    print("6. warnings that must fire")
    out, ink, rep = letter(d, [{"id": "f", "text": "KUROHAMA", "like": "pillar.text.png", "font": "sign", "shape": {"box": [1030, 170, 1245, 970]}},
                               {"id": "t", "text": "Kurohama Municipal Academy", "caps": False, "quad": BOARDS["pillar"], "stack": False, "font": "sign"},
                               {"id": "m", "text": "KUROHAMA", "quad": BOARDS["pillar"], "like": "pillar.text.png", "within": [0.1, 0.8, 0.9, 0.95], "font": "sign"}], "warn")
    check("lies on a surface in perspective" in out, "a sign set the ordinary way on a tilted board is flagged")
    check("TALL surface lettered across its width" in out, "a phrase set across a tall board is flagged")
    check("NOT WHERE THE SOURCE LETTERING WAS" in out, "lettering put away from its source is flagged")

    print("7. `mt quad` from hand-given corners, any order")
    qf = os.path.join(d, "roof.quad.json")
    c = BOARDS["roof"]
    p = subprocess.run(MT + ["quad", os.path.join(d, "source.png"), "--pts", ";".join(f"{x},{y}" for x, y in (c[2], c[0], c[3], c[1])),
                             "--out", qf, "--preview", os.path.join(d, "roof.quad.png")], capture_output=True, text=True)
    got = json.load(open(qf))["quad"] if os.path.isfile(qf) else None
    check(got is not None and corner_err(np.array(got), np.array(c, float)) < 0.01 and np.allclose(got[0], c[0]), "corners come back in page order, top-left first")
    check("IN PERSPECTIVE" in p.stdout and os.path.isfile(os.path.join(d, "roof.quad.png")), "prints the verdict and saves the preview")

    print(f"\n{'ALL PASSED' if not fails else str(len(fails)) + ' FAILED'}" + (f"  (files in {d})" if keep else ""))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
