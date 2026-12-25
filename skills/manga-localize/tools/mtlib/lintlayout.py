"""Lint of the finished lettering: where the set blocks ended up, measured from the typesetter's report and the page.

Each set region becomes a block: one rectangle a line, placed from the report (centre, size, face, lines) and
then corrected from the lettering's own pixels. The findings are measurements with a named threshold. None of
them is a remedy, and none of them ever calls for a container behind the text: lettering that crosses its
balloon is shortened, re-broken or set smaller.

  text-overlap     two blocks of typeset lettering intersect
  crosses-outline  lettering reaches or passes the outline of its own balloon (the interior mask under masks/)
  squeezed         lettering set narrower than SQUEEZE of its width (or stretched wider than 1 / SQUEEZE)
  tight-leading    lines set closer than TIGHT_LEADING of a capital's height apart
  size-spread      dialogue in one face whose largest size on the page is over SPREAD times its smallest (a question)
  low-contrast     lettering with no outline on a ground within LOW_CONTRAST grey levels of its own colour (a question)

Sound effects lie over art and over each other on purpose: they are measured for `squeezed` only.
"""
from __future__ import annotations

import math
import os
import re
import statistics

import cv2
import numpy as np
from PIL import Image

from . import typeface
from .lint import EFFECT_ROLES, _is_effect, _split_name, _walk, broken_once, name_breaks

SQUEEZE = 0.90            # the narrowest a line is condensed to; below it the wording is too long for the balloon
TIGHT_LEADING = 0.25      # (line pitch - capital height) / capital height. A guess: the typesetter's own setting gives 0.3 to 0.7
SPREAD = 1.5              # largest dialogue size on a page over the smallest, in one face. A guess
# Grey levels between the lettering and the mean of the page just round it. On drawn grounds dark type measured
# 238 on white, 190 on a 20% dot tone, 126 on 50%, 80 on 75%, and 5 to 34 on dark grey, hatching and black. The
# limit sits under the tones on purpose: over screentone the number says little, over a ground as dark as the type
# it says the line cannot be read.
LOW_CONTRAST = 60
SHARED = 0.10             # the part of the smaller of two interiors that may lie in the other. A guess
TOUCH = 2.0               # px at a page 1170 px high: lettering this near the edge of the interior reads as touching the outline
LOUD_ROLES = {"shout", "heavy", "scream", "heavy-round", "heavy-condensed", "round-heavy", "sign", "serif", "serif-bold",
              "hand", "hand-bold", "hand-thin", "hand-messy"} | EFFECT_ROLES


def _styles(job: dict, base_dir: str) -> dict:
    """The style sheet as the typesetter finds it: the job's own, then styles.json beside it and one folder up."""
    import json
    out = dict(job.get("styles") or {})
    for cand in (os.path.join(base_dir, "styles.json"), os.path.join(os.path.dirname(base_dir), "styles.json")):
        try:
            with open(cand) as f:
                sheet = json.load(f)
            for k, v in (sheet.get("styles") or sheet).items():
                if isinstance(v, dict):
                    out.setdefault(k, v)
        except (OSError, ValueError, AttributeError):
            pass
    return out


def squeeze_of(rep: dict, raw: dict) -> float:
    """The horizontal scale a region was set at: the report's `scale_x`, which the typesetter writes for every
    fitted region. The other names and the words ("condensed to 85% width") are read only for a report written
    before it did."""
    for k in ("scale_x", "sx", "squeeze"):
        if isinstance(rep.get(k), (int, float)) and rep[k] > 0:
            return float(rep[k])
    m = re.search(r"condensed to (\d+)% width", str(rep.get("like") or ""))
    if m:
        return int(m.group(1)) / 100.0
    if rep.get("mode") == "fit" and isinstance(raw.get("scale_x"), (int, float)) and raw["scale_x"] > 0:
        return float(raw["scale_x"])
    return 1.0


