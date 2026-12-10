#!/usr/bin/env python3
"""scangallery — a local before/after page for judging a scanclean run by eye.

  scangallery.py IN_DIR OUT_DIR [--every 40] [--pages REL ...]

Writes OUT_DIR/compare.html and OUT_DIR/compare/*.jpg. For each chosen page: the whole page before and after,
and one enlarged detail (the busiest 300 px square of the scan beside the same square of the 2x page). Chosen:
every Nth page, plus the pages worth a look for a reason (each colour page kind, the most turned, the darkest,
the one with most pale tone, anything the run flagged). Nothing is uploaded; open the HTML file in a browser.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re

import cv2
import numpy as np
from PIL import Image


def busiest(gray: np.ndarray, size: int = 300) -> tuple[int, int]:
    """Top-left corner of the square with the most mid-grey and edges: tone and line work together."""
    g = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA).astype(np.float32)
    act = cv2.Laplacian(g, cv2.CV_32F) ** 2
    k = size // 4
    score = cv2.boxFilter(act, -1, (k, k), normalize=True)
    h, w = g.shape
    score = score[k // 2: h - k // 2, k // 2: w - k // 2]
    if score.size == 0:                                 # a page smaller than the square itself
        return 0, 0
    y, x = np.unravel_index(int(score.argmax()), score.shape)
    return int(x * 4), int(y * 4)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("in_dir"); ap.add_argument("out_dir"); ap.add_argument("--every", type=int, default=40); ap.add_argument("--pages", nargs="*", default=[])
    a = ap.parse_args()
    log = json.load(open(os.path.join(a.out_dir, "scanclean.log.json")))
    log = [r for r in log if not r.get("error")]
    by = {r["file"]: r for r in log}
    why: dict[str, str] = {}
    for i, r in enumerate(sorted(by)):
        if i % a.every == a.every // 2:
            why[r] = "every %dth page" % a.every
    def add(rel, reason):
        if rel in by:
            why[rel] = reason if rel not in why or why[rel].startswith("every") else why[rel] + "; " + reason
    col = sorted((r for r in log if r["kind"] == "colour"), key=lambda r: -r["colour_fraction"])
    for r in col[:2]:
        add(r["file"], "full-colour page")
    for r in col[len(col) // 2: len(col) // 2 + 2]:
        add(r["file"], "spot-colour page")
    for r in col[-2:]:
        add(r["file"], "least colour of the colour pages")
    bw = [r for r in log if r["kind"] != "colour"]
    for r in sorted((r for r in log if r.get("deskewed")), key=lambda r: -abs(r["skew"]))[:2]:
        add(r["file"], f"most turned ({r['skew']:+.2f} degrees)")
    for r in sorted(bw, key=lambda r: -r.get("toned_blocks", 0))[:2]:
        add(r["file"], "most screentone")
    for r in sorted(bw, key=lambda r: -r["ink_fraction"])[:2]:
        add(r["file"], "darkest")
    for r in sorted(bw, key=lambda r: -r.get("tone_blocks_lost", 0))[:3]:
        if r.get("tone_blocks_lost", 0) > 0:
            add(r["file"], f"most tone blocks lost ({r['tone_blocks_lost']} of {r['toned_blocks']})")
    for rel in a.pages:
        add(rel, "asked for")
    cdir = os.path.join(a.out_dir, "compare")
    os.makedirs(cdir, exist_ok=True)
    two = os.path.isdir(os.path.join(a.out_dir, "2x"))
    items = []
    for rel in sorted(why):
        stem = os.path.splitext(rel)[0]
        src = Image.open(os.path.join(a.in_dir, rel)).convert("RGB")
        big = Image.open(os.path.join(a.out_dir, "2x", stem + ".png")).convert("RGB") if two else None
        p1 = os.path.join(a.out_dir, "1x" if two else "", stem + ".png")
        one = Image.open(p1).convert("RGB") if os.path.exists(p1) else big          # the scan-size set is optional: the 2x page stands in
        big = big or one
        # a file name made only of safe characters, and unique: "a/b" and "a_b" must not land on one picture
        tag = re.sub(r"[^A-Za-z0-9._-]", "_", stem) + "-" + hashlib.sha1(rel.encode()).hexdigest()[:6]
        ph = 900
        pw = src.width * ph // src.height
        page = Image.new("RGB", (pw * 2 + 10, ph), "white")
        page.paste(src.resize((pw, ph), Image.LANCZOS), (0, 0))
        page.paste(one.resize((pw, ph), Image.LANCZOS), (pw + 10, 0))
        page.save(os.path.join(cdir, tag + "_page.jpg"), quality=88)
        x, y = busiest(np.asarray(src.convert("L")))
        x, y = max(0, min(x, src.width - 300)), max(0, min(y, src.height - 300))
        k = big.width / src.width
        det = Image.new("RGB", (900 * 2 + 10, 900), "white")
        det.paste(src.crop((x, y, x + 300, y + 300)).resize((900, 900), Image.LANCZOS), (0, 0))
        det.paste(big.crop((int(x * k), int(y * k), int((x + 300) * k), int((y + 300) * k))).resize((900, 900), Image.LANCZOS), (910, 0))
        det.save(os.path.join(cdir, tag + "_detail.jpg"), quality=90)
        r = by[rel]
        facts = [r["kind"]] + ([f"deskewed {r['skew']:+.2f} degrees"] if r.get("deskewed") else []) + ([f"{r['specks_removed']} speck(s) removed"] if r.get("specks_removed") else [])
        items.append((rel, why[rel], ", ".join(facts), tag))
    n = {k: sum(1 for r in log if r["kind"] == k) for k in ("bw", "colour", "blank")}
    head = (f"{len(log)} pages cleaned: {n['bw'] + n['blank']} black-and-white, {n['colour']} colour; {sum(1 for r in log if r.get('deskewed'))} deskewed. "
            f"{len(items)} shown here. Left of each pair is the scan, right is the cleaned page"
            + (" (whole pages show the 1x set; details show the 2x set)." if two else "."))
    body = "".join(f'<section><h2>{html.escape(rel)}</h2><p>{html.escape(reason)} &middot; {html.escape(facts)}</p>'
                   f'<img loading="lazy" src="compare/{tag}_page.jpg" alt="whole page, before and after"><img loading="lazy" src="compare/{tag}_detail.jpg" alt="detail, before and after"></section>'
                   for rel, reason, facts, tag in items)
    doc = ('<!doctype html><meta charset="utf-8"><title>Scan cleanup: before and after</title><style>'
           'body{font:15px/1.5 -apple-system,Helvetica,Arial,sans-serif;margin:24px auto;max-width:1840px;padding:0 16px;background:#f4f4f2;color:#111}'
           'h1{font-size:22px}h2{font-size:16px;margin:28px 0 2px}p{margin:0 0 8px;color:#444}img{max-width:100%;display:block;margin:0 0 10px;border:1px solid #ccc;background:#fff}'
           f'</style><h1>Scan cleanup: before and after</h1><p>{html.escape(head)}</p>{body}')
    open(os.path.join(a.out_dir, "compare.html"), "w").write(doc)
    print(f"{len(items)} page(s) -> {os.path.join(a.out_dir, 'compare.html')}")


if __name__ == "__main__":
    main()
