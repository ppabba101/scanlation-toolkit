"""Where each letter goes: one text layout for measuring and for drawing, the same on every machine.

Pillow lays a string out with Raqm where the machine has that library and with its basic layout where it has
not. Only Raqm reads a font's GPOS kerning, so the same job was measured, broken and sized differently from one
machine to the next, and where Raqm was missing no pair was kerned at all ("LT" exactly as wide as "L" plus
"T"). The basic layout also rounds every advance to a whole pixel, so a line fitted at page size was not half
the width of the same line drawn at 2x.

Here the font file is read once with fontTools: each character's advance, and the face's own pair kerning (GPOS
pair positioning under the `kern` feature; the older `kern` table when the face has no such feature). A width
is arithmetic on those numbers in units of the font size, so it is cached per string, costs a dictionary lookup
the second time, and scales exactly. Drawing asks Pillow for one glyph at a time at the positions worked out
here, so Pillow's layout engine never decides where a letter goes.

Not done here: substitutions (ligatures, contextual alternates), mark positioning, right-to-left text. The
typesetter sets English in comic faces; a face that needs those is set without them, as it was before.

TYPESETTER_VERSION is written into every letter report. It goes up whenever sizes, breaks or the look of
the letters can change for a job that has not changed:
  1  Pillow's own layout: no GPOS kerning without Raqm, whole-pixel advances
  2  this module: the face's pair kerning, exact advances, identical with or without Raqm
  3  the plain-stroke I inside words, in a face that carries one on its lowercase key (see capital_i)
  4  type is narrowed to 90% of its width at most (it was 85%, 75%, then 65%); past that a region does not fit
  5  a word is hyphenated only where both parts can be said; the lobes of a joined balloon share one size
     and keep a wider margin at the cut between them (joined.py)
  6  sizes and breaks as in 5, the drawing is finer: each letter stands at its exact place, no longer at the
     nearest whole pixel, which made the spaces between small letters uneven
"""
from __future__ import annotations

import math
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

TYPESETTER_VERSION = 6

_FONT_CACHE: dict = {}
_FACES: dict = {}


def font_at(path: str, size: float) -> ImageFont.FreeTypeFont:
    """The face at a size, for drawing single glyphs and reading their boxes. Pinned to Pillow's basic layout
    so that a machine with Raqm draws what a machine without it draws."""
    key = (path, round(size, 2))
    f = _FONT_CACHE.get(key)
    if f is None:
        f = _FONT_CACHE[key] = ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)
    return f


def _x_advance(value) -> int:
    return int(getattr(value, "XAdvance", 0) or 0) if value is not None else 0


def _gpos_pair_lookups(tt) -> list:
    """The pair-positioning lookups of the face's `kern` feature, in lookup order. Each is a list of subtables:
    ("glyphs", {first: {second: units}}) or ("classes", first glyphs, class of first, class of second, table)."""
    gpos = tt["GPOS"].table
    if not getattr(gpos, "FeatureList", None) or not getattr(gpos, "LookupList", None):
        return []
    feats = gpos.FeatureList.FeatureRecord
    chosen = None
    scripts = {sr.ScriptTag: sr.Script for sr in gpos.ScriptList.ScriptRecord} if getattr(gpos, "ScriptList", None) else {}
    for tag in ("latn", "DFLT"):                      # the features a shaping engine would apply to English
        sc = scripts.get(tag)
        if sc is not None and sc.DefaultLangSys is not None:
            chosen = [i for i in sc.DefaultLangSys.FeatureIndex if feats[i].FeatureTag == "kern"]
            break
    if chosen is None:
        chosen = [i for i, fr in enumerate(feats) if fr.FeatureTag == "kern"]
    out = []
    for li in sorted({li for i in chosen for li in feats[i].Feature.LookupListIndex}):
        subs = []
        for st in gpos.LookupList.Lookup[li].SubTable:
            if getattr(st, "LookupType", None) == 9:   # an extension record wrapping the real subtable
                st = st.ExtSubTable
            if getattr(st, "LookupType", None) != 2:
                continue
            firsts = list(st.Coverage.glyphs)
            if st.Format == 1:
                table = {}
                for g1, ps in zip(firsts, st.PairSet):
                    table[g1] = {rec.SecondGlyph: _x_advance(rec.Value1) for rec in ps.PairValueRecord}
                subs.append(("glyphs", table))
            elif st.Format == 2:
                grid = [[_x_advance(c2.Value1) for c2 in c1.Class2Record] for c1 in st.Class1Record]
                subs.append(("classes", frozenset(firsts), dict(st.ClassDef1.classDefs), dict(st.ClassDef2.classDefs), grid))
        if subs:
            out.append(subs)
    return out


