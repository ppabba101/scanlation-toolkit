"""`check --interiors`: what is inside each balloon on the finished page besides the new lettering.

`check` looks under the masks of the removed lettering. Furigana beside a column, a small trailing character,
or a stroke that lay just outside the mask is not under it, so it passed. Inside a balloon the question is
simpler: the interior should hold the balloon's paper and the new lettering, and anything else is listed.

It is a list to look at, not a verdict. Scan grain dark enough to count, and what the artist drew inside a
balloon (a sweat drop, a heart, a mark left as drawn), is listed with everything else.

An interior mask often runs a little onto the balloon's own outline, and that sliver of outline is ink that is
not the new lettering. A mark that runs off the swept area is therefore listed apart, as lying on the edge of
the interior, and does not make the sweep fail. Left-over lettering is small (a few dozen pixels on a page
2800 px high), so the smallest mark listed is a few pixels, not a share of the balloon.
"""
from __future__ import annotations

import glob
import os

import cv2
import numpy as np

from .common import die, dilate, erode, load_mask


def interior_paths(given: list[str]) -> list[str]:
    """Mask files as given; a folder stands for every <id>.int.png in it."""
    out = []
    for p in given:
        if os.path.isdir(p):
            found = sorted(glob.glob(os.path.join(p, "*.int.png")))
            if not found:
                die(f"{p} holds no <id>.int.png: `balloons` writes one a balloon; or name the interior masks themselves")
            out += found
        else:
            out.append(p)
    return out


def sweep(gs: np.ndarray, gf: np.ndarray, letters: np.ndarray, paths: list[str], min_px: int = 6, contrast: int = 90,
          edge: float = 2.5) -> list[dict]:
    """For each interior mask: the marks in it that are neither paper nor new lettering.
    gs, gf: the source and the finished page in grey; letters: where the new lettering is.
    `edge` is how far in from the mask's rim the sweep starts, in px at a page 1170 px high."""
    k = max(1.0, gf.shape[0] / 1170.0)
    edge = edge * k
    new = dilate(letters, 2 * k)                                # the soft edge of the new lettering is lettering
    out = []
    for path in paths:
        m = load_mask(path, gf.shape)
        name = os.path.basename(path)
        rid = name[:-len(".int.png")] if name.endswith(".int.png") else os.path.splitext(name)[0]
        core = erode(m, edge)                                   # stay off the balloon's own outline
        if core.sum() < 50:
            out.append({"id": rid, "mask": path, "skipped": "the interior is too small to sweep", "marks": [], "px": 0})
            continue
        ground = float(np.median(gf[core]))
        dark = ground >= 128                                    # a light balloon holds dark marks; a black burst light ones
        ink = core & ((gf < ground - contrast) if dark else (gf > ground + contrast)) & ~new
        was = (gs < ground - contrast) if dark else (gs > ground + contrast)
        marks, rim = [], []
        if ink.any():
            # ink that runs off the swept area is where the mask lies on the balloon's own outline (or on art that
            # crosses it): each stroke that touches the rim of the swept area is set apart
            n, labels = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
            off = np.unique(labels[ink & dilate(~core, 1.5)])
            on_rim = ink & np.isin(labels, off)
            for part, into, group in ((ink & ~on_rim, marks, 4 * k), (on_rim, rim, 0)):
                # marks a few pixels apart are one thing to look at: a column of furigana is a dozen specks
                n, labels = cv2.connectedComponents(dilate(part, group).astype(np.uint8), connectivity=8)
                for i in range(1, n):
                    piece = part & (labels == i)
                    px = int(piece.sum())
                    if px < min_px:
                        continue
                    ys, xs = np.nonzero(piece)
                    into.append({"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "px": px,
                                 "in_source": round(float(was[piece].mean()), 2)})
                into.sort(key=lambda b: -b["px"])
        out.append({"id": rid, "mask": path, "ground": round(ground), "interior_px": int(core.sum()), "marks": marks,
                    "px": int(sum(b["px"] for b in marks)), "on_edge": rim})
    return out


def report(found: list[dict], had_letters: bool, min_px: int) -> bool:
    """Print the sweep. Returns True when no balloon holds anything to look at."""
    hit = [b for b in found if b["marks"]]
    for b in found:
        if b.get("skipped"):
            print(f"  interior {b['id']:<10} not swept: {b['skipped']}")
    for b in hit:
        shown = "; ".join(f"{m['bbox']} {m['px']} px ({'was in the source' if m['in_source'] >= 0.5 else 'not in the source'})" for m in b["marks"][:6])
        more = f"; and {len(b['marks']) - 6} more" if len(b["marks"]) > 6 else ""
        print(f"  interior {b['id']:<10} {len(b['marks'])} mark(s), {b['px']} px that are not the new lettering: {shown}{more}")
    for b in found:
        if b.get("on_edge"):
            shown = "; ".join(f"{m['bbox']} {m['px']} px" for m in b["on_edge"][:4]) + (f"; and {len(b['on_edge']) - 4} more" if len(b["on_edge"]) > 4 else "")
            print(f"  interior {b['id']:<10} on its edge, not counted: {shown} (ink that runs off the swept interior: most often the mask lying on the\n"
                  f"  {'':<19} balloon's own outline; left-over lettering that touches the outline would be listed here too)")
    total = sum(b["px"] for b in hit)
    print(f"interiors: {len(found)} balloon(s) swept, {len(hit)} hold ink that is not the new lettering ({total} px in marks of {min_px} px and over)"
          + (" -> LOOK" if hit else " -> nothing but paper and new lettering"))
    if hit:
        print("  This is a list to look at, not a verdict. Crop each box at 3x beside the source: left-over furigana or a stroke the mask missed\n"
              "  is erased (`fill --mask` inside a white balloon); a drawing the artist put in the balloon (a sweat drop, a heart, a mark left as\n"
              "  drawn) and scan grain are listed here too and stay. \"Was in the source\" means it survived the cleaning; \"not in the source\"\n"
              "  means the cleaning or the lettering put it there.")
    if not had_letters:
        print("  NOTE: no --letters was given, so the new lettering itself is listed above. Give work/letters.png (and model/*.letters.png).")
    return not hit
