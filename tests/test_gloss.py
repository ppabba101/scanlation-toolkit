"""A gloss: English beside lettering left as drawn. Tried on pages drawn here; no real page is used.

The rule these tests hold: outside the new glyphs and their thin outline, no pixel of the page changes. There is no
box, no plate, no backing shape and no retouch."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
MT = os.path.join(HERE, "..", "skills", "manga-localize", "tools", "mt.py")
FACE = "ComicNeue-Bold.ttf"                       # bundled: skills/manga-localize/fonts
PANELS = ((20, 20, 580, 380), (20, 400, 290, 780), (310, 400, 580, 780))
EFFECT, SIGN, TONED = [180, 76, 280, 204], [90, 470, 220, 560], [405, 516, 470, 644]


def mt(cwd, *args):
    return subprocess.run([sys.executable, MT, *args], cwd=str(cwd), capture_output=True, text=True)


def draw_page(path):
    """Three panels. 1: an effect as heavy strokes on clear paper, hatching to its right, a balloon lower left.
    2: solid black, with a signboard. 3: dot tone edge to edge round an effect, so no ground in it is clear."""
    im = Image.new("RGB", (600, 800), "white")
    d = ImageDraw.Draw(im)
    for box in PANELS:
        d.rectangle(box, outline="black", width=3)
    for k in range(5):
        d.line((200 + 14 * k, 80, 190 + 14 * k, 200), fill="black", width=7)
    d.line((185, 140, 275, 120), fill="black", width=7)
    for x in range(300, 560, 6):
        d.line((x, 40, x - 30, 360), fill="black", width=1)
    d.ellipse((40, 230, 180, 350), outline="black", width=3)
    d.rectangle((23, 403, 287, 777), fill="black")
    d.rectangle((90, 470, 220, 560), outline="white", width=3)
    for k in range(4):
        d.line((110 + 25 * k, 485, 105 + 25 * k, 545), fill="white", width=6)
    for y in range(404, 778, 5):
        for x in range(314 + (y // 5 % 2) * 2, 578, 5):
            d.point((x, y), fill="black")
            d.point((x + 1, y), fill="black")
    for k in range(3):
        d.line((420 + 18 * k, 520, 410 + 18 * k, 640), fill="black", width=8)
    im.save(path)


def regions(**over):
    rs = [{"id": "b1", "text": "Look out", "shape": {"ellipse": [48, 238, 172, 342]}},
          {"id": "s1", "mode": "gloss", "text": "Crash", "beside": EFFECT, "why": "two failed edits"},
          {"id": "s2", "mode": "gloss", "text": "Tea house", "beside": SIGN, "why": "ornate sign"},
          {"id": "s3", "mode": "gloss", "text": "Rumble", "beside": TONED, "why": "two failed edits"}]
    for r in rs:
        r.update(over.get(r["id"], {}))
    return rs


def letter(d, rs, *args, **top):
    draw_page(d / "page.png")
    json.dump({"defaults": {"font": FACE, "max_size": 20}, "regions": rs, **top}, open(d / "job.json", "w"))
    r = mt(d, "letter", "page.png", "--job", "job.json", "--out", "out.png", "--layer-out", "letters.png", *args)
    rows = {}
    if os.path.exists(d / "out.png.letter.json") and r.returncode == 0:
        rows = {x["id"]: x for x in json.load(open(d / "out.png.letter.json"))["regions"]}
    return r, rows


def inside(rect, box):
    return rect[0] >= box[0] and rect[1] >= box[1] and rect[2] <= box[2] and rect[3] <= box[3]


def apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def test_outside_the_glyphs_and_their_thin_outline_no_pixel_of_the_page_changes(tmp_path):
    """The hard rule: no box, plate, backing or retouch. Proved on the pixels, over clear paper, solid black and
    dot tone alike."""
    draw_page(tmp_path / "page.png")
    rs = [x for x in regions() if x.get("mode") == "gloss"]                # only the glosses: every change is theirs
    r, rows = letter(tmp_path, rs)
    assert r.returncode == 0, r.stdout + r.stderr
    before = np.array(Image.open(tmp_path / "page.png").convert("RGB")).astype(int)
    after = np.array(Image.open(tmp_path / "out.png").convert("RGB")).astype(int)
    layer = np.array(Image.open(tmp_path / "letters.png").convert("RGBA"))
    changed = np.abs(after - before).sum(axis=2) > 0
    drawn = layer[..., 3] > 0
    assert changed.any() and not (changed & ~drawn).any()                  # nothing changed where nothing was drawn
    accounted = np.zeros(changed.shape, bool)
    for rid in ("s1", "s2", "s3"):
        row = rows[rid]
        x0, y0, x1, y1 = row["ink_bbox"]
        accounted[y0:y1, x0:x1] = True
        here = layer[y0:y1, x0:x1]
        to_fill = np.abs(here[..., :3].astype(int) - np.array(row["fill"])).sum(axis=2)
        to_edge = np.abs(here[..., :3].astype(int) - np.array(row["outline_colour"])).sum(axis=2)
        glyph = (here[..., 3] > 128) & (to_fill < to_edge)                 # nearer the type's colour than its outline's
        assert glyph.any()
        reach = int(np.ceil(row["outline"])) + 2                           # the outline, and the soft edge of both
        near_glyph = cv2.dilate(glyph.astype(np.uint8), np.ones((2 * reach + 1, 2 * reach + 1), np.uint8)) > 0
        assert not ((here[..., 3] > 0) & ~near_glyph).any(), rid           # every drawn pixel is a glyph or hugs one
        assert row["outline"] <= 0.15 * row["size"] + 1                    # thin
        assert glyph.mean() < 0.6, rid                                     # letters, not a block in the type's colour
        # the gaps between the letters still show the page: on tone and hatching that is the artist's own ground
        gap = here[..., 3] == 0
        assert gap.any() and (after[y0:y1, x0:x1][gap] == before[y0:y1, x0:x1][gap]).all()
        jx0, jy0, jx1, jy1 = row["beside"]
        assert (after[jy0:jy1, jx0:jx1] == before[jy0:jy1, jx0:jx1]).all(), rid   # the Japanese is exactly as drawn
    assert not (changed & ~accounted).any()                                # and all of it is inside the reported boxes


def test_a_gloss_lands_on_the_nearest_clear_ground_inside_its_panel(tmp_path):
    r, rows = letter(tmp_path, regions())
    assert r.returncode == 0, r.stdout + r.stderr
    s1 = rows["s1"]
    assert s1["status"] == "set" and s1["mode"] == "gloss" and s1["subtitled"] and s1["placed_by"] == "the tool"
    assert s1["clear"] and s1["ink_under"] <= 0.02 and s1["gap"] <= 4 * s1["size"]
    assert inside(s1["ink_bbox"], PANELS[0]) and apart(s1["ink_bbox"], EFFECT) and apart(s1["ink_bbox"], [48, 238, 172, 342])
    assert s1["ink_bbox"][2] < 270                                         # not over the hatching, though that is as near
    assert s1["lines"] == ["CRASH"] and s1["font"] == FACE
    assert s1["size"] == 14 and "0.7" in s1["size_from"]                   # 0.7 of the job's dialogue size of 20
    assert "ink under the text 0%" in r.stdout and "SUBTITLED" in r.stdout and "Japanese left as drawn" in r.stdout
    # on black the type is light and its outline dark
    s2 = rows["s2"]
    assert s2["on"] == "dark" and sum(s2["fill"]) > 600 and sum(s2["outline_colour"]) < 150 and s2["clear"]
    assert inside(s2["ink_bbox"], PANELS[1]) and apart(s2["ink_bbox"], SIGN)
    assert rows["s1"]["on"] == "light" and sum(rows["s1"]["fill"]) < 150 and sum(rows["s1"]["outline_colour"]) > 600
    # every use is listed for the reviewer, with why
    doc = json.load(open(tmp_path / "out.png.letter.json"))
    listed = [x for x in doc["regions"] if x.get("subtitled")]
    assert [(x["id"], x["why"]) for x in listed] == [("s1", "two failed edits"), ("s2", "ornate sign"), ("s3", "two failed edits")]
    assert all(set(x) >= {"lines", "beside", "at", "ink_under", "clear", "ink_bbox"} for x in listed)
    assert not rows["b1"].get("subtitled")
    assert "s1 (two failed edits), s2 (ornate sign), s3 (two failed edits)" in r.stdout


def test_with_no_clear_ground_the_gloss_is_still_only_glyphs_and_says_how_much_is_under_it(tmp_path):
    """Panel 3 is dot tone from edge to edge and the gutter beside it is blank paper. The gloss stays in the panel,
    over the tone, flagged for the agent to look at; it does not go to the gutter and nothing is put behind it."""
    r, rows = letter(tmp_path, regions())
    s3 = rows["s3"]
    assert not s3["clear"] and 0.02 < s3["ink_under"] < 0.5 and s3["panel"] == "found from its border lines"
    assert inside(s3["ink_bbox"], PANELS[2])
    assert "OVER ART" in r.stdout and "there is no box" in r.stdout and "other places:" in r.stdout
    # and with the panel stated in the job it is the same
    r2, rows2 = letter(tmp_path, regions(s3={"panel": list(PANELS[2])}))
    assert rows2["s3"]["panel"] == "the job" and inside(rows2["s3"]["ink_bbox"], PANELS[2]) and rows2["s3"]["at"] == s3["at"]


def test_a_page_with_no_borders_says_nothing_kept_the_gloss_in_its_panel(tmp_path):
    Image.new("RGB", (400, 300), "white").save(tmp_path / "page.png")
    json.dump({"defaults": {"font": FACE, "max_size": 20}, "regions": [
        {"id": "s1", "mode": "gloss", "text": "Thud", "beside": [150, 100, 250, 180], "why": "two failed edits"}]}, open(tmp_path / "job.json", "w"))
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0 and "no closed panel border was found" in r.stdout and '"panel"' in r.stdout, r.stdout + r.stderr


def test_the_agent_can_place_it_and_the_size_is_a_job_field(tmp_path):
    r, rows = letter(tmp_path, regions(s1={"at": [120, 60]}, s2={"size": 18}), gloss={"size": 11, "outline": 2})
    assert r.returncode == 0, r.stdout + r.stderr
    s1 = rows["s1"]
    x0, y0, x1, y1 = s1["ink_bbox"]
    assert s1["placed_by"] == "the job" and abs((x0 + x1) / 2 - 120) <= 1 and abs((y0 + y1) / 2 - 60) <= 1
    assert s1["size"] == 11 and s1["size_from"] == "the job's gloss size" and s1["outline"] == 2
    assert rows["s2"]["size"] == 18 and rows["s2"]["size_from"] == "the region" and rows["s3"]["size"] == 11
    # placed over the lettering it glosses, or over the hatching: said, not silently accepted
    r, rows = letter(tmp_path, regions(s1={"at": [230, 140]}))
    assert rows["s1"]["over_japanese"] and "ON TOP OF THE JAPANESE" in r.stdout
    r, rows = letter(tmp_path, regions(s1={"at": [430, 200]}))
    assert not rows["s1"]["clear"] and "OVER ART" in r.stdout


def test_a_gloss_relettered_alone_lands_where_it_did_with_the_rest(tmp_path):
    """Two glosses beside the same lettering: the second takes the next place. Lettered alone it must not take the
    first one's, or a reviewer's fix to one region would move it."""
    rs = regions() + [{"id": "s1b", "mode": "gloss", "text": "Smash", "beside": EFFECT, "why": "two failed edits"}]
    r, rows = letter(tmp_path, rs)
    assert r.returncode == 0 and apart(rows["s1"]["ink_bbox"], rows["s1b"]["ink_bbox"]), r.stdout + r.stderr
    r, alone = letter(tmp_path, rs, "--only", "s1b")
    assert r.returncode == 0 and list(alone) == ["s1b"]
    assert alone["s1b"]["at"] == rows["s1b"]["at"] and alone["s1b"]["ink_bbox"] == rows["s1b"]["ink_bbox"]
    r, twice = letter(tmp_path, rs, "--scale", "2")                        # and at 2x it is the same place, twice the size
    assert twice["s1b"]["at"] == rows["s1b"]["at"] and Image.open(tmp_path / "out.png").size == (1200, 1600)
    big = np.array(Image.open(tmp_path / "letters.png"))[..., 3] > 0
    x0, y0, x1, y1 = rows["s1b"]["ink_bbox"]
    ys, xs = np.nonzero(big[2 * y0 - 2:2 * y1 + 2, 2 * x0 - 2:2 * x1 + 2])
    assert len(xs) and xs.max() - xs.min() >= 1.8 * (x1 - x0) - 4


def test_a_gloss_is_refused_without_its_reason_or_its_place(tmp_path):
    for change, said in (({"why": None}, ("'two failed edits'", "'ornate sign'", "fallback")),
                         ({"why": "it was hard"}, ("'two failed edits'", "'ornate sign'")),
                         ({"beside": None}, ('"beside"', "box")),
                         ({"shape": {"box": EFFECT}}, ('"shape"', "replace")),
                         ({"at": [5, 5]}, ("off the page", '"at"')),
                         ({"beside": [700, 900, 800, 950]}, ("off the page",))):
        r, _ = letter(tmp_path, regions(s1=change))
        assert r.returncode != 0 and not os.path.exists(tmp_path / "out.png"), (change, r.stdout)
        for s in said:
            assert s in r.stderr, (change, s, r.stderr)
    # no room within reach: the error names what to change
    r, _ = letter(tmp_path, regions(s3={"text": "A very long line of words that no panel this narrow could hold beside it"}))
    assert r.returncode != 0 and "no place for a gloss" in r.stderr and '"reach"' in r.stderr and '"at"' in r.stderr


def test_the_runner_puts_every_gloss_to_the_reviewer_and_a_doubtful_one_louder(tmp_path):
    """`final.png.letter.json` marked a gloss "subtitled", with its reason and what it lies on, but the runner's
    page flags did not mention it, so a page with English beside untouched Japanese reached review unremarked."""
    sys.path.insert(0, os.path.join(HERE, "..", "rig"))
    import run as rig
    pages = tmp_path / "pages" / "ch1"
    pages.mkdir(parents=True)
    Image.new("RGB", (60, 90), "white").save(pages / "001.png")
    rig.init(str(tmp_path / "run"), str(tmp_path / "pages"))
    runner = rig.Run(str(tmp_path / "run"))
    d = tmp_path / "page"
    d.mkdir()
    # s2 placed by the agent on the sign it glosses; s3 on dot tone, the only ground its panel has
    r, rows = letter(d, regions(s2={"at": [155, 515]}))
    assert r.returncode == 0 and rows["s2"]["over_japanese"] and not rows["s3"]["clear"], r.stdout + r.stderr
    os.rename(d / "out.png.letter.json", d / "final.png.letter.json")
    flags = {f["region"]: f for f in runner.page_flags(str(d))}
    assert sorted(flags) == ["s1", "s2", "s3"] and all(f["gloss"] and f["by"] == "letter" for f in flags.values()), flags
    assert flags["s1"]["say"] == "left as drawn with an English gloss beside it: two failed edits" and flags["s1"]["kind"] == "japanese-left"
    assert flags["s2"]["say"].startswith("LOOK AT THIS GLOSS: it lies on the Japanese it glosses") and flags["s2"]["say"].endswith(": ornate sign")
    assert "OVER ART" in flags["s3"]["say"] and flags["s3"]["say"].startswith("LOOK AT THIS GLOSS") and flags["s3"]["kind"] == "placement"
    # stated in the report: a gloss that leaves its panel
    doc = json.load(open(d / "final.png.letter.json"))
    next(x for x in doc["regions"] if x["id"] == "s1")["out_of_panel"] = True
    json.dump(doc, open(d / "final.png.letter.json", "w"))
    assert "it crosses out of its panel" in {f["region"]: f for f in runner.page_flags(str(d))}["s1"]["say"]
    # a series whose effects stay: the word beside each is what was asked for, and only one that sits badly is worth a look
    runner.cfg["series"]["mode"] = "notes"
    next(x for x in doc["regions"] if x["id"] == "s1")["out_of_panel"] = False
    json.dump(doc, open(d / "final.png.letter.json", "w"))
    assert [f["region"] for f in runner.page_flags(str(d))] == ["s2"]


def test_on_a_strip_the_words_are_one_size_whatever_the_height_of_the_piece(monkeypatch):
    sys.path.insert(0, os.path.join(HERE, "..", "skills", "manga-localize", "tools"))
    from mtlib import gloss
    cfg = gloss.settings({}, {"max_size": 31})
    monkeypatch.setenv("MT_STRIP", "1")
    assert {gloss.series_size(cfg, h, 690) for h in (700, 1500, 3000)} == {28.0}
    monkeypatch.setenv("MT_STRIP", "0")
    assert gloss.series_size(cfg, 2400, 1700) == 36.0
    monkeypatch.delenv("MT_STRIP")
    assert gloss.is_strip(3000, 690) and not gloss.is_strip(2400, 1700)


def test_the_look_of_the_words_beside_kept_effects_needs_no_style_sheet(tmp_path):
    draw_page(tmp_path / "source.png")
    job = {"regions": [{"id": "s1", "mode": "gloss", "text": "Crash", "beside": EFFECT, "why": "series keeps effects", "style": "effect-gloss"}]}
    (tmp_path / "job.json").write_text(json.dumps(job))
    r = mt(tmp_path, "letter", "source.png", "--job", "job.json", "--out", "final.png")
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_reader_of_kept_effects_is_asked_in_the_language_of_the_pages(monkeypatch):
    sys.path.insert(0, os.path.join(HERE, "..", "skills", "manga-localize", "tools"))
    from mtlib import gloss, glosscheck
    monkeypatch.delenv("MT_LANGUAGE", raising=False)
    assert glosscheck.prompt() == glosscheck.PROMPT
    for lang in ("Korean", "Chinese", "Thai"):
        monkeypatch.setenv("MT_LANGUAGE", lang)
        p = glosscheck.prompt()
        assert lang in p and "kana" not in p and '"original"' in p and not any("ぁ" <= c <= "ヺ" for c in p)
    assert gloss._kana("파직!!") == gloss._kana("파직~") == "파직" and gloss._kana("轰！") == "轰" and gloss._kana("ごん…") == "ゴン"


def test_the_words_are_white_on_every_dark_ground_and_as_large_in_every_group(tmp_path):
    rows = []
    for n, (ground, own) in enumerate((((0, 0, 0), {}), ((20, 40, 75), {"gloss": {"size": 15, "outline": 1}}), ((90, 120, 160), {"gloss": {"size": 19.4, "outline": 1}}))):
        d = tmp_path / str(n)
        d.mkdir()
        im = Image.new("RGB", (550, 1500), (0, 0, 0))                  # a night scene: nothing on it is white but the strokes
        ImageDraw.Draw(im).rectangle((0, 700, 550, 1500), fill=ground)
        ImageDraw.Draw(im).line((200, 200, 230, 300), fill="white", width=6)
        im.save(d / "source.png")
        job = {**own, "regions": [{"id": "s1", "mode": "gloss", "ja": "쿵", "text": "Thud", "beside": [190, 190, 240, 310], "why": "series keeps effects", "style": "effect-gloss"}]}
        (d / "job.json").write_text(json.dumps(job))
        r = mt(d, "letter", "source.png", "--job", "job.json", "--out", "final.png")
        assert r.returncode == 0, r.stdout + r.stderr
        rows += [x for x in json.loads((d / "final.png.letter.json").read_text())["regions"]]
    assert all(min(x["fill"]) >= 215 and max(x["outline_colour"]) <= 60 for x in rows), rows
    assert len({(x["size"], x["outline"]) for x in rows}) == 1


def test_no_rim_shows_on_plain_ground_of_a_middle_tone(tmp_path):
    """A white word with a black rim looked heavy on night blue; on plain ground the outline takes the ground's own colour."""
    blue = (70, 105, 150)
    im = Image.new("RGB", (600, 800), blue)
    ImageDraw.Draw(im).line((300, 300, 340, 420), fill=(10, 10, 20), width=12)
    im.save(tmp_path / "source.png")
    (tmp_path / "job.json").write_text(json.dumps({"source": "source.png", "defaults": {"font": "dialogue"}, "regions": [
        {"id": "s1", "mode": "gloss", "text": "Step", "beside": [290, 290, 350, 430], "why": "series keeps effects"}]}))
    r = mt(tmp_path, "letter", "source.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0, r.stdout + r.stderr
    row = json.loads((tmp_path / "out.png.letter.json").read_text())["regions"][0]
    assert np.abs(np.array(row["outline_colour"]) - np.array(blue)).max() <= 2, row["outline_colour"]
    assert abs(sum(row["fill"]) - sum(blue)) > 240
