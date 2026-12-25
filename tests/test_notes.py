"""Translator's notes: the editor writes them, a page after the chapter shows them. All lines are invented; no model is called."""
import json
import os
import re
import sys
import zipfile

import numpy as np
import pytest
from PIL import Image, ImageChops, ImageDraw

from test_book import EDITOR, done  # noqa: F401  (a fixture)
from test_library import packing_run
from test_owner import rig

import book  # noqa: E402
import notes  # noqa: E402

NOTE = "In the original, the word for keeper also means debtor."
FONTS = os.path.join(rig.REPO if hasattr(rig, "REPO") else os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "fonts")


def editor(root, sure="sure"):
    (root / "editor.py").write_text(EDITOR.replace("json.dump([", f'''json.dump([{{"n": [n], "kind": "note", "truth": "a pun", "reader": "misses it", "sure": "{sure}", "weight": "story", "look": "", "fix": [], "note": "{NOTE}"}}, ''')
                                    + "assert 'page of notes' in open('brief.txt').read()\n")


def on(root):
    t = (root / "run.toml").read_text()
    (root / "run.toml").write_text(re.sub(r"notes_page = \w+", "notes_page = true", t))


def test_a_note_quotes_the_line_as_it_is_printed_after_the_mending(done):  # noqa: F811
    on(done)
    editor(done)
    assert book.main(rig.Run(str(done)), ["read", "ch2", "--mend"]) == 0
    got = json.loads((done / "notes" / "ch2.json").read_text())
    assert got == [{"n": ["2.b1"], "page": 2, "line": "I saw the lighthouse keeper.", "note": NOTE}]


def test_a_sentence_in_two_joined_balloons_is_quoted_whole():
    en = {"9.b1": "... Shall I", "9.b1b": "carry it over?", "9.b2": "No.", "10.b1": "Then"}
    assert notes.quoted(["9.b1", "9.b1b", "9.b2"], en.get) == "Shall I carry it over?"
    assert notes.quoted(["9.b2", "9.b1"], en.get) == "No."
    assert notes.quoted(["9.b1", "10.b1"], {**en, "10.b1": "x"}.get) == "Shall I"
    assert notes.quoted(["9.b1", "9.b3"], {**en, "9.b3": "It is late."}.get) == "Shall I", "a new sentence is another line"
    assert notes.quoted(["10.b1", "9.b2"], en.get) == "Then", "another page is another place"


def test_an_unsure_note_is_not_kept_and_a_file_somebody_changed_stays(done):  # noqa: F811
    run = rig.Run(str(done))
    by = {"1.b1": {"en": "Morning."}}
    e = {"n": ["1.b1"], "kind": "note", "note": NOTE}
    assert notes.keep(run, "ch1", [{**e, "sure": "maybe"}], by) == []
    os.remove(notes.path(run, "ch1"))
    assert notes.keep(run, "ch1", [{**e, "sure": "likely", "weight": "small"}], by) == []
    os.remove(notes.path(run, "ch1"))
    assert len(notes.keep(run, "ch1", [{**e, "sure": "sure"}], by)) == 1
    assert notes.keep(run, "ch1", [{**e, "sure": "sure", "note": "another"}], by)[0]["note"] == NOTE


def test_switched_off_the_editor_is_not_asked(done):  # noqa: F811
    t = (done / "run.toml").read_text()
    (done / "run.toml").write_text(re.sub(r"notes_page = \w+", "notes_page = false", t))
    (done / "editor.py").write_text(EDITOR + "assert 'page of notes' not in open('brief.txt').read()\nassert '<TRANSLATORS' not in open('brief.txt').read()\n")
    assert book.main(rig.Run(str(done)), ["read", "ch2"]) == 0
    assert not (done / "notes").exists()


