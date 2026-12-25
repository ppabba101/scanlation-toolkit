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
             A series whose brief says that effects stay as drawn uses "series keeps effects"; no other job may.
  "at"       [cx, cy], the centre of the English, to place it yourself. Without it the tool proposes the nearest
             clear ground beside the box.
             A series' glosses are placed together (glossplan.py): "at" is then a wish, kept if it pairs well;
             "at_fixed": true makes it an order.
  "panel"    [x0, y0, x1, y1], the panel it must stay inside. Without it the tool infers the panel from the
             long straight border lines round the box, and says so when it finds none.
  "size"     px, kept as given. A series' glosses all have one size, face and weight, so leave it out there (it is held near that size, and "font"
             and "rotate" are not used). Without one the job's `"gloss": {"size": N}`; else `"gloss": {"scale": 0.7}` times the job's dialogue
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
SERIES_REASON = "series keeps effects"   # chosen for a whole series: only its own brief says so
SERIES_SIZE = 0.015  # of the page's height: the least size of a series gloss (24 px on a 2400 px page could not be read, trial of 2026-12-21)
STRIP_SIZE = 0.04    # of the width of a strip (28 px of 690): its pieces are cut to any height, and it is read as wide as the phone
SCALE = 0.7          # of the job's dialogue size
REACH = 4.0          # gloss sizes from the box
CLEAR = 0.02         # this share of the ground under the text may be line or tone and it still counts as clear
SIDES = ("below", "right", "above", "left")     # the order in which equally near, equally clear places are preferred


def _kana(t: str) -> str:
    """An effect's kana without the marks that only lengthen or clip it, so ゴンッ, ゴン and ごん… compare equal. Of a Korean or Chinese one, its letters without the marks."""
    other = "".join(c for c in str(t) if "가" <= c <= "힣" or "ㄱ" <= c <= "ㅣ" or "一" <= c <= "鿿")
    if other and not any("ぁ" <= c <= "ヺ" for c in str(t)):
        return other
    t = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in str(t))
    return "".join(c for c in t if "ァ" <= c <= "ヺ" and c != "ッ")


def listed(ja: str, base_dir: str) -> str | None:
    """The English the series glossary (beside the page folder) gives this effect, or None."""
    import json
    try:
        with open(os.path.join(base_dir, "..", "glossary.json")) as f:
            rows = json.load(f).get("effects") or []
        rows = [(x.get("ja"), x.get("en")) for x in rows] if isinstance(rows, list) else [(k, v.get("en") if isinstance(v, dict) else v) for k, v in rows.items()]
        want = _kana(ja)
        return next((str(en) for k, en in rows if en and want and any(_kana(part) == want for part in str(k).replace("、", "/").split("/"))), None)
    except Exception:  # noqa: BLE001  (no glossary, or one of another shape: nothing to compare with)
        return None


def is_strip(H: int, W: int) -> bool:
    """A piece of a long strip rather than a page. The runner says so (MT_STRIP), since a short piece looks like a page; without it, a very tall picture is one."""
    return {"1": True, "0": False}.get(os.environ.get("MT_STRIP", ""), H > 2.2 * W)


def series_size(cfg: dict, H: int, W: int) -> float:
    """The one size of the words beside a series' drawn effects: of a page seen whole, by its height; of a strip, by its width, whatever the height of the piece."""
    if is_strip(H, W):
        return float(round(STRIP_SIZE * W))                    # not the job's own: one group of a webtoon had set 18 px where the other had 22
    return max(cfg["size"], float(round(SERIES_SIZE * H)))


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
    if raw.get("why") not in REASONS + (SERIES_REASON,):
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
        self.marks_ii = None
        spread = page_rgb.max(axis=2).astype(np.int16) - page_rgb.min(axis=2)
        if float((spread > 30).mean()) > 0.05:             # a page in colour: black lines on night blue are as much in the way as on paper
            around = cv2.medianBlur(page_rgb, 41)
            self.marks_ii = _sums(np.abs(page_rgb.astype(np.int16) - around).max(axis=2) > 45)

    def light(self) -> tuple:
        """What white is on this page: its paper, if it has any. The lightest quarter of a night scene is blue or black: a chapter had the same "Creak" in white,
        in blue and in black with a white rim, from one picture to the next."""
        return self.paper if sum(self.paper) >= 3 * 215 else (250, 250, 250)

    def deep(self) -> tuple:
        return self.ink if sum(self.ink) <= 3 * 60 else (17, 17, 17)

    def unclear(self, x0, y0, x1, y1):
        """The share of a rectangle that is not the ground's own tone: dark marks on a light ground, light ones on
        a dark ground. 0 is flat paper or solid black; lines, tone dots and art raise it."""
        d = _in(self.dark_ii, x0, y0, x1, y1) / np.maximum(1, (x1 - x0) * (y1 - y0))
        u = np.minimum(d, 1.0 - d)
        if self.marks_ii is not None:
            u = np.maximum(u, _in(self.marks_ii, x0, y0, x1, y1) / np.maximum(1, (x1 - x0) * (y1 - y0)))
        return u, d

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


