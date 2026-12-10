"""A gloss: small English set beside lettering that is left exactly as the artist drew it.

A FALLBACK, never the first choice. Replacing an effect or a sign is the default; a region is glossed only when
the replacement was tried and failed twice, or when a sign is too ornate or calligraphic to recreate. The job
says which (`"why"`), and every gloss is recorded as subtitled in the letter report so a reviewer can list them.

What is drawn is the glyphs and a thin outline round them in the ground's own tone, so they read over art. No
pixel outside those glyphs and their outline changes: nothing is erased, nothing is retouched, and there is no
box, plate or backing shape of any kind. If there is no clear ground the gloss is still only glyphs; the tool
says how much of the ground under it is not clear and the agent looks.

A region in the job:

    {"id": "s3", "mode": "gloss", "text": "Crash", "beside": [410, 220, 470, 380], "why": "two failed edits"}

  "beside"   where the Japanese is: a box [x0, y0, x1, y1] or a mask file (its stroke mask). "like" is used
             when "beside" is absent.
  "why"      "two failed edits" or "ornate sign". Required: a gloss with no reason is refused.
  "at"       [cx, cy], the centre of the English, to place it yourself. Without it the tool proposes the nearest
             clear ground beside the box.
  "panel"    [x0, y0, x1, y1], the panel it must stay inside. Without it the tool infers the panel from the
             long straight border lines round the box, and says so when it finds none.
  "size"     px; else the job's `"gloss": {"size": N}`; else `"gloss": {"scale": 0.7}` times the job's dialogue
             size (`defaults.max_size`). The 0.7 is a starting guess, not a measured convention.

Job-wide, all optional: `"gloss": {"size", "scale", "outline" (px), "reach" (how far from the box to look, in
gloss sizes), "clear" (the share of unclear ground still called clear), "font"}`.
"""
from __future__ import annotations

import os

import cv2
import numpy as np

from .common import die, load_mask, parse_color

REASONS = ("two failed edits", "ornate sign")
SCALE = 0.7          # of the job's dialogue size
REACH = 4.0          # gloss sizes from the box
CLEAR = 0.02         # this share of the ground under the text may be line or tone and it still counts as clear
SIDES = ("below", "right", "above", "left")     # the order in which equally near, equally clear places are preferred


def settings(job: dict, defaults: dict) -> dict:
    g = dict(job.get("gloss") or {})
    size = float(g["size"]) if g.get("size") else round(float(g.get("scale", SCALE)) * float(defaults["max_size"]) * 2) / 2
    return {"size": size, "from": "the job's gloss size" if g.get("size") else
            f"{float(g.get('scale', SCALE)):g} of the job's dialogue size ({float(defaults['max_size']):g} px)",
            "outline": g.get("outline"), "reach": float(g.get("reach", REACH)), "clear": float(g.get("clear", CLEAR)),
            "font": g.get("font")}


def check(raw: dict) -> None:
    """A gloss must say why it is one, and where the lettering it glosses is."""
    rid = raw.get("id")
    if raw.get("why") not in REASONS:
        die(f"region {rid}: \"mode\": \"gloss\" needs \"why\": one of {', '.join(repr(x) for x in REASONS)}. A gloss is a fallback: "
            f"the Japanese is replaced unless the edit was tried and failed twice, or a sign is too ornate to recreate. "
            f"If neither is true, replace it (remove \"mode\").")
    if raw.get("beside") is None and not raw.get("like"):
        die(f"region {rid}: \"mode\": \"gloss\" needs \"beside\": the box [x0, y0, x1, y1] of the Japanese it sits beside, "
            f"or the path of its mask")
    if raw.get("shape") is not None or raw.get("quad") is not None:
        die(f"region {rid}: a gloss is set beside the lettering, not into a \"shape\" or on a \"quad\": remove that key, "
            f"or remove \"mode\": \"gloss\" to replace the lettering")