@pytest.mark.parametrize("size", [(966, 1400), (690, 5000)])
def test_many_notes_run_on_to_a_second_page_and_a_strip_is_as_tall_as_its_text(size):
    many = [{"page": i, "line": "The lighthouse keeper never came back.", "note": " ".join([NOTE] * 5)} for i in range(1, 9)]
    got = notes.draw(many, size, FONTS)
    assert all(im.width == size[0] for im in got)
    if size[1] > 2000:
        assert len(got) == 1 and got[0].height != size[1]
    else:
        assert len(got) > 1 and all(im.height == size[1] for im in got)
    for im in got:                                                   # nothing runs into the edge
        w, h = im.size
        dark = im.convert("L").point(lambda v: 255 if v < 200 else 0).getbbox()
        assert dark[0] > 0.08 * w and dark[2] < 0.92 * w and dark[3] < h - 40


def test_the_archive_ends_with_the_notes_and_is_packed_again_when_they_change(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 2),))
    rig.Run(str(root)).run()
    names = lambda: [n for n in zipfile.ZipFile(root / "library" / "ch1.cbz").namelist() if n.lower().endswith((".png", ".jpg", ".webp"))]  # noqa: E731
    before = names()
    out = sorted(os.listdir(root / "out" / "ch1"))
    (root / "notes").mkdir()
    (root / "notes" / "ch1.json").write_text(json.dumps([{"n": ["1.b1"], "page": 1, "line": "Morning.", "note": NOTE}]))
    import library
    run = rig.Run(str(root))
    run._pack_failed = set()
    assert library.pack_ready(run, run.queue()) == ["ch1"], (root / "run.log").read_text()
    after = names()
    assert len(after) == len(before) + 1
    assert sorted(os.listdir(root / "out" / "ch1")) == out, "the finished pages themselves are not touched"
    with zipfile.ZipFile(root / "library" / "ch1.cbz") as z, z.open(sorted(after)[-1]) as f:
        assert Image.open(f).convert("L").getpixel((3, 3)) > 245
    assert library.pack_ready(run, run.queue()) == []


def test_a_word_in_its_own_script_is_printed_and_not_as_empty_boxes():
    from PIL import ImageFont
    face = ImageFont.truetype(next(os.path.join(FONTS, "comicneue", f) for f in os.listdir(os.path.join(FONTS, "comicneue")) if f.endswith("-Regular.ttf")), 30)
    got = notes.runs("written \u706f\u53f0, \u201clighthouse\u201d", face, FONTS)
    assert [t for t, _ in got] == ["written ", "\u706f\u53f0", ", \u201clighthouse\u201d"]
    assert got[0][1] is face and got[1][1] is not face and got[2][1] is face


def test_after_pieces_of_a_strip_the_notes_are_only_as_tall_as_their_text(done):  # noqa: F811
    run = rig.Run(str(done))
    os.makedirs(done / "notes", exist_ok=True)
    (done / "notes" / "ch1.json").write_text(json.dumps([{"page": 1, "line": "Morning.", "note": NOTE}]))
    for f in os.listdir(done / "out" / "ch1"):
        os.remove(done / "out" / "ch1" / f)
    for i in range(6):
        Image.new("RGB", (690, 900 + 130 * i)).save(done / "out" / "ch1" / f"{i:04d}.png")
    assert notes.pages(run, "ch1")[0].height < 600
    for i in range(6):
        Image.new("RGB", (690, 1000)).save(done / "out" / "ch1" / f"{i:04d}.png")
    assert notes.pages(run, "ch1")[0].height == 1000


def sheet(w=1000, h=1450, margin=90, ground=255):
    """A page with one large grey picture and a blank margin round it."""
    im = Image.new("RGB", (w, h), (ground,) * 3)
    im.paste((120, 120, 120), (margin, margin, w - margin, h - margin))
    return im


def changed(a, b):
    return ImageChops.difference(a.convert("RGB"), b).getbbox()


