"""rig/intake.py on drawn pages: what it notices in a messy folder, and that sorting loses and changes nothing."""
import hashlib
import json
import os
import random
import sys
import zipfile

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rig"))
import intake  # noqa: E402


def page(seed, size=(800, 1150), paper=(255, 255, 255), ink=(10, 10, 10)):
    r = random.Random(seed)
    im = Image.new("RGB", size, paper)
    d = ImageDraw.Draw(im)
    for _ in range(14):
        x, y = r.randrange(size[0] - 200), r.randrange(size[1] - 200)
        d.rectangle([x, y, x + r.randrange(60, 200), y + r.randrange(60, 200)], outline=ink, fill=ink if r.random() < .4 else paper, width=5)
    return im


def plan(work):
    return json.loads((work / "plan.json").read_text())


def write(work, p):
    (work / "plan.json").write_text(json.dumps(p))


def prints(folder):
    return {str(f): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(folder.rglob("*")) if f.is_file()}


def test_natural_order_gaps_and_doubles_are_named(tmp_path, capsys):
    raw = tmp_path / "raw"
    raw.mkdir()
    for i in (1, 2, 3, 5, 10, 11):
        page(i).save(raw / f"scan {i}.png")
    page(3).save(raw / "scan 12.png")                                       # the same file under another name
    page(5).resize((640, 920)).save(raw / "scan 13.jpg", quality=70)        # page 5 again, smaller and compressed
    (raw / "scan 14.png").write_bytes(b"not a picture")
    (raw / "notes.txt").write_text("hello")
    before = prints(raw)
    intake.main(["look", str(raw), "--out", str(tmp_path / "work")])
    said = capsys.readouterr().out
    p = plan(tmp_path / "work")
    assert [e["file"] for e in p][:6] == [f"scan {i}.png" for i in (1, 2, 3, 5, 10, 11)]
    assert "numbers missing in the folder: 4, 6-9" in said
    assert "the same file twice (set to skip): image 7 = 3" in said and p[6]["skip"]
    assert "8 and 4" in said and not p[7].get("skip")
    assert "CANNOT BE READ: image 9 (scan 14.png)" in said and p[8]["skip"]
    assert "notes.txt" in said
    assert (tmp_path / "work" / "sheets" / "sheet-001.jpg").exists()
    assert prints(raw) == before


