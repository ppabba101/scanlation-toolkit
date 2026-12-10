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

TYPESETTER_VERSION is written into every letter report. It goes up whenever sizes or breaks can change for a
job that has not changed:
  1  Pillow's own layout: no GPOS kerning without Raqm, whole-pixel advances
  2  this module: the face's pair kerning, exact advances, identical with or without Raqm
"""
from __future__ import annotations

import os

from PIL import ImageFont

TYPESETTER_VERSION = 2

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


def draw_run(d, x: float, base: float, text: str, font: ImageFont.FreeTypeFont, fill: tuple,
             stroke_width: int = 0, stroke_fill: tuple | None = None, tracking: float = 0.0) -> float:
    """Draw one line with its left end at x on the baseline `base`; returns its width. `fill` and `stroke_fill`
    are RGB. Every outline is drawn before any letter, so a letter's outline never covers its neighbour."""
    xs, total = face(font.path).pen(text, font.size, tracking)
    if stroke_width and stroke_fill is not None:
        for ch, cx in zip(text, xs):
            if ch.strip():
                d.text((x + cx, base), ch, font=font, fill=stroke_fill + (255,), anchor="ls",
                       stroke_width=stroke_width, stroke_fill=stroke_fill + (255,))
    for ch, cx in zip(text, xs):
        if ch.strip():
            d.text((x + cx, base), ch, font=font, fill=fill + (255,), anchor="ls")
    return total


def kerning_used(paths) -> dict:
    """{font file name: kerning source} for a report."""
    return {os.path.basename(p): describe(p) for p in sorted(set(paths))}