def render(lines: list, fpath: str, size: float, fill: tuple, outline: float, outline_col: tuple, line_spacing: float, heavy: float = 0.0):
    """The glyphs and their outline on a transparent layer cut to the ink, and nothing else. `heavy` px thicken the strokes on
    every side, so that the word of a loud effect is not a large thin one."""
    from . import letter
    font = letter.font_at(fpath, size)
    apart = 1.6 * round(heavy)                      # thicker letters need the room between them that they took
    layer = letter._draw_lines(lines, font, fill, {"width": outline + round(heavy), "color": list(outline_col)}, size * line_spacing, apart)
    if round(heavy) > 0:
        ink = letter._draw_lines(lines, font, fill, {"width": round(heavy), "color": list(fill)}, size * line_spacing, apart)
        layer.alpha_composite(ink, ((layer.size[0] - ink.size[0]) // 2, (layer.size[1] - ink.size[1]) // 2))
    box = layer.getchannel("A").getbbox()
    return layer.crop(box) if box else layer


def propose(g: Ground, box: list, avoid: np.ndarray, wh: tuple, size: float, reach: float, clear: float,
            outside: np.ndarray | None, near: bool = False) -> list:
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
    # near AND level with the effect: a place that has slid to a corner reads as belonging to something else ("Bonk"
    # landed on a character's hair, a corner away from its effect, with a free place right beside it: 2026-12-21)
    cost = gap + 0.5 * along
    # clear ground first and the nearest of it; with none, the least unclear. Ties: side order, least slid, top-left.
    # (distance is compared in steps of half a gloss size: a pixel nearer does not outrank the side order)
    key = np.lexsort((X, Y, np.round(gap), np.round(along), side, np.floor(cost / max(1.0, 0.5 * size)),
                      np.where(is_clear, 0.0, np.round(unclear, 2)), ~is_clear))
    if near:
        # A series gloss: closeness against quiet ground, not quiet ground at any distance. Two words had gone 80-100 px
        # into the next panel for flat ground, where they read as that panel's sound; the edge carries a word over tone.
        key = np.lexsort((X, Y, side, cost / size + 6.0 * np.maximum(0.0, unclear - clear)))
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


def jp_ink(g: Ground, jp: np.ndarray, x0: int, y0: int, w: int, h: int) -> bool:
    """Does the rectangle cover ink of the Japanese itself? Inside a loose box round scattered kana there is free ground."""
    a = jp[y0:y0 + h, x0:x0 + w]
    u, _ = g.unclear(x0, y0, min(g.hw[1], x0 + w), min(g.hw[0], y0 + h))
    return bool(a.any()) and float(u) > 0.02


def set_gloss(raw: dict, r: dict, fpath: str, job: dict, cfg: dict, g: Ground, base_dir: str, S: float, placed: list):
    """Lay out one gloss. Returns (layer at output scale, its top-left on the output, the report row). `placed`
    holds the rectangles of glosses already laid out on this page, and is added to."""
    from . import letter
    H, W = g.hw
    check(raw)
    box, jp = where(raw, base_dir, (H, W))
    size = float(raw["size"]) if raw.get("size") else cfg["size"]
    series = raw["why"] == SERIES_REASON
    size_from = "the region" if raw.get("size") else cfg["from"]
    if raw.get("_planned") and not raw["_planned"].get("asked"):
        size_from = "the one size of the series' notes"
    if series and not raw.get("_planned") and size < series_size(cfg, H, W):
        size, size_from = series_size(cfg, H, W), "the one size of the series' notes"
    outline = float(raw.get("outline") or cfg["outline"] or max(1.0, round(0.1 * size)))
    if series:
        outline = max(outline, float(round(0.1 * size)))          # one look: a job may not thin it
    spacing = float(r.get("line_spacing", 1.12))
    text = letter.font_safe(str(raw["text"]), fpath)
    lines = [letter._caps(r, ln.strip(), fpath) for ln in (raw.get("lines") or text.split("\n")) if ln.strip()]
    # measured with the outline it will carry, in plain black on clear: only its extent is wanted here
    thick = float((raw.get("_planned") or {}).get("heavy", 0.0)) * size
    probe = render(lines, fpath, size, (0, 0, 0), outline, (255, 255, 255), spacing, thick)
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
    found = [] if raw.get("_planned") else propose(g, box, avoid | others, (w, h), size, cfg["reach"], cfg["clear"], outside, near=series)
    at_refused = None
    if raw.get("at") is not None and series and found and not raw.get("_planned"):       # a place of the agent's own may not cover lettering
        try:
            ax, ay = (float(v) for v in raw["at"])
            rx0, ry0 = max(0, int(round(ax - w / 2))), max(0, int(round(ay - h / 2)))
            if jp_ink(g, jp, rx0, ry0, w, h) or others[ry0:ry0 + h, rx0:rx0 + w].any():
                at_refused = [ax, ay]
        except (TypeError, ValueError):
            pass
    if raw.get("at") is not None and at_refused is None:
        try:
            cx, cy = (float(v) for v in raw["at"])
        except Exception:  # noqa: BLE001
            die(f"region {raw.get('id')}: \"at\" must be [cx, cy], the centre of the English, not {raw['at']!r}")
        x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
        fx, fy = min(max(x0, 4), W - w - 4), min(max(y0, 4), H - h - 4)
        if max(abs(fx - x0), abs(fy - y0)) <= max(8, 0.75 * h) and W > w + 8 and H > h + 8:
            x0, y0 = fx, fy                     # a few pixels over the edge: moved in, which is what was meant (a page failed as a whole for three)
        if x0 < 0 or y0 < 0 or x0 + w > W or y0 + h > H:
            die(f"region {raw.get('id')}: a gloss {w}x{h}px centred at {raw['at']} runs off the page ({W}x{H}). Move \"at\", or remove it and the tool proposes a place")
        bcx, bcy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
        ddx = max(0, box[0] - (x0 + w), x0 - box[2])
        ddy = max(0, box[1] - (y0 + h), y0 - box[3])
        side = (("below" if cy >= bcy else "above") if ddy >= ddx else ("right" if cx >= bcx else "left"))
        u, _ = g.unclear(x0, y0, x0 + w, y0 + h)
        best = {"at": [cx, cy], "side": side, "gap": round(float(np.hypot(ddx, ddy)), 1), "ink_under": round(float(u), 3),
                "clear": bool(u <= cfg["clear"])}
        by = "the plan for the page" if raw.get("_planned") else "the job"
    elif found:
        best, by = found[0], "the tool"
        x0, y0 = int(round(best["at"][0] - w / 2)), int(round(best["at"][1] - h / 2))
    else:
        die(f"region {raw.get('id')}: no place for a gloss {w}x{h}px within {cfg['reach']:g} gloss sizes of {box} that stays on the page"
            f"{'' if outside is None else ', inside its panel'} and off the other lettering. Give \"at\": [cx, cy] yourself, "
            f"a smaller \"size\", a shorter wording, or raise \"gloss\": {{\"reach\": N}} in the job.")
    over_jp = bool(jp[y0:y0 + h, x0:x0 + w].any())
    over_other = bool(others[y0:y0 + h, x0:x0 + w].any())
    if raw.get("_planned"):                  # measured there to the strokes themselves; the boxes round loose kana overlap
        over_jp = over_other = False
    out_of_panel = bool(outside is not None and outside[y0:y0 + h, x0:x0 + w].any())
    if series and not raw.get("outline") and best["ink_under"] > cfg["clear"]:
        outline = max(outline, float(round(0.14 * size)))      # over tone or line a stronger edge, still only round the glyphs
    # dark type with a paper outline on a light ground; on a dark ground the two change places
    _, d = g.unclear(x0, y0, x0 + w, y0 + h)
    on_dark = bool(d > 0.5)
    fill = parse_color(raw["fill"]) if raw.get("fill") else (g.light() if on_dark else (17, 17, 17))
    edge = g.deep() if sum(fill) >= 384 else g.light()
    if abs(sum(edge) - sum(fill)) < 240:                       # a page with no paper or no ink to speak of
        edge = (17, 17, 17) if sum(fill) >= 384 else (255, 255, 255)
    # on plain ground of one middle tone (night blue, a grey wall) there is nothing to keep the letters clear of, and a black or white rim only makes them heavy
    under = g.rgb[y0:y0 + h, x0:x0 + w].reshape(-1, 3)
    low, high = np.percentile(under @ np.array([0.299, 0.587, 0.114]), (4, 96))
    tone = tuple(int(v) for v in np.median(under, axis=0))
    if high - low < 28 and abs(sum(tone) - sum(fill)) >= 240:
        edge = tone
    layer = render(lines, fpath, size * S, tuple(fill), outline * S, edge, spacing, thick * S)
    ox, oy = int(round((x0 + w / 2.0) * S - layer.size[0] / 2.0)), int(round((y0 + h / 2.0) * S - layer.size[1] / 2.0))
    placed.append((x0, y0, x0 + w, y0 + h))
    row = {"id": raw.get("id"), "status": "set", "mode": "gloss", "subtitled": True, "why": raw["why"],
           "size": size, "size_from": size_from, "at_refused": at_refused, "ja": raw.get("ja"),
           "glossary": listed(raw["ja"], base_dir) if raw.get("ja") else None, "lines": lines,
           "font": os.path.basename(fpath), "role": raw.get("font", r.get("font")), "style": raw.get("style"),
           "beside": box, "at": [round(best["at"][0], 1), round(best["at"][1], 1)], "placed_by": by,
           "side": best["side"], "gap": best["gap"], "ink_under": best["ink_under"], "clear": best["clear"],
           "ink_bbox": [x0, y0, x0 + w, y0 + h], "outline": outline, "on": "dark" if on_dark else "light",
           "fill": list(fill), "outline_colour": list(edge), "panel": panel,
           "over_japanese": over_jp, "over_lettering": over_other, "out_of_panel": out_of_panel,
           "proposals": found[:4], "tell": (raw.get("_planned") or {}).get("tell"), "your_at_moved": (raw.get("_planned") or {}).get("moved")}
    return layer, (ox, oy), row


def plan_page(job: dict, g: Ground, cfg: dict, base_dir: str, resolve) -> dict:
    """Every series gloss of the job placed in one go (glossplan.py): {id: keys to set on its region}. {} when there is none.
    `resolve(raw)` gives (region, font path). A region with "at_fixed": true keeps its own "at"."""
    from . import glossplan, letter
    H, W = g.hw
    R = [x for x in job.get("regions", []) if x.get("mode") == "gloss" and x.get("why") == SERIES_REASON and not x.get("skip")
         and str(x.get("text") or "").strip() and (x.get("beside") is not None or x.get("like"))]
    if not R:
        return {}
    blocked = np.zeros((H, W), bool)
    for x in job.get("regions", []):
        if x.get("shape") is not None and not x.get("skip"):
            blocked |= letter.shape_mask(x["shape"], (H, W), base_dir)
    blocked = cv2.dilate(blocked.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    items, outside, face, fonts = [], {}, {}, {}
    for x in R:
        r, fpath = resolve(x)
        box = where(x, base_dir, (H, W))[0]
        plain = series_size(cfg, H, W)
        size = glossplan.even(float(x["size"]), plain) if x.get("size") else plain
        i = x["id"]
        text = letter.font_safe(str(x["text"]), fpath)
        words = text.replace("\n", " ").split()
        ways = [[" ".join(words)]] + ([[" ".join(words[:len(words) // 2]), " ".join(words[len(words) // 2:])]] if len(words) > 1 else [])
        if 3 <= len(words) <= 5:                    # one word to a line: a column beside an effect that runs down the page
            ways.append(words)
        fonts[i] = (r, fpath)
        if x.get("panel") is not None:
            a = [int(round(float(v))) for v in x["panel"]]
            outside[i] = np.ones((H, W), bool)
            outside[i][max(0, a[1]):a[3], max(0, a[0]):a[2]] = False
        else:
            outside[i] = g.panel_of(box)[0]
        face[i] = {tuple(w): [letter._caps(r, ln, fpath) for ln in w] for w in ways}
        items.append({"id": i, "box": box, "ja": x.get("ja"), "size": size, "exact": bool(x.get("size")), "ways": [list(x["lines"])] if x.get("at_fixed") and x.get("lines") else ways, "at": x.get("at"), "fixed": bool(x.get("at_fixed") and x.get("at") is not None)})
    r0, f0 = fonts[items[0]["id"]]
    seen: dict = {}

    def measure(lines, size):
        k = (tuple(lines), size)
        if k not in seen:
            o = float(cfg["outline"] or max(1.0, round(0.1 * size)))
            seen[k] = render([letter._caps(r0, ln, f0) for ln in lines], f0, size, (0, 0, 0), o, (255, 255, 255), float(r0.get("line_spacing", 1.12))).size
        return seen[k]
    got = glossplan.plan(items, g.dark, lambda *a: g.unclear(*a)[0], blocked, outside, measure, g.rgb)
    out = {}
    for x in R:
        p = got.get(x["id"])
        if p is None:
            continue
        old = x.get("at")
        moved = old if old is not None and float(np.hypot(old[0] - p["at"][0], old[1] - p["at"][1])) > 6 else None
        out[x["id"]] = {"at": p["at"], "size": p["size"], "lines": p["lines"], "_planned": {"tell": p["tell"], "moved": moved, "choices": p["choices"], "asked": bool(x.get("size"))}}
    return out


def line_for(rep: dict) -> str:
    """What `letter` prints for a gloss: where it went and the figure the agent judges it by."""
    side = rep["side"] + (" of" if rep["side"] in ("left", "right") else "")
    s = (f"  SUBTITLED  {rep['size']:g}px  {' / '.join(rep['lines'])}   {side} the Japanese, {rep['gap']:g}px from it, "
         f"centre ({rep['at'][0]:g}, {rep['at'][1]:g}) placed by {rep['placed_by']}; ink under the text {rep['ink_under']:.0%}"
         f"   [{rep['why']}; Japanese left as drawn; {rep['on']} ground]")
    if rep.get("your_at_moved"):
        s += (f"\n             NOTE: your \"at\" {rep['your_at_moved']} was weighed with every other effect on the page and this place pairs better. Look at it; if yours is truly better set \"at_fixed\": true"
              + (" and a \"size\" that fits there." if rep["size_from"] != "the region" else "."))
    if rep.get("placed_by") == "the plan for the page" and rep["gap"] > rep["size"]:
        s += f"\n             LOOK: no free place nearer than {rep['gap']:g}px was found: is it plain which effect it goes with? A shorter word may fit closer."
    if (rep.get("tell") or 0) > 0.5:
        s += f"\n             LOOK: another effect is nearly as near to this word as its own (ratio {rep['tell']}): is it plain which one it goes with?"
    if rep.get("at_refused"):
        s += f"\n             NOTE: your \"at\" {rep['at_refused']} covered lettering, so the tool's own place was used."
    if rep["why"] == SERIES_REASON and not rep.get("ja"):
        s += "\n             NOTE: add \"ja\": the kana as you read them, so the word can be compared with the glossary."
    said = " ".join(rep["lines"]).strip(" .!?~").lower()
    if rep.get("glossary") and said not in [x.strip(" .!?~").lower() for x in rep["glossary"].replace(",", "/").split("/")]:
        s += f"\n             <-- THE GLOSSARY SAYS {rep['glossary']!r} for {rep['ja']}: use it, unless the panel plainly shows another sound."
    if rep["why"] == SERIES_REASON and rep["gap"] > 1.5 * rep["size"]:
        s += (f"\n             <-- FAR FROM ITS EFFECT ({rep['gap']:g}px): it may read as another panel's sound. Look at it; tighten \"beside\" to the"
              f" largest piece, or give \"at\" beside the kana.")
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