def test_different_pages_are_not_called_alike(tmp_path, capsys):
    raw = tmp_path / "raw"
    raw.mkdir()
    for i in range(1, 31):
        page(100 + i).save(raw / f"{i:03d}.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "work")])
    assert "look alike" not in capsys.readouterr().out


@pytest.mark.parametrize("paper,ink,word", [((236, 222, 190), (60, 55, 50), "yellowed paper"), ((255, 255, 255), (5, 5, 5), "no cleaning needed")])
def test_it_says_whether_the_scans_need_cleaning(tmp_path, capsys, paper, ink, word):
    raw = tmp_path / "raw"
    raw.mkdir()
    for i in range(1, 5):
        page(i, paper=paper, ink=ink).save(raw / f"{i}.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "work")])
    said = capsys.readouterr().out
    assert word in said and "in colour: 0 of 4" in said                     # yellow paper is not colour


def test_spot_colour_and_a_coloured_ground_are_noticed(tmp_path, capsys):
    raw = tmp_path / "raw"
    raw.mkdir()
    for i in range(1, 8):
        page(i, paper=(255, 200, 200) if i == 2 else (250, 246, 232)).save(raw / f"{i}.png")
    im = page(5, paper=(250, 246, 232))
    ImageDraw.Draw(im).rectangle([300, 300, 420, 420], fill=(230, 90, 70))   # 1.5% of the page in red
    im.save(raw / "5.png")
    Image.new("RGB", (800, 1150), (14, 12, 18)).save(raw / "8.png")
    ImageDraw.Draw(dark := Image.open(raw / "8.png")).rectangle([100, 100, 700, 180], fill=(70, 66, 74))
    dark.save(raw / "8.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "work")])
    said = capsys.readouterr().out
    assert "in colour: 1 of 8 (2)" in said and "look at them before cleaning): image 5\n" in said


def test_chapters_skips_and_split_pages(tmp_path):
    raw, work, out = tmp_path / "raw", tmp_path / "work", tmp_path / "out"
    raw.mkdir()
    for i in range(1, 5):
        page(i, size=(1600, 1150) if i == 2 else (800, 1150)).save(raw / f"{i}.png")
    intake.main(["look", str(raw), "--out", str(work)])
    p = plan(work)
    p[0]["chapter"], p[1]["split"], p[2]["skip"], p[3]["chapter"] = "ch-001", "rtl", True, "ch-002"
    write(work, p)
    intake.main(["sort", str(work), str(out)])
    assert sorted(os.listdir(out / "ch-001")) == ["0001.png", "0002.png", "0003.png"] and os.listdir(out / "ch-002") == ["0001.png"]
    whole = np.asarray(Image.open(raw / "2.png"))
    assert np.array_equal(np.asarray(Image.open(out / "ch-001" / "0002.png")), whole[:, 800:])      # the right half is read first
    assert np.array_equal(np.asarray(Image.open(out / "ch-001" / "0003.png")), whole[:, :800])
    with pytest.raises(SystemExit, match="not overwritten"):
        intake.main(["sort", str(work), str(out)])


def test_a_strip_is_cut_between_panels_and_nothing_is_lost(tmp_path, capsys):
    raw, work, out = tmp_path / "raw", tmp_path / "work", tmp_path / "out"
    raw.mkdir()
    strip = Image.new("RGB", (700, 12000), (255, 255, 255))
    d, panels, y = ImageDraw.Draw(strip), [], 60
    r = random.Random(4)
    while y < 11200:
        h = r.randrange(420, 900)
        d.rectangle([20, y, 680, min(y + h, 11950)], fill=(r.randrange(200), 90, 160), outline=(0, 0, 0), width=4)
        panels.append((y, min(y + h, 11950)))
        y += h + r.randrange(60, 240)
    for i, a in enumerate(range(0, 12000, 2000)):                            # sliced by a site, straight through the panels
        strip.crop((0, a, 700, a + 2000)).save(raw / f"{i + 1}.png")
    intake.main(["look", str(raw), "--out", str(work)])
    assert "long vertical strips" in capsys.readouterr().out and all(e["strip"] for e in plan(work))
    intake.main(["sort", str(work), str(out), "--dry-run"])                  # the cuts can be looked at before a page is written
    assert "would be" in capsys.readouterr().out and not out.exists()
    drawn = list(work.glob("raw-all-cuts-*.jpg"))
    assert drawn and Image.open(drawn[0]).width > 1000
    intake.main(["sort", str(work), str(out)])
    assert "CUT THROUGH" not in capsys.readouterr().out
    pages = [Image.open(out / "raw" / f) for f in sorted(os.listdir(out / "raw"))]
    assert np.array_equal(np.vstack([np.asarray(p) for p in pages]), np.asarray(strip))
    at = 0
    for p in pages[:-1]:
        at += p.height
        assert not any(a <= at <= b for a, b in panels)


def test_a_strip_in_short_slices_is_known_by_the_drawing_that_runs_on(tmp_path, capsys):
    raw, pages = tmp_path / "raw", tmp_path / "pages"
    raw.mkdir(), pages.mkdir()
    strip = Image.new("RGB", (700, 6000), (255, 255, 255))
    d = ImageDraw.Draw(strip)
    for y in range(100, 5900, 900):
        d.rectangle([40, y, 660, y + 780], fill=(90, 120, 160), outline=(0, 0, 0), width=4)
        d.ellipse([200, y + 60, 480, y + 740], fill=(220, 180, 90))
    for i in range(6):                                                       # 700 x 1000: the shape of an ordinary page
        strip.crop((0, i * 1000, 700, (i + 1) * 1000)).save(raw / f"{i + 1}.jpg", quality=85)
        page = Image.new("RGB", (700, 1000), (240, 240, 240))                # drawn to the edges, each its own picture
        for k in range(5):
            ImageDraw.Draw(page).ellipse([k * 150 - i * 37, -60, k * 150 - i * 37 + 70 + 9 * i, 1060], fill=(30 * i, 40 * k, 90))
        page.save(pages / f"{i + 1}.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "a")])
    assert "the drawing goes on in the next image" in capsys.readouterr().out and all(e["strip"] for e in plan(tmp_path / "a"))
    intake.main(["look", str(pages), "--out", str(tmp_path / "b")])
    assert not any(e.get("strip") for e in plan(tmp_path / "b"))


def test_a_strip_without_a_gap_is_cut_and_said(tmp_path, capsys):
    raw, work = tmp_path / "raw", tmp_path / "work"
    raw.mkdir()
    noise = np.random.default_rng(1).integers(0, 255, (6000, 500, 3), dtype=np.uint8)
    Image.fromarray(noise).save(raw / "1.png")
    intake.main(["look", str(raw), "--out", str(work)])
    intake.main(["sort", str(work), str(tmp_path / "out")])
    assert "CUT THROUGH A DRAWING" in capsys.readouterr().out


def test_an_archive_cannot_write_outside_the_work_folder(tmp_path):
    raw, work = tmp_path / "raw", tmp_path / "work"
    raw.mkdir()
    page(1).save(tmp_path / "a.png")
    with zipfile.ZipFile(raw / "vol 1.cbz", "w") as z:
        z.write(tmp_path / "a.png", "../../escaped.png")
        z.write(tmp_path / "a.png", "ch1/01.png")
        z.write(tmp_path / "a.png", "__MACOSX/ch1/._01.png")
    intake.main(["look", str(raw), "--out", str(work)])
    assert not (tmp_path / "escaped.png").exists() and len(plan(work)) == 2
    assert all(os.path.realpath(e["path"]).startswith(os.path.realpath(work)) for e in plan(work))


def test_dark_scenes_in_a_colour_comic_are_not_called_grey_scans(tmp_path, capsys):
    raw = tmp_path / "raw"; raw.mkdir()
    rng = np.random.default_rng(1)
    for i in range(10):
        a = np.zeros((900, 690, 3), np.uint8)
        a[:] = (60, 60, 60) if i < 2 else (200, 60, 90)
        a[200:500, 100:500] = 175 if i < 2 else (40, 90, 220)
        a[600:640, 100:400] = rng.integers(0, 255, (40, 300, 1))
        Image.fromarray(a).save(raw / f"{i:03}.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "w")])
    said = capsys.readouterr().out
    assert "scan-clean" not in said and "drawn in colour" in said


def test_a_dark_strip_in_even_slices_is_a_strip_and_no_grey_scan(tmp_path, capsys):
    """750 x 1600 slices with a gutter like dark cloth: no drawing ran on, the pieces were alike, and they were called grey scans in need of cleaning. And
    "nearly blank: 27" about the twenty-seventh image was read as a count."""
    raw = tmp_path / "raw"; raw.mkdir()
    rng = np.random.default_rng(1)
    for i in range(8):
        a = np.clip(34 + rng.normal(0, 3, (1600, 750, 1)), 0, 255).astype(np.uint8).repeat(3, 2)
        if i < 7:
            a[300:700, 80:670] = 150 + 8 * i
            a[900:1300, 80:670] = 185
        Image.fromarray(a[:1600 if i < 7 else 448]).save(raw / f"{i + 1}.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "w")])
    said = capsys.readouterr().out
    assert all(e["strip"] for e in plan(tmp_path / "w")) and "scan-clean" not in said and "nearly blank: image 8\n" in said, said


def test_a_cut_through_a_drawing_goes_round_the_lettering():
    im = Image.new("RGB", (690, 4200))
    d = ImageDraw.Draw(im)
    for y in range(4200):                                     # one long picture: no row is empty
        d.line((0, y, 690, y), fill=(40, 60, 90)); d.line((0, y, 200, y), fill=(60, 80, 130))
    for y in range(1200, 1560, 12):                           # lettering where the cut would fall
        for x in range(80, 600, 24):
            d.rectangle((x, y, x + 9, y + 9), fill=(255, 255, 255))
    cuts, forced = intake.cut(im, 1380)
    assert forced and not any(1190 <= c <= 1570 for c in cuts)


def test_a_cut_can_be_moved_and_nothing_is_lost(tmp_path, capsys):
    raw, work = tmp_path / "raw", tmp_path / "w"
    raw.mkdir()
    a = np.zeros((9000, 690, 3), np.uint8)
    a[..., 0] = np.linspace(0, 250, 690)[None]                # one picture without a gap
    a[..., 1] = (np.arange(9000) // 40 % 200)[:, None]
    for i in range(3):
        Image.fromarray(a[i * 3000:(i + 1) * 3000]).save(raw / f"{i}.png")
    intake.main(["look", str(raw), "--out", str(work)])
    intake.main(["sort", str(work), str(tmp_path / "one")])
    intake.main(["sort", str(work), str(tmp_path / "two"), "--move", "2:-120"])
    pages = [[np.asarray(Image.open(p)) for p in sorted((tmp_path / d).rglob("*.png"))] for d in ("one", "two")]
    assert [len(x) for x in pages[1]][:3] == [len(pages[0][0]), len(pages[0][1]) - 120, len(pages[0][2]) + 120]
    assert np.array_equal(np.vstack(pages[1]), a) and list(work.glob("*-cuts.jpg"))
    with pytest.raises(SystemExit):
        intake.main(["sort", str(work), str(tmp_path / "three"), "--move", "2:-9000"])


def test_a_strip_cut_in_the_white_is_known_by_its_uneven_pieces(tmp_path, capsys):
    raw, real, work = tmp_path / "raw", tmp_path / "real", tmp_path / "work"
    raw.mkdir(), real.mkdir()
    r = random.Random(3)
    for i in range(8):
        page(i, size=(690, 420 + 190 * r.randrange(6))).save(real / f"{i + 1}.png")
    os.symlink(real, raw / "ep-1")                                           # and the pictures are only linked to
    intake.main(["look", str(raw), "--out", str(work)])
    assert "very different heights" in capsys.readouterr().out and all(e["strip"] for e in plan(work))


def test_a_caption_goes_with_its_picture_and_cuts_can_be_given(tmp_path, capsys):
    strip = Image.new("RGB", (700, 5000), (255, 255, 255))
    d = ImageDraw.Draw(strip)
    for a, b in ((100, 1180), (1240, 1290), (1700, 2700), (3000, 4900)):     # picture, its caption close below, the next scene far off
        d.rectangle([20, a, 680, b], fill=(40, 90, 160))
    assert intake.cut(strip, 1250)[0][0] == pytest.approx(1495, abs=3)
    raw, work, out = tmp_path / "raw", tmp_path / "work", tmp_path / "out"
    raw.mkdir()
    for i, a in enumerate(range(0, 5000, 2500)):
        strip.crop((0, a, 700, a + 2500)).save(raw / f"{i + 1}.png")
    intake.main(["look", str(raw), "--out", str(work)])
    intake.main(["sort", str(work), str(out), "--at", "1500,2850"])
    assert "cut at rows 1500,2850" in capsys.readouterr().out
    assert [Image.open(out / "raw" / f"{i:04d}.png").height for i in (1, 2, 3)] == [1500, 1350, 2150]


def test_a_gutter_drawn_as_dark_paper_is_a_gutter():
    r = np.random.default_rng(4)
    a = np.clip(np.float32([38, 34, 30]) + r.normal(0, 4, (6000, 700, 1)), 0, 255).astype(np.uint8)
    for y in (100, 1500, 2900, 4300):                                                       # four pictures of 1000 rows on one sheet of grained paper
        a[y:y + 1000] = np.asarray(page(y, (700, 1000), (190, 170, 150)))
    cuts, forced = intake.cut(Image.fromarray(a), 1400)
    assert forced == [] and [min(abs(c - g) for g in (1300, 2700, 4100)) < 60 for c in cuts] == [True] * 3


def test_a_long_page_rather_than_a_cut_through_its_picture():
    strip = Image.new("RGB", (700, 6000), (255, 255, 255))
    strip.paste(page(1, (700, 3300)), (0, 0))
    strip.paste(page(2, (700, 2400)), (0, 3500))
    ImageDraw.Draw(strip).rectangle([300, 0, 330, 3299], fill=(0, 0, 0))                     # a pillar all the way down: no empty row before the gutter
    assert 3300 < intake.cut(strip, 1400)[0][0] < 3750
    tall = Image.new("RGB", (700, 8000), (255, 255, 255))                                    # taller still: one long fall
    tall.paste(page(1, (700, 4300)), (0, 0))
    tall.paste(page(2, (700, 3400)), (0, 4500))
    ImageDraw.Draw(tall).rectangle([300, 0, 330, 4299], fill=(0, 0, 0))
    cuts, forced = intake.cut(tall, 1400)
    assert 4300 < cuts[0] < 4500 and cuts[0] not in forced


def test_a_few_pages_from_far_apart_are_not_taken_for_a_chapter(tmp_path, capsys):
    raw = tmp_path / "raw"
    raw.mkdir()
    for i in (17, 41):
        page(i).save(raw / f"v01_{i:03d}.png")
    intake.main(["look", str(raw), "--out", str(tmp_path / "work")])
    assert "jump: 17 to 41" in capsys.readouterr().out
    assert intake.jumps([f"{i}.png" for i in (1, 2, 3, 5, 10, 11)]) == [] and intake.jumps(["1.png", "2.png"]) == []
