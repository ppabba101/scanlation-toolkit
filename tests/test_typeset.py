"""The typesetter's own text layout: pair kerning read from the font, the same on every machine.
Drawn pages and bundled faces only; no model, no network."""
import argparse
import json
import os
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
FONTS = os.path.join(ROOT, "skills", "manga-localize", "fonts")
sys.path.insert(0, TOOLS)
from mtlib import letter, typeface  # noqa: E402

MT = [sys.executable, os.path.join(TOOLS, "mt.py")]
NEUE = os.path.join(FONTS, "comicneue", "ComicNeue-Bold.ttf")       # pair kerning in GPOS only
CHEWY = os.path.join(FONTS, "chewy", "Chewy-Regular.ttf")           # pair kerning in the old kern table only
RELIEF = os.path.join(FONTS, "comicrelief", "ComicRelief-Bold.ttf")  # no pair kerning at all


def mt(cwd, *args):
    return subprocess.run(MT + [str(a) for a in args], cwd=cwd, capture_output=True, text=True)


def job(d, regions, size=(400, 300), **top):
    Image.new("RGB", size, "white").save(d / "page.png")
    json.dump({"defaults": {"font": "ComicNeue-Bold.ttf", "min_size": 7, "max_size": 40, "fill": "#111",
                            "line_spacing": 1.14, "margin": 5, "caps": True}, "regions": regions, **top},
              open(d / "job.json", "w"))


def letter_here(d, **kw):
    """`mt letter` in this process, so a test can watch what it asks Pillow for."""
    a = argparse.Namespace(image=str(d / "page.png"), job=str(d / "job.json"), out=str(d / "out.png"), scale=1.0,
                           only=None, dry_run=False, layer_out=None, report=None, debug=None)
    for k, v in kw.items():
        setattr(a, k, v)
    letter.cmd_letter(a)
    return json.load(open(d / "out.png.letter.json"))


def ink_columns(layer):
    al = np.array(layer)[..., 3] > 0
    xs = np.nonzero(al.any(axis=0))[0]
    return int(xs.min()), int(xs.max())


# ------------------------------------------------------------------------------------------------ kerning

def test_a_pair_is_kerned_by_what_the_font_says():
    """Without Raqm, Pillow set "LT" exactly as wide as "L" plus "T": the face's GPOS kerning was never read."""
    f = typeface.face(NEUE)
    assert f.kerning == "GPOS"
    for pair, units in (("AV", -55), ("TO", -60), ("LT", -90), ("WA", -62), ("HH", 0)):
        got = (f.units(pair) - f.units(pair[0]) - f.units(pair[1])) * 1000
        assert abs(got - units) < 1e-6, (pair, got)


def test_a_face_with_only_the_old_kern_table_is_kerned_from_it():
    from fontTools.ttLib import TTFont
    tt = TTFont(CHEWY)
    names = {g: chr(c) for c, g in tt.getBestCmap().items() if chr(c).isalpha() and c < 128}
    table = tt["kern"].kernTables[0].kernTable
    (g1, g2), units = next((k, v) for k, v in sorted(table.items()) if v and k[0] in names and k[1] in names)
    f = typeface.face(CHEWY)
    assert f.kerning == "kern table"
    assert abs(f.kern(names[g1], names[g2]) * tt["head"].unitsPerEm - units) < 1e-6


def test_a_face_with_no_kerning_says_so_and_sets_plain_advances():
    f = typeface.face(RELIEF)
    assert f.kerning == "none" and "no pair kerning" in typeface.describe(RELIEF)
    assert f.units("LT") == f.units("L") + f.units("T")


def test_a_line_is_its_words_plus_kerned_spaces_and_scales_exactly():
    """The fitter adds words up instead of measuring every line; that must be the width the line is drawn at."""
    f = typeface.face(NEUE)
    words = "WAVE TO AVA, THEN WAIT".split()
    whole = f.units(" ".join(words))
    parts = f.units(words[0]) + sum(f.join(words[i - 1], words[i]) + f.units(words[i]) for i in range(1, len(words)))
    assert abs(whole - parts) < 1e-9
    assert f.width("WAVE TO AVA", 26) == 2 * f.width("WAVE TO AVA", 13)     # whole-pixel advances did not double