def one_line_size(b: dict) -> dict | None:
    """The size a block's words would set at on ONE line across its space, and whether the typesetter would call
    that undersized: {"size", "glyph", "undersized"}. None when the report does not hold what it takes (the face
    is not on this machine, or the region was not fitted into a shape)."""
    from . import typeface
    from .letter import SQUEEZE_FLOOR, small_for_source
    rep, font = b.get("rep") or {}, b.get("font_obj")
    wh = rep.get("shape_wh")
    if font is None or not (isinstance(wh, (list, tuple)) and len(wh) == 2) or not b.get("size"):
        return None
    words = "".join(ln.strip()[:-1] if ln.strip().endswith("-") and i < len(b["lines"]) - 1 else ln.strip() + " "
                    for i, ln in enumerate(b["lines"])).strip()
    units = typeface.face(font.path).width(words, 1.0)
    margin = float((b.get("raw") or {}).get("margin") or 5)
    room = float(wh[0]) - 2 * margin
    if units <= 0 or room <= 0:
        return None
    glyph = rep.get("src_glyph")
    size = room / (SQUEEZE_FLOOR * units)                       # as wide as the space, narrowed as far as the typesetter goes
    if glyph:
        size = min(size, 1.25 * float(glyph))                   # and no larger than the source's characters allow
    return {"size": size, "glyph": glyph, "undersized": small_for_source(size, glyph, wh, bool(rep.get("rotated")))}


def blocks(report: dict, job: dict, base_dir: str, inventory=None) -> list[dict]:
    """One block a set region, in the pixels of the finished page: its line rectangles as the report places them."""
    from .letter import _font_by_name, font_at
    S = float(report.get("scale") or 1.0)
    raws = {r.get("id"): r for r in job.get("regions") or [] if isinstance(r, dict)}
    styles = _styles(job, base_dir)
    inv = {}
    for key, e in _walk(inventory or {}):
        if isinstance(e.get("id"), str):
            inv.setdefault(e["id"], (key, str(e.get("kind") or e.get("type") or "")))
    out = []
    for rep in report.get("regions") or []:
        if not isinstance(rep, dict) or rep.get("status") != "set":
            continue
        raw = raws.get(rep.get("id"), {})
        st = styles.get(raw.get("style") or "", {})
        role = str(rep.get("role") or raw.get("font") or st.get("font") or (job.get("defaults") or {}).get("font") or "dialogue")
        key, kind = inv.get(rep.get("id"), ("", ""))
        effect = bool(rep.get("mode") == "place" or raw.get("drawn") or role in EFFECT_ROLES or _is_effect(key, f"{raw.get('kind') or ''} {kind}"))
        b = {"id": rep.get("id"), "mode": rep.get("mode"), "effect": effect, "role": role, "font": rep.get("font"), "size": rep.get("size"),
             "lines": list(rep.get("lines") or []), "sx": squeeze_of(rep, raw), "polys": [], "raw": raw, "rep": rep, "S": S,
             "plain": rep.get("mode") == "fit" and not effect and role not in LOUD_ROLES and not rep.get("rotated")}
        if rep.get("mode") == "fit" and rep.get("shape_c") and b["lines"] and b["size"]:
            # the report names the face by file name: look it up where the typesetter keeps and finds faces
            name = str(rep.get("font") or "")
            path = next((p for p in (os.path.join(base_dir, name), _font_by_name().get(name.lower())) if p and os.path.isfile(p)), None)
            font = font_at(path, float(b["size"]) * S) if path else None
            if font is None:
                b["unmeasured"] = f"the face {name} is not on this machine"
            else:
                cap = typeface.ink_box(font, "H")
                spacing = float(raw.get("line_spacing") or st.get("line_spacing") or (job.get("defaults") or {}).get("line_spacing") or 1.12)
                off = rep.get("offset_from_shape_centre") or (0, 0)
                stroke = float((raw.get("stroke") or st.get("stroke") or {}).get("width", 0) or 0) * S
                b.update(font_obj=font, cap_top=cap[1], cap_h=cap[3] - cap[1], pitch=float(b["size"]) * S * spacing, stroke=stroke,
                         cx=(rep["shape_c"][0] + off[0]) * S, cy=(rep["shape_c"][1] + off[1]) * S,
                         angle=float(raw.get("rotate") or 0) if rep.get("rotated") else 0.0)
                top = None
                ink_bb, pitch = rep.get("ink_bbox"), rep.get("line_pitch")
                if isinstance(pitch, (int, float)) and pitch > 0 and isinstance(ink_bb, (list, tuple)) and len(ink_bb) == 4:
                    # A report that records the drawn block: its lines are placed as the typesetter drew them, with the
                    # face's kerned widths and the recorded pitch, from the top and middle of the ink. (An older report
                    # has neither, and its lines are placed from Pillow's advances, a few px off on a kerned face.)
                    face = typeface.face(path)
                    b["widths"] = [face.pen(ln, font.size)[1] * b["sx"] + 2 * stroke for ln in b["lines"]]
                    b["pitch"] = float(pitch) * S
                    if not b["angle"]:                          # the box of a turned block says little about its lines
                        x0, y0, x1, _ = (float(v) * S for v in ink_bb)
                        first = typeface.ink_box(font, b["lines"][0])
                        b["cx"] = (x0 + x1) / 2
                        if first[3] > first[1]:
                            top = y0 + stroke - first[1] + cap[1]
                _place(b, top)
        elif isinstance(rep.get("ink_bbox"), (list, tuple)) and len(rep["ink_bbox"]) == 4:
            x0, y0, x1, y1 = (v * S for v in rep["ink_bbox"])
            b["polys"] = [np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)]
        out.append(b)
    return out


