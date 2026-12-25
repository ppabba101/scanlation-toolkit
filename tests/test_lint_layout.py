"""`mt lint --page`: the finished lettering measured from the typesetter's report and the page. Drawn pages lettered
by the real typesetter in a bundled face; no model, no network."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import lintlayout  # noqa: E402

MT = [sys.executable, os.path.join(TOOLS, "mt.py")]
FACE = "ComicNeue-Bold.ttf"                       # a bundled face by file name: a role would resolve to this machine's fonts
BALLOONS = {"b1": (60, 60, 340, 240), "b2": (360, 80, 640, 300), "b3": (80, 400, 300, 760), "b4": (360, 420, 640, 640)}


def mt(cwd, *args):
    return subprocess.run(MT + [str(a) for a in args], cwd=cwd, capture_output=True, text=True)


def shape(i):
    return {"mask": f"masks/b{i}.int.png"}


def page(d, regions, balloons=BALLOONS, scale=None, out="final.png", **job):
    """A white page of drawn balloons, each with its interior mask, lettered by `mt letter` with a layer."""
    os.makedirs(d / "masks", exist_ok=True)
    os.makedirs(d / "work", exist_ok=True)
    size = (700, 900)
    img = Image.new("RGB", size, (255, 255, 255))
    g = ImageDraw.Draw(img)
    for rid, b in balloons.items():
        g.ellipse(b, fill=(255, 255, 255), outline=(0, 0, 0), width=4)
        m = Image.new("L", size, 0)
        ImageDraw.Draw(m).ellipse((b[0] + 6, b[1] + 6, b[2] - 6, b[3] - 6), fill=255)
        m.save(d / "masks" / f"{rid}.int.png")
    img.save(d / "source.png")
    (d / "job.json").write_text(json.dumps({"source": "source.png", "defaults": {"font": FACE, "min_size": 10, "max_size": 30},
                                           "regions": regions, **job}))
    r = mt(d, "letter", "source.png", "--job", "job.json", "--out", out, "--layer-out", "work/letters.png", *(["--scale", scale] if scale else []))
    assert r.returncode == 0, r.stdout + r.stderr
    return d


def lint(d, *args, page_name="final.png"):
    r = mt(d, "lint", "job.json", "--page", page_name, "--no-spell", "--json", "work/lint.json", *args)
    got = json.load(open(d / "work" / "lint.json")) if os.path.exists(d / "work" / "lint.json") else None
    return r, [f for f in (got or {}).get("findings", [])]


CLEAN = [{"id": "b1", "text": "HELLO THERE, HOW ARE YOU TODAY?", "shape": shape(1)},
         {"id": "b2", "text": "I AM QUITE WELL, THANK YOU. JUST PASSING BY.", "shape": shape(2)},
         {"id": "b3", "text": "A FINE DAY, JUDGE.", "shape": shape(3)},
         {"id": "b4", "text": "QUITE SO; (I THINK).", "shape": shape(4)}]


def test_a_cleanly_lettered_page_has_no_findings(tmp_path):
    r, got = lint(page(tmp_path, CLEAN))
    assert r.returncode == 0 and got == [] and "4 set block(s) measured on letters.png" in r.stdout and "clean" in r.stdout, r.stdout + r.stderr


def test_the_same_page_at_twice_the_size_and_a_block_on_a_slant_are_clean_too(tmp_path):
    regions = CLEAN[:3] + [{**CLEAN[3], "rotate": 12}]
    r, got = lint(page(tmp_path, regions, scale=2, out="final@2x.png"), page_name="final@2x.png")
    assert r.returncode == 0 and got == [], r.stdout + r.stderr


def test_line_boxes_follow_the_drawn_ink_where_the_report_records_it(tmp_path):
    """Lines were placed from Pillow's advances, which leave out the face's pair kerning the typesetter draws with:
    on a kerned face each box was several px wider than the ink. A report with "ink_bbox" and "line_pitch" now
    places them as drawn; an older report without them is still measured the old way."""
    d = page(tmp_path, [{"id": "b1", "text": "WAVY TOYS AVATAR WAVY TOYS", "shape": shape(1)}])
    rep = json.load(open(d / "final.png.letter.json"))
    row = rep["regions"][0]
    assert len(row["lines"]) > 1 and row["line_pitch"] and row["ink_bbox"]
    job = json.load(open(d / "job.json"))

    def extent(report):
        b = lintlayout.blocks(report, job, str(d))[0]
        pts = np.concatenate(b["polys"])
        return [pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()], b
    (x0, y0, x1, y1), b = extent(rep)
    ink = row["ink_bbox"]
    assert abs(x0 - ink[0]) <= 2 and abs(x1 - ink[2]) <= 2 and abs(y0 - ink[1]) <= 2, ((x0, y0, x1, y1), ink)
    assert b["pitch"] == row["line_pitch"]
    old = json.loads(json.dumps(rep))
    for k in ("ink_bbox", "line_pitch"):
        old["regions"][0].pop(k)
    (ox0, _, ox1, _), _ = extent(old)
    assert (x0 - ox0) + (ox1 - x1) >= 6, "the old measurement is kept for an older report, and it is wider than the ink"
    r, got = lint(d)
    assert r.returncode == 0 and got == [], r.stdout


def test_two_blocks_that_lie_on_each_other_are_reported_with_the_place(tmp_path):
    regions = [{"id": "b1", "text": "HELLO THERE, HOW ARE YOU?", "shape": shape(1)}, {"id": "b2", "text": "I AM QUITE WELL.", "shape": shape(1)},
               {"id": "b3", "text": "FINE DAY.", "shape": shape(3)}]
    r, got = lint(page(tmp_path, regions))
    # (b2 also stands outside the balloon the page has under its own name: a finding of its own)
    f, = [f for f in got if f["code"] == "text-overlap"]
    assert r.returncode == 1 and (f["region"], f["level"]) == ("b1", "error"), r.stdout
    x0, y0, x1, y1 = f["box"]
    assert f["measure"]["other"] == "b2" and f["measure"]["px"] > 200 and 60 < x0 < x1 < 340 and 60 < y0 < y1 < 240
    assert "text-overlap" in r.stdout and "b2" in r.stdout


def test_a_sound_effect_set_in_type_may_lie_over_dialogue(tmp_path):
    regions = [CLEAN[0], {"id": "s1", "text": "WHAM", "mode": "place", "size": 60, "center": [200, 150], "font": "Bangers-Regular.ttf"},
               {"id": "s2", "text": "KRAK", "shape": shape(1), "font": "sfx", "fonts": {}}]
    r, got = lint(page(tmp_path, regions, fonts={"sfx": "Bangers-Regular.ttf"}))
    assert r.returncode == 0 and got == [], r.stdout + r.stderr


def test_lettering_that_passes_its_balloons_outline_is_reported(tmp_path):
    """The job fits the line to a box wider than the balloon; the interior mask under masks/ is the balloon."""
    regions = [{"id": "b1", "text": "THIS LINE IS FAR TOO LONG FOR THE BALLOON IT SITS IN", "shape": {"box": [0, 70, 390, 230]}}, CLEAN[1]]
    r, got = lint(page(tmp_path, regions))
    assert r.returncode == 1 and [(f["code"], f["region"]) for f in got] == [("crosses-outline", "b1")], r.stdout
    assert got[0]["measure"]["outside_px"] > 50 and got[0]["measure"]["clearance"] == 0 and "outside" in got[0]["reason"]


def test_lettering_that_only_comes_up_to_the_outline_is_reported_with_its_distance(tmp_path):
    d = page(tmp_path, CLEAN[:2])
    with Image.open(d / "work" / "letters.png") as im:
        ink = np.array(im)[..., 3] > 100
    ink[:, 350:] = False                                            # b1's lettering
    near = cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8))          # a balloon whose edge is one pixel from every letter
    Image.fromarray(cv2.dilate(near, np.ones((41, 1), np.uint8)) * 255).save(d / "masks" / "b1.int.png")
    r, got = lint(d)
    assert [(f["code"], f["region"]) for f in got] == [("crosses-outline", "b1")], r.stdout
    assert got[0]["measure"]["outside_px"] == 0 and 0 < got[0]["measure"]["clearance"] < 2 and "within" in got[0]["reason"]


def test_squeezed_lettering_is_reported_below_ninety_percent_and_not_at_it(tmp_path):
    regions = [{**CLEAN[0], "scale_x": 0.8}, {**CLEAN[1], "scale_x": 0.9}, CLEAN[2]]
    r, got = lint(page(tmp_path, regions))
    assert r.returncode == 1 and [(f["code"], f["region"], f["measure"]["scale"]) for f in got] == [("squeezed", "b1", 0.8)], r.stdout
    assert "80%" in got[0]["reason"] and "text_short" in got[0]["reason"]


def test_the_squeeze_is_read_from_the_report_however_it_is_stated():
    assert lintlayout.squeeze_of({"mode": "fit", "like": "source characters 21px, weight 2, condensed to 85% width"}, {}) == 0.85
    assert lintlayout.squeeze_of({"mode": "fit", "sx": 0.92, "like": "condensed to 85% width"}, {}) == 0.92, "a stated field wins over the words"
    assert lintlayout.squeeze_of({"mode": "fit", "like": ""}, {"scale_x": 0.7}) == 0.7
    assert lintlayout.squeeze_of({"mode": "fit"}, {}) == 1.0


def test_lines_set_too_close_are_reported_from_the_pixels_not_the_job(tmp_path):
    regions = [{**CLEAN[0], "line_spacing": 0.82}, CLEAN[1]]
    d = page(tmp_path, regions)
    r, got = lint(d)
    assert r.returncode == 1 and [(f["code"], f["region"]) for f in got] == [("tight-leading", "b1")], r.stdout
    m = got[0]["measure"]
    assert m["measured"] and 0.15 < m["leading"] < 0.25 and abs(m["pitch"] - 0.82 * 30) <= 1.0
    # the job is edited after the page was lettered: the page still has the tight lines, and that is what is measured
    job = json.load(open(d / "job.json"))
    del job["regions"][0]["line_spacing"]
    (d / "job.json").write_text(json.dumps(job))
    r, got = lint(d)
    assert [(f["code"], f["region"]) for f in got] == [("tight-leading", "b1")] and abs(got[0]["measure"]["pitch"] - 0.82 * 30) <= 1.0


def test_dialogue_set_at_very_different_sizes_on_one_page_is_one_question_listing_every_block(tmp_path):
    small = dict(BALLOONS, b4=(420, 480, 560, 560))
    regions = CLEAN[:3] + [{"id": "b4", "text": "WHAT A VERY LONG THING TO SAY IN A SMALL BALLOON", "shape": shape(4)}]
    r, got = lint(page(tmp_path, regions, balloons=small))
    assert r.returncode == 0, "a question does not fail the page"
    assert [(f["code"], f["region"], f["level"]) for f in got] == [("size-spread", "b4", "question")], r.stdout
    assert got[0]["measure"]["ratio"] > 1.5 and set(got[0]["measure"]["sizes"]) == {"b1", "b2", "b3", "b4"}
    assert all(f"b{i} " in got[0]["reason"] for i in (1, 2, 3, 4))


def test_dark_lettering_on_a_dark_ground_is_a_question_and_lettering_over_screentone_is_not(tmp_path):
    """What the drawn grounds showed: the measure separates type on a ground of its own colour from type on white,
    and says little over dot tone, so the limit is set below the tones."""
    os.makedirs(tmp_path / "work")
    img = np.full((900, 700), 255, np.uint8)
    cells = {"white": (30, 30), "tone": (30, 250), "black": (30, 470), "halo": (30, 690), "burst": (370, 30), "grey": (370, 250)}
    for name, (x, y) in cells.items():
        if name in ("black", "halo", "burst"):
            img[y:y + 200, x:x + 300] = 0
        if name == "grey":
            img[y:y + 200, x:x + 300] = 0x33
        if name == "tone":
            for yy in range(y, y + 200, 6):
                for xx in range(x + (3 if (yy // 6) % 2 else 0), x + 300, 6):
                    cv2.circle(img, (xx, yy), 2, 0, -1, cv2.LINE_AA)                     # about a 50% dot tone
    Image.fromarray(img).save(tmp_path / "source.png")
    regions = [{"id": n, "text": "THE QUIET ASIDE GOES HERE", "shape": {"box": [x + 20, y + 20, x + 280, y + 180]}} for n, (x, y) in cells.items()]
    regions[3]["stroke"] = {"width": 2, "color": "auto"}
    regions[4]["fill"] = "#fff"
    (tmp_path / "job.json").write_text(json.dumps({"source": "source.png", "defaults": {"font": FACE, "min_size": 10, "max_size": 30}, "regions": regions}))
    r = mt(tmp_path, "letter", "source.png", "--job", "job.json", "--out", "final.png", "--layer-out", "work/letters.png")
    assert r.returncode == 0, r.stdout + r.stderr
    r, got = lint(tmp_path)
    assert r.returncode == 0 and sorted((f["code"], f["region"], f["level"]) for f in got) == [("low-contrast", "black", "question"), ("low-contrast", "grey", "question")], r.stdout
    assert all(f["measure"]["difference"] < 40 for f in got) and "never a box" in got[0]["reason"], [f["measure"] for f in got]


def test_a_name_the_typesetter_hyphenated_is_reported(tmp_path):
    d = page(tmp_path, CLEAN[:1])
    rep = json.load(open(d / "final.png.letter.json"))
    rep["regions"][0]["lines"] = ["HELLO HOSHI-", "GAKI, HOW ARE", "YOU TODAY?"]
    (d / "final.png.letter.json").write_text(json.dumps(rep))
    (d / "glossary.json").write_text(json.dumps({"characters": [{"ja": "x", "en": "Hoshigaki"}]}))
    r, got = lint(d)
    assert ("name-split", "b1", "error") in [(f["code"], f["region"], f["level"]) for f in got] and "Hoshigaki" in r.stdout, r.stdout


def test_a_name_the_typesetter_broke_twice_is_an_error(tmp_path):
    d = page(tmp_path, CLEAN[:1])
    rep = json.load(open(d / "final.png.letter.json"))
    rep["regions"][0].update(lines=["HO-", "SHI-", "GAKI"], shape_wh=[128, 330], src_glyph=60)     # even where one line is undersized
    (d / "final.png.letter.json").write_text(json.dumps(rep))
    (d / "glossary.json").write_text(json.dumps({"characters": [{"ja": "x", "en": "Hoshigaki"}]}))
    got = [f for f in lint(d)[1] if f["code"] == "name-split"]
    assert [f["level"] for f in got] == ["error"] and "broken 2 times" in got[0]["reason"] and "ONCE" in got[0]["reason"], got


def test_a_name_broken_once_is_a_question_when_one_line_would_be_undersized(tmp_path):
    """The name rule tells the agent to break a name once where one line would be undersized. Lint then reported
    exactly that as an error. It is now asked about when one line would be undersized by the typesetter's own
    test, and an error only when the name would have set at a readable size on one line."""
    d = page(tmp_path, CLEAN[:1])
    (d / "glossary.json").write_text(json.dumps({"characters": [{"ja": "x", "en": "Hoshigaki"}]}))
    rep = json.load(open(d / "final.png.letter.json"))
    row = rep["regions"][0]
    row["lines"] = ["HOSHI-", "GAKI"]

    def name_split(**figures):
        row.update(figures)
        (d / "final.png.letter.json").write_text(json.dumps(rep))
        return [f for f in lint(d)[1] if f["code"] == "name-split"]
    # a tall narrow space, 128 px across, whose source characters were 60 px: one line sets near 22 px
    got = name_split(shape_wh=[128, 330], src_glyph=60)
    assert len(got) == 1 and got[0]["level"] == "question" and "the rule's remedy" in got[0]["reason"], got
    assert got[0]["measure"]["one_line_size"] < 0.65 * 60 and got[0]["measure"]["source_glyph"] == 60
    # the same break in a space wide enough for the name on one line at the source's size
    got = name_split(shape_wh=[400, 200], src_glyph=30)
    assert len(got) == 1 and got[0]["level"] == "error" and "goes on one line" in got[0]["reason"], got
    assert got[0]["measure"]["one_line_size"] >= 30


def test_without_the_layer_the_cleaned_page_is_used_and_a_stale_layer_is_refused(tmp_path):
    regions = [{"id": "b1", "text": "THIS LINE IS FAR TOO LONG FOR THE BALLOON IT SITS IN", "shape": {"box": [0, 70, 390, 230]}}, CLEAN[1]]
    d = page(tmp_path, regions)
    os.remove(d / "work" / "letters.png")
    r, got = lint(d)
    assert [(f["code"], f["region"]) for f in got] == [("crosses-outline", "b1")] and "measured on the page against source.png" in r.stdout, r.stdout
    Image.new("RGBA", (700, 900), (0, 0, 0, 0)).save(d / "work" / "old.png")
    lay = Image.new("RGBA", (700, 900), (0, 0, 0, 0))
    ImageDraw.Draw(lay).rectangle((400, 700, 600, 800), fill=(10, 10, 10, 255))           # lettering that is not on this page
    lay.save(d / "work" / "old.png")
    r, got = lint(d, "--layer", "work/old.png")
    assert "does not match the page" in r.stdout and "not run: lettering pixels" in r.stdout, r.stdout
    assert [(f["code"], f["region"]) for f in got] == [("crosses-outline", "b1")], "the report alone still places the block outside its balloon"


def test_two_interiors_that_run_into_each_other_are_named_from_the_masks_before_any_lettering(tmp_path):
    # one joined balloon of two lobes, masked twice: each mask takes its own lobe and half of the other
    d = page(tmp_path, CLEAN, balloons={"b1": (60, 60, 300, 240), "b2": (190, 80, 430, 300), "b3": BALLOONS["b3"], "b4": BALLOONS["b4"]})
    for name in ("final.png", "final.png.letter.json", "work/letters.png"):
        os.remove(d / name)                                         # nothing has been lettered yet
    r = mt(d, "lint", "job.json", "--no-spell", "--json", "work/lint.json")
    out = json.load(open(d / "work" / "lint.json"))
    (f,) = out["findings"]
    assert r.returncode == 1 and (f["code"], f["region"], f["measure"]["other"]) == ("interiors-overlap", "b1", "b2"), r.stdout
    assert 0.1 < f["measure"]["share"] < 0.6 and 190 <= f["box"][0] and f["box"][2] <= 300 and "Split the two masks" in r.stdout
    assert [(x["kind"], x["region"]) for x in out["flags"]] == [("placement", "b1")]
    # balloons that only touch, and an effect drawn across a balloon, are not this
    job = json.load(open(d / "job.json"))
    job["regions"][1]["font"] = "sfx"
    (d / "job.json").write_text(json.dumps(job))
    assert mt(d, "lint", "job.json", "--no-spell").returncode == 0
    d2 = page(tmp_path / "touch", CLEAN, balloons={"b1": (60, 60, 300, 240), "b2": (285, 80, 525, 300), "b3": BALLOONS["b3"], "b4": BALLOONS["b4"]})
    r = mt(d2, "lint", "job.json", "--no-spell")
    assert r.returncode == 0 and "interiors-overlap" not in r.stdout, r.stdout


def test_a_block_set_in_a_face_this_machine_lacks_is_named_as_not_measured(tmp_path):
    d = page(tmp_path, [{**CLEAN[0], "scale_x": 0.8}, CLEAN[1]])
    rep = json.load(open(d / "final.png.letter.json"))
    rep["regions"][0]["font"] = "A-Licensed-Face-Elsewhere.otf"
    (d / "final.png.letter.json").write_text(json.dumps(rep))
    r, got = lint(d)
    assert [(f["code"], f["region"]) for f in got] == [("squeezed", "b1")], "what needs no font is still checked"
    assert "not run: blocks of b1" in r.stdout and "A-Licensed-Face-Elsewhere.otf is not on this machine" in r.stdout and r.stderr == "", r.stdout + r.stderr


def test_lint_says_what_to_do_when_the_page_has_no_report(tmp_path):
    d = page(tmp_path, CLEAN[:1])
    os.remove(d / "final.png.letter.json")
    r = mt(d, "lint", "job.json", "--page", "final.png", "--no-spell")
    assert r.returncode != 0 and "letter.json" in r.stderr and "--letter" in r.stderr, r.stdout + r.stderr
    r = mt(d, "lint", "job.json", "--no-spell")
    assert r.returncode == 0 and "add --page final.png" in r.stdout
