"""Deterministic lettering with real fonts.

Two modes per region:
  fit   — text is wrapped and sized to sit inside a shape (balloon interior
          mask, ellipse, polygon, box). Size is the largest that fits, capped
          at max_size so dialogue stays one size across the page.
  place — text is drawn at an explicit centre/size/rotation/shear, for sound
          effects, signs, and anything the artist lettered by hand.
"""
from __future__ import annotations

import json
import math
import os
import random

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import typeface
from .common import die, erode, load_mask, load_rgb, parse_color, save_rgb, write_json
from .typeface import font_at  # noqa: F401  (surface.py and the tests reach it as letter.font_at)

SKILL_FONTS = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "fonts"))
FONT_DIRS = [SKILL_FONTS, os.path.expanduser("~/Library/Fonts"), "/Library/Fonts",
             "/System/Library/Fonts/Supplemental", "/System/Library/Fonts", os.path.expanduser("~/.fonts"),
             os.path.expanduser("~/.local/share/fonts"), "/usr/share/fonts", "/usr/local/share/fonts", "C:/Windows/Fonts"]
# role -> filenames tried in order. Anything not found falls through to the next.
BUILTIN = {
    # role -> names tried in order. A name with * is a pattern matched without regard to case
    # against every font file found (so a licensed family you own is picked up whatever its
    # files are called). First the faces professional letterers use, if you have them installed;
    # then the openly licensed ones bundled in fonts/.
    "dialogue": ["*wild*words*roman*", "*wildwords*rom*", "*wildwords-r*", "animeace2_reg.otf", "ComicNeue-Bold.ttf", "Comic Sans MS Bold.ttf"],
    # bold speech inside a balloon: the dialogue face's own bold italic where there is one
    "shout": ["*wild*words*bold*ital*", "*wildwords*bi*", "*wild*words*bold*", "animeace2_bld.otf", "Sriracha-Regular.ttf", "ComicNeue-BoldItalic.ttf", "Comic Sans MS Bold.ttf"],
    # heavier than bold speech: the dialogue family's bold, set larger (reads well, and keeps one family on the page)
    "heavy": ["*wild*words*bold*", "animeace2_bld.otf", "LuckiestGuy-Regular.ttf", "Sriracha-Regular.ttf", "ComicNeue-Bold.ttf"],
    # a scream drawn as display lettering in the source: a display comic face
    "scream": ["*badaboom*", "*komika*axis*", "Bangers-Regular.ttf", "LuckiestGuy-Regular.ttf", "Anton-Regular.ttf"],
    # printed matter in the scene: signs, labels, screens, documents
    # (a plain bold sans from the system where there is one; no such face is bundled, so the last resort is the round bold)
    "sign": ["Arial Bold.ttf", "Helvetica.ttc", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf", "ComicNeue-Bold.ttf"],
    "heavy-round": ["LilitaOne-Regular.ttf", "LuckiestGuy-Regular.ttf", "Chewy-Regular.ttf"],
    "heavy-condensed": ["Anton-Regular.ttf", "LondrinaSolid-Black.ttf", "Impact.ttf"],
    "serif": ["CharisSIL-Regular.ttf", "ShipporiMincho-Regular.ttf", "Georgia.ttf", "Times New Roman.ttf", "DejaVuSerif.ttf"],
    "serif-bold": ["CharisSIL-Bold.ttf", "Georgia Bold.ttf", "Times New Roman Bold.ttf", "DejaVuSerif-Bold.ttf", "ShipporiMincho-Regular.ttf"],
    "thought": ["*wild*words*ital*", "animeace2_ital.otf", "ComicNeue-BoldItalic.ttf", "ComicNeue-Italic.ttf"],
    # narration and monologue stay in the dialogue family (one family, bolded or italicised)
    "narration": ["*wild*words*roman*", "animeace2_reg.otf", "ComicNeue-Bold.ttf"],
    "sfx": ["Bangers-Regular.ttf", "Impact.ttf"],
    "brush": ["Knewave-Regular.ttf", "PermanentMarker-Regular.ttf", "Bangers-Regular.ttf", "MarkerFelt.ttc"],
    "marker": ["PermanentMarker-Regular.ttf", "SedgwickAveDisplay-Regular.ttf", "MarkerFelt.ttc"],
    "scrawl": ["RockSalt-Regular.ttf", "PermanentMarker-Regular.ttf"],
    "round": ["ComicNeue-Bold.ttf", "Sriracha-Regular.ttf", "Chewy-Regular.ttf"],
    "round-heavy": ["Chewy-Regular.ttf", "LilitaOne-Regular.ttf"],
    "outline": ["LondrinaOutline-Regular.ttf", "Bangers-Regular.ttf"],
    "horror": ["Creepster-Regular.ttf", "RockSalt-Regular.ttf"],
    # small hand-written asides (scrawled notes, muttered remarks beside a character)
    "hand": ["PatrickHand-Regular.ttf", "Kalam-Regular.ttf", "MarkerFelt.ttc", "ChalkboardSE.ttc", "Comic Sans MS.ttf"],
    "hand-bold": ["Kalam-Bold.ttf", "CaveatBrush-Regular.ttf", "GochiHand-Regular.ttf", "MarkerFelt.ttc"],
    "hand-thin": ["ShadowsIntoLightTwo-Regular.ttf", "ArchitectsDaughter-Regular.ttf", "PatrickHand-Regular.ttf"],
    "hand-messy": ["GloriaHallelujah.ttf", "Mansalva-Regular.ttf", "CoveredByYourGrace.ttf"],
}

_FONT_INDEX: list | None = None


def _font_index() -> list:
    """Every font file under the font folders, once, in the folders' order (the bundled families first). System
    folders are walked four levels down: Linux keeps faces in /usr/share/fonts/truetype/<family>/."""
    global _FONT_INDEX
    if _FONT_INDEX is None:
        out = []
        for d in FONT_DIRS:
            if not os.path.isdir(d):
                continue
            for root, dirs, files in os.walk(d):
                if root.count(os.sep) - d.rstrip(os.sep).count(os.sep) > 3:
                    dirs[:] = []
                    continue
                for f in files:
                    if f.lower().endswith((".ttf", ".otf", ".ttc")):
                        out.append(os.path.join(root, f))
        _FONT_INDEX = out
    return _FONT_INDEX


_FONT_NAMES: dict | None = None


def _font_by_name() -> dict:
    """File name (lower case) -> path, the first one found in the font folders' order."""
    global _FONT_NAMES
    if _FONT_NAMES is None:
        _FONT_NAMES = {}
        for f in _font_index():
            _FONT_NAMES.setdefault(os.path.basename(f).lower(), f)
    return _FONT_NAMES


_VF_CACHE: dict = {}


def visual_factor(fpath: str, caps: bool) -> float:
    """How much larger than its nominal size a face must be set for its letters to look as tall
    as the dialogue face's capitals (0.84 of the size). Only ever enlarges, at most 1.5x."""
    key = (fpath, caps)
    if key not in _VF_CACHE:
        try:
            f = ImageFont.truetype(fpath, 200)
            def h(ch):
                b = f.getbbox(ch)
                return (b[3] - b[1]) / 200.0
            vis = h("H") if caps else 0.5 * (h("H") + h("x"))
            _VF_CACHE[key] = float(min(1.5, max(1.0, 0.84 / max(0.2, vis))))
        except Exception:
            _VF_CACHE[key] = 1.0
    return _VF_CACHE[key]


def find_font(name: str, job_fonts: dict, base_dir: str) -> str:
    wanted = [job_fonts[name]] if name in job_fonts else BUILTIN.get(name, [name])
    if isinstance(wanted, str):
        wanted = [wanted]
    import fnmatch
    for cand in wanted:
        if "*" in cand:
            hits = [f for f in _font_index() if fnmatch.fnmatch(os.path.basename(f).lower(), cand.lower())]
            if hits:
                return sorted(hits, key=len)[0]
            continue
        for p in [cand, os.path.join(base_dir, cand)] + [os.path.join(d, cand) for d in FONT_DIRS]:
            if os.path.isfile(os.path.expanduser(p)):
                return os.path.expanduser(p)
        hit = _font_by_name().get(os.path.basename(cand).lower())   # in a subfolder: a bundled family, a Linux font folder
        if hit:
            return hit
    die(f"font {name!r} not found (tried {wanted}); add it under fonts/ or map it in the job's \"fonts\"")
    return ""


_CMAP_CACHE: dict = {}
# what to draw instead when a font has no glyph for a character
_SUBST = {"—": "--", "―": "--", "–": "-", "…": "...", "〜": "~", "～": "~", "！": "!", "？": "?", "♪": "~", "’": "'", "‘": "'", "“": '"', "”": '"'}


def font_safe(text: str, path: str) -> str:
    """Replace characters the font cannot draw (they would vanish) with plain equivalents."""
    if path not in _CMAP_CACHE:
        try:
            from fontTools.ttLib import TTFont
            tt = TTFont(path, fontNumber=0, lazy=True)
            _CMAP_CACHE[path] = set(tt.getBestCmap() or {})
        except ImportError:
            if not _CMAP_CACHE:                          # said once: without it a dash or an ellipsis the face lacks is simply not drawn
                print("WARNING: fonttools is not installed, so characters a font cannot draw are not replaced "
                      "(a long dash, an ellipsis or a curly quote may vanish): pip install fonttools")
            _CMAP_CACHE[path] = None
        except Exception:
            _CMAP_CACHE[path] = None
    cmap = _CMAP_CACHE[path]
    if not cmap:
        return text
    return "".join(ch if (ord(ch) in cmap or ch in " \n") else _SUBST.get(ch, ch) for ch in text)


def shape_mask(shape: dict, page_shape, base_dir: str) -> np.ndarray:
    h, w = page_shape[:2]
    if "mask" in shape:
        p = shape["mask"]
        return load_mask(p if os.path.isabs(p) else os.path.join(base_dir, p), (h, w))
    canvas = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(canvas)
    if "ellipse" in shape:
        x0, y0, x1, y1 = shape["ellipse"]
        d.ellipse([x0, y0, x1, y1], fill=255)
    elif "box" in shape:
        x0, y0, x1, y1 = shape["box"]
        d.rectangle([x0, y0, x1, y1], fill=255)
    elif "poly" in shape:
        d.polygon([tuple(p) for p in shape["poly"]], fill=255)
    else:
        die(f"shape needs one of mask/ellipse/box/poly: {shape}")
    return np.array(canvas) > 127


def _breaks(words: list[str]):
    n = len(words)
    # every wrap of up to 8 words is 128 candidates; of 12 words it is 2048, tried at every
    # size and position, which took minutes and looked like a hang
    if n <= 8:
        for bits in range(1 << (n - 1)):
            lines, cur = [], [words[0]]
            for i in range(1, n):
                if bits >> (i - 1) & 1:
                    lines.append(" ".join(cur))
                    cur = [words[i]]
                else:
                    cur.append(words[i])
            lines.append(" ".join(cur))
            yield lines
    else:  # long text: balanced greedy wraps at a range of target widths
        total = sum(len(w) + 1 for w in words)
        seen = set()
        for k in range(1, min(n, 14) + 1):
            target = total / k
            for slack in (1.08, 0.94, 1.25):       # a few shapes per line count, not one
                lines, cur = [], ""
                for w in words:
                    if cur and len(cur) + 1 + len(w) > target * slack:
                        lines.append(cur)
                        cur = w
                    else:
                        cur = f"{cur} {w}".strip()
                lines.append(cur)
                if tuple(lines) not in seen:
                    seen.add(tuple(lines))
                    yield lines


def _caps(r: dict, text: str, font_path: str) -> str:
    """The text as this region sets it: as written when "caps" is false; otherwise upper-cased, and in a face
    that keeps a plain-stroke I on its lowercase key, with that I inside words (typeface.py, the capital I)."""
    if not r.get("caps", True):
        return text
    return typeface.set_caps(text, font_path, r.get("_acronyms", typeface.ACRONYMS), bool(r.get("plain_i", True)))


def _half_widths(mask: np.ndarray, cx: int) -> np.ndarray:
    """For each row, the widest run centred on cx that stays inside the mask."""
    h, w = mask.shape
    hw = np.zeros(h, np.int32)
    cx = int(np.clip(cx, 0, w - 1))
    for y in np.nonzero(mask[:, cx])[0]:
        row = mask[y]
        left = cx - np.argmax(~row[cx::-1]) if not row[: cx + 1].all() else -1
        right_run = row[cx:]
        right = cx + (np.argmax(~right_run) if not right_run.all() else len(right_run))
        hw[y] = min(cx - left - 1, right - cx - 1)
    return hw


def _fit_core(r: dict, mask: np.ndarray, font_path: str, S: float, shift: bool) -> dict | None:
    margin = r["margin"] * S
    inner = erode(mask, margin) if margin > 0 else mask
    if not inner.any():
        return None
    ys, xs = np.nonzero(inner)
    cx0 = int(round(r["center"][0] * S)) if r.get("center") else int(round(xs.mean()))
    cy0 = r["center"][1] * S if r.get("center") else float(ys.mean())
    bbox_h = ys.max() - ys.min() + 1
    bbox_w = xs.max() - xs.min() + 1
    # Horizontal positions to try: the preferred centre first, then shifts toward the room.
    # A block may slide away from a near edge when that lets it be set larger.
    shifts = [0.0] + ([sg * f * bbox_w for f in (0.06, 0.12, 0.2, 0.3) for sg in (-1, 1)] if shift else [])
    cxs = []
    for d in shifts:
        c = int(round(cx0 + d))
        if xs.min() <= c <= xs.max() and inner[:, c].any():
            cxs.append(c)
    hw_cache = {c: _half_widths(inner, c) for c in cxs}
    text = _caps(r, r["text"], font_path)
    forced = r.get("lines") or (text.split("\n") if "\n" in text else None)
    if forced:
        forced = _caps(r, "\n".join(forced), font_path).split("\n")
    words = text.split()
    # Widths come from the font file (advances and pair kerning), at size 1: each wrap and each word is measured
    # once here and multiplied by the size below. Asking Pillow for every line at every size was nine tenths of
    # the run, and its answer depended on the machine's text layout library.
    face = typeface.face(font_path)
    wraps = [forced] if forced else list(_breaks(words))
    wrap_units = [[face.units(ln) for ln in lines] for lines in wraps]
    word_units = [face.units(w_) for w_ in words]
    gap_units = [0.0] + [face.join(words[i - 1], words[i]) for i in range(1, len(words))]   # the space before word i, kerned
    stroke = (r.get("stroke") or {}).get("width", 0) * S
    size = r["max_size"] * S
    step = max(0.5, 0.5 * S)
    offsets = [0.0] + [sg * f * bbox_h for f in (0.04, 0.08, 0.13, 0.18) for sg in (-1, 1)]
    fallback = None
    pending = None
    sx = r.get("_sx", 1.0)
    # As large as fits, but not covering more of the balloon than the source did. (A single vertical
    # column of Japanese has a very small box: the same words in English need more room, so the cap
    # is never tighter than about a third of the balloon.)
    target = r.get("_src_area")
    cap = max(1.15 * target * S * S, 0.36 * float(mask.sum())) if target else None
    while size >= r["min_size"] * S - 1e-6:
        font = font_at(font_path, size)
        cap_top, cap_bot = font.getbbox("H", anchor="ls")[1], font.getbbox("H", anchor="ls")[3]
        cap_h = cap_bot - cap_top
        line_h = size * r["line_spacing"]
        # `best` is the best break that stays under the cover cap; `over` the best that does not.
        # The cap used to be checked only on the single best-scoring break of each size: when that
        # one was too wide the whole size was thrown away, although a break into more, shorter lines
        # passed at the same size. In a tall narrow balloon that is the break a letterer uses, and
        # the tool set such lines at 7 px where breaks set by hand reached 11.7.
        best = over = None
        for lines, units in zip(wraps, wrap_units):
            widths = [u * size * sx + 2 * stroke for u in units]
            block_h = cap_h + (len(lines) - 1) * line_h
            for cx in cxs:
                hw = hw_cache[cx]
                for off in offsets:
                    top = cy0 + off - block_h / 2
                    ok, min_slack = True, 1e9
                    for i, wd in enumerate(widths):
                        y_a = int(math.floor(top + i * line_h))
                        y_b = int(math.ceil(top + i * line_h + cap_h))
                        if y_a < 0 or y_b >= len(hw):
                            ok = False
                            break
                        avail = 2 * int(hw[y_a: y_b + 1].min())
                        if wd > avail:
                            ok = False
                            break
                        min_slack = min(min_slack, (avail - wd) / max(avail, 1))
                    if ok:
                        score = (min_slack - abs(off) / max(bbox_h, 1) * 2 - abs(cx - cx0) / max(bbox_w, 1) * 1.5
                                 - 0.015 * len(lines))
                        if r.get("_src_aspect"):
                            score -= 0.25 * abs(math.log((max(widths) / max(block_h, 1.0)) / r["_src_aspect"]))
                        cand = {"score": score, "lines": lines, "top": top, "size": size, "cap_h": cap_h,
                                "line_h": line_h, "cx": cx, "slack": round(min_slack, 3), "off": off,
                                "block_w": max(widths), "block_h": block_h}
                        if cap is None or cand["block_w"] * cand["block_h"] <= cap:
                            if best is None or score > best["score"]:
                                best = cand
                        elif over is None or score > over["score"]:
                            over = {**cand, "over_cap": True}
                        break  # smallest workable vertical offset for this wrap and position
        # Wraps cut to the balloon's own shape. The wraps above give every line about the same
        # width, so in a round balloon the first and last lines hit the curve and the whole
        # block has to shrink. Here each line takes as many words as fit the width the balloon
        # has at that line's height: short at the top and bottom, long in the middle, as a
        # letterer breaks it.
        if not forced and len(words) >= 5:
            k_ = size * sx
            for cx in cxs:
                hw = hw_cache[cx]
                for off in offsets:
                    found = False
                    for L in range(2, min(len(words), 14) + 1):
                        block_h = cap_h + (L - 1) * line_h
                        top = cy0 + off - block_h / 2
                        if top < 0 or top + block_h >= len(hw):
                            continue
                        for fill in (0.82, 0.92, 1.0):         # the most even break that works
                            lines_, widths, wi, ok, min_slack = [], [], 0, True, 1e9
                            for i in range(L):
                                y_a = int(math.floor(top + i * line_h))
                                y_b = int(math.ceil(top + i * line_h + cap_h))
                                avail = 2 * int(hw[y_a: y_b + 1].min()) - 2 * stroke
                                cur, wsum = [], 0.0
                                while wi < len(words):
                                    add = (word_units[wi] + (gap_units[wi] if cur else 0.0)) * k_
                                    if wsum + add > avail * fill:
                                        break
                                    if cur and len(words) - wi <= (L - i - 1):   # keep a word for every line left
                                        break
                                    cur.append(words[wi])
                                    wsum += add
                                    wi += 1
                                if not cur:
                                    ok = False
                                    break
                                lines_.append(" ".join(cur))
                                widths.append(wsum + 2 * stroke)
                                min_slack = min(min_slack, (avail - wsum) / max(avail, 1))
                            if not ok or wi < len(words):
                                continue
                            last_short = max(0.0, 0.45 - widths[-1] / max(max(widths), 1.0))
                            score = (min_slack - abs(off) / max(bbox_h, 1) * 2 - abs(cx - cx0) / max(bbox_w, 1) * 1.5
                                     - 0.015 * L - 0.4 * last_short)
                            if r.get("_src_aspect"):
                                score -= 0.25 * abs(math.log((max(widths) / max(block_h, 1.0)) / r["_src_aspect"]))
                            cand = {"score": score, "lines": lines_, "top": top, "size": size, "cap_h": cap_h,
                                    "line_h": line_h, "cx": cx, "slack": round(max(0.0, min_slack), 3), "off": off,
                                    "block_w": max(widths), "block_h": block_h}
                            if cap is None or cand["block_w"] * cand["block_h"] <= cap:
                                if best is None or score > best["score"]:
                                    best = cand
                            elif over is None or score > over["score"]:
                                over = {**cand, "over_cap": True}
                            found = True
                            break
                    if found:
                        break  # smallest workable vertical offset at this position
        if best:
            # A block pushed up or down to fit reads as badly centred. Prefer a centred
            # fit unless it costs more than about an eighth of the size.
            if pending is not None and best["size"] < 0.88 * pending["size"]:
                return pending
            if abs(best["off"]) <= 0.05 * bbox_h:
                return best
            if pending is None:
                pending = best
        elif over:
            fallback = over
        size -= step
    return pending or fallback


_SUFFIXES = ("MENT", "NESS", "TION", "SION", "ABLE", "IBLE", "LESS", "SHIP", "WARD", "HOOD", "ING", "MEN", "MAN", "FUL", "EST", "ERS", "ISH", "ITY", "OUS", "ED", "ER", "LY")
_PREFIXES = ("UNDER", "OVER", "INTER", "SUPER", "COUNTER", "EVERY", "SOME", "ANY", "OUT", "UN", "RE", "DIS", "MIS", "PRE", "NON")


# Everyday compounds and a few words the rules below break in the wrong place. Not a dictionary:
# add a word here when a page shows it broken badly.
_COMPOUNDS = {"WEEKEND": 4, "WEEKDAY": 4, "BIRTHDAY": 5, "HOMEWORK": 4, "CLASSROOM": 5, "CLASSMATE": 5, "AFTERNOON": 5,
              "GIRLFRIEND": 4, "BOYFRIEND": 3, "BEDROOM": 3, "BATHROOM": 4, "DOWNSTAIRS": 4, "GOODBYE": 4, "GRANDMA": 5,
              "GRANDPA": 5, "GRANDFATHER": 5, "GRANDMOTHER": 5, "HEADACHE": 4, "STOMACH": 4, "YESTERDAY": 6, "BREAKFAST": 5,
              "SOMETIMES": 4, "ANYWHERE": 3, "NOWHERE": 3, "HANDSOME": 4, "LUNCHTIME": 5, "SCHOOLYARD": 6, "CHILDHOOD": 5,
              "BATTLEFIELD": 6, "BATTLEGROUND": 6, "PLAYGROUND": 4, "BACKGROUND": 4}


# Consonant groups an English syllable can begin with. A break is offered only where what follows it starts
# with one of these (or with a vowel): "TL" cannot begin a syllable, so BAT-TLEFIELD is not a break.
_ONSETS = frozenset(("B C D F G H J K L M N P Q R S T V W X Y Z BL BR CH CL CR DR DW FL FR GL GR KN PH PL PR SC SH SK "
                     "SL SM SN SP ST SW TH TR TW WH WR SCH SCR SHR SPL SPR SQU STR THR CHR PHR").split())
_INFLECTIONS = ("ING", "INGS", "ED", "ER", "ERS", "EST", "ES")


def _legit_break(w: str, i: int) -> bool:
    """Can the capitals word w be broken before its letter i so that both parts can be said? Not a dictionary:
    it refuses the breaks that are certainly wrong, and lets through some a dictionary would place a letter
    away (PRO-BABLY)."""
    left, right = w[:i], w[i:]
    V = "AEIOU"
    k = 0
    while k < len(right) and right[k] not in V and not (right[k] == "Y" and k > 0):
        k += 1
    if k == len(right):                                   # no vowel after the break: not a syllable
        return False
    onset = right[:k]
    if onset and onset not in _ONSETS:
        # a consonant and LE closing the word is its own syllable (TROU-BLE, CAS-TLES); anywhere else it is not
        if not (len(right) in (3, 4) and right[0] in "BCDFGKPTZ" and right[1:3] == "LE" and right[3:] in ("", "S", "D")):
            return False
    j = len(left)
    while j > 0 and left[j - 1] not in V + "Y":           # a Y inside or ending the first part is a vowel (EVERY-, PLAY-)
        j -= 1
    if j == 0:                                            # no vowel before the break
        return False
    coda = left[j:]
    if left[-1] == "C" and right[0] == "K":               # KNUC-KLES: CK is one sound
        return False
    if left[-1] == right[0] and right[0] in "LSFZ" and right[1:] in _INFLECTIONS:
        groups = sum(1 for n, ch in enumerate(left) if ch in V and (n == 0 or left[n - 1] not in V))
        if groups == 1:                                   # PASS-ING, FALL-ING: the pair belongs to a one-syllable word
            return False
    if len(coda) >= 2:
        a, b = coda[-2], coda[-1]
        if b in "LR" and a not in "LR":                   # LITTL-EST, WRESTL-ING: a syllable does not end that way
            return False
        # after a doubled consonant the break goes between the pair (STEP-PING, IMPOS-SIBLE), except where the
        # pair ends a word of its own and an ending follows (PASS-ING, FALL-ING)
        if a == b and (a not in "LSFZ" or (right[0] in V and right not in _INFLECTIONS)):
            return False
    if left.endswith("E") and right[0] == "R" and len(left) >= 2 and left[-2] not in V:
        return False                                      # DANGE-ROUS, DIFFE-RENT: that E is said with the R
    if w.endswith("ED") and len(right) == 3 and right[0] not in "TD":
        return False                                      # ANSWE-RED: -ED is not a syllable there
    return True


def hyphen_points(word: str) -> list[int]:
    """Places a long word may be broken, best first. Letters only; both halves at least 3 long.
    Not a dictionary: a suffix, a prefix, a doubled consonant, else between two consonants or
    after a vowel near the middle. The break is always printed so a bad one is seen."""
    core = word.rstrip(".,!?~-…")
    w = core.upper()
    if len(w) < 7 or not w.isalpha():
        return []
    V = "AEIOUY"
    out: list[int] = []
    mid = len(w) / 2
    for stem, cut in _COMPOUNDS.items():                            # WEEK-END, not WEE-KEND
        if w == stem or (w.startswith(stem) and w[len(stem):] in ("S", "ES", "'S")):
            return [cut]
    for pre in _PREFIXES:                                           # SOME-THING, UNDER-ESTIMATE
        if w.startswith(pre) and len(w) - len(pre) >= 3 and len(pre) >= 3:
            out.append(len(pre))
    for i in range(3, len(w) - 2):                                  # STEP-PING, before the bare suffix
        if w[i - 1] == w[i] and w[i] not in V:
            out.append(i)
    if w.endswith("THING") and len(w) >= 8:                         # SOME-THING, ANY-THING: never SOMETH-ING
        out.append(len(w) - 5)
    for suf in _SUFFIXES:                                           # SWORDS-MEN
        if w.endswith(suf) and len(w) - len(suf) >= 3 and len(suf) >= 3 and not (suf == "ING" and w.endswith("THING")):
            out.append(len(w) - len(suf))
    for end in ("LE", "LES", "LED"):                                # TROU-BLE, HAN-DLE, SIM-PLES: consonant + LE is its own syllable
        i = len(w) - len(end) - 1
        if w.endswith(end) and i >= 3 and w[i] not in V and w[i - 1] != w[i]:
            out.append(i)
    cands = []
    for i in range(3, len(w) - 2):
        a, b = w[i - 1], w[i]
        if a == b and a not in V:
            continue
        elif a + b in ("SH", "CH", "TH", "PH", "WH", "GH", "CK", "TS", "QU"):
            # one sound written with two letters is never split: without this line FAS-HION and LAUG-HING
            # are both offered. The break goes before the pair when a vowel precedes it.
            if w[i - 2] in V and i - 1 >= 3 and i + 1 < len(w) and w[i + 1] in V:
                cands.append((abs(i - 1 - mid), i - 1))
            continue
        elif a not in V and b not in V and w[i - 2] in V and (i + 1 < len(w) and w[i + 1] in V):   # SWORDS-MEN, HOS-TESS
            cands.append((abs(i - mid), i))
        elif a in V and b not in V and i + 1 < len(w) and w[i + 1] in V:                           # PA-PER
            cands.append((abs(i - mid) + 0.5, i))
    out += [i for _, i in sorted(cands)]
    seen, res = set(), []
    for i in out:
        # every break the rules above propose is put to one test: can both parts be said? A doubled consonant
        # used to be split wherever it stood, which gave BAT-TLEFIELD on a real page.
        if i not in seen and 3 <= i <= len(w) - 3 and _legit_break(w, i):
            seen.add(i)
            res.append(i)
    return res[:4]


def fit_region(r: dict, mask: np.ndarray, font_path: str, S: float) -> dict | None:
    """Centred where the source text sat; slid sideways only when that is clearly larger."""
    base = _fit_core(r, mask, font_path, S, shift=False)
    if base is None:
        return _fit_core(r, mask, font_path, S, shift=True)
    # the sideways search is nine times the work: run it only when the centred fit came out
    # well under the source's size, and only over sizes that would be a clear gain
    like = r.get("_like")
    if not like or base["size"] >= 0.9 * like["glyph"] * S or base["size"] >= r["max_size"] * S - 1e-6:
        return base
    alt = _fit_core({**r, "min_size": 1.1 * base["size"] / S}, mask, font_path, S, shift=True)
    return alt if alt is not None else base


# How far type may be narrowed. Letterers put the limit at about 90% of a face's own width: at 94% it starts to
# show, because narrowing thins the upright strokes. The typesetter used to go on to 85%, 75% and 65%.
SQUEEZE_FLOOR = 0.90
SQUEEZE_STEPS = (0.95, 0.90)


def _worth(sx: float) -> float:
    """The gain in size that justifies narrowing to sx: three quarters of what the narrowing makes room for."""
    return 1.0 + 0.75 * (1.0 / sx - 1.0)


def fit_text(r: dict, raw: dict, mask: np.ndarray, fpath: str, centred_on):
    """Every way of fitting ONE wording into a region: centre choice, hyphenating a long word, narrowing the
    type as far as SQUEEZE_FLOOR. Returns (fit or None, what it was centred on, hyphenation note). `raw` is the
    region as the job wrote it (what it states itself is not overridden); `mask` is at page scale."""
    fit = fit_region(r, mask, fpath, 1.0)
    if centred_on == "source lettering":
        # centring on the source must not cost legibility: compare with the shape's own centre
        r_shape = {k: v for k, v in r.items() if k != "center"}
        alt = fit_region(r_shape, mask, fpath, 1.0)
        if fit is None and alt is not None:
            fit, centred_on = alt, "shape (source centre did not fit)"
        # Where the Japanese sat comes before how large the English can be: a reader
        # asked for a line "a bit smaller and in the same place" rather than larger
        # wherever it fits. Give the place up only when holding it would cost a third
        # of the size, and never when the job names the place itself (center_on).
        elif fit is not None and alt is not None and not raw.get("center_on") and fit["size"] < 0.7 * alt["size"]:
            centred_on = (f"shape (source centre would shrink the text from "
                          f"{round(alt['size'], 1)} to {round(fit['size'], 1)} px)")
            fit = alt
    hyph_note = ""
    free = not raw.get("lines") and "\n" not in r["text"]
    glyph = (r.get("_like") or {}).get("glyph")

    def hyph_variants(text):
        """The text with its longest word broken at each allowed place, best first."""
        words = text.split()
        long_i = max(range(len(words)), key=lambda i: len(words[i])) if words else -1
        if long_i < 0 or len(words[long_i]) < 7:
            return
        wd = words[long_i]
        core = wd.rstrip(".,!?~-…")
        tail = wd[len(core):]
        for cut in hyphen_points(wd):
            yield (" ".join(words[:long_i] + [core[:cut] + "-", core[cut:] + tail] + words[long_i + 1:]),
                   f"   <-- hyphenated {core[:cut]}-{core[cut:]} to gain size: check it reads, or set \"lines\" yourself")

    cur = r                 # the wording being set; carries the hyphenated text once one is taken
    if free and ((fit is None) or (glyph and fit["size"] < 0.8 * glyph)):
        # One long word sets the size of a whole narrow balloon. Letterers hyphenate it.
        # Tried also when nothing fits at all: that case used to skip straight to
        # condensing, and a three-word line whose long word was wider than the balloon
        # came out at 7 px where the same line broken by hand set at 11.7.
        for trial_text, note in hyph_variants(r["text"]):
            trial = fit_region({**r, "text": trial_text}, mask, fpath, 1.0)
            if trial is not None and (fit is None or trial["size"] >= 1.12 * fit["size"]):
                fit, hyph_note, cur = trial, note, {**r, "text": trial_text}
                break
    if fit is not None and glyph and "scale_x" not in raw:
        # Letterers narrow type a little when it would otherwise come out well under the source's
        # size: 95%, then 90%, and no further. A width is taken only when the size it gains is most
        # of what the narrowing makes room for.
        # (A font size of N draws capitals about 0.65 N tall: to stand as tall as the source's
        # characters the English wants a size near their height.)
        want, full = 0.9 * glyph, fit["size"]
        for sx in SQUEEZE_STEPS:
            if fit["size"] >= want:
                break
            trial = fit_region({**cur, "_sx": sx}, mask, fpath, 1.0)
            if trial is not None and trial["size"] > fit["size"] and trial["size"] >= _worth(sx) * full:
                trial["sx"] = sx
                fit = trial
    elif fit is not None and raw.get("scale_x"):
        fit["sx"] = float(raw["scale_x"])
    if fit is None and "scale_x" not in raw:
        # Nothing fits at full width, whole or hyphenated: narrow the type before giving up, but only
        # as far as the floor. Each width is tried whole and with the long word broken; 90% is taken
        # over 95% only for a clear gain. Past the floor the region is reported as not fitting, with
        # the numbers to reword it by (shortfall), and is not squeezed further: that is the job's call
        # to make, with "scale_x" on the region.
        variants = [(r["text"], "")] + (list(hyph_variants(r["text"])) if free else [])
        for sx in SQUEEZE_STEPS:
            if fit is not None and (not glyph or fit["size"] >= 0.9 * glyph):
                break
            for trial_text, note in variants:
                trial = fit_region({**r, "text": trial_text, "_sx": sx}, mask, fpath, 1.0)
                if trial is not None and (fit is None or trial["size"] > 1.06 * fit["size"]):
                    trial["sx"] = sx
                    fit, hyph_note = trial, note
    return fit, centred_on, hyph_note


def choose_wording(r: dict, raw: dict, mask: np.ndarray, fpath: str, centred_first):
    """The region fitted, with its shorter wording taken where the job gives one and the measurement calls for
    it. Returns (fit or None, what it was centred on, hyphenation note, the region as set, a note on the wording)."""
    fit, centred_on, hyph_note = fit_text(r, raw, mask, fpath, centred_first)
    short_note = ""
    if raw.get("text_short") and not raw.get("lines") and "\n" not in r["text"]:
        # A script can give each line a shorter wording for tight balloons. Whether the full
        # line fits is a measurement, so the tool makes the call, not the agent: a model handed
        # both wordings takes the short one far more often than the fit requires, and the voice
        # of the page goes with it.
        want = (r.get("_like") or {}).get("glyph")
        why = ("it does not fit at all" if fit is None else
               f"it would set at {round(fit['size'], 1)} px, too small to read" if fit["size"] < 8 else
               f"it would set at {round(fit['size'], 1)} px against source characters of {want} px" if want and fit["size"] < 0.7 * want else
               "it needs a word broken with a hyphen" if hyph_note else
               f"the job narrows it to {int(fit['sx'] * 100)}% width" if fit.get("sx", 1.0) < SQUEEZE_FLOOR else "")
        if why:
            r2 = {**r, "text": font_safe(raw["text_short"], fpath)}
            fit2, c2, h2 = fit_text(r2, raw, mask, fpath, centred_first)
            # the short wording must actually be better: clearly larger, or as large with no broken word
            if fit2 is not None and (fit is None or fit2["size"] >= 1.12 * fit["size"]
                                     or (hyph_note and not h2 and fit2["size"] >= 0.95 * fit["size"])):
                fit, centred_on, hyph_note, r = fit2, c2, h2, r2
                short_note = f"   [text_short used: the full line was tried first; {why}]"
            else:
                short_note = f"   [full line kept although {why}: text_short is no better]"
    return fit, centred_on, hyph_note, r, short_note


# A setting counts as clearly larger from this gain up. Narrowing to the 90% floor can gain 11% at most, so a
# line that differs from the typesetter's own choice only in width is never called undersized for it.
REMEDY_GAIN = 1.12


def small_for_source(size: float, glyph, shape_wh, rotated: bool) -> bool:
    """Is the English a fraction of the size of the lettering it replaces? Vertical Japanese leaves a TALL
    NARROW space, and level English fitted across its width comes out far under the source's size."""
    sw, sh = shape_wh or (0, 0)
    return bool(glyph and not rotated and (size < 0.5 * glyph or (sh > 2.2 * sw and size < 0.65 * glyph)))


def larger_setting(r: dict, raw: dict, mask: np.ndarray, fpath: str, centred_first, fit: dict) -> dict | None:
    """Another setting of the same words that the typesetter can compute itself and that is clearly larger:
    other line breaks, or one hyphen break of the longest word. None when there is none, which is always the
    case for a region the typesetter broke itself: its own search has already tried them."""
    if not (raw.get("lines") or "\n" in str(raw.get("text") or "")):
        return None
    text = font_safe(" ".join(str(raw.get("text") or "").split()), fpath)
    if not text:
        return None
    free_r = {k: v for k, v in r.items() if k != "lines"}
    free_r["text"] = text
    free_raw = {k: v for k, v in raw.items() if k not in ("lines", "text_short")}
    free_raw["text"] = text
    alt, _, hyph = fit_text(free_r, free_raw, mask, fpath, centred_first)
    if alt is None or alt["size"] < REMEDY_GAIN * fit["size"]:
        return None
    lines = [ln.upper() for ln in alt["lines"]] if r.get("caps", True) else list(alt["lines"])
    return {"lines": lines, "size": round(float(alt["size"]), 1), "hyphenated": bool(hyph),
            "scale_x": round(float(alt.get("sx", 1.0)), 2)}


def shortfall(r: dict, raw: dict, mask: np.ndarray, fpath: str) -> dict:
    """A wording that did not fit, in numbers to reword it by: how much too long it is at min_size, about how
    many characters that is, and the size it would set at as written. Measured with the fitter itself."""
    lo = float(r["min_size"])
    width = float(raw["scale_x"]) if raw.get("scale_x") else SQUEEZE_FLOOR
    n = sum(1 for ch in r["text"] if not ch.isspace())
    out = {"min_size": lo, "width": width, "chars": n}
    small = fit_region({**r, "max_size": lo, "min_size": max(2.0, 0.4 * lo), "_sx": width}, mask, fpath, 1.0)
    if small is not None:
        out["fits_at_size"] = round(float(small["size"]), 1)

    def fits(sx: float) -> bool:
        return fit_region({**r, "max_size": lo, "min_size": lo, "_sx": sx}, mask, fpath, 1.0) is not None

    a, b = 0.3 * width, width                   # a width that fits (if any does), and one that does not
    if fits(a):
        for _ in range(7):
            m = (a + b) / 2
            a, b = (m, b) if fits(m) else (a, m)
        out["width_needed"] = math.floor(a * 100) / 100
        out["over"] = round(width / a - 1, 2)
        out["cut_chars"] = max(1, math.ceil(n * (1 - a / width)))
    return out


def ground_colours(page_rgb: np.ndarray, where: np.ndarray) -> tuple[tuple, tuple, float]:
    """The lightest and darkest colours of the page behind a piece of lettering, and how dark it
    is on the whole. Over dot tone the 'light' colour is the paper between the dots."""
    px = page_rgb[where] if where.any() else page_rgb.reshape(-1, 3)
    g = px.astype(np.float32).mean(axis=1)
    gmin, gmax = float(np.percentile(g, 1)), float(np.percentile(g, 99))
    lo, hi = gmin + 0.3 * (gmax - gmin), gmax - 0.3 * (gmax - gmin)      # the dots, and the paper between them
    light = tuple(int(v) for v in np.median(px[g >= hi], axis=0)) if (g >= hi).any() else (255, 255, 255)
    dark = tuple(int(v) for v in np.median(px[g <= lo], axis=0)) if (g <= lo).any() else (0, 0, 0)
    return light, dark, float(g.mean())


def resolve_colours(r: dict, page_rgb: np.ndarray, where: np.ndarray) -> dict:
    """"auto" colours. stroke colour "auto" / "background": the outline takes the page's own
    colour behind the text (the paper of a dot tone, or the black of a dark panel), whichever
    sets the fill off. fill "auto": dark on a light ground, light on a dark one."""
    st = r.get("stroke")
    fill = r.get("fill", "#111")
    want_fill = isinstance(fill, str) and fill.lower() == "auto"
    want_stroke = isinstance(st, dict) and str(st.get("color", "")).lower() in ("auto", "background", "bg", "match")
    if not (want_fill or want_stroke):
        return r
    light, dark, mean = ground_colours(page_rgb, where)
    r = dict(r)
    if want_fill:
        fill = (17, 17, 17) if mean >= 110 else (255, 255, 255)
        r["fill"] = list(fill)
    if want_stroke:
        f = parse_color(r["fill"])
        col = light if sum(f) < 384 else dark
        if abs(sum(col) - sum(f)) < 240:          # the page offers nothing that sets the fill off: use plain contrast
            col = (255, 255, 255) if sum(f) < 384 else (17, 17, 17)
        r["stroke"] = {**st, "color": list(col)}
    return r


def _draw_lines(lines, font, fill, stroke, line_h, tracking=0.0, jitter=None):
    """Render lines centred on a transparent layer. Every letter is placed by typeface.py (the face's advances
    and pair kerning), so the layer is as wide as the fit measured it."""
    sw = int(round((stroke or {}).get("width", 0)))
    sf = parse_color((stroke or {}).get("color", "#fff")) if stroke else None
    asc, desc = font.getmetrics()
    face = typeface.face(font.path)
    pens = [face.pen(ln, font.size, tracking) for ln in lines]
    widths = [w for _, w in pens]
    pad = int(sw * 2 + font.size * 0.6 + 8)
    W = int(max(widths) + 2 * pad)
    Hh = int(asc + desc + line_h * (len(lines) - 1) + 2 * pad)
    layer = Image.new("RGBA", (W, Hh), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rng = random.Random((jitter or {}).get("seed", 1))
    for i, ln in enumerate(lines):
        base = pad + asc + i * line_h
        x0 = (W - widths[i]) / 2
        if not jitter:
            typeface.draw_run(d, x0, base, ln, font, fill, sw, sf, tracking)
            continue
        for c, cx in zip(ln, pens[i][0]):
            if not c.strip():
                continue
            cw = face.advance(c) * font.size
            x = x0 + cx
            rot = rng.uniform(-1, 1) * jitter.get("rotate", 0)
            dy = rng.uniform(-1, 1) * jitter.get("dy", 0) * font.size
            sc = 1 + rng.uniform(-1, 1) * jitter.get("scale", 0)
            f2 = font_at(font.path, font.size * sc)
            g = Image.new("RGBA", (int(cw * 2 + pad * 2), int(font.size * 2.4 + pad * 2)), (0, 0, 0, 0))
            gd = ImageDraw.Draw(g)
            gd.text((g.size[0] / 2, g.size[1] / 2), c, font=f2, fill=fill + (255,), anchor="mm",
                    stroke_width=sw, stroke_fill=(sf + (255,)) if sf else None)
            g = g.rotate(rot, resample=Image.BICUBIC)
            cap = font.getbbox("H", anchor="ls")
            mid_y = base + (cap[1] + cap[3]) / 2 + dy
            layer.alpha_composite(g, (int(round(x + cw / 2 - g.size[0] / 2)), int(round(mid_y - g.size[1] / 2))))
    return layer


def _place_layer(r: dict, font_path: str, S: float) -> Image.Image:
    lines = _caps(r, "\n".join(r.get("lines") or r["text"].split("\n")), font_path).split("\n")
    size = r["size"] * S
    font = font_at(font_path, size)
    stroke = dict(r["stroke"]) if r.get("stroke") else None
    if stroke:
        stroke["width"] = stroke.get("width", 0) * S
    layer = _draw_lines(lines, font, parse_color(r.get("fill", "#000")), stroke, size * r.get("line_spacing", 1.0),
                        tracking=r.get("tracking", 0) * S, jitter=r.get("jitter"))
    sx = r.get("scale_x", 1.0)
    sy = r.get("scale_y", 1.0)
    if sx != 1.0 or sy != 1.0:
        layer = layer.resize((max(1, int(layer.size[0] * sx)), max(1, int(layer.size[1] * sy))), Image.LANCZOS)
    shear = r.get("shear", 0.0)
    if shear:
        w, h = layer.size
        extra = int(abs(shear) * h)
        wide = Image.new("RGBA", (w + 2 * extra, h), (0, 0, 0, 0))
        wide.alpha_composite(layer, (extra, 0))
        # x' = x + shear*(y - h/2): positive leans the top to the right
        layer = wide.transform(wide.size, Image.AFFINE, (1, shear, -shear * h / 2, 0, 1, 0), resample=Image.BICUBIC)
    if r.get("rotate"):
        layer = layer.rotate(r["rotate"], resample=Image.BICUBIC, expand=True)
    if r.get("opacity", 1.0) < 1.0:
        al = np.array(layer)
        al[..., 3] = (al[..., 3] * r["opacity"]).astype(np.uint8)
        layer = Image.fromarray(al)
    return layer


DEFAULTS = {"font": "dialogue", "max_size": 15, "min_size": 8, "fill": "#111", "line_spacing": 1.12,
            "margin": 4, "caps": True}


def load_sheet(job: dict, base_dir: str, given: list | None = None) -> tuple[dict, dict, dict]:
    """The defaults a job's regions start from, the styles they may name, and where those styles came from:
    {"read": [{"path", "sha256"}], "looked": [...], "unreadable": {path: why}}, paths relative to the job's
    folder. The chapter's own choice of faces and its acronyms, when its style sheet gives them, are written
    into `job`. `given` are sheets named with --styles: read first, so they win, and each must be readable."""
    import hashlib
    defaults = dict(DEFAULTS)
    defaults.update(job.get("defaults", {}))
    # A style sheet makes choices consistent across a chapter: a region says WHAT it is
    # ("style": "whisper") and the sheet says how that is set. Looked for in the job itself,
    # then any sheet given with --styles (a reviewer's re-letter passes the run's own sheet, which can sit
    # above the chapter), then styles.json beside the job, then one folder up (the chapter folder).
    styles = dict(job.get("styles", {}))
    found: dict = {"in_job": sorted(styles), "read": [], "looked": [], "unreadable": {}}
    given = [os.path.abspath(g) for g in given or []]
    for g in given:
        if not os.path.isfile(g):
            die(f"no style sheet at {g} (given with --styles). Fix: give the path of the chapter's styles.json, or leave "
                f"--styles out to use the sheet beside the job or one folder above it.")
    usual = [c for c in (os.path.join(base_dir, "styles.json"), os.path.join(os.path.dirname(base_dir), "styles.json"))
             if not any(os.path.exists(c) and os.path.samefile(c, g) for g in given)]
    for cand in list(dict.fromkeys(given)) + usual:
        rel = os.path.relpath(cand, base_dir)
        found["looked"].append(rel)
        if os.path.isfile(cand):
            try:
                data = open(cand, "rb").read()
                sheet = json.loads(data)
                if isinstance(sheet.get("fonts"), dict):       # the chapter's own choice of face for a role
                    job["fonts"] = {**sheet["fonts"], **job.get("fonts", {})}
                if isinstance(sheet.get("acronyms"), list):    # the series' initialisms: they keep the barred I
                    job["acronyms"] = list(job.get("acronyms", [])) + sheet["acronyms"]
                for k, v in (sheet.get("styles") or sheet).items():
                    if isinstance(v, dict):
                        styles.setdefault(k, v)
                found["read"].append({"path": rel, "file": os.path.basename(cand),
                                      "where": ("beside the job" if os.path.dirname(cand) == base_dir else
                                                "one folder up" if os.path.dirname(cand) == os.path.dirname(base_dir) else
                                                "given with --styles"),
                                      "sha256": hashlib.sha256(data).hexdigest()})
            except Exception as e:  # noqa: BLE001
                if cand in given:
                    die(f"the style sheet given with --styles could not be read: {cand}: {type(e).__name__}: {e}. "
                        f"Fix: repair its JSON, or give another sheet.")
                found["unreadable"][rel] = f"{type(e).__name__}: {e}"
                print(f"note: could not read {cand}: {e}")
    return defaults, styles, found


def require_styles(regions: list, styles: dict, found: dict, base_dir: str) -> None:
    """Stop, before anything is set, if a region names a style that cannot be resolved.

    Such a region used to be set quietly with the defaults. The same job then gave a different page depending
    on the folder it was run from: the bold face where the chapter's styles.json sat one folder up, the regular
    face at other sizes, with exit 0, in a copy that had left the sheet behind. A style is a statement of how a
    line is set; when it cannot be read there is nothing correct to fall back to."""
    missing = [(r.get("id"), r["style"]) for r in regions if r.get("style") and r["style"] not in styles]
    if not missing:
        return
    names = sorted({st for _, st in missing})
    where = [f"the job's own \"styles\" ({', '.join(found['in_job']) or 'none'})"]
    read = {x["path"] for x in found["read"]}
    for rel in found["looked"]:
        full = os.path.normpath(os.path.join(base_dir, rel))
        state = ("read" if rel in read else f"could NOT be read ({found['unreadable'][rel]})" if rel in found["unreadable"]
                 else "no such file")
        where.append(f"{full} ({state})")
    die(f"{len(missing)} region(s) name a style the typesetter cannot find: {', '.join(repr(n) for n in names)} "
        f"(regions {', '.join(str(i) for i, _ in missing[:12])}{'...' if len(missing) > 12 else ''}). Nothing was set.\n"
        f"  looked in: " + "; ".join(where) + "\n"
        f"  styles found: {', '.join(sorted(styles)) or 'none'}\n"
        f"  Fix: put the chapter's styles.json beside the job or one folder above it (a page copied elsewhere needs its "
        f"sheet copied too), name it with --styles PATH, or add the style to the sheet. A region is never set in a default face in place of a style it names.")


def resolve_region(raw: dict, job: dict, defaults: dict, styles: dict, base_dir: str, page_hw: tuple, src: dict):
    """A region as it will be set: defaults, then its style, then what it states itself; and, where it is to be
    set like its source lettering, what that lettering measures. Returns (region, the style's own settings, font
    path, a note on the source lettering). `src` holds the source page between calls. Used by `letter` and by
    `capacity`, so that what one promises the other does."""
    H, W = page_hw
    st_key = raw.get("style")
    st_def = {}
    if st_key and st_key in styles:
        st_def = {k: v for k, v in styles[st_key].items() if k not in ("when", "note", "example")}
    r = {**defaults, **st_def, **raw}
    like_note = ""
    if raw.get("scale_x"):
        r["_sx"] = float(raw["scale_x"])            # a width given in the job is the width the fit is measured at
    if raw.get("like"):
        from .style import measure_style
        if src.get("gray") is None:
            sp = job.get("source", "source.png")
            src["gray"] = cv2.cvtColor(load_rgb(sp if os.path.isabs(sp) else os.path.join(base_dir, sp)), cv2.COLOR_RGB2GRAY)
        lp = raw["like"]
        st = measure_style(src["gray"], load_mask(lp if os.path.isabs(lp) else os.path.join(base_dir, lp), (H, W)))
        if st:
            r["_like"] = st
            if "center_on" not in raw and "center" not in raw:
                r["center_on"] = raw["like"]
            if "max_size" not in raw and "max_size" not in st_def:      # as large as the source characters, no larger; a style's own limit stands
                r["max_size"] = max(float(r["min_size"]), round(1.25 * st["glyph"], 1))
            if "font" not in raw and "font" not in st_def:      # a style's face is a choice, not a default
                r["font"] = st["role"]
            if "fill" not in raw and "fill" not in st_def and st["light_on_dark"]:
                r["fill"] = "#fff"
            b = st["bbox"]
            r["_src_aspect"] = max(0.05, (b[2] - b[0]) / max(1, b[3] - b[1]))
            like_note = f"source characters {st['glyph']}px, weight {st['weight_class']}"
    fpath = find_font(r["font"], job.get("fonts", {}), base_dir)
    # characters the face cannot draw are replaced for the face that will actually set them (`like` may
    # have just chosen it)
    r["text"] = font_safe(str(r.get("text") or ""), fpath)
    if r.get("lines"):
        r["lines"] = [font_safe(ln, fpath) for ln in r["lines"]]
    if r.get("_like"):
        # "As large as the source characters" has to mean as large to the EYE. A kana fills its
        # square; a handwriting face set mixed-case at the same nominal size shows letters half
        # as tall (Patrick Hand: capitals 0.67, lowercase 0.47 of the size, against 0.84 for the
        # dialogue face), and breaths and asides came out tiny beside the Japanese they replaced.
        vf = visual_factor(fpath, r.get("caps", True))
        if vf > 1.04:
            r["_like"] = {**r["_like"], "glyph": round(r["_like"]["glyph"] * vf, 1)}
            if "max_size" not in raw and "max_size" not in st_def:
                r["max_size"] = max(float(r["min_size"]), round(1.25 * r["_like"]["glyph"], 1))
            like_note += f", x{vf:.2f} for this face (its letters are small for their nominal size)"
    return r, st_def, fpath, like_note


def place_in_shape(r: dict, raw: dict, base_dir: str, page_hw: tuple, job: dict | None = None):
    """Where in its shape a fitted region goes and how much of it the text may cover. Sets the region's centre
    and the source lettering's area in `r`; returns (shape mask at page scale, what it is centred on, a note).
    With the job, a lobe of a joined balloon keeps a wider margin from the cut it shares with its neighbour."""
    H, W = page_hw
    mask = shape_mask(r["shape"], (H, W), base_dir)
    if job is not None and raw.get("joined_with"):
        from . import joined
        mask, r["_cut_margin"] = joined.clear_of_cut(mask, r, raw, job, base_dir, (H, W))
    centred_on = None
    note = ""
    if r.get("center_on") and not r.get("center"):
        # put the English where the artist put the Japanese: the centre of the removed lettering
        cp = r["center_on"]
        cm = load_mask(cp if os.path.isabs(cp) else os.path.join(base_dir, cp), (H, W))
        if cm.any():
            cys, cxs = np.nonzero(cm)
            r["center"] = [float(cxs.min() + cxs.max()) / 2, float(cys.min() + cys.max()) / 2]
            centred_on = "source lettering"
            # In a balloon whose Japanese sat about in the middle, the English goes exactly
            # in the middle: a block a few pixels off the balloon's centre reads as badly
            # centred. Text the artist put well off-centre (one lobe of a double balloon,
            # beside a face), and any place the job names itself, is held where it was.
            if not raw.get("center_on") and mask.any():
                mys, mxs = np.nonzero(mask)
                bw_, bh_ = mxs.max() - mxs.min() + 1, mys.max() - mys.min() + 1
                if abs(r["center"][0] - mxs.mean()) <= 0.18 * bw_ and abs(r["center"][1] - mys.mean()) <= 0.18 * bh_:
                    r.pop("center")
                    centred_on = "the balloon (its source text sat near the middle)"
    if r.get("_like") and mask.any():
        from .style import inset
        ins = inset(r["_like"], mask)
        # Vertical Japanese leaves wide gaps at the sides that horizontal English cannot
        # copy without shrinking. Carry over COVERAGE instead: the English block should
        # take up about as much of the balloon as the source lettering did.
        # The margin is NOT taken from the source: a short word in a big balloon has wide
        # gaps all round, and copying them only shrinks the English. Coverage and the
        # character-size cap are what stop overfilling.
        b = r["_like"]["bbox"]
        r["_src_area"] = float((b[2] - b[0]) * (b[3] - b[1]))
        note = f", source covered {ins['fill_w'] * ins['fill_h']:.0%} of the balloon box"
    return mask, centred_on, note


def cmd_letter(a) -> None:
    with open(a.job) as f:
        job = json.load(f)
    base_dir = os.path.dirname(os.path.abspath(a.job))
    page = load_rgb(a.image)
    H, W = page.shape[:2]
    S = float(a.scale)
    if S != 1.0:
        page_out = cv2.resize(page, (int(round(W * S)), int(round(H * S))), interpolation=cv2.INTER_LANCZOS4)
    else:
        page_out = page.copy()
    canvas = Image.fromarray(page_out).convert("RGBA")
    letters = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    defaults, styles, sheets = load_sheet(job, base_dir, getattr(a, "styles", None))
    only = set(a.only.split(",")) if a.only else None
    require_styles([x for x in job["regions"] if not (only and x["id"] not in only) and not x.get("skip")
                    and str(x.get("text") or "").strip()], styles, sheets, base_dir)
    report, debug = [], []
    faces_used: set = set()
    acronyms = typeface.ACRONYMS | {str(x).upper() for x in job.get("acronyms", [])}
    i_forms: dict = {}          # face file -> which capital I it offers, for the faces that set capitals with an I in them
    i_unmet: set = set()        # faces with no plain-stroke I that were given a word wanting one
    src: dict = {}              # the source page, read once when a region asks to be set like its source lettering
    # Lobes of a joined balloon (joined.py) are sized together: each is prepared and fitted here, from the whole
    # job whatever --only selects, and the loop below takes its fit from this.
    from . import joined
    lobes: dict = {}
    for raw in job["regions"]:
        if joined.eligible(raw) and joined.partners(raw, job):
            require_styles([raw], styles, sheets, base_dir)        # a neighbour fitted in a default face would set the size wrongly
            l_r, l_st, l_fpath, l_like = resolve_region(raw, job, defaults, styles, base_dir, (H, W), src)
            l_r["_acronyms"] = acronyms
            l_mask, l_centred, l_cover = place_in_shape(l_r, raw, base_dir, (H, W), job)
            lobes[raw["id"]] = {"raw": raw, "r": l_r, "st_def": l_st, "fpath": l_fpath, "like_note": l_like, "mask": l_mask,
                                "centred_on": l_centred, "cover_note": l_cover}
    for group in joined.groups(lobes):
        for rid, plan in (joined.size_together(group, lobes) or {}).items():
            lobes[rid]["plan"] = plan
    # Glosses (gloss.py): English set beside lettering left as drawn. Every gloss in the job is laid out, in job
    # order, whether or not this run draws it, so one re-lettered alone lands where it did with the rest.
    gloss_ground, gloss_cfg, gloss_placed = None, None, []
    for raw in job["regions"]:
        if raw.get("mode") == "gloss" and not raw.get("skip") and str(raw.get("text") or "").strip():
            from . import gloss
            if gloss_ground is None:
                gloss_ground, gloss_cfg = gloss.Ground(page), gloss.settings(job, defaults)
            g_raw = {k: v for k, v in raw.items() if k != "like"}          # it is not set like the Japanese it sits beside
            if gloss_cfg["font"] and "font" not in raw and "style" not in raw:
                g_raw["font"] = gloss_cfg["font"]
            if raw.get("style") and raw["style"] not in styles:
                require_styles([raw], styles, sheets, base_dir)
            g_r, _, g_fpath, _ = resolve_region(g_raw, job, defaults, styles, base_dir, (H, W), src)
            g_r["_acronyms"] = acronyms
            g_layer, g_at, g_row = gloss.set_gloss({**g_raw, **({"like": raw["like"]} if raw.get("like") and raw.get("beside") is None else {})},
                                                   g_r, g_fpath, job, gloss_cfg, gloss_ground, base_dir, S, gloss_placed)
            if only and raw["id"] not in only:
                continue
            faces_used.add(g_fpath)
            # the glyphs and their outline are laid over the page and nothing else is: no erase, no ground, no box
            letters.alpha_composite(g_layer, (max(0, g_at[0]), max(0, g_at[1])), (max(0, -g_at[0]), max(0, -g_at[1])))
            report.append(g_row)
            continue
        if only and raw["id"] not in only:
            continue
        if raw.get("skip") or not str(raw.get("text") or "").strip():      # nothing to set (blank text included)
            report.append({"id": raw["id"], "status": "skipped"})
            continue
        st_key = raw.get("style")
        lobe = lobes.get(raw["id"])
        if lobe:
            r, st_def, fpath, like_note = lobe["r"], lobe["st_def"], lobe["fpath"], lobe["like_note"]
        else:
            r, st_def, fpath, like_note = resolve_region(raw, job, defaults, styles, base_dir, (H, W), src)
        faces_used.add(fpath)
        r["_acronyms"] = acronyms
        if r.get("caps", True) and r.get("plain_i", True) and "I" in (r["text"] + " ".join(r.get("lines") or [])).upper():
            form = i_forms[os.path.basename(fpath)] = typeface.capital_i(fpath)
            if form == "crossbar only" and typeface.wants_plain_i(r["text"] + " " + " ".join(r.get("lines") or []), acronyms):
                i_unmet.add(os.path.basename(fpath))
        mode = r.get("mode") or ("place" if "size" in raw and "shape" not in raw else "fit")
        if r.get("quad") is not None:
            # Lettering that lies on a surface drawn in perspective (a signboard, a wall, a van's side):
            # laid out flat, then projected onto the four corners of its place on the page. surface.py.
            from . import surface
            like_m = None
            if raw.get("like"):
                lp = raw["like"]
                like_m = load_mask(lp if os.path.isabs(lp) else os.path.join(base_dir, lp), (H, W))
            if isinstance(r["quad"], str) and r["quad"].lower() == "auto":
                # the corners are read off the source lettering itself: its outline follows the surface
                if like_m is None or not like_m.any():
                    die(f"region {r['id']}: \"quad\": \"auto\" needs \"like\": the stroke mask of the source lettering on the surface")
                q_full = surface.enclosing_quad(like_m)
                r.setdefault("surface_margin", 0.0)
                quad_from = "the source lettering's outline"
            else:
                q_full = surface.load_quad(r["quad"], base_dir)
                quad_from = "the job"
            if r.get("turn"):
                q_full = surface.turn(q_full, int(r["turn"]) // 90)
            r["quad"] = q_full.tolist()
            q_here = surface.sub_quad(q_full, r["within"]) if r.get("within") else q_full
            qm = surface.quad_mask(q_here * S, page_out.shape)
            r = resolve_colours(r, page_out, qm)
            layer, info = surface.render(r, fpath, font_at, S, canvas.size, base_dir)
            letters.alpha_composite(layer)
            al = np.array(layer)[..., 3] > 0
            ys, xs = np.nonzero(al)
            bb = [round(xs.min() / S), round(ys.min() / S), round(xs.max() / S), round(ys.max() / S)] if al.any() else None
            cover = float(al.sum()) / max(1.0, float(surface.quad_mask(np.asarray(info["quad"]) * S, page_out.shape).sum()))
            # does the English take the place the source lettering took? (corner to corner, as a share of its size)
            off = None
            if like_m is not None and like_m.any() and al.any():
                al1 = cv2.resize(al.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST) > 0 if S != 1.0 else al
                qs, qi = surface.enclosing_quad(like_m), surface.enclosing_quad(al1)
                if qs is not None and qi is not None:
                    diag = float(np.hypot(*(qs.max(0) - qs.min(0)))) or 1.0
                    off = round(float(np.mean(np.hypot(*(qs - qi).T))) / diag, 2)
            report.append({"id": r["id"], "status": "set", "mode": "surface", "size": info.get("letter_h"), "ink_bbox": bb,
                           "font": os.path.basename(fpath), "role": raw.get("font", r.get("font")), "style": st_key,
                           "surface": info, "stack": bool(info.get("stacked")), "ink_share": round(cover, 2),
                           "quad_from": quad_from, "off_source": off, "like": like_note})
            debug.append(qm)
            continue
        if mode == "fit":
            persp_note = None
            role_ = str(raw.get("font", r.get("font")) or "")
            if raw.get("like") and (role_ == "sign" or "sign" in str(st_key or "").lower() or raw.get("on_surface")):
                # Level type on a board the artist drew at an angle looks pasted on.
                try:
                    from . import surface
                    lp = raw["like"]
                    lm_ = load_mask(lp if os.path.isabs(lp) else os.path.join(base_dir, lp), (H, W))
                    q_ = surface.enclosing_quad(lm_) if lm_.sum() >= 400 else None
                    if q_ is not None:
                        d_ = surface.describe(q_)
                        if d_["in_perspective"]:
                            persp_note = (f"its source lettering lies on a surface in perspective (edges differ {max(d_['narrowing']):.2f}x, sides {max(d_['fan']):.0f} deg off parallel)."
                                          f" Set it ON the surface: replace \"shape\" with \"quad\": \"auto\" (corners from the source lettering), or use `mt quad` for the board's own corners.")
                except Exception:  # noqa: BLE001
                    pass
            if lobe:
                mask, centred_on, cover_note = lobe["mask"], lobe["centred_on"], lobe["cover_note"]
            else:
                mask, centred_on, cover_note = place_in_shape(r, raw, base_dir, (H, W), job)
            like_note += cover_note
            sys_, sxs_ = np.nonzero(mask)
            shape_c = ((sxs_.min() + sxs_.max()) / 2, (sys_.min() + sys_.max()) / 2) if len(sxs_) else (0, 0)
            shape_wh = ((sxs_.max() - sxs_.min() + 1), (sys_.max() - sys_.min() + 1)) if len(sxs_) else (1, 1)
            # The layout is decided once, at page scale, and then drawn at the output scale.
            # Fitting again at 2x used to pick different sizes and breaks than the 1x page.
            mask_fit = mask
            if S != 1.0:
                mask = cv2.resize(mask.astype(np.uint8), (canvas.size[0], canvas.size[1]), interpolation=cv2.INTER_NEAREST) > 0
            centred_first = centred_on
            plan = (lobe or {}).get("plan")
            if plan:                # one size with the other lobes of its balloon, worked out before this loop
                fit, centred_on, hyph_note, r, short_note = plan["result"]
                fit = dict(fit)
            else:
                fit, centred_on, hyph_note, r, short_note = choose_wording(r, raw, mask_fit, fpath, centred_first)
            # Is it far under the size of what it replaces, and can the typesetter itself do better? Decided here,
            # at page scale, and written into the report as fields: nobody reads the verdict out of a sentence.
            small, remedy = False, None
            if fit is not None:
                small = small_for_source(fit["size"], (r.get("_like") or {}).get("glyph"), shape_wh, bool(r.get("rotate")))
                if small:
                    # (a lobe sized with its neighbours is compared at the width and largest size they share)
                    remedy = larger_setting(r, raw if not plan or raw.get("scale_x") else {**raw, "scale_x": plan["scale_x"]},
                                            mask_fit, fpath, centred_first, fit)
            # Scale LAST, after every way of finding a fit. The condensing fallback above used to
            # run after this step, so on a 2x page a region it rescued was drawn at 1x size and 1x
            # position: an empty balloon and tiny text toward the top-left corner of the page.
            if fit is not None and S != 1.0:
                fit = dict(fit)
                for k_ in ("size", "top", "cx", "line_h", "cap_h", "block_w", "block_h"):
                    if k_ in fit:
                        fit[k_] = fit[k_] * S
            if fit is None:
                # An erased balloon with nothing in it is the worst outcome of a pass nobody checks:
                # the reader loses the line altogether. Put the source lettering back where it was
                # removed, so the page still says what it said, and keep the hard flag.
                put_back = False
                if raw.get("like"):
                    try:
                        sp = job.get("source", "source.png")
                        src_rgb = load_rgb(sp if os.path.isabs(sp) else os.path.join(base_dir, sp))
                        lp = raw["like"]
                        lm = load_mask(lp if os.path.isabs(lp) else os.path.join(base_dir, lp), (H, W))
                        if lm.any() and src_rgb.shape[:2] == (H, W):
                            grow = cv2.dilate(lm.astype(np.uint8), np.ones((13, 13), np.uint8)) * 255
                            patch = Image.fromarray(src_rgb).convert("RGBA")
                            gm = Image.fromarray(grow)
                            if patch.size != canvas.size:
                                patch = patch.resize(canvas.size, Image.LANCZOS)
                                gm = gm.resize(canvas.size, Image.NEAREST)
                            canvas.paste(patch, (0, 0), gm)
                            put_back = True
                    except Exception:  # noqa: BLE001  (a missing source or mask leaves the old behaviour)
                        put_back = False
                state_ = ("The source lettering has been PUT BACK so the balloon is not empty" if put_back
                          else "The balloon is EMPTY on the page")
                # How far off it is, so the next wording is chosen by a number and not by trial: the
                # type is not narrowed past the floor to make it fit.
                sf = shortfall(r, raw, mask_fit, fpath)
                at = (f"at the {int(sf['width'] * 100)}% width the job gives" if raw.get("scale_x")
                      else f"even narrowed to {int(SQUEEZE_FLOOR * 100)}% width, the narrowest type is set")
                how = ""
                if sf.get("over") is not None:
                    how += (f" At {sf['min_size']:g} px it is about {sf['over']:.0%} too long for this shape: cut about "
                            f"{sf['cut_chars']} of its {sf['chars']} characters, or break it differently (\"lines\").")
                if sf.get("fits_at_size") is not None:
                    how += f" As written it fits at {sf['fits_at_size']:g} px."
                if sf.get("width_needed") is not None and not raw.get("scale_x"):
                    how += (f" The exception, for a line that cannot be reworded: \"scale_x\": {sf['width_needed']:.2f} on this region"
                            f" (letterers do not go under {SQUEEZE_FLOOR:.2f}).")
                report.append({"id": r["id"], "status": "overflow", "put_back": put_back, "shortfall": sf,
                               "note": f"NOT LETTERED: does not fit at min_size {r['min_size']} {at}.{how} {state_}: shorten, re-break the lines, widen the shape, or lower min_size"
                                       + (f"\n             <-- AND {persp_note}" if persp_note else "")})
                continue
            font = font_at(fpath, fit["size"])
            r = resolve_colours(r, page_out, mask)
            stroke = dict(r["stroke"]) if r.get("stroke") else None
            if stroke:
                stroke["width"] = stroke.get("width", 0) * S
            layer = _draw_lines(fit["lines"], font, parse_color(r["fill"]), stroke, fit["line_h"])
            if fit.get("sx", 1.0) != 1.0:
                layer = layer.resize((max(1, int(round(layer.size[0] * fit["sx"]))), layer.size[1]), Image.LANCZOS)
            if r.get("rotate"):
                # fitted text on a slant (a hand-lettered aside, a banner): the block is fitted
                # level, then turned about its own centre
                lw0, lh0 = layer.size
                layer = layer.rotate(float(r["rotate"]), resample=Image.BICUBIC, expand=True)
                fit = dict(fit)
                fit["_rot_shift"] = ((layer.size[0] - lw0) / 2.0, (layer.size[1] - lh0) / 2.0)
            # centre the layer's first cap-top on fit["top"]
            asc, _ = font.getmetrics()
            pad = int(int(round((stroke or {}).get("width", 0))) * 2 + font.size * 0.6 + 8)
            cap = font.getbbox("H", anchor="ls")
            first_cap_top_in_layer = pad + asc + cap[1]
            ox = int(round(fit["cx"] - layer.size[0] / 2))
            oy = int(round(fit["top"] - first_cap_top_in_layer - fit.get("_rot_shift", (0, 0))[1]))
            if not any(ch.isalnum() for ln in fit["lines"] for ch in ln):
                # dots, dashes, "!!": the ink sits on the baseline, not in the capital-height box,
                # so centring by capital height lands it low. Centre the ink itself.
                al = np.array(layer)[..., 3] > 0
                if al.any():
                    iy, ix = np.nonzero(al)
                    bh = fit["cap_h"] + (len(fit["lines"]) - 1) * fit["line_h"]
                    oy = int(round(fit["top"] + bh / 2 - (iy.min() + iy.max()) / 2))
                    ox = int(round(fit["cx"] - (ix.min() + ix.max()) / 2))
            letters.alpha_composite(layer, (max(0, ox), max(0, oy)), (max(0, -ox), max(0, -oy)))
            # the drawn block, outline included, in page pixels (the faint fringe resampling leaves is not ink)
            ink = layer.getchannel("A").point(lambda v: 255 if v >= 48 else 0).getbbox()
            ink_bbox = ([round((ox + ink[0]) / S), round((oy + ink[1]) / S), round((ox + ink[2]) / S), round((oy + ink[3]) / S)]
                        if ink else None)
            block_h = fit["cap_h"] + (len(fit["lines"]) - 1) * fit["line_h"]
            bc = (fit["cx"] / S, (fit["top"] + block_h / 2) / S)
            off = (round(bc[0] - shape_c[0], 1), round(bc[1] - shape_c[1], 1))
            off_centre = abs(off[0]) > 0.12 * shape_wh[0] or abs(off[1]) > 0.12 * shape_wh[1]
            report.append({"id": r["id"], "status": "set", "mode": "fit", "size": round(fit["size"] / S, 1),
                           "lines": [ln.upper() for ln in fit["lines"]] if r.get("caps", True) else fit["lines"],
                           "slack": fit["slack"], "font": os.path.basename(fpath),
                           "centred_on": (joined.centred_label(centred_on, raw, (plan or {}).get("with") or []) if lobe
                                          else centred_on or "shape"), "offset_from_shape_centre": off,
                           "joined_with": list(raw.get("joined_with") or []) if lobe else None,
                           "sized_with": (plan or {}).get("with") if lobe else None,
                           "shared_size": round(plan["size"], 1) if plan else None,
                           "cut_margin": r.get("_cut_margin") if lobe else None,
                           "like": like_note + (f", condensed to {int(fit['sx'] * 100)}% width" if fit.get("sx", 1.0) != 1.0 else ""),
                           # the horizontal scale, under this one name (1.0 is the face's own width); the distance
                           # from one baseline to the next; the box of the drawn ink
                           "scale_x": round(float(fit.get("sx", 1.0)), 2),
                           "line_pitch": round(fit["line_h"] / S, 1), "ink_bbox": ink_bbox,
                           # undersized: far under its source AND the typesetter can itself set it clearly larger
                           # (how is in "remedy"). small_for_source is the size test alone, kept for whoever wants it.
                           "undersized": bool(remedy), "small_for_source": small, "remedy": remedy,
                           "off_centre": bool(off_centre and not centred_on), "hyphenated": hyph_note,
                           "wording": ("text_short" if short_note.startswith("   [text_short") else "text") if raw.get("text_short") else None, "short_note": short_note,
                           "role": raw.get("font", r.get("font")), "style": st_key,
                           "src_weight": (r.get("_like") or {}).get("weight"), "src_glyph": (r.get("_like") or {}).get("glyph"),
                           "shape_wh": (round(shape_wh[0]), round(shape_wh[1])), "shape_c": (round(shape_c[0]), round(shape_c[1])), "rotated": bool(r.get("rotate")),
                           "perspective_note": persp_note})
            debug.append(mask)
        else:
            cx, cy = r["center"][0] * S, r["center"][1] * S
            near = np.zeros(page_out.shape[:2], bool)
            rad = int(max(20, r.get("size", 20) * 2) * S)
            near[max(0, int(cy) - rad):int(cy) + rad, max(0, int(cx) - rad * 2):int(cx) + rad * 2] = True
            r = resolve_colours(r, page_out, near)
            layer = _place_layer(r, fpath, S)
            ox, oy = int(round(cx - layer.size[0] / 2)), int(round(cy - layer.size[1] / 2))
            letters.alpha_composite(layer, (max(0, ox), max(0, oy)), (max(0, -ox), max(0, -oy)))
            al = np.array(layer)[..., 3] > 0
            ys, xs = np.nonzero(al)
            bb = [round((ox + xs.min()) / S), round((oy + ys.min()) / S), round((ox + xs.max()) / S), round((oy + ys.max()) / S)] if al.any() else None
            report.append({"id": r["id"], "status": "set", "mode": "place", "size": r["size"], "ink_bbox": bb,
                           "font": os.path.basename(fpath)})
    canvas.alpha_composite(letters)
    out = np.array(canvas.convert("RGB"))
    for rep in report:
        line = f"  {rep['id']:<8} {rep['status']}"
        if rep["status"] == "set" and rep["mode"] == "fit":
            line += f"  {rep['size']}px  slack {rep['slack']}  {' / '.join(rep['lines'])}"
            if rep["size"] < 8:
                line += "   <-- TOO SMALL to read: shorten the line (fewer words), or set a forced \"lines\" break"
            if rep.get("hyphenated"):
                line += rep["hyphenated"]
            if rep.get("short_note"):
                line += rep["short_note"]
            if rep.get("scale_x", 1.0) < SQUEEZE_FLOOR - 1e-6:
                line += (f"   <-- SQUEEZED to {rep['scale_x']:.0%} width by the job's \"scale_x\": under the {SQUEEZE_FLOOR:.0%} floor"
                         f" letterers hold, and it shows as thin upright strokes. An exception: look at it, and reword if you can.")
            elif rep.get("scale_x", 1.0) < 1.0:
                line += f"   [narrowed to {rep['scale_x']:.0%} width]"
            if rep.get("off_centre"):
                line += f"   <-- OFF-CENTRE in its shape by {rep['offset_from_shape_centre']} px: check the shape, or set center_on"
            elif rep.get("centred_on") != "shape":
                line += f"   [centred on {rep['centred_on']}]"
            if rep.get("like"):
                line += f"\n             set like the source: {rep['like']}; font {rep['font']}"
            if rep.get("perspective_note"):
                line += f"\n             <-- FLAT ON A TILTED SURFACE: {rep['perspective_note']}"
            # Vertical Japanese leaves a TALL NARROW space. Level English fitted across its width comes out a
            # fraction of the source's size: a shout that filled the panel became a 45 px word, a caption 27 px
            # type at the top of an empty box (the first failure a reader notices on a page).
            g_, (sw_, sh_) = rep.get("src_glyph"), rep.get("shape_wh") or (0, 0)
            if rep.get("undersized"):
                fix = rep["remedy"]
                how = (f"breaking it once as {' / '.join(fix['lines'])}" if fix["hyphenated"] and len(fix["lines"]) == 2
                       else f"set as {' / '.join(fix['lines'])}, it")
                at_width = "" if fix["scale_x"] >= 1.0 else f" at {fix['scale_x']:.0%} width"
                line += (f"\n             <-- UNDERSIZED: the source lettering was about {g_:.0f}px and this is {rep['size']}px, in a space {sw_}x{sh_}px."
                         f" Do NOT deliver it this small: {how} sets at {fix['size']:g}px{at_width}."
                         f" Give those \"lines\", or remove \"lines\" and the typesetter breaks it so."
                         f" A person's NAME or a one-word line: break it ONCE at a syllable boundary with a hyphen, \"lines\": [\"TAKA-\", \"HASHI\"],"
                         f" so that it sets at a readable size, and never squeeze it.")
            elif rep.get("small_for_source"):
                line += (f"\n             small for its source ({rep['size']}px where the source characters were about {g_:.0f}px) but as large as this space,"
                         f" {sw_}x{sh_}px, allows: no other break the typesetter can make sets it clearly larger. Deliver it."
                         f" (Only if this is a narration BOX and not a balloon may its text run down the box, \"rotate\": -90; a big hand-drawn shout is an effect, lettered with `edit`.)")
        elif rep["status"] == "set" and rep["mode"] == "surface":
            sf_ = rep["surface"]
            line += (f"  on a surface {sf_['flat_wh'][0]:.0f}x{sf_['flat_wh'][1]:.0f}px (corners from {rep.get('quad_from')}), letters {rep['size']}px high"
                     f"{', stacked one letter a row' + (' (chosen because the surface is tall and the word short)' if sf_.get('auto_stacked') else '') if rep.get('stack') else ''}"
                     f", widened x{sf_.get('widen', 1.0)}; ink {rep['ink_bbox']}; font {rep['font']}")
            if rep.get("like"):
                line += f"\n             source: {rep['like']}"
            if rep.get("off_source") is not None and rep["off_source"] > 0.15:
                line += (f"\n             <-- NOT WHERE THE SOURCE LETTERING WAS: its corners are off by {rep['off_source']:.0%} of the source lettering's size."
                         " Look at both at 2x: wrong corner order (\"turn\"), a quad of the whole board used without \"within\", or a short word in a long place (\"stretch\", \"stack\").")
            if sf_.get("tall_unstacked"):
                line += ("\n             <-- a TALL surface lettered across its width: the letters come out small. A short name is stacked (\"stack\": true);"
                         " a phrase runs down or up the surface (\"turn\": 90 or 270, as the source's reading direction).")
            if not sf_["in_perspective"] and not sf_["turned"]:
                line += "\n             NOTE: this quad is level and flat; ordinary lettering would do the same."
            if rep["size"] is not None and rep["size"] < 8:
                line += "\n             <-- TOO SMALL to read on this surface: shorten the wording, or give it more of the surface (\"within\")."
            fw_, fh_ = sf_.get("fill", (1, 1))
            if fw_ * fh_ < 0.45 and not sf_.get("tall_unstacked"):
                line += (f"\n             <-- the lettering spans only {fw_:.0%} of the width and {fh_:.0%} of the height of its place: sign lettering fills its board."
                         " Add \"stretch\": true (it is widened or heightened to fill), break it into \"lines\", or give it a tighter \"within\".")
        elif rep["status"] == "set" and rep["mode"] == "gloss":
            from . import gloss
            line = f"  {rep['id']:<8}" + gloss.line_for(rep)
        elif rep["status"] == "set":
            line += f"  {rep['size']}px  ink {rep['ink_bbox']}"
        elif rep.get("note"):
            line += f"  {rep['note']}"
        print(line)
    # ---- are the choices consistent? ------------------------------------------------------
    sets = [x for x in report if x.get("status") == "set"]
    if styles:
        bare = [x["id"] for x in sets if x.get("mode") == "fit" and not x.get("style")]
        if bare:
            print(f"  NOTE: a style sheet is in use but {len(bare)} region(s) name no style: {bare[:12]}. Give each a \"style\" so pages match.")
    by_file = [x["id"] for x in sets if x.get("role") and x["role"] not in BUILTIN]
    if by_file:
        print(f"  NOTE: font given by file name for {by_file[:10]}: fine for a one-off, but a role or a style keeps other pages the same.")
    # Weight measured at scan size is rough, so regions are judged against this page's own
    # ordinary dialogue, and only clear contradictions are reported.
    import statistics as _st
    meas = [x for x in sets if x.get("src_weight") and x.get("src_glyph")]
    plain = [x for x in meas if (x.get("role") or "dialogue") in ("dialogue", "thought", "narration")]
    if len(plain) >= 3:
        mw, mg = _st.median(x["src_weight"] for x in plain), _st.median(x["src_glyph"] for x in plain)
        for x in meas:
            role = x.get("role") or "dialogue"
            rw, rg = x["src_weight"] / mw, x["src_glyph"] / mg
            if role == "dialogue" and rw >= 1.5 and rg >= 1.15:
                print(f"  NOTE {x['id']}: set as dialogue, but its source is {rw:.1f}x as heavy and {rg:.1f}x as large as this page's "
                      f"ordinary dialogue. Bold speech is \"shout\", a heavy line \"heavy\" (FONTS.md).")
            elif role in ("shout", "heavy") and rw <= 1.1 and rg <= 1.15:
                print(f"  NOTE {x['id']}: set as {role}, but its source measures like this page's ordinary dialogue "
                      f"({rw:.1f}x weight, {rg:.1f}x size). Look at a zoom: if it is not bolder, it is \"dialogue\" (FONTS.md).")
    # A giant source line that English can only replace at half the size (a tall narrow strip
    # holds one 63 px column but not 63 px words) came out in the regular face and looked thin
    # beside what it replaced. The same family's bold keeps the line's presence.
    for x in sets:
        if (x.get("mode") == "fit" and x.get("src_glyph") and x["src_glyph"] >= 28 and x["size"] < 0.62 * x["src_glyph"]
                and (x.get("role") or "dialogue") in ("dialogue", "narration", "thought")):
            print(f"  NOTE {x['id']}: set at {x['size']}px where the source characters are {x['src_glyph']}px, in a regular face. "
                  f"A line that large loses its presence at this size: use the bold of the same family (\"shout\") or reword it shorter.")
    n_over = sum(r["status"] == "overflow" for r in report)
    # A region whose Japanese was left as drawn carries "subtitled": true in its own row of the report (with why,
    # where, and the ink under it). The row is the record: a list beside it would go stale when one region is
    # re-lettered and its row replaced.
    subtitled = [x for x in sets if x.get("subtitled")]
    if subtitled:
        print(f"  SUBTITLED, the Japanese left as drawn: " + ", ".join(f"{x['id']} ({x['why']})" for x in subtitled)
              + f". A fallback, not a finish: each is listed in the letter report for the reviewer. Gloss size {gloss_cfg['size']:g}px"
              + f" ({gloss_cfg['from']}).")
    # Which layout set this page: a report from before the typesetter read kerning itself has no such entry, and
    # its sizes and breaks are not expected to match a re-run.
    kerning = typeface.kerning_used(faces_used)
    if kerning:
        print(f"  typesetter v{typeface.TYPESETTER_VERSION}; pair kerning: " + "; ".join(f"{k} {v}" for k, v in kerning.items()))
    if sheets["read"]:
        print("  style sheet: " + ", ".join(f"{x['file']} ({x['where']}, sha256 {x['sha256'][:12]})" for x in sheets["read"]))
    said = {"lowercase key": "plain stroke inside words (from the face's lowercase key); the barred I kept for the pronoun, its contractions and acronyms",
            "plain": "the face's capital I is a plain stroke",
            "crossbar only": "the face has no plain-stroke I: every capital I is set barred"}
    capital_i = {k: said[v] for k, v in sorted(i_forms.items())}
    for k in sorted(i_unmet):
        print(f"  NOTE: {k} has no plain-stroke I, so every capital I on this page is the barred form, inside words too. "
              f"Nothing is faked. A lettering face that keeps the plain stroke on its lowercase key is set by the convention (FONTS.md).")
    if a.dry_run:
        print(f"dry run: {len(report) - n_over} fit, {n_over} overflow; nothing written")
        return
    save_rgb(out, a.out)
    # Signs left flat on a tilted board are written down beside the output EVERY time (an empty list when there are
    # none), so the run's driver can flag the page whether or not the agent heeded the warning above.
    try:
        write_json([{"id": x["id"], "note": x["perspective_note"]} for x in report if x.get("perspective_note")],
                   a.out + ".flat-signs.json")
    except Exception:  # noqa: BLE001
        pass
    # What this pass was run on, beside the output: a later fix to one region (new wording, a size, a position)
    # re-runs the typesetter on the same underlay with no model call, and needs to know which file that was.
    try:
        write_json({"image": os.path.abspath(a.image), "job": os.path.abspath(a.job), "scale": S, "only": a.only,
                    "typesetter": {"version": typeface.TYPESETTER_VERSION, "kerning": kerning, "capital_i": capital_i},
                    # which sheet the styles came from, and its digest: a later re-letter of one region is the
                    # same page only if it reads the same sheet
                    # (its file name, which of the two places it was found in, and its digest: no path, so the
                    # report says nothing about the machine it was written on)
                    "style_sheets": [{k: x[k] for k in ("file", "where", "sha256")} for x in sheets["read"]],
                    "regions": report}, a.out + ".letter.json")
    except Exception:  # noqa: BLE001
        pass
    if a.layer_out:
        from .common import _atomic
        _atomic(a.layer_out, letters.save)          # makes the folder: work/letters.png used to crash after the page was written
    if a.report:
        write_json(report, a.report)
    if a.debug:
        dbg = out.copy()
        for m in debug:
            edge = m & ~erode(m, max(1, S))
            dbg[edge] = (255, 0, 160)
        save_rgb(dbg, a.debug)
    print(f"lettered {len(report) - n_over} region(s), {n_over} overflow, at {S}x -> {a.out}")


def cmd_stylecheck(a) -> None:
    """Across the pages of a chapter: which style or role each page used, and where pages disagree.

    One page setting most of its balloons heavy while its neighbours set a few is two agents
    reading the same lettering differently. This prints the table and names the pages to look at."""
    import glob
    import statistics as _st
    root = a.chapter
    sheet = {}
    sp = os.path.join(root, "styles.json")
    if os.path.isfile(sp):
        d = json.load(open(sp))
        sheet = d.get("styles") or d
    jobs = sorted(glob.glob(os.path.join(root, "*", "job.json")))
    if not jobs:
        die(f"no <page>/job.json under {root}")
    rows, keys = [], []
    for jp in jobs:
        job = json.load(open(jp))
        page = os.path.basename(os.path.dirname(jp))
        cnt: dict = {}
        bare, unknown, files = [], [], []
        for r in job.get("regions", []):
            if not r.get("text") or r.get("skip"):
                continue
            st = r.get("style")
            role = r.get("font") or (sheet.get(st, {}).get("font") if st else None) or job.get("defaults", {}).get("font", "dialogue")
            key = st or role
            cnt[key] = cnt.get(key, 0) + 1
            if key not in keys:
                keys.append(key)
            if sheet and not st:
                bare.append(r["id"])
            if st and sheet and st not in sheet:
                unknown.append(f"{r['id']}:{st}")
            if r.get("font") and r["font"] not in BUILTIN:
                files.append(f"{r['id']}:{r['font']}")
        rows.append((page, cnt, bare, unknown, files))
    print(f"style sheet: {'styles.json, ' + str(len(sheet)) + ' style(s)' if sheet else 'NONE: pages chose faces on their own (write styles.json; see FONTS.md)'}")
    print(f"{'page':<10}" + "".join(f"{k[:14]:>15}" for k in keys) + "   regions")
    for page, cnt, *_ in rows:
        n = sum(cnt.values())
        print(f"{page:<10}" + "".join(f"{(str(cnt.get(k, 0)) + ' (' + str(round(100 * cnt.get(k, 0) / max(1, n))) + '%)') if cnt.get(k) else '-':>15}" for k in keys) + f"   {n}")
    for k in keys:
        shares = [(page, cnt.get(k, 0) / max(1, sum(cnt.values()))) for page, cnt, *_ in rows if sum(cnt.values()) >= 5]
        if len(shares) >= 3:
            med = _st.median(v for _, v in shares)
            odd = [f"{pg} ({round(100 * v)}%)" for pg, v in shares if abs(v - med) >= 0.3]
            if odd:
                print(f"  LOOK: {k!r} is used very differently on {', '.join(odd)} than on the other pages (median {round(100 * med)}%). "
                      f"Compare those balloons' SOURCE lettering with a neighbouring page's and make them agree.")
    for page, cnt, bare, unknown, files in rows:
        if bare:
            print(f"  {page}: {len(bare)} region(s) with no style: {bare[:10]}")
        if unknown:
            print(f"  {page}: style not in the sheet: {unknown[:10]}")
        if files:
            print(f"  {page}: font by file name: {files[:10]}")