def _place(b: dict, top: float | None = None) -> None:
    """The block's line rectangles (capital height by line width), turned with the block when it was set on a slant.
    `top` is the first line's capital top when it has been measured; otherwise the block is centred on its centre."""
    n = len(b["lines"])
    block_h = b["cap_h"] + (n - 1) * b["pitch"]
    y = b["cy"] - block_h / 2 if top is None else top
    th = math.radians(b.get("angle") or 0)
    c, s = math.cos(th), math.sin(th)
    b["polys"] = []
    for i, ln in enumerate(b["lines"]):
        w = b["widths"][i] if b.get("widths") else b["font_obj"].getlength(ln) * b["sx"] + 2 * b["stroke"]
        ya = y + i * b["pitch"]
        pts = [(-w / 2, ya - b["cy"]), (w / 2, ya - b["cy"]), (w / 2, ya + b["cap_h"] - b["cy"]), (-w / 2, ya + b["cap_h"] - b["cy"])]
        b["polys"].append(np.array([[b["cx"] + dx * c + dy * s, b["cy"] - dx * s + dy * c] for dx, dy in pts], np.float32))


def _raster(polys, shape) -> np.ndarray:
    m = np.zeros(shape, np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(p).astype(np.int32)], 1)
    return m > 0


def _box(mask: np.ndarray, S: float) -> list[int]:
    ys, xs = np.nonzero(mask)
    return [int(xs.min() / S), int(ys.min() / S), int(math.ceil((xs.max() + 1) / S)), int(math.ceil((ys.max() + 1) / S))]


