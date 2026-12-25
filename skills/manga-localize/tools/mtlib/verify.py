"""Checks that do not depend on anyone's opinion."""
from __future__ import annotations

import os

import cv2
import numpy as np

from .common import dilate, load_mask, load_rgb, save_rgb, write_json


def cmd_diff(a) -> None:
    """Where do two same-size pages differ, and is all of it inside the masks
    that were supposed to change? Exit status 1 if anything changed outside."""
    A, B = load_rgb(a.a), load_rgb(a.b)
    if A.shape != B.shape:
        print(f"sizes differ: {A.shape[1]}x{A.shape[0]} vs {B.shape[1]}x{B.shape[0]}")
        raise SystemExit(1)
    d = np.abs(A.astype(np.int16) - B.astype(np.int16)).max(axis=2)
    changed = d > a.tol
    allowed = np.zeros(changed.shape, bool)
    for p in a.allow or []:
        allowed |= load_mask(p, changed.shape)
    if a.grow:
        allowed = dilate(allowed, a.grow)
    outside = changed & ~allowed
    total = changed.size
    res = {"changed_px": int(changed.sum()), "changed_frac": round(float(changed.mean()), 5),
           "allowed_px": int(allowed.sum()), "changed_outside_allowed_px": int(outside.sum()),
           "identical_outside_allowed": bool(not outside.any())}
    if outside.any():
        n, labels, stats, _ = cv2.connectedComponentsWithStats(outside.astype(np.uint8), connectivity=8)
        blobs = sorted(([int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 0] + stats[i, 2]), int(stats[i, 1] + stats[i, 3]),
                         int(stats[i, 4])] for i in range(1, n)), key=lambda b: -b[4])
        res["outside_blobs"] = [{"bbox": b[:4], "px": b[4]} for b in blobs[:12]]
    print(f"changed {res['changed_px']} px ({res['changed_frac']:.2%} of page); "
          f"outside allowed masks: {res['changed_outside_allowed_px']} px")
    for b in res.get("outside_blobs", []):
        print(f"  outside: bbox {b['bbox']}  {b['px']} px")
    if a.heat:
        heat = (B * 0.35 + 160).clip(0, 255).astype(np.uint8)
        heat[changed & allowed] = (40, 150, 60)
        heat[outside] = (230, 30, 30)
        save_rgb(heat, a.heat)
        print(f"heatmap (green = changed inside masks, red = changed outside) -> {a.heat}")
        from . import budget
        note = budget.over_budget_note(a.heat, heat.shape[1], heat.shape[0], a)
        if note:
            print(note)
    if a.json:
        write_json(res, a.json)
    if outside.any() and a.allow:
        raise SystemExit(1)


def cmd_union(a) -> None:
    out = None
    for p in a.masks:
        m = load_mask(p)
        out = m if out is None else (out | m)
    from .common import save_mask
    save_mask(out, a.out)
    print(f"union of {len(a.masks)} masks: {int(out.sum())} px -> {a.out}")