def where(raw: dict, base_dir: str, hw: tuple) -> tuple[list, np.ndarray]:
    """The Japanese the gloss sits beside: (box [x0, y0, x1, y1], its pixels as a mask)."""
    H, W = hw
    b = raw.get("beside") if raw.get("beside") is not None else raw.get("like")
    m = np.zeros((H, W), bool)
    if isinstance(b, str):
        m = load_mask(b if os.path.isabs(b) else os.path.join(base_dir, b), (H, W))
        if not m.any():
            die(f"region {raw.get('id')}: the mask {b} is empty, so there is nothing to set the gloss beside")
        ys, xs = np.nonzero(m)
        return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], m
    try:
        x0, y0, x1, y1 = (int(round(float(v))) for v in b)
    except Exception:  # noqa: BLE001
        die(f"region {raw.get('id')}: \"beside\" must be a box [x0, y0, x1, y1] or the path of a mask, not {b!r}")
    x0, y0, x1, y1 = max(0, min(x0, x1)), max(0, min(y0, y1)), min(W, max(x0, x1)), min(H, max(y0, y1))
    if x1 <= x0 or y1 <= y0:
        die(f"region {raw.get('id')}: \"beside\" {b} is empty or off the page ({W}x{H})")
    m[y0:y1, x0:x1] = True
    return [x0, y0, x1, y1], m


def _sums(mask: np.ndarray) -> np.ndarray:
    return cv2.integral(mask.astype(np.uint8))


def _in(ii: np.ndarray, x0, y0, x1, y1):
    """How many set pixels in the rectangle(s) [x0, x1) x [y0, y1); scalars or arrays."""
    return ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]


class Ground:
    """What the page offers a gloss: which pixels are dark, where its panels' borders run, its paper and ink."""

    def __init__(self, page_rgb: np.ndarray):
        self.rgb = page_rgb
        self.hw = page_rgb.shape[:2]
        g = cv2.cvtColor(page_rgb, cv2.COLOR_RGB2GRAY)
        self.dark = g < 128
        self.dark_ii = _sums(self.dark)
        lightest, darkest = g >= np.percentile(g, 75), g <= np.percentile(g, 5)
        self.paper = tuple(int(v) for v in np.median(page_rgb[lightest], axis=0)) if g.max() >= 128 else (255, 255, 255)
        self.ink = tuple(int(v) for v in np.median(page_rgb[darkest], axis=0)) if g.min() < 128 else (17, 17, 17)
        self._panels = None

    def unclear(self, x0, y0, x1, y1):
        """The share of a rectangle that is not the ground's own tone: dark marks on a light ground, light ones on
        a dark ground. 0 is flat paper or solid black; lines, tone dots and art raise it."""
        d = _in(self.dark_ii, x0, y0, x1, y1) / np.maximum(1, (x1 - x0) * (y1 - y0))
        return np.minimum(d, 1.0 - d), d

    def panels(self) -> np.ndarray:
        """Each pixel's panel, as a label: the page cut along its long straight edges, where the tone changes
        along a level or upright line for a good part of the page. A drawn border gives two such edges and a
        black panel against the gutter gives one; hatching, tone dots and curved art give none. A border broken
        by an effect or left open joins two panels into one label, which only loosens the limit."""
        if self._panels is None:
            H, W = self.hw
            n = max(60, int(0.12 * min(H, W)))
            d = self.dark
            level = np.zeros((H, W), np.uint8)
            level[1:] = d[1:] != d[:-1]
            upright = np.zeros((H, W), np.uint8)
            upright[:, 1:] = d[:, 1:] != d[:, :-1]
            # thickened across the line first, so a border a scan has tilted by a pixel or two still reads as one run
            level = cv2.morphologyEx(cv2.dilate(level, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, n), np.uint8))
            upright = cv2.morphologyEx(cv2.dilate(upright, np.ones((1, 3), np.uint8)), cv2.MORPH_OPEN, np.ones((n, 1), np.uint8))
            cuts = cv2.dilate(level | upright, np.ones((3, 3), np.uint8))
            self._panels = cv2.connectedComponents((cuts == 0).astype(np.uint8), connectivity=4)[1]
        return self._panels

    def panel_of(self, box: list) -> tuple[np.ndarray | None, str]:
        """The pixels a gloss beside this box may not leave (as a mask of what is OUTSIDE), and how it was found."""
        lab = self.panels()
        H, W = self.hw
        x0, y0, x1, y1 = box
        # the panel is what lies round the box, not what is in it: a signboard is a closed rectangle of its own
        ring = np.zeros((H, W), bool)
        ring[max(0, y0 - 10):y1 + 10, max(0, x0 - 10):x1 + 10] = True
        ring[max(0, y0 - 4):y1 + 4, max(0, x0 - 4):x1 + 4] = False
        inside = lab[ring]
        inside = inside[inside > 0]
        if not len(inside):
            return None, "not found"
        mine = int(np.bincount(inside).argmax())
        share = float((lab == mine).mean())
        if share > 0.9:                       # the label is the whole page: no closed border was found round it
            return None, "not found"
        return lab != mine, "found from its border lines"


