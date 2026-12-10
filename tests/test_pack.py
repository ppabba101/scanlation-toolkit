"""What an archive tells a reader app, the record inside it, and the source-type mark in its pages.
Every page is drawn here. No model, no paid call."""
import io
import json
import os
import subprocess
import sys
import zipfile

import pytest
from PIL import Image, ImageChops, ImageDraw, features

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
import pack  # noqa: E402

MARK = "compositeWithTrainedAlgorithmicMedia"
# the order the ComicInfo schema lists its elements in (it is a sequence), for the ones written here
SCHEMA_ORDER = ["Title", "Series", "Number", "Count", "Volume", "Summary", "Notes", "Year", "Month", "Day", "Translator", "Tags", "Web",
                "PageCount", "LanguageISO", "Manga"]


def run(*args):
    return subprocess.run([sys.executable, os.path.join(TOOLS, "pack.py")] + [str(a) for a in args], capture_output=True, text=True)


def draw_page(i, size=(600, 900), colour=False):
    """A page with panels, a balloon and grain: enough texture that a lossy codec has something to lose."""
    im = Image.new("RGB", size, "white")
    g = ImageDraw.Draw(im)
    for k in range(6):
        x, y = 40 + 85 * ((i * 3 + k) % 6), 60 + 130 * k
        g.rectangle([x, y, x + 150, y + 100], outline="black", width=4)
        g.line([(x, y), (x + 150, y + 100)], fill=(90, 90, 90), width=3)
    g.ellipse([330, 40 + 20 * i, 560, 190 + 20 * i], fill="white", outline="black", width=4)
    if colour:
        g.rectangle([60, 700, 260, 840], fill=(200, 40, 40))
    grain = Image.effect_noise(size, 14)
    return Image.merge("RGB", [ImageChops.add(c, grain, 1, -128) for c in im.split()])


@pytest.fixture()
def pages(tmp_path):
    d = tmp_path / "ch1"
    d.mkdir()
    for i in range(1, 5):
        draw_page(i, colour=i == 3).save(d / f"p{i}.png")
    return d


def read(archive, name):
    with zipfile.ZipFile(archive) as z:
        return z.read(name)


def page_names(archive):
    with zipfile.ZipFile(archive) as z:
        return sorted(n for n in z.namelist() if os.path.splitext(n)[1] in pack.IMG_EXT)


# ---- what a reader app sees

def test_every_tag_given_is_written_in_schema_order_and_the_reading_direction_is_unchanged(pages, tmp_path):
    out = tmp_path / "a.cbz"
    r = run("make", pages, "--out", out, "--manga", "--series", "A & B", "--volume", 2, "--number", 13, "--title", "The <First> Step",
            "--translator", "machine translation (not reviewed by a person)", "--language", "en", "--tags", "machine translated, test",
            "--summary", "Two people talk.", "--count", 40, "--web", "https://example.org/x?a=1&b=2", "--date", "2026-01-02", "--notes", "A note.")
    assert r.returncode == 0, r.stderr
    ci = read(out, "ComicInfo.xml").decode()
    at = [ci.index(f"<{k}>") for k in SCHEMA_ORDER]
    assert at == sorted(at), ci
    for line in ("<Manga>YesAndRightToLeft</Manga>", "<Translator>machine translation (not reviewed by a person)</Translator>",
                 "<LanguageISO>en</LanguageISO>", "<Tags>machine translated, test</Tags>", "<Count>40</Count>", "<Year>2026</Year>",
                 "<Month>1</Month>", "<Day>2</Day>", "<Series>A &amp; B</Series>", "<Title>The &lt;First&gt; Step</Title>",
                 "<Web>https://example.org/x?a=1&amp;b=2</Web>", "<PageCount>4</PageCount>"):
        assert line in ci, line
    info = run("info", out)
    assert "Translator: machine translation (not reviewed by a person)" in info.stdout and "LanguageISO: en" in info.stdout


def test_a_tag_with_no_value_is_left_out(pages, tmp_path):
    out = tmp_path / "a.cbz"
    assert run("make", pages, "--out", out, "--manga", "--translator", "", "--tags", "").returncode == 0
    ci = read(out, "ComicInfo.xml").decode()
    assert "<Manga>YesAndRightToLeft</Manga>" in ci and "<PageCount>4</PageCount>" in ci
    for tag in ("Translator", "LanguageISO", "Tags", "Summary", "Count", "Web", "Year", "Notes", "Series"):
        assert f"<{tag}>" not in ci, tag


