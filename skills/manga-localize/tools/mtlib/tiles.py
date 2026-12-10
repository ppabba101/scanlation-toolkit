"""tiles: every region of a page on one numbered sheet, the source crop beside the result crop.

The final check asks for a zoomed look at every region, one `crop` call each, and a reviewer needs the same
looks. This lays all of them out at once: each region is cut from the source page and from the finished page at
the same box, numbered, labelled with its id and the page-pixel box it shows, and packed onto as many sheets as
the view budget needs. `--only` and `--failed` lay out a chosen few, for example the regions `check` flagged.

Regions are enlarged by `--zoom` on a page about 1170 px high (the size the toolkit's pixel defaults are written
for) and proportionally less on a larger scan, so a sheet holds about the same number of regions whatever the
scan's resolution; a region too large for a tile is shown smaller and the index says so.

What it is not good for: a tile is smaller than a 4x crop. It shows that a region is lettered, where, how large
and in what style, and it shows gross leftovers. Fine residue (a stroke tip, a grey ghost, a wrong letter in
small type) still needs `mt crop` of that region at 3-4x. The index gives each tile's scale.
"""
from __future__ import annotations

import glob
import json
import os
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import budget
from .common import _atomic, die, load_mask, load_rgb, write_json
from .view import _font, region_box

HEADER, LABEL, CAPTION, GAP, PAD = 18, 30, 13, 6, 10     # px on the sheet: header line, a tile's two label lines, "source"/"result", between halves, between tiles
MIN_HALF = 44                                             # a crop narrower than this still gets room for its caption
WIDE = 2.2                                                # a region this many times wider than tall is shown source over result
REF_H = 1170                                              # the page height the toolkit's pixel defaults are written for


def _mask_box(path: str, shape) -> list | None:
    if not os.path.isfile(path):
        return None
    try:
        ys, xs = np.nonzero(load_mask(path, shape[:2]))
    except SystemExit:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None


def _box_of(it: dict, base: str, shape) -> list | None:
    """Where a listed region is: its box, its shape, its quad's corners, the pieces it is drawn in, or the mask of
    the source lettering it is set like."""
    b = region_box(it, base, shape)
    if b:
        return b
    q = it.get("quad")
    if isinstance(q, list) and len(q) == 4 and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in q):
        return [min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)]
    parts = [p["box"] for p in it.get("parts") or [] if isinstance(p, dict) and isinstance(p.get("box"), list) and len(p["box"]) == 4]
    if parts:
        return [min(p[0] for p in parts), min(p[1] for p in parts), max(p[2] for p in parts), max(p[3] for p in parts)]
    if isinstance(it.get("like"), str):
        return _mask_box(it["like"] if os.path.isabs(it["like"]) else os.path.join(base, it["like"]), shape)
    return None


def read_regions(paths: list[str], shape) -> tuple[list[dict], list[str]]:
    """Every entry with an id in the lists of an inventory.json, regions.json or job.json, in file order: regions,
    effects, sfx, whatever the lists are called. Returns the ones with a box, and the ids that have none."""
    found, no_box, seen = [], [], set()
    for path in paths:
        if not os.path.isfile(path):
            die(f"no such region list: {path}")
        try:
            data = json.load(open(path))
        except ValueError as e:
            die(f"{path} is not JSON ({e}): tiles needs an inventory.json, regions.json or job.json")
        base = os.path.dirname(os.path.abspath(path))
        lists = [data] if isinstance(data, list) else [v for v in data.values() if isinstance(v, list)] if isinstance(data, dict) else []
        for items in lists:
            for it in items:
                if not isinstance(it, dict) or it.get("id") is None:
                    continue
                rid = str(it["id"])
                if rid in seen:
                    continue                                   # the same region listed in the inventory and the job: shown once
                b = _box_of(it, base, shape)
                if b and b[2] > b[0] and b[3] > b[1]:
                    seen.add(rid)
                    found.append({"id": rid, "box": [int(round(float(v))) for v in b]})
                elif rid not in no_box:
                    no_box.append(rid)
    return found, [r for r in no_box if r not in seen]