def _lettering_mask(path: str, shape) -> np.ndarray:
    """A mask PNG, or an RGBA lettering layer (alpha > 0 = lettering)."""
    from PIL import Image
    im = Image.open(path)
    if im.mode == "RGBA":
        m = np.array(im)[..., 3] > 40
    else:
        m = np.array(im.convert("L")) > 127
    if m.shape != tuple(shape):
        m = cv2.resize(m.astype(np.uint8), (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    return m


def sharpness(gs: np.ndarray, gf: np.ndarray, glyph: np.ndarray | None = None, block: int = 64) -> float:
    """How sharp the final's line art is beside the source's, as the median over the inked blocks: 1.0 = the same pixels.
    A script that enlarges the whole page, draws on it and shrinks it again softens every line of it (0.2-0.6 on the four
    pages it was found on), and no other measure here sees that. Blocks that hold the old lettering (`glyph`) are left out: it is
    meant to go, and on a page that is mostly lettering its removal would read as softening."""
    old = None if glyph is None else cv2.dilate(glyph.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    r = []
    for y in range(0, gs.shape[0] - block, block):
        for x in range(0, gs.shape[1] - block, block):
            s = gs[y:y + block, x:x + block]
            if s.std() > 40 and (old is None or not old[y:y + block, x:x + block].any()):
                r.append(cv2.Laplacian(gf[y:y + block, x:x + block], cv2.CV_32F).std() / max(cv2.Laplacian(s, cv2.CV_32F).std(), 1e-3))
    return float(np.median(r)) if len(r) >= 8 else 1.0


def cmd_check(a) -> None:
    """Two failures a clean diff cannot see, measured.

    residue  — pixels of the source lettering that are still dark in the final
               and are not under new lettering: strokes that were not removed.
    lost art — pixels that were dark in the source, were NOT lettering, and are
               light in the final: lines, hatching or tone that got whited out.
    """
    src, fin = load_rgb(a.source), load_rgb(a.final)
    same_size = src.shape == fin.shape
    if not same_size:
        fin = cv2.resize(fin, (src.shape[1], src.shape[0]), interpolation=cv2.INTER_AREA)
    gs, gf = cv2.cvtColor(src, cv2.COLOR_RGB2GRAY), cv2.cvtColor(fin, cv2.COLOR_RGB2GRAY)
    shape = gs.shape
    glyph = np.zeros(shape, bool)
    for p in a.glyph:
        glyph |= load_mask(p, shape)
    sharp = round(sharpness(gs, gf, glyph), 3) if same_size else None      # a 2x final is shrunk here, so it cannot be judged
    from .common import blanket_parts
    for bbox, area, ink in blanket_parts(gs, glyph):
        print(f"WARNING: a --glyph mask covers a solid area {bbox} ({area} px), only {round(100 * ink)}% of it lettering ink. "
              f"Art lost inside it is counted as removed lettering, so this check cannot see it. Look at that area beside the source.")
    letters = np.zeros(shape, bool)
    for p in a.letters or []:
        letters |= _lettering_mask(p, shape)
    near_letters = dilate(letters, 3)
    # Residue, two kinds, both where the lettering was dark on a lighter ground:
    #  stubs  — surviving ink just outside the removed lettering that touches it and
    #           ENDS within a few px: a stroke tip the mask missed. Ink that carries on
    #           past the band is a line of the art passing through, and is not counted.
    #  smears — thick dark blobs under the removed lettering: the mask was too tight
    #           and the restoration grew the leftover edge back.
    k3 = np.ones((3, 3), np.uint8)
    band = dilate(glyph, 12) & ~glyph
    # stub-or-through is decided on the SOURCE ink, so a line that a new letter now
    # crosses is still recognised as a line passing through
    src_ink = band & (gs < 128)
    rim = band & ~dilate(glyph, 9)
    inner = dilate(glyph, 2)
    n, labels = cv2.connectedComponents(src_ink.astype(np.uint8), connectivity=8)
    stubs = np.zeros(shape, bool)
    if n > 1:
        touches_rim = np.unique(labels[rim & src_ink])
        touches_inner = np.unique(labels[inner & src_ink])
        # a stroke tip is thin; a blob of solid black art that happens to end here is not
        dt = cv2.distanceTransform(src_ink.astype(np.uint8), cv2.DIST_L2, 3)
        for i in touches_inner:
            if i != 0 and i not in touches_rim:
                comp = labels == i
                if float(dt[comp].max()) <= 3.5:
                    stubs |= comp
    stubs &= (gf < 128) & ~near_letters
    under = glyph & ~near_letters
    thick = cv2.morphologyEx(((gf < 110) & under).astype(np.uint8), cv2.MORPH_OPEN,
                             cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))) > 0
    smears = thick & (cv2.medianBlur(gs, 31) > 120)   # not inside solid black areas
    # Dark restored art is not a smear. Where the art just outside the removed lettering is
    # itself dark (a black figure, heavy hatching, night sky), a dark patch under the mask is
    # what belongs there; every hard page failed this check on such patches and the agents
    # learned to ignore it.
    if smears.any():
        ns, labs = cv2.connectedComponents(smears.astype(np.uint8), connectivity=8)
        outside = ~dilate(glyph, 1)
        for i in range(1, ns):
            blob = labs == i
            ring = dilate(blob, 10) & outside
            if ring.sum() > 30 and float((gf[ring] < 110).mean()) >= 0.3:
                smears[blob] = False
    # white lettering on black (bursts): glyph pixels that are still light on a dark ground
    ground = cv2.medianBlur(gf, 31)
    light_left = glyph & (gs > 170) & (cv2.medianBlur(gs, 31) < 90) & (gf > 170) & (ground < 90) & ~near_letters
    light_left = cv2.morphologyEx(light_left.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    # untouched — lettering that was never removed at all. The three measures above look for what a removal leaves
    # behind (a tip, a thick blob, a light ghost), so thin strokes that were simply not erased passed all of them:
    # the source page itself, given as the final, read "0 px -> OK". A piece of the mask counts as untouched when
    # the final is the same as the source over all of it AND its ink is still there. A removal changes the ink,
    # and art restored over a dark ground changes the light parts, so neither is caught by this.
    untouched = np.zeros(shape, bool)
    valid = glyph & ~near_letters
    if valid.any():
        nc, lab = cv2.connectedComponents(glyph.astype(np.uint8), connectivity=8)
        same = np.abs(gs.astype(np.int16) - gf.astype(np.int16)) <= 25
        ink = np.abs(gs.astype(np.int16) - cv2.medianBlur(gs, 31).astype(np.int16)) > 60
        def count(sel):
            return np.bincount(lab[sel], minlength=nc).astype(np.float64)
        n_all, n_same = count(valid), count(valid & same)
        n_ink, n_ink_same = count(valid & ink), count(valid & ink & same)
        ids = np.flatnonzero((n_all >= 40) & (n_ink >= 12) & (n_same >= 0.97 * n_all) & (n_ink_same >= 0.9 * n_ink))
        ids = ids[ids != 0]
        if len(ids):
            untouched = np.isin(lab, ids) & valid & ink
    residue = stubs | smears | light_left | untouched
    art = (gs < 110) & ~dilate(glyph, 3)
    lost = art & (gf > 170) & ~near_letters
    lost = cv2.morphologyEx(lost.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)) > 0
    res = {"glyph_px": int(glyph.sum()), "letters_px": int(letters.sum()), "residue_px": int(residue.sum()),
           "untouched_px": int(untouched.sum()), "lost_art_px": int(lost.sum())}
    # Continuity: where lettering was removed, is there as much drawn line as in
    # the art immediately around it? Lines that ran behind the lettering should
    # run on through; a blank patch scores near 0, a faithful restoration near 1.
    cont = []
    for path in a.glyph:
        g = load_mask(path, shape)
        if not g.any():
            continue
        under = g & ~near_letters
        ring = dilate(g, 14) & ~dilate(g, 4) & ~near_letters & ~dilate(glyph, 4)
        if under.sum() < 40 or ring.sum() < 40:
            continue
        ring_ink = float((gs[ring] < 128).mean())
        under_ink = float((gf[under] < 128).mean())
        entry = {"mask": path, "around_ink": round(ring_ink, 4), "restored_ink": round(under_ink, 4)}
        # does drawn ink actually run INTO the lettering's footprint? Lettering on flat
        # balloon paper has none, and a blank result there is correct, not a fault.
        edge = dilate(g, 2) & ~g
        crossing = float((gs[edge] < 100).mean()) if edge.any() else 0.0
        entry["ink_entering"] = round(crossing, 4)
        if crossing >= 0.008 and 0.02 <= ring_ink <= 0.6:   # thin speed lines are ~1-2% of the boundary
            entry["ratio"] = round(under_ink / ring_ink, 2)
        cont.append(entry)
    res["continuity"] = cont
    blank = [c for c in cont if c.get("ratio") is not None and c["ratio"] < a.min_continuity]
    res["blank_under_lettering"] = [c["mask"] for c in blank]
    for name, m in (("residue", residue), ("lost_art", lost)):
        if m.any():
            n, labels, stats, _ = cv2.connectedComponentsWithStats(dilate(m, 3).astype(np.uint8), connectivity=8)
            held = np.bincount(labels[m], minlength=n)
            blobs = sorted(([int(stats[i, 0]), int(stats[i, 1]), int(stats[i, 0] + stats[i, 2]), int(stats[i, 1] + stats[i, 3]),
                             int(held[i])] for i in range(1, n)), key=lambda b: -b[4])
            res[f"{name}_blobs"] = [{"bbox": b[:4], "px": b[4]} for b in blobs[:10]]
    worst = max([b["px"] for n_ in ("residue", "lost_art") for b in res.get(f"{n_}_blobs", [])] or [0])
    res["largest_blob_px"] = worst
    ok = res["residue_px"] <= a.max_residue and res["lost_art_px"] <= a.max_lost and worst < a.max_blob and not blank
    res["sharpness"] = sharp
    if sharp is not None and sharp < 0.9:
        ok = False
        print(f"WHOLE PAGE SOFTENED: its lines are {sharp:.0%} as sharp as the source's. A script resized or re-saved the whole page. "
              "Start again from source.png and change only the pixels under the lettering.")
    res["ok"] = ok
    print(f"old lettering left behind: {res['residue_px']} px   original art whited out: {res['lost_art_px']} px   "
          f"blank where art should continue: {len(blank)} region(s)   -> {'OK' if ok else 'FAIL'}")
    if res["untouched_px"]:
        print(f"  NOT REMOVED: {res['untouched_px']} px of source lettering under the --glyph mask are exactly as in the source "
              "(the mask was given but nothing was erased there)")
    for c in cont:
        if c.get("ratio") is not None:
            import os as _os
            print(f"  continuity {_os.path.basename(c['mask']):<18} art around {c['around_ink']:.1%} ink, "
                  f"restored {c['restored_ink']:.1%} ink  (ratio {c['ratio']})" + ("  <-- BLANK" if c in blank else ""))
    for name in ("residue", "lost_art"):
        for b in res.get(f"{name}_blobs", []):
            print(f"  {name}: bbox {b['bbox']}  {b['px']} px")
    if a.heat:
        heat = (fin * 0.4 + 150).clip(0, 255).astype(np.uint8)
        heat[dilate(residue, 1)] = (230, 30, 30)
        heat[dilate(lost, 1)] = (30, 90, 230)
        save_rgb(heat, a.heat)
        print(f"heatmap (red = old lettering left, blue = art whited out) -> {a.heat}")
        from . import budget
        note = budget.over_budget_note(a.heat, heat.shape[1], heat.shape[0], a)   # page size on purpose, as `diff`'s is
        if note:
            print(note)
    if getattr(a, "interiors", None):
        # inside each balloon: anything that is neither its paper nor the new lettering (interiors.py)
        from . import interiors
        res["interiors"] = interiors.sweep(gs, gf, letters, interiors.interior_paths(a.interiors), a.min_interior)
        res["interiors_clear"] = interiors.report(res["interiors"], bool(a.letters), a.min_interior)
        ok = ok and res["interiors_clear"]
    if a.json:
        write_json(res, a.json)
    if not ok:
        raise SystemExit(1)


def _shape_stats(g: np.ndarray, mask: np.ndarray) -> dict | None:
    """Footprint and fill style of the lettering under a mask."""
    from .common import fill_holes
    if mask.sum() < 30:
        return None
    ring = dilate(mask, 8) & ~dilate(mask, 3)
    ground = float(np.median(g[ring])) if ring.sum() > 20 else 255.0
    vals = g[mask]
    t, _ = cv2.threshold(vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = np.zeros(mask.shape, bool)
    ink[mask] = (vals <= t) if ground >= 128 else (vals > t)
    if ink.sum() < 20:
        return None
    ys, xs = np.nonzero(ink)
    sil = fill_holes(cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0)
    solid = float(ink.sum()) / max(1.0, float(sil.sum()))
    dt = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 3)
    # what fills the letters: look well inside the silhouette, away from its edge line
    # (the part of the silhouette that is not line: for solid letters there is almost none)
    body = sil & ~dilate(ink, 1.5)
    if body.sum() < max(40, 0.08 * sil.sum()):
        # solid letters; or an outline whose silhouette did not close, which says nothing
        fill = ("white" if ground < 128 else "black") if solid >= 0.72 else None
    else:
        m = float(g[body].mean())
        fill = "black" if m < 75 else ("white" if m >= 205 else "tone")
        # an outline with nothing inside it: the art or pattern behind shows through the
        # letters, so their inside looks like what surrounds them, not like paper or flat tone
        # (often the background inside is drawn paler than outside: still see-through, not white)
        pale = False
        if ring.sum() > 50 and 60 <= ground <= 215 and float(g[ring].std()) > 30 and float(g[body].std()) > 25 and m < 236:
            dm = m - float(g[ring].mean())
            if abs(dm) < 28:
                fill = "see-through"
            elif 28 <= dm <= 95:
                fill, pale = "see-through", True
    # even strokes or tapered blades: across an even stroke the distance to its edge averages
    # half the stroke's half-width; a stroke that tapers to a point averages much less
    d = dt[ink]
    taper = round(float(2.0 * d.mean() / max(1.0, np.percentile(d, 95))), 2)
    return {"w": int(xs.max() - xs.min() + 1), "h": int(ys.max() - ys.min() + 1), "solid": round(solid, 2),
            "stroke": round(max(1.0, 4.0 * float(dt[ink].mean()) - 2.0), 1), "fill": fill, "even": taper,
            "pale": bool(locals().get("pale", False)),
            "style": "solid" if solid >= 0.72 else "outlined (hollow)", "light_on_dark": ground < 128}


def describe_style(st: dict, k: float = 1.0) -> str:
    """A sentence for the image prompt, from measurements of the source effect. k scales pixel
    sizes to the picture the model receives."""
    span = max(st["w"], st["h"]) * k
    sw = st["stroke"] * k
    if st["style"].startswith("outlined"):
        body = {"tone": "filled with grey dot screentone", "black": "filled black", "white": "left white (hollow)", None: "hollow",
                "see-through": "NOT filled at all: the background shows straight through the inside of every letter (do not fill them white)"}[st["fill"]]
        if st["fill"] == "see-through" and st.get("pale"):
            body = "NOT filled white: the background pattern shows through the inside of every letter, only paler than outside (keep it visible)"
        how = f"letters drawn as an outline about {sw:.0f} px thick, their bodies {body}"
    else:
        how = f"solid {'white' if st['light_on_dark'] else 'black'} strokes about {sw:.0f} px thick"
    ends = "strokes taper to sharp points like blades; do not round them or even them out" if st["even"] < 0.78 else "strokes keep an even width"
    return (f"Measured on the original: the effect spans about {st['w'] * k:.0f} x {st['h'] * k:.0f} px in this picture; {how}; {ends}. "
            f"Match these: strokes as heavy as the original's, neither fatter nor thinner, and letters no rounder or tidier.")


def cmd_sfxstyle(a) -> None:
    """Does the new sound effect look like the one it replaces? Compares footprint and fill
    style (solid ink versus an outline with a body) between the source lettering and the result."""
    gs = cv2.cvtColor(load_rgb(a.source), cv2.COLOR_RGB2GRAY)
    gf = cv2.cvtColor(load_rgb(a.final), cv2.COLOR_RGB2GRAY)
    src = _shape_stats(gs, load_mask(a.glyph, gs.shape))
    new = _shape_stats(gf, dilate(load_mask(a.letters, gf.shape), 1))
    if not src or not new:
        print("could not measure one side; check the masks")
        raise SystemExit(1)
    faults = []
    span_s, span_n = max(src["w"], src["h"]), max(new["w"], new["h"])
    area_s, area_n = src["w"] * src["h"], new["w"] * new["h"]
    # the footprint is part of the style: the English should be about as big as what it replaces
    if span_n < 0.8 * span_s or area_n < 0.6 * area_s:
        faults.append(f"SMALLER than the source: longest side {span_n}px against {span_s}px, box area {area_n / area_s:.0%} of the source's. "
                      "Re-run the effect's `edit` with --reuse --grow-to <its source stroke mask>: the lettering is enlarged to the source's size at no model cost")
    if src["style"] != new["style"]:
        faults.append(f"FILL STYLE CHANGED: the source is {src['style']}, the result is {new['style']}")
    # Polarity is not compared: a mask of light source strokes and a mask of a dark outline
    # measure opposite things on an effect that has not changed, and it raised false alarms.
    if new["stroke"] < 0.6 * src["stroke"]:
        faults.append(f"THINNER: strokes {new['stroke']}px against the source's {src['stroke']}px")
    if new["stroke"] > 1.5 * src["stroke"] and new["stroke"] - src["stroke"] >= 2:
        faults.append(f"THICKER: strokes {new['stroke']}px against the source's {src['stroke']}px; the English reads heavier than the original")
    if src.get("fill") and new.get("fill") and src["fill"] != new["fill"]:
        faults.append(f"FILL CHANGED: the source's letters are {src['fill']} inside, the result's are {new['fill']}")
    if src["even"] < 0.78 and new["even"] > src["even"] + 0.2:
        faults.append(f"STROKES EVENED OUT: the source's strokes taper to points ({src['even']}), the result's keep an even width ({new['even']})")
    from . import motion
    ls, lf = load_mask(a.glyph, gs.shape), load_mask(a.letters, gf.shape)
    way, got = motion.measure(load_rgb(a.source), ls), motion.measure(load_rgb(a.final), lf)
    if motion.smeared(way, src["h"]) and motion.missing(way, got) > 0.6 * way["length"]:
        faults.append(f"SHARPER than the source, which is {motion.words(way)}. Type takes that key. A drawn effect takes this, three seconds and no paid call: "
                      f"mt blur {a.source} --mask {a.glyph} --page {a.final} --letters {a.letters} --out {a.final}")
    from . import inkcolour
    cs, cf = inkcolour.measure(load_rgb(a.source), ls), inkcolour.measure(load_rgb(a.final), lf)
    if inkcolour.off(cs, cf):
        faults.append(f"COLOUR OFF: {inkcolour.differs(cs, cf)}. No new drawing is needed: "
                      f"mt recolour {a.source} --mask {a.glyph} --page {a.final} --letters {a.letters} --out {a.final}")
    print(f"source: {src['w']}x{src['h']}px, {src['style']} (ink fills {src['solid']:.0%} of its silhouette), strokes {src['stroke']}px")
    print(f"result: {new['w']}x{new['h']}px, {new['style']} (ink fills {new['solid']:.0%} of its silhouette), strokes {new['stroke']}px")
    if "fades" in cs:
        print(f"the original's {inkcolour.words(cs)}: see that the English fades the same way")
    for f in faults:
        print("  " + f)
    print("-> " + ("MATCHES in size, fill, stroke weight and colour" if not faults else f"{len(faults)} difference(s) from the source"))
    if a.json:
        write_json({"source": src, "result": new, "faults": faults,
                    "of": {k: os.path.abspath(getattr(a, k)) for k in ("source", "final", "glyph", "letters")}}, a.json)
    if faults:
        raise SystemExit(1)


def cmd_sfxdescribe(a) -> None:
    """Measure a source effect and print the style sentence to paste into the image prompt."""
    from .model import request_size
    from .common import parse_box
    img = load_rgb(a.source)
    gs = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    st = _shape_stats(gs, load_mask(a.glyph, gs.shape))
    if not st:
        print("could not measure the effect; check the mask")
        raise SystemExit(1)
    k = 1.0
    if a.box:
        x0, y0, x1, y1 = parse_box(a.box, img.shape)
        k = request_size(x1 - x0, y1 - y0, a.target_px)[0] / (x1 - x0)
    print(f"source: {st['w']}x{st['h']}px, {st['style']}, inside: {st['fill']}, strokes {st['stroke']}px, evenness {st['even']}"
          + (f"   (the model receives the crop at {k:.2f}x)" if a.box else ""))
    print(describe_style(st, k))
    from . import inkcolour, motion
    ink = inkcolour.words(inkcolour.measure(img, load_mask(a.glyph, gs.shape)))
    if ink:
        print(f"Colours, measured: {ink}. Give the codes in the request: \"ivory\" or \"bone\" for a white rim comes back cream.")
    way = motion.measure(img, load_mask(a.glyph, gs.shape))
    if motion.smeared(way, st["h"]):
        print(f"It is {motion.words(way)}. Have the letters drawn SHARP, on a plate that is clean already, and smear them afterwards with `mt blur`:"
              " asked for motion blur, an image model draws brush streaks.")
    # The numbers have been wrong exactly where it mattered: white needles crossing a black
    # figure measured "solid black", and the prompt written from that came back black twice.
    # So the tool also puts the effect in front of the agent at 6x and asks the questions a
    # measurement cannot answer.
    m = load_mask(a.glyph, gs.shape)
    ys, xs = np.nonzero(m)
    x0, y0 = max(0, int(xs.min()) - 12), max(0, int(ys.min()) - 12)
    x1, y1 = min(gs.shape[1], int(xs.max()) + 13), min(gs.shape[0], int(ys.max()) + 13)
    z = max(2.0, min(6.0, 1400.0 / max(x1 - x0, y1 - y0)))
    view = a.view or os.path.join("views", "sfx-" + os.path.splitext(os.path.basename(a.glyph))[0] + "-zoom.png")
    from . import budget
    from .view import ruler_view, save_view
    fit = budget.fit(a, x1 - x0, y1 - y0, z)
    z = fit.scale
    save_view(ruler_view(img[y0:y1, x0:x1], x0, y0, z, None, False), view, fit,
              more="For the 6x look the questions below need, crop one letter or one stroke of the effect: "
                   "`mt crop SOURCE --box x0,y0,x1,y1 --scale 6`.")
    print(f"LOOK at {view} ({budget.scale_text(z)}) before you use that sentence, and correct it from what you see:")
    print("  1. Down the MIDDLE of a stroke: ink or paper? (black strokes with a white edge and white strokes with a black outline look alike at 2x)")
    print("  2. INSIDE the letters: paper white, grey dot tone, the background showing through, or black?")
    print("  3. How many separate PARTS is the effect drawn in, and where is each? Every part goes in the hull and in the prompt.")
    print("  4. The strokes: straight or curved, even or tapering to points, single or in parallel bundles, and what path do the long ones take?")
    print("  If the mask also covers black art the effect crosses, the measured fill and thickness above are not to be trusted.")
    print("  Worked prompts for each kind of construction: prompts/sfx-examples.md in the skill folder.")