def test_the_drawn_line_is_as_wide_as_it_was_measured():
    size = 200
    font = typeface.font_at(NEUE, size)
    f = typeface.face(NEUE)

    def ink(text):
        """Ink columns measured from the line's own left end (a layer is centred on its measured width)."""
        layer = letter._draw_lines([text], font, (0, 0, 0), None, size)
        left = (layer.size[0] - f.width(text, size)) / 2
        x0, x1 = ink_columns(layer)
        return x0 - left, x1 - left

    (l0, l1), (t0, t1), (p0, p1) = ink("L"), ink("T"), ink("LT")
    xs, total = f.pen("LT", size)
    assert abs(xs[1] - (f.advance("L") - 0.090) * size) < 1e-6                 # T starts 90 units early
    assert abs(total - f.width("LT", size)) < 1e-9
    assert abs(p0 - l0) <= 1 and abs(p1 - (xs[1] + t1)) <= 1, (p0, l0, p1, xs[1] + t1)   # each letter is where the pen put it
    assert f.advance("L") * size + t1 - p1 > 0.07 * size                        # visibly closer than unkerned


def test_an_outline_does_not_cover_the_letter_beside_it():
    """Letters are drawn one at a time: every outline has to go down before any letter."""
    font = typeface.font_at(NEUE, 60)
    plain = np.array(letter._draw_lines(["AVAWAY"], font, (0, 0, 0), None, 60))
    lined = np.array(letter._draw_lines(["AVAWAY"], font, (0, 0, 0), {"width": 5, "color": "#fff"}, 60))
    black = lambda a: int(((a[..., 3] == 255) & (a[..., :3].sum(axis=2) == 0)).sum())   # noqa: E731
    assert black(lined) >= 0.99 * black(plain) > 0


def test_pillow_never_lays_out_a_string(tmp_path, monkeypatch):
    """Which layout library Pillow has must not matter: the fit measures from the font file and the drawing asks
    for one glyph at a time. A machine with Raqm then sets what a machine without it sets."""
    assert typeface.font_at(NEUE, 20).layout_engine == ImageFont.Layout.BASIC
    drawn = []
    real_text, real_len = ImageDraw.ImageDraw.text, ImageFont.FreeTypeFont.getlength

    def text(self, xy, text, *a, **k):
        drawn.append(text)
        return real_text(self, xy, text, *a, **k)

    def getlength(self, text, *a, **k):
        assert len(text) <= 1, f"Pillow was asked how wide {text!r} is"
        return real_len(self, text, *a, **k)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", text)
    monkeypatch.setattr(ImageFont.FreeTypeFont, "getlength", getlength)
    job(tmp_path, [{"id": "a", "text": "Wave to Ava, then wait for the late train", "shape": {"ellipse": [20, 20, 380, 280]}},
                   {"id": "b", "text": "TOWN", "size": 30, "center": [200, 150], "tracking": 2, "stroke": {"width": 2, "color": "#fff"}}])
    rep = letter_here(tmp_path)
    assert [r["status"] for r in rep["regions"]] == ["set", "set"]
    assert drawn and all(len(t) == 1 for t in drawn), sorted(set(t for t in drawn if len(t) != 1))


def test_the_report_names_the_typesetter_version_and_the_kerning_used(tmp_path):
    job(tmp_path, [{"id": "a", "text": "LATE TRAIN", "shape": {"box": [20, 20, 380, 280]}},
                   {"id": "b", "text": "NO KERNING HERE", "font": "ComicRelief-Bold.ttf", "shape": {"box": [20, 20, 380, 280]}}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0, r.stdout + r.stderr
    ts = json.load(open(tmp_path / "out.png.letter.json"))["typesetter"]
    assert ts["version"] == typeface.TYPESETTER_VERSION >= 2
    assert ts["kerning"]["ComicNeue-Bold.ttf"] == "GPOS" and ts["kerning"]["ComicRelief-Bold.ttf"].startswith("none")
    assert f"typesetter v{typeface.TYPESETTER_VERSION}" in r.stdout and "ComicNeue-Bold.ttf GPOS" in r.stdout


def test_a_font_fonttools_cannot_read_is_still_set_and_reported_unkerned(tmp_path, monkeypatch):
    def broken(self):
        raise ValueError("bad table")
    monkeypatch.setattr(typeface.Face, "_load", broken)
    monkeypatch.setattr(typeface, "_FACES", {})
    f = typeface.face(NEUE)
    assert f.kerning == "none" and "could not be read" in f.why
    assert abs(f.units("LT") * 1000 - (513 + 524)) < 2          # Pillow's advances at a size where rounding is nothing
    job(tmp_path, [{"id": "a", "text": "LATE TRAIN", "shape": {"box": [20, 20, 380, 280]}}])
    assert letter_here(tmp_path)["regions"][0]["status"] == "set"