def lettering_mask(page_rgb: np.ndarray, layer_path: str | None, underlay_path: str | None):
    """(where the new lettering is on the finished page, what that was read from), or (None, why not).
    The layer `letter --layer-out` writes is the lettering itself; failing that, whatever differs between the
    finished page and the cleaned page the typesetter ran on."""
    shape = page_rgb.shape[:2]
    if layer_path and os.path.exists(layer_path):
        with Image.open(layer_path) as im:
            layer = np.array(im.convert("RGBA"))
        if layer.shape[:2] != shape:
            return None, f"{layer_path} is {layer.shape[1]}x{layer.shape[0]} and the page is {shape[1]}x{shape[0]}: it is from another run"
        ink = layer[..., 3] > 100
        solid = layer[..., 3] >= 250
        if solid.sum() >= 50:
            same = (np.abs(layer[..., :3][solid].astype(np.int16) - page_rgb[solid].astype(np.int16)).max(axis=1) <= 48).mean()
            if same < 0.8:
                return None, (f"{layer_path} does not match the page ({same:.0%} of its lettering is there): it is from an earlier run. "
                              "Run `letter` again with --layer-out")
        return ink, os.path.basename(layer_path)
    if underlay_path and os.path.exists(underlay_path):
        with Image.open(underlay_path) as im:
            under = np.array(im.convert("RGB"))
        if under.shape[:2] != shape:
            under = cv2.resize(under, (shape[1], shape[0]), interpolation=cv2.INTER_LANCZOS4)
        return np.abs(under.astype(np.int16) - page_rgb.astype(np.int16)).max(axis=2) > 40, "the page against " + os.path.basename(underlay_path)
    return None, "no lettering layer: run `letter` with --layer-out work/letters.png and give it as --layer"


def attribute(bs: list[dict], ink: np.ndarray) -> None:
    """Give every piece of lettering to the block whose lines it lies on, then correct each block's lines from
    its own pixels: where the first line really starts and how far apart the lines really are."""
    n, labels = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    if n <= 1:
        return
    counts = []
    for b in bs:
        if not b["polys"]:
            counts.append(np.zeros(n, np.int64))
            continue
        pad = max(2, int(round(0.18 * float(b.get("size") or 12) * b["S"]))) if b["mode"] == "fit" else 2
        seed = cv2.dilate(_raster(b["polys"], ink.shape).astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)) > 0
        counts.append(np.bincount(labels[seed], minlength=n))
    counts = np.stack(counts)
    counts[:, 0] = 0
    owner = np.where(counts.max(axis=0) > 0, counts.argmax(axis=0), -1)
    for i, b in enumerate(bs):
        ids = np.flatnonzero(owner == i)
        if not len(ids):
            continue
        mine = np.isin(labels, ids)
        b["ink"] = mine
        if b.get("font_obj") is None or b.get("angle"):
            continue
        ys = np.nonzero(mine.any(axis=1))[0]
        first = typeface.ink_box(b["font_obj"], b["lines"][0])
        last = typeface.ink_box(b["font_obj"], b["lines"][-1])
        if first[3] <= first[1] or last[3] <= last[1]:
            continue                                            # a line with nothing to draw
        base0 = ys.min() + b["stroke"] - first[1]               # the baseline of the first line, from its topmost ink
        base1 = ys.max() + 1 - b["stroke"] - last[3]
        if len(b["lines"]) > 1:
            pitch = (base1 - base0) / (len(b["lines"]) - 1)
            if 0.5 * b["pitch"] <= pitch <= 2.0 * b["pitch"]:   # otherwise a piece of the block went to a neighbour: keep the report's
                b["pitch"], b["measured"] = pitch, True
        _place(b, top=base0 + b["cap_top"])