class Face:
    """One font file: what each character advances by and how each pair is kerned, as fractions of the size."""

    def __init__(self, path: str):
        self.path = path
        self.kerning = "none"            # "GPOS", "kern table", or "none" (see `why`)
        self.why = "the face has no pair kerning"
        self._cmap: dict = {}
        self._hmtx: dict = {}
        self._upem = 1000.0
        self._notdef = 0
        self._lookups: list = []
        self._kern_tables: list = []
        self._adv: dict = {}
        self._pair: dict = {}
        self._width: dict = {}
        self._readable = False
        try:
            self._load()
            self._readable = True
        except ImportError:
            self.why = "fontTools is not installed (pip install fonttools): widths are Pillow's and nothing is kerned"
        except Exception as e:  # noqa: BLE001  (a font fontTools cannot parse is still set, unkerned)
            self.why = f"the font's tables could not be read ({type(e).__name__}): widths are Pillow's and nothing is kerned"

    def _load(self) -> None:
        from fontTools.ttLib import TTFont
        tt = TTFont(self.path, fontNumber=0, lazy=True)
        try:
            self._upem = float(tt["head"].unitsPerEm)
            self._cmap = dict(tt.getBestCmap() or {})
            self._hmtx = dict(tt["hmtx"].metrics)
            self._notdef = self._hmtx.get(tt.getGlyphOrder()[0], (0, 0))[0]
            if "GPOS" in tt:
                self._lookups = _gpos_pair_lookups(tt)
            if self._lookups:
                self.kerning, self.why = "GPOS", ""
            elif "kern" in tt:
                # A subtable that is vertical, cross-stream or a minimum is not a pair adjustment along the line.
                old = getattr(tt["kern"], "version", 0) == 0
                self._kern_tables = [dict(t.kernTable) for t in tt["kern"].kernTables
                                     if getattr(t, "kernTable", None)
                                     and (not old or (getattr(t, "coverage", 1) & 0x07) == 0x01)]
                if self._kern_tables:
                    self.kerning, self.why = "kern table", ""
        finally:
            tt.close()

    def advance(self, ch: str) -> float:
        a = self._adv.get(ch)
        if a is None:
            if self._readable:
                g = self._cmap.get(ord(ch))
                a = (self._hmtx[g][0] if g in self._hmtx else self._notdef) / self._upem
            else:                                       # Pillow's advance at a size where rounding to a pixel is nothing
                a = font_at(self.path, 1000).getlength(ch) / 1000.0
            self._adv[ch] = a
        return a

    def kern(self, a: str, b: str) -> float:
        """What the face moves `b` by when it follows `a` (negative closes the pair up)."""
        if self.kerning == "none":
            return 0.0
        k = self._pair.get((a, b))
        if k is None:
            g1, g2 = self._cmap.get(ord(a)), self._cmap.get(ord(b))
            units = 0
            if g1 is not None and g2 is not None:
                for subs in self._lookups:              # every lookup applies; within one, the first subtable that takes the pair
                    for st in subs:
                        if st[0] == "glyphs":
                            v = st[1].get(g1, {}).get(g2)
                            if v is None:
                                continue
                            units += v
                            break
                        if g1 in st[1]:
                            c1, c2 = st[2].get(g1, 0), st[3].get(g2, 0)
                            if c1 < len(st[4]) and c2 < len(st[4][c1]):
                                units += st[4][c1][c2]
                            break
                for table in self._kern_tables:
                    units += table.get((g1, g2), 0)
            k = self._pair[(a, b)] = units / self._upem
        return k

    def units(self, text: str) -> float:
        """Width of a string at size 1, kerned. Multiply by the size."""
        w = self._width.get(text)
        if w is None:
            w, prev = 0.0, None
            for ch in text:
                w += self.advance(ch)
                if prev is not None:
                    w += self.kern(prev, ch)
                prev = ch
            self._width[text] = w
        return w

    def join(self, left: str, right: str) -> float:
        """What a space between two words adds at size 1: units(left + " " + right) - units(left) - units(right)."""
        if not left or not right:
            return self.advance(" ")
        return self.advance(" ") + self.kern(left[-1], " ") + self.kern(" ", right[0])

    def width(self, text: str, size: float, tracking: float = 0.0) -> float:
        return self.units(text) * size + tracking * max(0, len(text) - 1)

    def pen(self, text: str, size: float, tracking: float = 0.0) -> tuple[list[float], float]:
        """Where each character's origin sits along the line, and the line's width."""
        xs, x, prev = [], 0.0, None
        for ch in text:
            if prev is not None:
                x += self.kern(prev, ch) * size + tracking
            xs.append(x)
            x += self.advance(ch) * size
            prev = ch
        return xs, x


