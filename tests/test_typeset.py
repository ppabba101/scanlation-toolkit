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


# ------------------------------------------------------------------------------------------------ the capital I

def lettering_face(path):
    """A tiny all-capitals face built the way lettering faces are: a barred I on the capital key, a plain stroke
    on the lowercase key, every other letter one block on both keys. Made here so no licensed face is needed."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def glyph(*rects):
        pen = TTGlyphPen(None)
        for x0, y0, x1, y1 in rects:
            pen.moveTo((x0, y0)); pen.lineTo((x0, y1)); pen.lineTo((x1, y1)); pen.lineTo((x1, y0)); pen.closePath()
        return pen.glyph()

    glyphs = {".notdef": glyph((50, 0, 450, 700)), "space": glyph()}
    adv = {".notdef": (500, 50), "space": (250, 0)}
    cmap = {32: "space"}
    for ch in "ABCDEFGHJKLMNOPQRSTUVWXYZ":
        glyphs[ch], adv[ch] = glyph((60, 0, 540, 700)), (600, 60)
        cmap[ord(ch)] = cmap[ord(ch.lower())] = ch
    glyphs["I"], adv["I"] = glyph((60, 600, 540, 700), (240, 100, 360, 600), (60, 0, 540, 100)), (600, 60)
    glyphs["i"], adv["i"] = glyph((60, 0, 180, 700)), (240, 60)
    for name, ch, rect, a in (("period", ".", (60, 0, 160, 100), 220), ("quotesingle", "'", (60, 500, 140, 700), 200),
                              ("hyphen", "-", (40, 300, 260, 380), 300)):
        glyphs[name], adv[name] = glyph(rect), (a, rect[0])
        cmap[ord(ch)] = name
    cmap[ord("I")], cmap[ord("i")] = "I", "i"
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(list(glyphs))
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(adv)
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Test Lettering Caps", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    fb.save(str(path))
    return str(path)


@pytest.mark.parametrize("text, want", [
    ("I THINK IT IS", "I THiNK iT iS"),                                  # the pronoun keeps its bars; words do not
    ("I'M SURE I'D KNOW IF I'LL WIN; I'VE TRIED", "I'M SURE I'D KNOW iF I'LL WiN; I'VE TRiED"),
    ("THE F.B.I. WANTS MY I.D.", "THE F.B.I. WANTS MY I.D."),              # dotted initials: each letter stands alone
    ("THE FBI AND THE CIA", "THE FBI AND THE CIA"),                       # initialisms on the short built-in list
    ("I-I DIDN'T", "I-I DiDN'T"),                                         # a stuttered pronoun
    ("I-IT'S HIM", "i-iT'S HiM"),                                         # a stuttered IT is not the pronoun
    ("HI! I\nIN LINE", "Hi! I\niN LiNE"),
])
def test_only_the_pronoun_its_contractions_and_acronyms_keep_the_barred_i(text, want):
    assert typeface.plain_i(text) == want
    assert typeface.plain_i(text).upper() == text


def test_which_capital_i_a_face_has_is_read_off_its_glyphs(tmp_path):
    made = lettering_face(tmp_path / "caps.ttf")
    assert typeface.capital_i(made) == "lowercase key"
    assert typeface.capital_i(NEUE) == "crossbar only"                  # its lowercase i is a dotted i, not a capital stroke
    assert typeface.capital_i(os.path.join(FONTS, "bangers", "Bangers-Regular.ttf")) == "plain"
    assert typeface.capital_i(os.path.join(FONTS, "patrickhandsc", "PatrickHandSC-Regular.ttf")) == "plain"
    assert typeface.set_caps("It is I", made) == "iT iS I" and typeface.set_caps("It is I", NEUE) == "IT IS I"


def test_a_lettering_face_sets_the_plain_i_inside_words(tmp_path):
    """Upper-casing the line put the barred I in THINK, IT and IS: the best-known mark of amateur lettering."""
    made = lettering_face(tmp_path / "caps.ttf")
    f = typeface.face(made)
    size = 40

    def ink_width(**region):
        job(tmp_path, [{"id": "a", "font": made, "size": size, "center": [300, 100], **region}], size=(600, 200), **region.pop("_job", {}))
        rep = letter_here(tmp_path)
        x0, _, x1, _ = rep["regions"][0]["ink_bbox"]
        return x1 - x0 + 1, rep

    def ink_of(keyed):                  # advance to advance, less the side bearings (60 units each side)
        return f.width(keyed, size) - 0.12 * size

    got, rep = ink_width(text="Kit is I")
    assert abs(got - ink_of("KiT iS I")) <= 2, (got, ink_of("KiT iS I"), ink_of("KIT IS I"))
    assert "plain stroke inside words" in rep["typesetter"]["capital_i"]["caps.ttf"]
    got, _ = ink_width(text="Kit is I", plain_i=False)                 # the rule switched off for a region
    assert abs(got - ink_of("KIT IS I")) <= 2
    got, _ = ink_width(text="Kit is I", _job={"acronyms": ["kit"]})    # an initialism the job names keeps its bars
    assert abs(got - ink_of("KIT iS I")) <= 2
    got, _ = ink_width(text="Kit is I", caps=False)                    # not all-capitals lettering: set as typed
    assert abs(got - ink_of("Kit is I")) <= 2


def test_the_fit_is_measured_with_the_i_that_is_drawn(tmp_path):
    made = lettering_face(tmp_path / "caps.ttf")
    f = typeface.face(made)
    wide, narrow = f.width("MINIMISING", 30), f.width("MiNiMiSiNG", 30)
    box = [20, 20, 20 + int((wide + narrow) / 2) + 10, 120]             # room for the plain strokes only
    region = {"id": "a", "text": "minimising", "font": made, "shape": {"box": box}, "min_size": 30, "max_size": 30, "margin": 5,
              "lines": ["minimising"], "scale_x": 1.0}                    # one line at full width: no hyphen, no condensing
    job(tmp_path, [region], size=(600, 200))
    rep = letter_here(tmp_path)["regions"][0]
    assert rep["status"] == "set" and rep["lines"] == ["MINIMISING"], rep    # the report shows the words, not the keys
    job(tmp_path, [{**region, "plain_i": False}], size=(600, 200))
    assert letter_here(tmp_path)["regions"][0]["status"] == "overflow"


def test_a_face_with_no_plain_i_is_left_alone_and_said_once(tmp_path):
    job(tmp_path, [{"id": "a", "text": "I think it is", "shape": {"box": [20, 20, 380, 140]}},
                   {"id": "b", "text": "This is it", "shape": {"box": [20, 150, 380, 280]}}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0 and r.stdout.count("has no plain-stroke I") == 1, r.stdout + r.stderr
    got = json.load(open(tmp_path / "out.png.letter.json"))
    assert "no plain-stroke I" in got["typesetter"]["capital_i"]["ComicNeue-Bold.ttf"]
    assert " ".join(got["regions"][0]["lines"]) == "I THINK IT IS"
    job(tmp_path, [{"id": "a", "text": "I'm sure I'd know", "shape": {"box": [20, 20, 380, 140]}}])   # nothing here wants a plain I
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert "has no plain-stroke I" not in r.stdout


# ------------------------------------------------------------------------------------------------ the squeeze floor

WORD, SIZE = "INCONTROVERTIBLE", 20


def one_line_box(share, text=WORD, size=SIZE, margin=5):
    """A box that holds one line and no second one, whose usable width is `share` of the line's own width."""
    usable = int(typeface.face(NEUE).width(text, size) * share)
    return [20, 20, 20 + usable + 2 * margin, 20 + int(size * 1.5) + 2 * margin]