def test_a_date_that_is_not_a_date_is_refused_with_the_form_to_use(pages, tmp_path):
    r = run("make", pages, "--out", tmp_path / "a.cbz", "--date", "December 2026")
    assert r.returncode == 1 and "YYYY-MM-DD" in r.stderr and not (tmp_path / "a.cbz").exists()


# ---- the record inside the archive

def test_the_provenance_record_goes_in_and_survives_a_repack(pages, tmp_path):
    rec = tmp_path / "rec.json"
    rec.write_text(json.dumps({"review": {"pages": 4, "approved_by_a_person": 1}, "rights": {"statement": "drawn for this test"}}))
    first, small = tmp_path / "a.cbz", tmp_path / "small.cbz"
    assert run("make", pages, "--out", first, "--preset", "lossless", "--provenance", rec, "--manga").returncode == 0
    assert json.loads(read(first, "provenance.json"))["rights"]["statement"] == "drawn for this test"
    assert run("make", first, "--out", small, "--preset", "small").returncode == 0      # an archive made smaller keeps its record
    assert json.loads(read(small, "provenance.json")) == json.loads(rec.read_text())
    assert "<Manga>YesAndRightToLeft</Manga>" in read(small, "ComicInfo.xml").decode()
    assert "provenance.json: 1 of 4 pages approved by a person when packed" in run("info", small).stdout
    assert len(page_names(small)) == 4, "the record is not counted as a page"


def test_a_provenance_file_that_is_not_a_json_object_is_refused(pages, tmp_path):
    bad = tmp_path / "rec.json"
    bad.write_text("[1, 2]")
    r = run("make", pages, "--out", tmp_path / "a.cbz", "--provenance", bad)
    assert r.returncode == 1 and "one JSON object" in r.stderr and not (tmp_path / "a.cbz").exists()


# ---- the source type in each page

CODECS = [("lossless", []), ("lossless", ["--image", "png"]), ("high", []), ("high", ["--image", "jpeg"])] + \
    ([("high", ["--image", "avif"])] if features.check("avif") else [])


@pytest.mark.parametrize("preset,extra", CODECS, ids=[f"{p}-{(e or ['', 'webp'])[1]}" for p, e in CODECS])
def test_the_source_type_is_written_into_every_re_encoded_page_and_read_back_from_the_file(pages, tmp_path, preset, extra):
    out = tmp_path / "a.cbz"
    r = run("make", pages, "--out", out, "--preset", preset, "--source-type", MARK, "--no-comicinfo", *extra)
    assert r.returncode == 0, r.stderr
    assert f"source type {MARK} in 4 of 4 pages" in r.stdout
    for n in page_names(out):
        data = read(out, n)
        assert ("http://cv.iptc.org/newscodes/digitalsourcetype/" + MARK).encode() in data, n
        with Image.open(io.BytesIO(data)) as im:
            assert pack.source_type(im) == MARK, n                   # parsed from the image's own XMP, not from a side file
    assert f"source type {MARK}: in 4 of 4 pages" in run("info", out).stdout


def test_pages_whose_bytes_are_kept_cannot_take_the_mark_and_the_tool_says_so(pages, tmp_path):
    out = tmp_path / "a.cbz"
    r = run("make", pages, "--out", out, "--source-type", MARK, "--no-comicinfo")       # the default: bytes untouched
    assert r.returncode == 0 and "4 page(s) kept their own bytes and carry no source-type mark" in r.stdout
    assert read(out, "001.png") == (pages / "p1.png").read_bytes()
    with Image.open(io.BytesIO(read(out, "001.png"))) as im:
        assert pack.source_type(im) is None


def test_a_mark_already_in_a_page_survives_being_made_smaller_and_no_other_metadata_does(pages, tmp_path):
    marked, small = tmp_path / "a.cbz", tmp_path / "small.cbz"
    assert run("make", pages, "--out", marked, "--preset", "lossless", "--source-type", MARK, "--no-comicinfo").returncode == 0
    r = run("make", marked, "--out", small, "--preset", "small", "--image", "jpeg")     # no --source-type this time
    assert r.returncode == 0 and f"source type {MARK} in 4 of 4 pages" in r.stdout
    for n in page_names(small):
        with Image.open(io.BytesIO(read(small, n))) as im:
            assert pack.source_type(im) == MARK
    with Image.open(io.BytesIO(read(small, "001.jpg"))) as im:
        assert im.info["xmp"] == pack.xmp_packet(MARK), "only the source type is carried, in a packet written here"


def test_a_bad_source_type_is_refused(pages, tmp_path):
    r = run("make", pages, "--out", tmp_path / "a.cbz", "--source-type", "made by ai")
    assert r.returncode != 0 and MARK in r.stderr