def face(path: str) -> Face:
    f = _FACES.get(path)
    if f is None:
        f = _FACES[path] = Face(path)
    return f


def describe(path: str) -> str:
    """One phrase for a report: which kerning this face is set with."""
    f = face(path)
    return f.kerning if f.kerning != "none" else f"none ({f.why})"


def _finer(size: float) -> int:
    """How many times larger a line is drawn before it is brought down to its size. FreeType sets each letter on whole pixels and rounds its stems
    to them; at the size of a page's speech that moved letters by up to a pixel and a half and left words unevenly spaced ("objec tion")."""
    return max(1, min(8, int(round(256 / max(size, 1.0)))))


def ink_box(font: ImageFont.FreeTypeFont, text: str) -> tuple[float, float, float, float]:
    """The box of a string's ink from its origin on the baseline, as `draw_run` draws it: not rounded to whole pixels, as Pillow's box at the size itself is."""
    k = _finer(font.size)
    return tuple(v / k for v in font_at(font.path, font.size * k).getbbox(text, anchor="ls"))


def draw_run(d, x: float, base: float, text: str, font: ImageFont.FreeTypeFont, fill: tuple,
             stroke_width: int = 0, stroke_fill: tuple | None = None, tracking: float = 0.0) -> float:
    """Draw one line with its left end at x on the baseline `base`; returns its width. `fill` and `stroke_fill`
    are RGB. Every outline is drawn before any letter, so a letter's outline never covers its neighbour."""
    xs, total = face(font.path).pen(text, font.size, tracking)
    if not text.strip():
        return total
    k = _finer(font.size)
    big = font_at(font.path, font.size * k)
    asc, desc = big.getmetrics()
    pad = int(font.size) + int(stroke_width) + 2                    # letters can lean out of their own width
    ox, oy = math.floor(x) - pad, math.floor(base) - asc // k - pad
    size = (int(total) + 2 * pad + 2, asc // k + desc // k + 2 * pad + 2)

    def lay(width: float, colour: tuple) -> None:
        m = Image.new("L", (size[0] * k, size[1] * k), 0)
        md = ImageDraw.Draw(m)
        for ch, cx in zip(text, xs):
            if ch.strip():
                md.text(((x + cx - ox) * k, (base - oy) * k), ch, font=big, fill=255, anchor="ls", stroke_width=width * k, stroke_fill=255)
        d.bitmap((ox, oy), m.reduce(k) if k > 1 else m, fill=colour + (255,))
    if stroke_width and stroke_fill is not None:
        lay(stroke_width, stroke_fill)
    lay(0, fill)
    return total


def kerning_used(paths) -> dict:
    """{font file name: kerning source} for a report."""
    return {os.path.basename(p): describe(p) for p in sorted(set(paths))}


# ---- the capital I --------------------------------------------------------------------------------------
#
# Comic lettering is all capitals, and a comic face has two capital I's: the one with a bar across its top and
# foot, and a plain stroke. Convention keeps the barred one for the pronoun "I", its contractions (I'M, I'LL,
# I'D, I'VE) and initials or acronyms (F.B.I.), and sets the plain stroke inside every other word. Faces made
# for lettering put the barred form on the capital key and the plain stroke on the lowercase key, so text that
# has simply been upper-cased comes out with a bar on every I. Which form a face has on which key is read off
# the glyphs' shapes, not off the face's name.

# Initialisms common in dialogue that are not also ordinary words. A series adds its own in the job's or the
# style sheet's "acronyms"; a dotted form (F.B.I., I.D.) needs no entry, since each letter then stands alone.
ACRONYMS = frozenset({"FBI", "CIA", "ID", "IQ", "ICU", "VIP", "DIY", "MRI", "HIV", "IOU"})

_I_FORM: dict = {}


def _stroke_profile(path: str, ch: str, size: int = 300) -> dict | None:
    """One glyph's ink: where it starts and how tall it is (in ems), how wide it is near the top, across the
    middle and near the foot, and whether any row between top and foot is empty (the gap under a dot)."""
    font = font_at(path, size)
    im = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(im).text((size, size * 2), ch, font=font, fill=255, anchor="ls")
    a = np.asarray(im) > 96
    rows = np.nonzero(a.any(axis=1))[0]
    if not len(rows):
        return None
    top, foot = int(rows.min()), int(rows.max())
    ext = np.zeros(foot - top + 1)
    for k, y in enumerate(range(top, foot + 1)):
        xs = np.nonzero(a[y])[0]
        if len(xs):
            ext[k] = xs.max() - xs.min() + 1
    h = len(ext)

    def band(lo: float, hi: float) -> float:
        return float(np.median(ext[int(lo * h): max(int(lo * h) + 1, int(hi * h))]))

    return {"top": (size * 2 - top) / size, "height": h / size, "head": band(0.03, 0.12), "stem": max(1.0, band(0.35, 0.65)),
            "foot": band(0.88, 0.97), "gap": bool((ext == 0).any()), "px": h}


def capital_i(path: str) -> str:
    """Which capital I the face offers:
      "lowercase key"  a barred I on the capital key and a plain stroke of the same height on the lowercase key
      "plain"          the capital I is itself a plain stroke (most sans and display faces): nothing to choose
      "crossbar only"  the capital I is barred and the face has no plain stroke to set instead"""
    form = _I_FORM.get(path)
    if form is None:
        form = "plain"
        try:
            cap, low = _stroke_profile(path, "I"), _stroke_profile(path, "i")
            barred = cap is not None and cap["head"] >= 1.5 * cap["stem"] and cap["foot"] >= 1.5 * cap["stem"]
            if barred:
                stroke = (low is not None and not low["gap"] and low["head"] <= 1.35 * low["stem"]
                          and low["foot"] <= 1.35 * low["stem"] and low["px"] >= 2.5 * low["stem"]
                          and low["height"] >= 0.9 * cap["height"] and abs(low["top"] - cap["top"]) <= 0.08)
                form = "lowercase key" if stroke else "crossbar only"
        except Exception:  # noqa: BLE001  (a face that cannot be drawn is reported elsewhere)
            form = "plain"
        _I_FORM[path] = form
    return form


_WORD = re.compile(r"[^\W_]+")


def plain_i(text: str, acronyms=ACRONYMS) -> str:
    """Upper-case text with every I that convention sets as a plain stroke written as "i" (the key that holds
    it). Left barred: the word I, with or without a contraction after it; single letters (so dotted initials);
    a stuttered I-I; and the acronyms given. I-IT'S is a stutter of IT, so both are plain."""
    out, last = [], 0
    words = list(_WORD.finditer(text))
    for k, m in enumerate(words):
        w = m.group()
        if "I" not in w:
            continue
        if w == "I":
            # the pronoun, unless it is the stuttered start of the word that follows (I-IT'S, I-I-IF)
            j, plain = k, False
            while j + 1 < len(words) and text[words[j].end(): words[j + 1].start()] == "-":
                j += 1
                if words[j].group() != "I":
                    plain = words[j].group().startswith("I") and words[j].group() not in acronyms
                    break
            if not plain:
                continue
        elif w in acronyms:
            continue
        out.append(text[last: m.start()])
        out.append(w.replace("I", "i"))
        last = m.end()
    out.append(text[last:])
    return "".join(out)


def set_caps(text: str, path: str, acronyms=ACRONYMS, plain: bool = True) -> str:
    """Text as an all-capitals region is set in this face: upper-cased, and where the face keeps a plain-stroke
    I on its lowercase key, with that I inside words. Upper-casing the result gives the plain text back."""
    text = text.upper()
    if plain and "I" in text and capital_i(path) == "lowercase key":
        return plain_i(text, acronyms)
    return text


def wants_plain_i(text: str, acronyms=ACRONYMS) -> bool:
    """Does this text hold an I that convention sets as a plain stroke?"""
    up = text.upper()
    return "I" in up and plain_i(up, acronyms) != up