def one_word(d, share, text=WORD, **region):
    job(d, [{"id": "a", "text": text, "shape": {"box": one_line_box(share, text)}, "min_size": SIZE, "max_size": SIZE, **region}])
    r = mt(d, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    return json.load(open(d / "out.png.letter.json"))["regions"][0], r.stdout + r.stderr


def test_type_is_narrowed_to_ninety_percent_and_no_further(tmp_path):
    """The fitter went on to 85%, 75% and 65% width. Letterers stop at about 90%: past it the strokes thin visibly."""
    rep, out = one_word(tmp_path, 1.02)
    assert rep["status"] == "set" and rep["scale_x"] == 1.0
    rep, out = one_word(tmp_path, 0.97)
    assert rep["status"] == "set" and rep["scale_x"] == 0.95 and "[narrowed to 95% width]" in out, out
    rep, out = one_word(tmp_path, 0.92)
    assert rep["status"] == "set" and rep["scale_x"] == 0.90, out
    for share in (0.88, 0.84, 0.78, 0.70, 0.62):          # each of these used to be squeezed in
        rep, out = one_word(tmp_path, share)
        assert rep["status"] == "overflow" and "NOT LETTERED" in out, (share, out)


def test_a_line_that_does_not_fit_says_by_how_much(tmp_path):
    rep, out = one_word(tmp_path, 0.80)
    sf = rep["shortfall"]
    assert rep["status"] == "overflow"
    assert sf["min_size"] == SIZE and sf["chars"] == len(WORD) and 0.76 <= sf["width_needed"] <= 0.80, sf
    assert 0.11 <= sf["over"] <= 0.19 and sf["cut_chars"] in (2, 3) and sf["fits_at_size"] < SIZE, sf
    assert f"cut about {sf['cut_chars']} of its {len(WORD)} characters" in out and f"fits at {sf['fits_at_size']:g} px" in out, out
    assert f"\"scale_x\": {sf['width_needed']:.2f}" in out, out
    # the numbers hold: that many characters shorter it sets, at the size the report gave it sets as written
    letters = "M" * 14
    rep, _ = one_word(tmp_path, 0.75, text=letters)
    cut = rep["shortfall"]["cut_chars"]
    box = one_line_box(0.75, letters)
    job(tmp_path, [{"id": "a", "text": letters[cut:], "shape": {"box": box}, "min_size": SIZE, "max_size": SIZE},
                   {"id": "b", "text": letters[cut - 2:], "shape": {"box": box}, "min_size": SIZE, "max_size": SIZE},
                   {"id": "c", "text": letters, "shape": {"box": box}, "min_size": rep["shortfall"]["fits_at_size"], "max_size": SIZE}])
    got = {x["id"]: x for x in letter_here(tmp_path)["regions"]}
    assert got["a"]["status"] == "set" and got["a"]["scale_x"] >= 0.90, got["a"]
    assert got["b"]["status"] == "overflow"
    assert got["c"]["status"] == "set" and got["c"]["size"] == rep["shortfall"]["fits_at_size"], got["c"]


def test_a_region_may_state_a_narrower_width_itself_and_is_flagged(tmp_path):
    """The exception: a width written on the region is honoured, and the report calls it out."""
    rep, out = one_word(tmp_path, 0.80)
    width = rep["shortfall"]["width_needed"]
    rep, out = one_word(tmp_path, 0.80, scale_x=width)
    assert rep["status"] == "set" and rep["scale_x"] == width and "SQUEEZED to" in out and "floor" in out, out
    job(tmp_path, [{"id": "a", "text": WORD, "shape": {"box": one_line_box(0.80)}}], defaults={"font": "ComicNeue-Bold.ttf", "min_size": SIZE, "max_size": SIZE, "fill": "#111", "line_spacing": 1.14, "margin": 5, "scale_x": 0.7})
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert json.load(open(tmp_path / "out.png.letter.json"))["regions"][0]["status"] == "overflow", "a page-wide default must not lower the floor: " + r.stdout


def test_text_sized_from_its_source_is_not_narrowed_past_the_floor_to_gain_size(tmp_path):
    """Where the English comes out smaller than the source characters the fitter narrows it to win size back."""
    src = np.full((300, 400, 3), 255, np.uint8)
    for k in range(4):                                   # a column of four 34 px characters, as vertical Japanese sits
        src[40 + k * 44: 74 + k * 44, 183:217] = 0
    like = (src[..., 0] < 128).astype(np.uint8) * 255
    Image.fromarray(src).save(tmp_path / "source.png")
    Image.fromarray(like).save(tmp_path / "like.png")
    seen = []
    for half in (34, 40, 46, 52, 58):
        job(tmp_path, [{"id": "a", "text": "Understood. We leave at dawn.", "like": "like.png",
                        "shape": {"box": [200 - half, 20, 200 + half, 240]}}], source="source.png",
            defaults={"font": "ComicNeue-Bold.ttf", "min_size": 7, "fill": "#111", "line_spacing": 1.14, "margin": 5})
        rep = letter_here(tmp_path)["regions"][0]
        assert rep["status"] == "set" and rep["scale_x"] >= 0.90, rep
        seen.append(rep["scale_x"])
    assert min(seen) < 1.0, f"the test needs a balloon where narrowing is taken: {seen}"


# ------------------------------------------------------------------------------------------------ capacity

from mtlib import capacity  # noqa: E402

OTHER = ("Nobody told me the shop would close early today, so I walked all the way there for nothing and came "
         "back with empty hands and sore feet, which is about what I expected from this week.").split()


def shapes_page(d, size=14):
    """Four balloons of different shapes on one page, sized by the job's own max_size; one is a mask file."""
    Image.new("RGB", (700, 500), "white").save(d / "page.png")
    m = Image.new("L", (700, 500), 0)
    ImageDraw.Draw(m).ellipse([380, 260, 560, 400], fill=255)
    m.save(d / "blob.int.png")
    regions = [{"id": "wide", "shape": {"ellipse": [20, 20, 240, 130]}}, {"id": "tall", "shape": {"ellipse": [380, 20, 480, 210]}},
               {"id": "box", "shape": {"box": [20, 220, 150, 300]}}, {"id": "blob", "shape": {"mask": "blob.int.png"}}]
    doc = {"defaults": {"font": "ComicNeue-Bold.ttf", "min_size": 8, "max_size": size, "fill": "#111", "line_spacing": 1.14,
                        "margin": 5, "caps": True}, "regions": regions}
    json.dump(doc, open(d / "job.json", "w"))
    return doc


def set_with(d, doc, texts):
    """Letter the page with these texts in its regions: {id: report row}."""
    json.dump({**doc, "regions": [{**r, "text": texts[r["id"]]} for r in doc["regions"]]}, open(d / "job.json", "w"))
    return {x["id"]: x for x in letter_here(d)["regions"]}


def at_full_size(row, size):
    return row["status"] == "set" and row["size"] >= size and row["scale_x"] == 1.0 and not row["hyphenated"]


def test_a_line_within_the_stated_capacity_sets_at_that_size_and_one_over_it_does_not(tmp_path):
    doc = shapes_page(tmp_path)
    r = mt(tmp_path, "capacity", "page.png", "--job", "job.json")
    assert r.returncode == 0, r.stdout + r.stderr
    cap = {x["id"]: x for x in json.load(open(tmp_path / "capacity.json"))["regions"]}
    assert set(cap) == {"wide", "tall", "box", "blob"} and all(c["size"] == 14 and c["words"] >= 3 for c in cap.values()), cap
    for c in cap.values():
        assert c["chars"] == len(c["sample"]) and c["lines"] == len(c["line_chars"]) and c["chars_per_line"] == max(c["line_chars"])
        assert f"holds about {c['chars']} characters ({c['words']} words) in {c['lines']} line(s)" in r.stdout
    assert cap["wide"]["chars"] > cap["box"]["chars"] and cap["tall"]["chars_per_line"] < cap["wide"]["chars_per_line"]
    # the same job, lettered: what capacity said fits, fits at that size, at full width, with no word broken
    got = set_with(tmp_path, doc, {k: c["sample"] for k, c in cap.items()})
    assert all(at_full_size(got[k], 14) for k in cap), got
    assert all(len(got[k]["lines"]) <= cap[k]["lines"] for k in cap)            # the typesetter may find evener, fewer lines
    # one word more does not
    got = set_with(tmp_path, doc, {k: capacity.filler(c["words"] + 1) for k, c in cap.items()})
    assert not any(at_full_size(got[k], 14) for k in cap), got
    # Characters are a rough unit. With other words the figure held to within a tenth in the wide shapes and to
    # between 0.6 and 1.5 times in the tall one, where a single long word decides; so what is claimed for any
    # wording is only the band: half the figure fits everywhere, twice the figure nowhere.
    def other(limit, over=False):
        """Whole words of the other passage: as many as stay within `limit` characters, or the first that pass it."""
        n = 1
        while len(" ".join(OTHER[i % len(OTHER)] for i in range(n + 1))) <= limit:
            n += 1
        return " ".join(OTHER[i % len(OTHER)] for i in range(n + (1 if over else 0)))
    got = set_with(tmp_path, doc, {k: other(0.5 * c["chars"]) for k, c in cap.items()})
    assert all(at_full_size(got[k], 14) for k in cap), got
    got = set_with(tmp_path, doc, {k: other(2 * c["chars"], over=True) for k, c in cap.items()})
    assert not any(at_full_size(got[k], 14) for k in cap), got
    assert "tall" in r.stdout and r.stdout.count("narrow:") == 1 and cap["tall"]["narrow"] and not cap["wide"]["narrow"]


def test_capacity_says_what_size_a_longer_line_comes_down_to(tmp_path):
    doc = shapes_page(tmp_path)
    r = mt(tmp_path, "capacity", "page.png", "--job", "job.json", "--only", "box", "--words", "2,16,90", "--out", "cap.json")
    assert r.returncode == 0, r.stdout + r.stderr
    (box,) = json.load(open(tmp_path / "cap.json"))["regions"]
    assert 2 < box["words"] < 16, box
    short, longer, far = box["at_words"]
    assert short["size"] == 14 and 8 <= longer["size"] < 14 and far["size"] is None, box["at_words"]
    assert "90 words" in r.stdout and "do not fit at 8px" in r.stdout
    # and that is the size the typesetter gives the same line
    got = set_with(tmp_path, {**doc, "regions": [x for x in doc["regions"] if x["id"] == "box"]}, {"box": capacity.filler(16)})
    assert got["box"]["size"] == longer["size"] and got["box"]["scale_x"] == longer["width"]


def test_capacity_of_a_region_set_like_its_source_is_at_the_source_characters_size(tmp_path):
    src = np.full((420, 400, 3), 255, np.uint8)
    for k in range(5):                                   # a column of five 20 px characters
        src[60 + k * 28: 80 + k * 28, 190:210] = 0
    Image.fromarray(src).save(tmp_path / "source.png")
    Image.fromarray((src[..., 0] < 128).astype(np.uint8) * 255).save(tmp_path / "like.png")
    Image.new("RGB", (400, 420), "white").save(tmp_path / "page.png")
    doc = {"source": "source.png", "defaults": {"font": "ComicNeue-Bold.ttf", "min_size": 8, "fill": "#111", "line_spacing": 1.14, "margin": 5},
           "regions": [{"id": "a", "like": "like.png", "shape": {"ellipse": [90, 20, 310, 400]}}]}
    json.dump(doc, open(tmp_path / "job.json", "w"))
    r = mt(tmp_path, "capacity", "page.png", "--job", "job.json")
    assert r.returncode == 0, r.stdout + r.stderr
    (cap,) = json.load(open(tmp_path / "capacity.json"))["regions"]
    assert "source lettering" in cap["size_from"] and 18 <= cap["size"] <= 26 and cap["words"] >= 2, cap
    got = set_with(tmp_path, doc, {"a": cap["sample"]})["a"]
    assert got["status"] == "set" and got["size"] >= cap["size"] and got["scale_x"] == 1.0, (got, cap)
    got = set_with(tmp_path, doc, {"a": capacity.filler(cap["words"] * 3)})["a"]
    assert got["status"] != "set" or got["size"] < cap["size"], (got, cap)


def test_capacity_from_bare_interior_masks_before_there_is_a_job(tmp_path):
    shapes_page(tmp_path)
    os.remove(tmp_path / "job.json")
    r = mt(tmp_path, "capacity", "page.png", "--mask", "blob.int.png", "--font", "ComicNeue-Bold.ttf", "--size", 12)
    assert r.returncode == 0, r.stdout + r.stderr
    (row,) = json.load(open(tmp_path / "capacity.json"))["regions"]
    assert row["id"] == "blob" and row["size"] == 12 and row["size_from"] == "--size" and row["font"] == "ComicNeue-Bold.ttf" and row["words"] > 5
    assert "rough unit" in r.stdout and "never cut meaning" in r.stdout


def test_capacity_marks_a_line_already_written_that_is_over(tmp_path):
    doc = shapes_page(tmp_path)
    doc["regions"][2]["text"] = " ".join(OTHER)
    doc["regions"][0]["text"] = "Fine."
    json.dump(doc, open(tmp_path / "job.json", "w"))
    r = mt(tmp_path, "capacity", "page.png", "--job", "job.json")
    cap = {x["id"]: x for x in json.load(open(tmp_path / "capacity.json"))["regions"]}
    assert cap["box"]["text_over"] == len(" ".join(OTHER)) - cap["box"]["chars"] > 0 and cap["wide"]["text_over"] == 0
    assert "over at this size" in r.stdout and "text_over" not in cap["tall"]


def test_capacity_fails_with_the_fix_when_it_has_nothing_to_measure(tmp_path):
    Image.new("RGB", (300, 200), "white").save(tmp_path / "page.png")
    r = mt(tmp_path, "capacity", "page.png")
    assert r.returncode != 0 and "--job" in r.stderr + r.stdout and "--mask" in r.stderr + r.stdout
    json.dump({"regions": [{"id": "s1", "text": "BAM", "size": 30, "center": [100, 100]}]}, open(tmp_path / "job.json", "w"))
    r = mt(tmp_path, "capacity", "page.png", "--job", "job.json")
    assert r.returncode != 0 and "\"shape\"" in r.stderr + r.stdout
    r = mt(tmp_path, "capacity", "page.png", "--job", "nope.json")
    assert r.returncode != 0 and "nope.json" in r.stderr + r.stdout
    r = mt(tmp_path, "capacity", "page.png", "--mask", "page.png", "--words", "a,b")
    assert r.returncode != 0 and "--words 12,20" in r.stderr + r.stdout


def test_capacity_help_gives_an_example_and_says_what_the_number_is_for(tmp_path):
    r = mt(tmp_path, "capacity", "--help")
    assert r.returncode == 0 and "mt capacity work/clean.png --job job.json" in r.stdout
    flat = " ".join(r.stdout.split())
    assert "Characters are a rough unit" in flat and "Meaning is never cut" in flat and "choosing between two wordings" in flat


# ------------------------------------------------------------------------------------------------ style sheets

def styled_page(d):
    """A chapter folder with its style sheet, and one page folder under it whose job names styles from it."""
    import hashlib
    page = d / "ch1" / "p001"
    page.mkdir(parents=True)
    sheet = {"styles": {"raised-voice": {"font": "ComicNeue-BoldItalic.ttf", "max_size": 30},
                        "speech": {"font": "ComicNeue-Regular.ttf", "max_size": 16}}}
    (d / "ch1" / "styles.json").write_text(json.dumps(sheet))
    job(page, [{"id": "a", "text": "Get back here", "style": "raised-voice", "shape": {"box": [20, 20, 380, 140]}},
               {"id": "b", "text": "All right", "style": "speech", "shape": {"box": [20, 150, 380, 280]}}])
    return page, hashlib.sha256((d / "ch1" / "styles.json").read_bytes()).hexdigest()


def test_a_style_the_typesetter_cannot_find_is_an_error_not_a_default_face(tmp_path):
    """A page copied out of its chapter folder left styles.json behind, and the identical job was set in the
    default face at other sizes, with no warning and exit 0."""
    import shutil
    page, digest = styled_page(tmp_path)
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.load(open(page / "out.png.letter.json"))
    assert [x["font"] for x in got["regions"]] == ["ComicNeue-BoldItalic.ttf", "ComicNeue-Regular.ttf"]
    # which sheet, and which version of it: a file name, which of the two places, and a digest; never a path
    assert got["style_sheets"] == [{"file": "styles.json", "where": "one folder up", "sha256": digest}]
    assert f"style sheet: styles.json (one folder up, sha256 {digest[:12]})" in r.stdout
    assert str(tmp_path) not in json.dumps(got["style_sheets"]) and ".." not in json.dumps(got["style_sheets"])
    # the same page folder somewhere its sheet is not
    copy = tmp_path / "elsewhere" / "p001"
    shutil.copytree(page, copy, ignore=shutil.ignore_patterns("out.png*"))
    r = mt(copy, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode != 0 and not (copy / "out.png").exists() and not (copy / "out.png.letter.json").exists(), r.stdout + r.stderr
    for said in ("'raised-voice'", "'speech'", "regions a, b", "no such file", "Nothing was set",
                 str(copy / "styles.json"), str(tmp_path / "elsewhere" / "styles.json"), "one folder above"):
        assert said in r.stderr, (said, r.stderr)
    r = mt(copy, "capacity", "page.png", "--job", "job.json")                 # and capacity would promise the wrong room
    assert r.returncode != 0 and "'raised-voice'" in r.stderr and not (copy / "capacity.json").exists()
    # a region that is not being set does not stop the page
    r = mt(copy, "letter", "page.png", "--job", "job.json", "--out", "out.png", "--only", "none-of-them")
    assert r.returncode == 0, r.stderr
    shutil.copy(tmp_path / "ch1" / "styles.json", copy / "styles.json")       # the sheet beside the job is found as well
    r = mt(copy, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0 and json.load(open(copy / "out.png.letter.json"))["style_sheets"] == [{"file": "styles.json", "where": "beside the job", "sha256": digest}]


def test_a_style_sheet_named_with_styles_is_read_first_and_recorded(tmp_path):
    """A sheet that is neither beside the job nor one folder up (a review root's) can be named with --styles; its
    styles win over the usual places, and the report still says which sheet was read."""
    import hashlib
    page, digest = styled_page(tmp_path)
    far = tmp_path / "styles.json"                       # two folders up: not where letter looks on its own
    far.write_text(json.dumps({"styles": {"raised-voice": {"font": "ComicNeue-Regular.ttf", "max_size": 30},
                                          "whisper": {"font": "ComicNeue-Italic.ttf", "max_size": 12}}}))
    doc = json.load(open(page / "job.json"))
    doc["regions"][1]["style"] = "whisper"
    json.dump(doc, open(page / "job.json", "w"))
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode != 0 and "'whisper'" in r.stderr and "--styles" in r.stderr, r.stderr
    r = mt(page, "capacity", "page.png", "--job", "job.json")
    assert r.returncode != 0 and "'whisper'" in r.stderr
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png", "--styles", far)
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.load(open(page / "out.png.letter.json"))
    assert [x["font"] for x in got["regions"]] == ["ComicNeue-Regular.ttf", "ComicNeue-Italic.ttf"], "the named sheet wins"
    assert got["style_sheets"] == [{"file": "styles.json", "where": "given with --styles", "sha256": hashlib.sha256(far.read_bytes()).hexdigest()},
                                   {"file": "styles.json", "where": "one folder up", "sha256": digest}]
    r = mt(page, "capacity", "page.png", "--job", "job.json", "--styles", far)
    assert r.returncode == 0 and (page / "capacity.json").exists(), r.stdout + r.stderr
    # the usual sheet named with --styles is read once, and keeps its place in the record
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png", "--styles", tmp_path / "ch1" / "styles.json", "--only", "a")
    assert r.returncode == 0 and json.load(open(page / "out.png.letter.json"))["style_sheets"] == [
        {"file": "styles.json", "where": "one folder up", "sha256": digest}], r.stderr
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png", "--styles", tmp_path / "nowhere.json")
    assert r.returncode != 0 and "no style sheet at" in r.stderr and "--styles" in r.stderr
    (tmp_path / "bad.json").write_text("{not json")
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png", "--styles", tmp_path / "bad.json")
    assert r.returncode != 0 and "could not be read" in r.stderr


def test_a_style_sheet_that_cannot_be_read_is_named_and_one_in_the_job_needs_no_file(tmp_path):
    page, _ = styled_page(tmp_path)
    (tmp_path / "ch1" / "styles.json").write_text("{not json")
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode != 0 and "could NOT be read" in r.stderr and str(tmp_path / "ch1" / "styles.json") in r.stderr, r.stderr
    os.remove(tmp_path / "ch1" / "styles.json")
    doc = json.load(open(page / "job.json"))
    doc["styles"] = {"raised-voice": {"font": "ComicNeue-BoldItalic.ttf"}, "speech": {}}
    doc["regions"].append({"id": "c", "text": "", "style": "never-written", "shape": {"box": [20, 20, 380, 140]}})   # nothing to set
    json.dump(doc, open(page / "job.json", "w"))
    r = mt(page, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0, r.stderr
    got = json.load(open(page / "out.png.letter.json"))
    assert got["style_sheets"] == [] and got["regions"][0]["font"] == "ComicNeue-BoldItalic.ttf"


# ------------------------------------------------------------------------------------------------ hyphenation

def test_a_word_is_broken_only_where_both_parts_can_be_said():
    """A real page came back with BAT- / TLEFIELD: a doubled consonant was split wherever it stood. No English
    syllable begins TL, so that is not a break; the word breaks at BATTLE-FIELD or not at all."""
    from mtlib import letter
    def breaks(w):
        return [w[:i] + "-" + w[i:] for i in letter.hyphen_points(w)]
    assert breaks("BATTLEFIELD") == ["BATTLE-FIELD"] and breaks("battlefields") == ["battle-fields"]
    for w, never in (("SETTLEMENT", "SET-TLEMENT"), ("BOTTLENECK", "BOT-TLENECK"), ("MIDDLEMAN", "MID-DLEMAN"), ("PUZZLEMENT", "PUZ-ZLEMENT"),
                     ("LITTLEST", "LIT-TLEST"), ("LITTLEST", "LITTL-EST"), ("WRESTLING", "WRESTL-ING"), ("SOMETHING", "SOMETH-ING"),
                     ("EVERYTHING", "EVERYTH-ING"), ("STEPPING", "STEPP-ING"), ("IMPOSSIBLE", "IMPOSS-IBLE"), ("DANGEROUS", "DANGE-ROUS"),
                     ("DIFFERENT", "DIFFE-RENT"), ("ANSWERED", "ANSWE-RED"), ("LAUGHING", "LAU-GHING"), ("PASSING", "PAS-SING"),
                     ("KNUCKLES", "KNUC-KLES"), ("PLAYGROUND", "PLAYG-ROUND")):
        assert never not in breaks(w), (w, breaks(w))
    for w, first in (("SETTLEMENT", "SETTLE-MENT"), ("STEPPING", "STEP-PING"), ("SOMETHING", "SOME-THING"), ("TROUBLE", "TROU-BLE"),
                     ("CASTLES", "CAS-TLES"), ("PASSING", "PASS-ING"), ("FALLING", "FALL-ING"), ("SWORDSMEN", "SWORDS-MEN"),
                     ("IMPOSSIBLE", "IMPOS-SIBLE"), ("TOMORROW", "TOMOR-ROW"), ("UNDERSTOOD", "UNDER-STOOD"), ("PLAYGROUND", "PLAY-GROUND")):
        assert breaks(w)[:1] == [first], (w, breaks(w))             # the breaks that were right are still offered first
    onsets = letter._ONSETS
    for w in ("BATTLEFIELD INCONTROVERTIBLE UNBELIEVABLE GENTLEMEN COUNTRYSIDE EXPLANATION SURRENDER COMMANDER DISAPPEARED "
              "HAPPENED SUDDENLY WONDERFUL TERRIBLE MOUNTAIN STRANGER HAMBURGER RIDICULOUS ABSOLUTELY BEAUTIFUL REMEMBER").split():
        for i in letter.hyphen_points(w):
            head = w[i:]
            k = next(n for n, ch in enumerate(head) if ch in "AEIOU" or (ch == "Y" and n))
            assert not head[:k] or head[:k] in onsets, (w, w[:i] + "-" + w[i:])


def test_the_page_is_never_set_with_a_break_no_one_would_say(tmp_path):
    """The word in a balloon too narrow for it whole: set as BATTLE- / FIELD, and reported as hyphenated."""
    Image.new("RGB", (300, 400), "white").save(tmp_path / "page.png")
    job(tmp_path, [{"id": "a", "text": "The battlefield", "font": "ComicNeue-Bold.ttf", "max_size": 30, "min_size": 26,
                    "shape": {"box": [20, 20, 170, 220]}}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0, r.stdout + r.stderr
    row = json.load(open(tmp_path / "out.png.letter.json"))["regions"][0]
    assert row["status"] == "set" and row["hyphenated"], row
    assert "BATTLE-" in row["lines"] and "FIELD" in row["lines"] and not any(x.startswith("TLE") for x in row["lines"]), row["lines"]


def test_the_letters_layer_is_written_into_a_folder_that_does_not_exist_yet(tmp_path):
    """`--layer-out work/letters.png` with no work/ folder crashed after the page had been written."""
    job(tmp_path, [{"id": "a", "text": "All right", "font": "ComicNeue-Bold.ttf", "shape": {"box": [20, 20, 380, 140]}}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out/final.png", "--layer-out", "work/deep/letters.png",
           "--report", "reports/r.json", "--debug", "dbg/d.png")
    assert r.returncode == 0, r.stdout + r.stderr
    for made in ("out/final.png", "work/deep/letters.png", "reports/r.json", "dbg/d.png"):
        assert (tmp_path / made).exists(), made
    assert Image.open(tmp_path / "work/deep/letters.png").mode == "RGBA"


# ------------------------------------------------------------------------------------------------ undersized

def tall_space(d, w, h, glyph, text, n=None, **more):
    """A tall narrow space w x h whose source lettering was one column of `glyph` px characters; the English is
    lettered into it. Returns (what letter printed, the region's row of the report)."""
    W, H = w + 120, h + 80
    src = np.full((H, W, 3), 255, np.uint8)
    x0 = (W - glyph) // 2
    for i in range(n or max(1, int((h - 20) // (glyph * 1.25)))):
        y = 50 + int(i * glyph * 1.25)
        src[y:y + glyph, x0:x0 + glyph] = 0
    Image.fromarray(src).save(d / "source.png")
    Image.fromarray(((src[..., 0] < 128) * 255).astype(np.uint8)).save(d / "glyph.png")
    Image.new("RGB", (W, H), "white").save(d / "clean.png")
    json.dump({"source": "source.png", "defaults": {"font": "ComicNeue-Bold.ttf", "min_size": 7, "margin": 5},
               "regions": [{"id": "n", "text": text, "like": "glyph.png", "font": "ComicNeue-Bold.ttf",     # named: `like` alone picks
                           "shape": {"box": [60, 40, 60 + w, 40 + h]}, **more}]},                  # a face by role, which differs by machine
              open(d / "job.json", "w"))
    r = mt(d, "letter", "clean.png", "--job", "job.json", "--out", "final.png")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout, json.load(open(d / "final.png.letter.json"))["regions"][0]


@pytest.mark.parametrize("w, h, glyph", [(152, 517, 76), (163, 663, 104)])
def test_a_line_as_large_as_its_space_allows_is_not_called_undersized(tmp_path, w, h, glyph):
    """Three short words in a tall narrow balloon, each already alone on its line, came out at about half the
    size of the source characters and were marked UNDERSIZED, do not deliver. Nothing sets them larger: no word
    is long enough to break. An agent told the page is not finished can only thrash, or reword away from the
    meaning. The size against the source is still recorded; the verdict is kept for when there is a remedy."""
    out, row = tall_space(tmp_path, w, h, glyph, "Stop right there!")
    assert row["lines"] == ["STOP", "RIGHT", "THERE!"] and row["size"] < 0.65 * glyph and row["scale_x"] == 0.9, row
    assert row["small_for_source"] is True and row["undersized"] is False and row["remedy"] is None
    assert "UNDERSIZED" not in out and "Do NOT" not in out, out
    assert "small for its source" in out and "as large as this space" in out, out
    assert row["src_glyph"] >= glyph - 3 and row["shape_wh"] == [w + 1, h + 1]      # the old figures, as fields (enlarged for a face
                                                                                     # whose capitals are short for their size)
    # the same three lines given by hand are the same case: the typesetter's own breaks are no larger
    out2, row2 = tall_space(tmp_path, w, h, glyph, "Stop right there!", lines=["Stop", "right", "there!"])
    assert row2["size"] == row["size"] and row2["undersized"] is False and "UNDERSIZED" not in out2


def test_undersized_is_said_only_with_the_setting_that_is_larger(tmp_path):
    """A nine-letter name forced onto one line of a 128 px space whose source characters were 42 px: breaking
    it once is clearly larger, so this is the real case, and the warning names the break and its size."""
    out, one = tall_space(tmp_path, 128, 330, 42, "TAKAHASHI", lines=["TAKAHASHI"])
    assert one["undersized"] is True and one["small_for_source"] is True
    fix = one["remedy"]
    assert fix["lines"] == ["TAKA-", "HASHI"] and fix["hyphenated"] and fix["size"] >= 1.12 * one["size"], fix
    assert "UNDERSIZED" in out and f"breaking it once as TAKA- / HASHI sets at {fix['size']:g}px" in out, out
    # The remedy itself, unsqueezed and with a wide margin, lands a hair under the old line (0.65 of the source
    # size): it is as large as the space allows, so it is not undersized, and the warning that sent the agent here
    # is gone. (On a real page: 27.0 px against 27.3.)
    out, two = tall_space(tmp_path, 128, 330, 42, "TAKAHASHI", lines=["TAKA-", "HASHI"], scale_x=1, margin=15)
    assert two["scale_x"] == 1.0 and 0.62 * two["src_glyph"] < two["size"] < 0.65 * two["src_glyph"], two
    assert two["small_for_source"] is True and two["undersized"] is False and "UNDERSIZED" not in out
    # left to the typesetter, the name is broken the same way with no "lines" at all
    out, free = tall_space(tmp_path, 128, 330, 42, "TAKAHASHI")
    assert free["lines"] == ["TAKA-", "HASHI"] and free["undersized"] is False and "UNDERSIZED" not in out
    # breaks given by hand that waste the space are undersized too, and the larger breaks are named
    out, bad = tall_space(tmp_path, 152, 517, 76, "Stop right there!", lines=["Stop right there!"])
    assert bad["undersized"] is True and bad["remedy"]["lines"] == ["STOP", "RIGHT", "THERE!"] and not bad["remedy"]["hyphenated"]
    assert "set as STOP / RIGHT / THERE!, it sets at" in out, out


def test_the_report_states_the_width_the_pitch_and_the_ink_as_fields(tmp_path):
    """The runner and lint read the horizontal scale out of the words "condensed to N% width". It is a field,
    `scale_x`, with the line pitch and the box of the drawn ink beside it."""
    _, row = tall_space(tmp_path, 128, 330, 42, "TAKAHASHI", lines=["TAKA-", "HASHI"], scale_x=0.75)
    assert row["scale_x"] == 0.75 and "sx" not in row and "squeeze" not in row
    assert row["line_pitch"] == pytest.approx(row["size"] * 1.12, abs=0.6)
    x0, y0, x1, y1 = row["ink_bbox"]
    out = np.array(Image.open(tmp_path / "final.png").convert("L")) < 128
    ys, xs = np.nonzero(out)
    assert abs(xs.min() - x0) <= 1 and abs(xs.max() + 1 - x1) <= 1 and abs(ys.min() - y0) <= 1 and abs(ys.max() + 1 - y1) <= 1
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rig"))
    from mtlib import lintlayout
    assert lintlayout.squeeze_of({"scale_x": 0.75, "like": "condensed to 99% width"}, {}) == 0.75      # the field, not the words
    assert lintlayout.squeeze_of({"like": "condensed to 85% width"}, {}) == 0.85                       # a report from before the field