def read_flags(path: str, shape) -> list[dict]:
    """Every flagged place in a JSON written by `check --json` or `diff --json`: each "bbox" in it, named after the
    list it is in (residue, lost_art, outside), and each mask `check` listed as blank where art should continue."""
    if not os.path.isfile(path):
        die(f"no such file: {path}. --failed takes the JSON that `mt check --json FILE` (or `mt diff --json FILE`) wrote")
    try:
        data = json.load(open(path))
    except ValueError as e:
        die(f"{path} is not JSON ({e}): --failed takes the file written by `mt check --json`")
    out = []

    def walk(o, name):
        if isinstance(o, dict):
            b = o.get("bbox")
            if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b):
                out.append({"what": re.sub(r"_?blobs$", "", name) or "flagged", "box": [int(v) for v in b]})
            for k, v in o.items():
                walk(v, k if isinstance(v, (list, dict)) else name)
        elif isinstance(o, list):
            for v in o:
                walk(v, name)

    walk(data, "")
    base = os.path.dirname(os.path.abspath(path))
    for m in data.get("blank_under_lettering", []) if isinstance(data, dict) else []:
        if isinstance(m, str):
            b = _mask_box(m, shape) or _mask_box(os.path.join(base, m), shape) or _mask_box(os.path.join(os.path.dirname(base), m), shape)
            if b:
                out.append({"what": "blank", "box": b})
    return out


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _shown(box, pad: float, least: int, W: int, H: int) -> list:
    x0, y0, x1, y1 = box
    p = max(least, pad * ((x1 - x0) * (y1 - y0)) ** 0.5)       # by the box's mean side: a long thin box is not padded by its length
    return [int(max(0, x0 - p)), int(max(0, y0 - p)), int(min(W, x1 + p)), int(min(H, y1 + p))]


def _sheet_size(b: budget.Budget) -> tuple[int, int]:
    """The largest sheet the budget allows, a little wider than tall so pairs sit side by side."""
    if b.unlimited:
        return 1600, 1200
    if b.pixels is None:
        return b.edge, b.edge
    w = int((b.pixels * 1.3) ** 0.5)
    if b.edge is not None:
        w = min(w, b.edge)
    h = b.pixels // w
    return w, (min(h, b.edge) if b.edge is not None else h)


def _half(crop: np.ndarray, caption: str, marks: list, f) -> Image.Image:
    h, w = crop.shape[:2]
    im = Image.new("RGB", (max(w, MIN_HALF), h + CAPTION), (255, 255, 255))
    im.paste(Image.fromarray(crop), (0, CAPTION))
    d = ImageDraw.Draw(im)
    d.text((1, 0), caption, fill=(90, 90, 90), font=f)
    d.rectangle([0, CAPTION, w - 1, CAPTION + h - 1], outline=(205, 205, 205), width=1)   # where the crop ends: white paper on a white sheet has no edge
    for x0, y0, x1, y1 in marks:                              # a flagged place, outlined just outside it so the place itself stays visible
        d.rectangle([x0 - 3, y0 - 3 + CAPTION, x1 + 3, y1 + 3 + CAPTION], outline=(225, 30, 30), width=1)
    return im


def _cell(n: int, t: dict, src: np.ndarray, fin: np.ndarray) -> Image.Image:
    """One tile: number and id, the page-pixel box shown and its scale, then source and result. Records in the tile
    where the two crops sit inside it."""
    x0, y0, x1, y1 = t["shown"]
    s = t["scale"]
    size = (max(1, int(round((x1 - x0) * s))), max(1, int(round((y1 - y0) * s))))
    interp = cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA
    marks = [[(m[0] - x0) * s, (m[1] - y0) * s, (m[2] - x0) * s, (m[3] - y0) * s] for m in t.get("flags", [])]
    small = _font(10)
    halves = [_half(cv2.resize(src[y0:y1, x0:x1], size, interpolation=interp), "source", [], small),
              _half(cv2.resize(fin[y0:y1, x0:x1], size, interpolation=interp), "result", marks, small)]
    if t["stacked"]:
        pw, ph = max(h.size[0] for h in halves), halves[0].size[1] + GAP + halves[1].size[1]
    else:
        pw, ph = halves[0].size[0] + GAP + halves[1].size[0], max(h.size[1] for h in halves)
    big, f = _font(13), _font(11)
    line1 = f"{n}  {t['id']}" + (f"  ({t['what']})" if t.get("what") else "")
    line2 = "{},{},{},{}  {}".format(*t["shown"], budget.scale_text(round(s, 2)))
    probe = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    cw = int(max(pw, probe.textlength(line1, font=big) + 2, probe.textlength(line2, font=f) + 2))
    cell = Image.new("RGB", (cw, LABEL + ph), (255, 255, 255))
    d = ImageDraw.Draw(cell)
    d.text((0, 0), line1, fill=(0, 0, 160), font=big)
    d.text((0, 16), line2, fill=(60, 60, 60), font=f)
    second = (0, LABEL + halves[0].size[1] + GAP) if t["stacked"] else (halves[0].size[0] + GAP, LABEL)
    cell.paste(halves[0], (0, LABEL))
    cell.paste(halves[1], second)
    t["crops"] = [[0, LABEL + CAPTION, size[0], LABEL + CAPTION + size[1]],
                  [second[0], second[1] + CAPTION, second[0] + size[0], second[1] + CAPTION + size[1]]]
    return cell