def render(lines: list, fpath: str, size: float, fill: tuple, outline: float, outline_col: tuple, line_spacing: float):
    """The glyphs and their outline on a transparent layer cut to the ink, and nothing else."""
    from . import letter
    font = letter.font_at(fpath, size)
    layer = letter._draw_lines(lines, font, fill, {"width": outline, "color": list(outline_col)}, size * line_spacing)
    box = layer.getchannel("A").getbbox()
    return layer.crop(box) if box else layer


def propose(g: Ground, box: list, avoid: np.ndarray, wh: tuple, size: float, reach: float, clear: float,
            outside: np.ndarray | None) -> list:
    """Places for a block of wh = (w, h) beside the box, best first: clear ground first and nearest among it,
    else the least unclear. Each is {"at", "side", "gap", "ink_under", "clear"}; at most one per side follows the
    best. Empty when the block fits nowhere within reach."""
    H, W = g.hw
    w, h = int(np.ceil(wh[0])), int(np.ceil(wh[1]))
    bx0, by0, bx1, by1 = box
    far = int(round(reach * size))
    step = max(1, int(size // 4))
    xs = np.arange(max(1, bx0 - far - w), min(W - w - 1, bx1 + far) + 1, step)
    ys = np.arange(max(1, by0 - far - h), min(H - h - 1, by1 + far) + 1, step)
    if not len(xs) or not len(ys):
        return []
    X, Y = np.meshgrid(xs, ys)
    X, Y = X.ravel(), Y.ravel()
    dx = np.maximum(0, np.maximum(bx0 - (X + w), X - bx1))
    dy = np.maximum(0, np.maximum(by0 - (Y + h), Y - by1))
    gap = np.hypot(dx, dy)
    ok = (gap <= far) & (_in(_sums(avoid), X, Y, X + w, Y + h) == 0)
    if outside is not None:
        ok &= _in(_sums(outside), X, Y, X + w, Y + h) == 0
    if not ok.any():
        return []
    X, Y, dx, dy, gap = X[ok], Y[ok], dx[ok], dy[ok], gap[ok]
    unclear, _ = g.unclear(X, Y, X + w, Y + h)
    cx, cy = X + w / 2.0, Y + h / 2.0
    bcx, bcy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
    # which side of the box: the direction it is clear of it by more
    side = np.where(dy >= dx, np.where(cy >= bcy, 0, 2), np.where(cx >= bcx, 1, 3))
    along = np.where(side % 2 == 0, np.abs(cx - bcx), np.abs(cy - bcy))      # how far it has slid along that edge
    is_clear = unclear <= clear
    # clear ground first and the nearest of it; with none, the least unclear. Ties: side order, least slid, top-left.
    # (distance is compared in steps of one gloss size: a pixel nearer does not outrank the side order)
    key = np.lexsort((X, Y, np.round(gap), np.round(along), side, np.floor(gap / max(1.0, size)),
                      np.where(is_clear, 0.0, np.round(unclear, 2)), ~is_clear))
    out, seen = [], set()
    for k in key:
        s = int(side[k])
        if s in seen:
            continue
        seen.add(s)
        out.append({"at": [float(cx[k]), float(cy[k])], "side": SIDES[s], "gap": round(float(gap[k]), 1),
                    "ink_under": round(float(unclear[k]), 3), "clear": bool(is_clear[k])})
        if len(seen) == 4:
            break
    return out


def taken(job: dict, base_dir: str, hw: tuple, but: str) -> np.ndarray:
    """Where other lettering goes on this page: every other region's shape and every other gloss's Japanese. A
    balloon's interior is the clearest ground on a page and a gloss must never land in one. Read from the whole
    job, whatever part of it this run sets, so one region re-lettered alone is placed as it was with the rest."""
    from . import letter
    H, W = hw
    out = np.zeros((H, W), bool)
    for x in job.get("regions", []):
        if x.get("id") == but or x.get("skip"):
            continue
        try:
            if x.get("shape") is not None:
                out |= letter.shape_mask(x["shape"], (H, W), base_dir)
            elif x.get("mode") == "gloss" and (x.get("beside") is not None or x.get("like")):
                out |= where(x, base_dir, hw)[1]
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001  (a region this run does not set and cannot read does not stop the gloss)
            continue
    return out


def set_gloss(raw: dict, r: dict, fpath: str, job: dict, cfg: dict, g: Ground, base_dir: str, S: float, placed: list):
    """Lay out one gloss. Returns (layer at output scale, its top-left on the output, the report row). `placed`
    holds the rectangles of glosses already laid out on this page, and is added to."""
    from . import letter
    H, W = g.hw
    check(raw)
    box, jp = where(raw, base_dir, (H, W))
    size = float(raw["size"]) if raw.get("size") else cfg["size"]
    outline = float(raw.get("outline") or cfg["outline"] or max(1.0, round(0.1 * size)))
    spacing = float(r.get("line_spacing", 1.12))
    text = letter.font_safe(str(raw["text"]), fpath)
    lines = [letter._caps(r, ln.strip(), fpath) for ln in (raw.get("lines") or text.split("\n")) if ln.strip()]
    # measured with the outline it will carry, in plain black on clear: only its extent is wanted here
    probe = render(lines, fpath, size, (0, 0, 0), outline, (255, 255, 255), spacing)
    w, h = probe.size
    pad = int(np.ceil(max(2.0, 0.3 * size)))
    avoid = cv2.dilate(jp.astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)) > 0
    others = taken(job, base_dir, (H, W), raw.get("id"))
    for x0, y0, x1, y1 in placed:
        others[max(0, y0 - pad):y1 + pad, max(0, x0 - pad):x1 + pad] = True
    if raw.get("panel") is not None:
        try:
            px0, py0, px1, py1 = (int(round(float(v))) for v in raw["panel"])
        except Exception:  # noqa: BLE001
            die(f"region {raw.get('id')}: \"panel\" must be a box [x0, y0, x1, y1], not {raw['panel']!r}")
        outside = np.ones((H, W), bool)
        outside[max(0, py0):py1, max(0, px0):px1] = False
        panel = "the job"
    else:
        outside, panel = g.panel_of(box)
    found = propose(g, box, avoid | others, (w, h), size, cfg["reach"], cfg["clear"], outside)
    if raw.get("at") is not None:
        try:
            cx, cy = (float(v) for v in raw["at"])
        except Exception:  # noqa: BLE001
            die(f"region {raw.get('id')}: \"at\" must be [cx, cy], the centre of the English, not {raw['at']!r}")
        x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
        if x0 < 0 or y0 < 0 or x0 + w > W or y0 + h > H:
            die(f"region {raw.get('id')}: a gloss {w}x{h}px centred at {raw['at']} runs off the page ({W}x{H}). Move \"at\", or remove it and the tool proposes a place")
        bcx, bcy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
        ddx = max(0, box[0] - (x0 + w), x0 - box[2])
        ddy = max(0, box[1] - (y0 + h), y0 - box[3])
        side = (("below" if cy >= bcy else "above") if ddy >= ddx else ("right" if cx >= bcx else "left"))
        u, _ = g.unclear(x0, y0, x0 + w, y0 + h)
        best = {"at": [cx, cy], "side": side, "gap": round(float(np.hypot(ddx, ddy)), 1), "ink_under": round(float(u), 3),
                "clear": bool(u <= cfg["clear"])}
        by = "the job"
    elif found:
        best, by = found[0], "the tool"
        x0, y0 = int(round(best["at"][0] - w / 2)), int(round(best["at"][1] - h / 2))
    else:
        die(f"region {raw.get('id')}: no place for a gloss {w}x{h}px within {cfg['reach']:g} gloss sizes of {box} that stays on the page"
            f"{'' if outside is None else ', inside its panel'} and off the other lettering. Give \"at\": [cx, cy] yourself, "
            f"a smaller \"size\", a shorter wording, or raise \"gloss\": {{\"reach\": N}} in the job.")
    over_jp = bool(jp[y0:y0 + h, x0:x0 + w].any())
    over_other = bool(others[y0:y0 + h, x0:x0 + w].any())
    out_of_panel = bool(outside is not None and outside[y0:y0 + h, x0:x0 + w].any())
    # dark type with a paper outline on a light ground; on a dark ground the two change places
    _, d = g.unclear(x0, y0, x0 + w, y0 + h)
    on_dark = bool(d > 0.5)
    fill = parse_color(raw["fill"]) if raw.get("fill") else (g.paper if on_dark else (17, 17, 17))
    edge = g.ink if sum(fill) >= 384 else g.paper
    if abs(sum(edge) - sum(fill)) < 240:                       # a page with no paper or no ink to speak of
        edge = (17, 17, 17) if sum(fill) >= 384 else (255, 255, 255)
    layer = render(lines, fpath, size * S, tuple(fill), outline * S, edge, spacing)
    ox, oy = int(round((x0 + w / 2.0) * S - layer.size[0] / 2.0)), int(round((y0 + h / 2.0) * S - layer.size[1] / 2.0))
    placed.append((x0, y0, x0 + w, y0 + h))
    row = {"id": raw.get("id"), "status": "set", "mode": "gloss", "subtitled": True, "why": raw["why"],
           "size": size, "size_from": "the region" if raw.get("size") else cfg["from"], "lines": lines,
           "font": os.path.basename(fpath), "role": raw.get("font", r.get("font")), "style": raw.get("style"),
           "beside": box, "at": [round(best["at"][0], 1), round(best["at"][1], 1)], "placed_by": by,
           "side": best["side"], "gap": best["gap"], "ink_under": best["ink_under"], "clear": best["clear"],
           "ink_bbox": [x0, y0, x0 + w, y0 + h], "outline": outline, "on": "dark" if on_dark else "light",
           "fill": list(fill), "outline_colour": list(edge), "panel": panel,
           "over_japanese": over_jp, "over_lettering": over_other, "out_of_panel": out_of_panel,
           "proposals": found[:4]}
    return layer, (ox, oy), row


def line_for(rep: dict) -> str:
    """What `letter` prints for a gloss: where it went and the figure the agent judges it by."""
    side = rep["side"] + (" of" if rep["side"] in ("left", "right") else "")
    s = (f"  SUBTITLED  {rep['size']:g}px  {' / '.join(rep['lines'])}   {side} the Japanese, {rep['gap']:g}px from it, "
         f"centre ({rep['at'][0]:g}, {rep['at'][1]:g}) placed by {rep['placed_by']}; ink under the text {rep['ink_under']:.0%}"
         f"   [{rep['why']}; Japanese left as drawn; {rep['on']} ground]")
    if not rep["clear"]:
        s += (f"\n             <-- OVER ART: {rep['ink_under']:.0%} of the ground under it is line or tone, and there is no box to hide that."
              f" Look at it at 2x. If it does not read or covers something that matters, give \"at\": [cx, cy] on clearer ground.")
    if rep["over_japanese"]:
        s += "\n             <-- ON TOP OF THE JAPANESE it glosses: move \"at\" off the lettering."
    if rep["over_lettering"]:
        s += "\n             <-- OVER ANOTHER REGION'S LETTERING: move \"at\"."
    if rep["out_of_panel"]:
        s += "\n             <-- CROSSES OUT OF ITS PANEL: move \"at\" inside it."
    others = [p for p in rep.get("proposals", []) if p["at"] != rep["at"] and [round(p["at"][0], 1), round(p["at"][1], 1)] != rep["at"]]
    if others:
        s += "\n             other places: " + "; ".join(
            f"{p['side']} at [{p['at'][0]:g}, {p['at'][1]:g}] ({p['ink_under']:.0%} ink, {p['gap']:g}px away)" for p in others[:3])
    if rep["panel"] == "not found":
        s += "\n             NOTE: no closed panel border was found round it, so nothing kept it inside its panel: check, or give \"panel\": [x0, y0, x1, y1]."
    return s