def interior_of(b: dict, base_dir: str, shape, masks_dir: str | None) -> np.ndarray | None:
    """The inside of the balloon a block was set in: the interior mask the page's masks folder holds for it."""
    cands = [os.path.join(masks_dir or os.path.join(base_dir, "masks"), f"{b['id']}.int.png")]
    sm = (b["raw"].get("shape") or {}).get("mask")
    if sm:
        cands.append(sm if os.path.isabs(sm) else os.path.join(base_dir, sm))
    for p in cands:
        if os.path.exists(p):
            with Image.open(p) as im:
                m = np.array(im.convert("L")) > 127
            if shape is not None and m.shape != tuple(shape):
                m = cv2.resize(m.astype(np.uint8), (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST) > 0
            return m if m.any() else None
    return None


def shared_interiors(job: dict, base_dir: str, ids, masks_dir: str | None = None) -> list[dict]:
    """Two regions whose interiors overlap, read from the masks alone, so it can be asked before any lettering.
    The typesetter centres each block in its own interior. Two lobes of one joined balloon, masked so that each
    runs into the other, put both blocks towards the join. `ids`: the regions to compare (typeset prose)."""
    held = []
    for r in job.get("regions") or []:
        if isinstance(r, dict) and r.get("id") in ids:
            m = interior_of({"id": r["id"], "raw": r}, base_dir, None, masks_dir)
            if m is not None:
                ys, xs = np.nonzero(m)
                held.append((r, m, (xs.min(), ys.min(), xs.max(), ys.max()), len(xs)))
    out = []
    for i, (ra, ma, ba, na) in enumerate(held):
        for rb, mb, bb, nb in held[i + 1:]:
            if ma.shape != mb.shape or ba[0] > bb[2] or bb[0] > ba[2] or ba[1] > bb[3] or bb[1] > ba[3]:
                continue
            both = ma & mb
            px, share = int(both.sum()), float(both.sum()) / min(na, nb)
            if share > SHARED:
                box = _box(both, 1.0)
                out.append({"code": "interiors-overlap", "level": "error", "region": ra["id"], "text": "",
                            "reason": f"its interior and {rb['id']}'s share {px} px at {box}, {share:.0%} of the smaller (the limit is {SHARED:.0%}): one joined "
                                      f"balloon masked twice? Split the two masks where the lobes meet, so each block is centred in its own lobe",
                            "box": box, "measure": {"other": rb["id"], "px": px, "share": round(share, 3)}})
    return out


def layout_findings(report: dict, job: dict, base_dir: str, page_rgb: np.ndarray, ink: np.ndarray | None, inventory=None,
                    names=None, masks_dir: str | None = None, unmeasured: dict | None = None) -> list[dict]:
    """The findings. `unmeasured`, when given, is filled with {region id: why its block could not be placed}."""
    shape = page_rgb.shape[:2]
    bs = blocks(report, job, base_dir, inventory)
    if unmeasured is not None:
        unmeasured.update({b["id"]: b["unmeasured"] for b in bs if b.get("unmeasured")})
    if ink is not None:
        attribute(bs, ink)
    k = max(1.0, shape[0] / 1170.0)                             # pixel limits are stated for a page 1170 px high
    out: list[dict] = []

    def add(b, code, reason, box=None, level="error", **measure):
        out.append({"code": code, "level": level, "region": b["id"], "text": " / ".join(b["lines"]), "reason": reason,
                    **({"box": box} if box else {}), "measure": measure})

    rasters = {b["id"]: _raster(b["polys"], shape) for b in bs if b["polys"]}
    grey = cv2.cvtColor(page_rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    # ---- text-overlap
    typeset = [b for b in bs if b["polys"] and not b["effect"]]
    span = {b["id"]: (np.concatenate(b["polys"]).min(axis=0), np.concatenate(b["polys"]).max(axis=0)) for b in typeset}
    for i, a in enumerate(typeset):
        for b in typeset[i + 1:]:
            (a0, a1), (b0, b1) = span[a["id"]], span[b["id"]]
            if a0[0] > b1[0] or b0[0] > a1[0] or a0[1] > b1[1] or b0[1] > a1[1]:
                continue                                        # their boxes are apart: nothing to compare pixel by pixel
            both = rasters[a["id"]] & rasters[b["id"]]
            if both.sum() >= 4:
                box = _box(both, a["S"])
                add(a, "text-overlap", f"its lettering and {b['id']}'s lie on each other over {int(both.sum())} px at {box}: move one, re-break it or set it smaller",
                    box, other=b["id"], px=int(both.sum()))
    for b in bs:
        # ---- squeezed
        if b["mode"] == "fit" and (b["sx"] < SQUEEZE - 1e-6 or b["sx"] > 1 / SQUEEZE + 1e-6):
            how = "condensed" if b["sx"] < 1 else "stretched"
            add(b, "squeezed", f"set {how} to {b['sx']:.0%} of its width at {b['size']} px (the limit is {SQUEEZE:.0%}): the line is too long for the balloon; "
                "shorten it, give a \"text_short\", or accept smaller type at full width", scale=round(b["sx"], 3), size=b["size"])
        if b["effect"]:
            continue
        # ---- crosses-outline
        mine = b.get("ink")
        if mine is None and ink is None and b["polys"]:
            mine = rasters[b["id"]]
        inner = interior_of(b, base_dir, shape, masks_dir) if b["mode"] == "fit" else None
        mates = [str(j) for q in ("joined_with", "shares_balloon_with") for j in (b["raw"].get(q) or [])]
        if inner is not None and mates:                      # the seam of a two-part balloon is no outline: the whole balloon is its inside
            for other in (interior_of({"id": j, "raw": {}}, base_dir, shape, masks_dir) for j in mates):
                inner = inner | other if other is not None else inner
            g = 2 * int(round(2 * k)) + 5
            inner = cv2.morphologyEx(inner.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((g, g), np.uint8)) > 0
        if mine is not None and mine.any() and inner is not None:
            outside = mine & ~inner
            dist = cv2.distanceTransform(inner.astype(np.uint8), cv2.DIST_L2, 5)
            near = max(0.0, float(dist[mine].min()) - 1.0)          # clear pixels between the lettering and the interior's edge
            if outside.sum() >= 3:
                add(b, "crosses-outline", f"{int(outside.sum())} px of its lettering lie outside its balloon's interior at {_box(outside, b['S'])}: "
                    "shorten the line, re-break it, or set it smaller", _box(outside, b["S"]), outside_px=int(outside.sum()), clearance=0.0)
            elif near < TOUCH * k:
                ys, xs = np.nonzero(mine & (dist <= near + 1.01))
                at = [int(xs[0] / b["S"]), int(ys[0] / b["S"])]
                add(b, "crosses-outline", f"its lettering comes within {near:.1f} px of its balloon's outline at {at} (under {TOUCH * k:.1f} px reads as touching): "
                    "shorten the line, re-break it, or set it smaller", [at[0] - 6, at[1] - 6, at[0] + 6, at[1] + 6], outside_px=0, clearance=round(near, 1))
        # ---- low-contrast (never for lettering with an outline: the thin outline round each letter is the remedy)
        own = b.get("ink")
        if own is not None and own.sum() >= 60 and not b.get("stroke") and not (b["raw"].get("stroke") or {}).get("width"):
            r_ = max(3, int(round(0.12 * float(b.get("size") or 20) * b["S"])))
            ring = (cv2.dilate(own.astype(np.uint8), np.ones((2 * r_ + 1, 2 * r_ + 1), np.uint8)) > 0) & ~(cv2.dilate(own.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
            if ink is not None:
                ring &= ~ink                                    # a neighbour's lettering is not this block's ground
            if ring.sum() >= 60:
                fill, ground = float(np.median(grey[own])), float(grey[ring].mean())
                if abs(fill - ground) < LOW_CONTRAST:
                    add(b, "low-contrast", f"its lettering (grey level {fill:.0f}) is on a ground of about {ground:.0f}: {abs(fill - ground):.0f} levels apart, "
                        f"under {LOW_CONTRAST}. Look at it at 3x: if it cannot be read, set \"fill\": \"auto\" or give it a thin outline "
                        "(\"stroke\": {\"width\": 2, \"color\": \"auto\"}); never a box behind it", _box(own, b["S"]), level="question",
                        fill=round(fill), ground=round(ground), difference=round(abs(fill - ground)))
        # ---- tight-leading
        if b.get("font_obj") is not None and len(b["lines"]) > 1 and not b.get("angle"):
            gap = (b["pitch"] - b["cap_h"]) / max(1.0, b["cap_h"])
            if gap < TIGHT_LEADING:
                add(b, "tight-leading", f"its lines are {b['pitch'] / b['S']:.1f} px apart with capitals {b['cap_h'] / b['S']:.1f} px high: the gap between lines is "
                    f"{gap:.2f} of a capital (under {TIGHT_LEADING} they run together). Raise \"line_spacing\", or shorten the line so fewer lines are needed",
                    leading=round(gap, 2), pitch=round(b["pitch"] / b["S"], 1), cap_height=round(b["cap_h"] / b["S"], 1),
                    measured=bool(b.get("measured")))
        # ---- a name the typesetter broke with a hyphen
        if names and len(b["lines"]) > 1:
            for name, hyphen in dict(_split_name(b["lines"], names)).items():
                if not hyphen:
                    continue
                if name_breaks(b["lines"], name) > 1:
                    add(b, "name-split", f"the name {name} was broken {name_breaks(b['lines'], name)} times: a name is broken ONCE, at a syllable, and only "
                        f"where one line would be undersized; force two lines with \"lines\" or keep it whole")
                    continue
                if not broken_once(b["lines"], name):
                    add(b, "name-split", f"the name {name} was hyphenated inside a longer line: a name is broken only when it stands alone and one line "
                        f"would be undersized; force the breaks with \"lines\" or shorten the line so the name stays whole")
                    continue
                # The name alone, broken once: the remedy the name rule gives when one line would be undersized.
                # Whether it would be is worked out as the typesetter judges it, from the report's own figures.
                one = one_line_size(b)
                if one is None:
                    add(b, "name-split", f"the name {name} is broken once with a hyphen: right where on one line it would be undersized; "
                        f"where one line sets at a readable size, keep it on one", level="question")
                elif one["undersized"]:
                    add(b, "name-split", f"the name {name} is broken once with a hyphen. On one line it would set at about {one['size']:.0f} px where the "
                        f"source characters were about {one['glyph']:.0f} px, which is undersized, so the break is the rule's remedy: check that it reads",
                        level="question", one_line_size=round(one["size"], 1), source_glyph=one["glyph"])
                else:
                    add(b, "name-split", f"the name {name} is broken with a hyphen, but on one line it would set at about {one['size']:.0f} px"
                        + (f" where the source characters were about {one['glyph']:.0f} px" if one["glyph"] else "")
                        + ": a readable size, so it goes on one line", one_line_size=round(one["size"], 1), source_glyph=one["glyph"])
    # ---- size-spread: dialogue in one face on one page, largest against smallest. One finding a face, every block listed.
    by_face: dict[str, list] = {}
    for b in bs:
        if b["plain"] and b["size"]:
            by_face.setdefault(str(b["font"]), []).append(b)
    for face, group in by_face.items():
        sizes = sorted(float(b["size"]) for b in group)
        if len(group) < 3 or sizes[-1] <= SPREAD * sizes[0]:
            continue
        med = statistics.median(sizes)
        far = max(group, key=lambda b: abs(math.log(float(b["size"]) / med)))
        listed = ", ".join(f"{b['id']} {b['size']:g}" for b in sorted(group, key=lambda b: float(b["size"])))
        add(far, "size-spread", f"dialogue on this page is set from {sizes[0]:g} to {sizes[-1]:g} px in {face} ({sizes[-1] / sizes[0]:.2f} times; over {SPREAD} "
            f"reads as different voices): {listed}. This block is the furthest from the usual {med:g} px. A whisper or a shout may be meant; "
            "otherwise reword the small ones shorter", level="question", sizes={b["id"]: b["size"] for b in group}, ratio=round(sizes[-1] / sizes[0], 2), median=med)
    return out