def test_the_margin_line_stands_on_blank_paper_and_nothing_else_is_touched():
    im = sheet()
    out, box = notes.on_page(im, "“Nine” and “suffering” are both read ku.", FONTS, at=(700, 1200))
    x0, y0, x1, y1 = changed(im, out)
    assert box[0] - 2 <= x0 and box[1] - 2 <= y0 and x1 <= box[2] + 2 and y1 <= box[3] + 2
    assert box[1] >= 1360 and box[3] <= 1450 - 10                    # under the picture, not over it, nor out at the very edge
    top, tb = notes.on_page(im, "“Nine” and “suffering” are both read ku.", FONTS, at=(300, 100))
    assert tb[3] <= 90                                               # a line at the head of the page has its key there


def test_a_page_that_is_drawn_to_its_edges_gets_no_line():
    im = Image.effect_noise((1000, 1450), 90).convert("RGB")
    assert notes.on_page(im, "A line.", FONTS) == (None, None)
    black = sheet(margin=60)
    black.paste((0, 0, 0), (0, 700, 1000, 1450))                     # a night sky that runs off the page is not paper
    _, box = notes.on_page(black, "A line.", FONTS, at=(500, 500))
    assert box[3] <= 60


def test_a_narrow_page_uses_the_column_at_its_side():
    im = sheet(margin=0)
    im.paste((255, 255, 255), (870, 0, 1000, 1450))
    _, box = notes.on_page(im, "Sadako is the ghost in the film Ring.", FONTS, at=(500, 600))
    assert box[0] >= 870 and box[2] <= 1000 and abs((box[1] + box[3]) / 2 - 600) < 150


def test_the_line_keeps_away_from_loose_speech():
    im = Image.new("RGB", (1000, 1450), "white")
    speech = (300, 1300, 700, 1340)
    _, near = notes.on_page(im, "A line.", FONTS, at=(500, 1320))
    _, box = notes.on_page(im, "A line.", FONTS, at=(500, 1320), lines=[speech])
    assert near[1] < speech[3] and near[3] > speech[1]
    assert box[1] >= speech[3] + 20 or box[3] <= speech[1] - 20 or box[0] >= speech[2] + 20 or box[2] <= speech[0] - 20


def test_a_strip_takes_the_band_between_two_pictures_on_white_or_black():
    for ground in (255, 0):
        im = sheet(690, 1800, 0, ground)
        im.paste((ground,) * 3, (0, 800, 690, 1000))
        out, box = notes.on_page(im, "A line.", FONTS, at=(300, 700), strip=True)
        assert box[1] >= 800 and box[3] <= 1000
        assert abs(np.asarray(out)[box[1]:box[3], box[0]:box[2]].astype(int) - ground).max() > 180


def test_only_a_sure_note_gets_its_margin_and_the_finished_page_stays_as_it_is(done):  # noqa: F811
    run = rig.Run(str(done))
    if os.path.exists(notes.path(run, "ch1")):
        os.remove(notes.path(run, "ch1"))                            # the run's own editor had found nothing; a file that is there is left alone
    g = next(g for g in run.queue() if g["chapter"] == "ch1")
    by = {"1.b1": {"p": "p001", "id": "b1", "en": "Nine.", "g": g["id"]}, "2.b1": {"p": "p002", "id": "b1", "en": "Ku.", "g": g["id"]}}
    kept = notes.keep(run, "ch1", [{"n": ["1.b1"], "kind": "note", "sure": "sure", "note": NOTE, "margin": "“Nine” is also read ku."},
                                   {"n": ["2.b1"], "kind": "note", "sure": "likely", "weight": "story", "note": NOTE, "margin": "Perhaps this."}], by)
    assert [k.get("margin") for k in kept] == ["“Nine” is also read ku.", None]
    own = notes.own_pages(run, "ch1")
    sheet().save(own[0])
    before = open(own[0], "rb").read()
    report = os.path.join(run.gdir(g), "p001", "final.png.letter.json")
    was = open(report).read() if os.path.exists(report) else None
    if was is not None:
        os.remove(report)
    lined, left = notes.margins(run, "ch1")                              # where the line stands is not known: not just anywhere on the page
    assert not lined and "not known" in left[0][1]
    with open(report, "w") as f:
        json.dump({"regions": [{"id": "b1", "ink_bbox": [400, 1150, 600, 1250]}]}, f)
    lined, left = notes.margins(run, "ch1")
    assert list(lined) == [os.path.basename(own[0])] and not left
    folder = notes.staged(run, "ch1", str(done / "staged"))
    folder = folder if isinstance(folder, str) else str(done / "staged")
    assert changed(Image.open(own[0]), Image.open(os.path.join(folder, os.path.splitext(os.path.basename(own[0]))[0] + ".png")).convert("RGB"))
    assert open(own[0], "rb").read() == before
    Image.effect_noise((1000, 1450), 90).convert("RGB").save(own[0])
    lined, left = notes.margins(run, "ch1")
    assert not lined and "no blank paper" in left[0][1]
    os.remove(report)
    if was is not None:
        with open(report, "w") as f:
            f.write(was)