def cmd_tiles(a) -> None:
    src, fin = load_rgb(a.source), load_rgb(a.final)
    H, W = src.shape[:2]
    if fin.shape != src.shape:
        print(f"note: {a.final} is {fin.shape[1]}x{fin.shape[0]} and the source {W}x{H}: it is resized to the source for the "
              f"comparison (give the finished page at the page's own size, not an @2x copy)")
        fin = cv2.resize(fin, (W, H), interpolation=cv2.INTER_AREA)
    regions, no_box = read_regions(a.regions, src.shape)
    if not regions:
        die(f"no region with a box in {', '.join(a.regions)}: tiles needs an inventory.json, regions.json or job.json "
            f"whose entries have \"id\" and \"box\" (a job region's \"shape\" also counts)")
    chosen = regions
    flags = read_flags(a.failed, src.shape) if a.failed else []
    if a.only or a.failed:
        want = [s.strip() for s in (a.only or "").split(",") if s.strip()]
        known = {r["id"] for r in regions}
        unknown = [w for w in want if w not in known]
        if unknown:
            die(f"--only names {', '.join(unknown)}, which {', '.join(a.regions)} does not list with a box. "
                f"Listed: {', '.join(sorted(known))}")
        hit = set(want)
        for fl in flags:
            fl["in"] = [r["id"] for r in regions if _overlap(_shown(r["box"], a.pad, 12, W, H), fl["box"])]
            hit.update(fl["in"])
        chosen = [r for r in regions if r["id"] in hit]
        for r in chosen:
            r["flags"] = [fl["box"] for fl in flags if r["id"] in fl["in"]]
        for i, fl in enumerate([fl for fl in flags if not fl["in"]], 1):      # flagged, but inside no listed region
            chosen.append({"id": f"{fl['what']}-{i}", "box": fl["box"], "flags": [fl["box"]], "what": "in no listed region", "loose": True})
        if not chosen:
            print(f"nothing to show: {a.failed} flags no place on the page. No sheet written.")
            return

    b = budget.resolve(a)
    sheet_w, sheet_h = _sheet_size(b)
    room = sheet_h - HEADER - 2 * PAD - LABEL                 # height a tile's pictures may take on a sheet
    half = max(40, min(int(a.tile), (sheet_w - 2 * PAD - GAP) // 2, room - CAPTION))
    half_stacked = min(half, (room - GAP) // 2)               # two pictures, one over the other
    # The enlargement is stated for a page REF_H px high and scaled down for a larger scan, so a tile holds the same
    # share of the page, and a sheet about the same number of regions, whatever the scan's resolution.
    zoom = float(a.zoom) * min(1.0, REF_H / H)
    for t in chosen:
        t["shown"] = _shown(t["box"], 1.0 if t.get("loose") else a.pad, 40 if t.get("loose") else 12, W, H)
        w, h = t["shown"][2] - t["shown"][0], t["shown"][3] - t["shown"][1]
        t["stacked"] = w >= WIDE * h
        if t["stacked"]:                      # source over result: the pair may be as wide as two halves side by side
            fit = min((2 * half + GAP) / w, (half_stacked - CAPTION) / h)
        else:
            fit = half / max(w, h)
        if t.get("loose"):                                     # a flagged spot is small: let it fill its tile
            t["scale"], t["capped"] = min(4.0, fit), False
        else:
            t["scale"] = min(zoom, fit)
            t["capped"] = fit < 0.8 * zoom                     # too large for a tile: shown smaller than the others

    cells = [_cell(n, t, src, fin) for n, t in enumerate(chosen, 1)]
    # shelf packing, in the order the regions are listed: a row fills left to right, a sheet fills top to bottom
    sheets, rows, row, x, y = [], [], [], PAD, HEADER + PAD
    def close_row():
        nonlocal row, x, y
        if row:
            rows.append((y, row))
            y += max(c.size[1] for _, c in row) + PAD
            row, x = [], PAD
    def close_sheet():
        nonlocal rows, y
        close_row()
        if rows:
            sheets.append(rows)
        rows, y = [], HEADER + PAD
    for n, c in enumerate(cells, 1):
        if row and x + c.size[0] + PAD > sheet_w:
            close_row()
        if (rows or row) and y + max([c.size[1]] + [k.size[1] for _, k in row]) + PAD > sheet_h:
            close_sheet()
        row.append((n, c))
        x += c.size[0] + PAD
    close_sheet()

    root, ext = os.path.splitext(a.out)
    names = [a.out] + [f"{root}-{i}{ext}" for i in range(2, len(sheets) + 1)]
    for stale in glob.glob(f"{glob.escape(root)}-*{ext}"):
        if re.fullmatch(re.escape(root) + r"-\d+" + re.escape(ext), stale) and stale not in names:
            os.remove(stale)
            print(f"removed {stale}: a sheet left by an earlier, longer run of tiles")
    index, f = [], _font(11)
    for si, (name, sheet_rows) in enumerate(zip(names, sheets), 1):
        width = max(PAD + sum(c.size[0] + PAD for _, c in r) for _, r in sheet_rows)
        height = max(ry + max(c.size[1] for _, c in r) for ry, r in sheet_rows) + PAD
        nums = [n for _, r in sheet_rows for n, _ in r]
        span = f"tile {nums[0]}" if len(nums) == 1 else f"tiles {nums[0]}-{nums[-1]}"
        head = f"{span} of {len(cells)}   sheet {si}/{len(sheets)}   box = page px shown"
        width = max(width, int(ImageDraw.Draw(Image.new("RGB", (4, 4))).textlength(head, font=f)) + 2 * PAD)
        im = Image.new("RGB", (width, height), (255, 255, 255))
        d = ImageDraw.Draw(im)
        d.text((PAD, 2), head, fill=(60, 60, 60), font=f)
        for ry, r in sheet_rows:
            cx = PAD
            for n, c in r:
                im.paste(c, (cx, ry))
                t = chosen[n - 1]
                index.append({"n": n, "id": t["id"], "box": t["box"], "shown": t["shown"], "scale": round(t["scale"], 3), "capped": t["capped"],
                              "sheet": name, "source_at": [v + (cx, ry)[i % 2] for i, v in enumerate(t["crops"][0])],
                              "result_at": [v + (cx, ry)[i % 2] for i, v in enumerate(t["crops"][1])],
                              **({"flags": t["flags"]} if t.get("flags") else {})})
                cx += c.size[0] + PAD
        _atomic(name, lambda tmp, im=im: im.save(tmp))
        fits = b.unlimited or b.allows(*im.size)
        print(f"{name}: {span}, {im.size[0]}x{im.size[1]} px"
              + ("" if fits else f"  WARNING: over the view budget {b.text} ({b.origin}); a model may receive it reduced. Lower --tile."))
    index.sort(key=lambda e: e["n"])
    print(f"{len(index)} tile(s) on {len(sheets)} sheet(s) inside the view budget {b.text} ({b.origin}), regions at {budget.scale_text(round(zoom, 2))} "
          f"unless too large for a tile; each tile is source then result (left and right, or top and bottom for a wide region)")
    print(f"  {'#':>3}  {'id':<12} {'region box':<22} {'shown (page px)':<22} {'scale':<7} sheet")
    below = []
    for e in index:
        note = ""
        if e["capped"]:
            below.append(e["id"])
            note = "   <-- too large for a tile, shown smaller: crop it"
        if e.get("flags"):
            note += f"   flagged at {'; '.join(','.join(str(v) for v in fl) for fl in e['flags'][:3])}" + (" ..." if len(e["flags"]) > 3 else "")
        print(f"  {e['n']:>3}  {e['id']:<12} {','.join(str(v) for v in e['box']):<22} {','.join(str(v) for v in e['shown']):<22} "
              f"{budget.scale_text(round(e['scale'], 2)):<7} {e['sheet']}{note}")
    if no_box:
        print(f"  listed with no box, NOT shown: {', '.join(no_box)}")
    left_out = len(regions) - sum(1 for t in chosen if not t.get("loose"))
    if left_out:
        print(f"  {left_out} other listed region(s) not shown (--only / --failed)")
    print("  A tile is smaller than a 4x crop: it shows what is lettered, where and how large, and gross leftovers. For fine "
          "residue or small type, `mt crop FINAL --box <shown>` at 3-4x"
          + (f"; needed for {', '.join(below)}, shown smaller than the rest." if below else "."))
    if a.json:
        write_json({"source": os.path.abspath(a.source), "final": os.path.abspath(a.final), "budget": b.text,
                    "sheets": names, "tiles": index, "no_box": no_box}, a.json)