def test_a_line_is_found_where_the_letterer_set_it(tmp_path):
    (tmp_path / "job.json").write_text(json.dumps({"regions": [{"id": "b1", "text": "A", "shape": {"mask": "m.png"}}, {"id": "b2", "text": "B", "shape": {"box": [0, 0, 20, 10]}},
                                                               {"id": "b3", "text": "C", "shape": {"box": [0, 0, 900, 900]}}]}))
    (tmp_path / "final.png.letter.json").write_text(json.dumps({"regions": [{"id": "b1", "ink_bbox": [100, 200, 140, 260]}, {"id": "b3", "ink_bbox": [10, 10, 30, 30]}, {"id": "b4", "status": "skipped"}]}))
    assert notes.boxes(str(tmp_path)) == {"b1": [100, 200, 140, 260], "b2": [0, 0, 20, 10], "b3": [10, 10, 30, 30]}
    assert notes.where(str(tmp_path), "b1") == [120, 230] and notes.where(str(tmp_path), "b9") is None
    assert notes.boxes(str(tmp_path / "gone")) == {}


def test_the_notes_are_set_as_a_book_sets_them():
    assert notes.curly('"Hoichi" said "I\'m \'fine\'", the dogs\' names ("ku"), rock \'n\' roll in the \'90s') == \
        "\u201cHoichi\u201d said \u201cI\u2019m \u2018fine\u2019\u201d, the dogs\u2019 names (\u201cku\u201d), rock \u2019n\u2019 roll in the \u201990s"
    assert notes.curly("...'The Woman,' huh. Rock...'n' roll") == "...\u2018The Woman,\u2019 huh. Rock...\u2019n\u2019 roll"
    f = notes.face(FONTS, "Regular", 30)
    text = "In Japanese, four can be read shi, which is also the sound of the word for death. The joke makes the head count sound like a count of the dead."
    assert " ".join(notes.paragraph(text, f, 740)) == text
    assert all(f.getlength(r) <= 740 for r in notes.paragraph(text, f, 740))


def test_the_margin_line_is_a_little_stronger_than_the_books_italics():
    dark = lambda f: sum(bytes(f.getmask("both read ku in Japanese")))  # noqa: E731
    assert dark(notes.face(FONTS, "It", 20)) < dark(notes.margin_face(FONTS, 20))


def test_a_line_far_from_its_scene_is_left_to_the_end_page():
    im = Image.new("RGB", (1000, 1450), (120, 120, 120))
    ImageDraw.Draw(im).rectangle((0, 0, 1000, 140), fill="white")            # the only paper is the head of the page
    assert notes.on_page(im, "A line.", FONTS, at=(500, 400))[1]
    assert notes.on_page(im, "A line.", FONTS, at=(500, 1300)) == (None, None)
