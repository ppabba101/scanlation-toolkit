"""Lines the original prints in one size stand in one size across the pages of a group (mtlib/samesize.py)."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "..", "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import samesize  # noqa: E402

LONG, WORD = "가나다라마바사", "응"


def page(root, name, rows):
    d = root / name
    d.mkdir()
    (d / "job.json").write_text(json.dumps({"regions": [{"id": i, "ja": ja} for i, _, _, ja in rows]}))
    (d / "final.png.letter.json").write_text(json.dumps({"regions": [
        {"id": i, "status": "set", "mode": "fit", "role": "dialogue", "style": "speech", "size": s, "src_glyph": src, "lines": ["Hello there"]} for i, s, src, _ in rows]}))
    return str(d)


def pages(root, *sizes):
    return [page(root, f"p{n:03d}", [("b1", s, src, ja)]) for n, (s, src, ja) in enumerate(sizes, 1)]


def test_a_line_that_stands_apart_is_asked_about_once(tmp_path):
    P = pages(tmp_path, (36, 44, LONG), (37, 44, LONG), (36, 45, LONG), (30, 44, LONG), (43, 44, LONG))
    got = samesize.asked_once(str(tmp_path), P)
    assert list(got) == ["p004", "p005"] and got["p004"][0][0] == "size@b1" and "mostly about 36" in got["p004"][0][1]
    assert samesize.asked_once(str(tmp_path), P) == {}


def test_what_the_original_prints_apart_stays_apart(tmp_path):
    assert samesize.asked_once(str(tmp_path), pages(tmp_path, *[(36, 44, LONG)] * 4, (22, 26, LONG), (60, 75, LONG))) == {}


def test_one_syllable_measures_too_small_to_excuse_a_small_line(tmp_path):
    assert list(samesize.asked_once(str(tmp_path), pages(tmp_path, *[(36, 44, LONG)] * 4, (28, 17, WORD)))) == ["p005"]


def test_few_lines_tell_nothing(tmp_path):
    assert samesize.asked_once(str(tmp_path), pages(tmp_path, (36, 44, LONG), (28, 44, LONG), (44, 44, LONG))) == {}


def test_a_line_whose_original_was_not_measured_counts_too(tmp_path):
    got = samesize.asked_once(str(tmp_path), pages(tmp_path, *[(38, None, LONG)] * 5, (31, None, LONG)))
    assert list(got) == ["p006"] and "was not measured" in got["p006"][0][1]


def test_the_command_lists_them_side_by_side(tmp_path):
    P = pages(tmp_path, *[(36, 44, LONG)] * 4, (30, 44, LONG))
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "sizes", *P], capture_output=True, text=True)
    assert r.returncode == 0 and "usual size 36 px" in r.stdout and r.stdout.count("<- apart") == 1, r.stdout + r.stderr


def faced(root, name, font, role):
    """One speech balloon in a chapter whose sheet sets speech in Barlow Medium; `font` is what the job asks for this line alone."""
    (root / "styles.json").write_text(json.dumps({"fonts": {"dialogue": "Medium.ttf"}, "styles": {"speech": {"font": "dialogue"}, "sign": {"font": "Medium.ttf"}}}))
    d = root / name
    d.mkdir()
    (d / "job.json").write_text(json.dumps({"regions": [{"id": "b1", "ja": LONG, "style": "speech", **({"font": font} if font else {})}]}))
    (d / "final.png.letter.json").write_text(json.dumps({"regions": [{"id": "b1", "status": "set", "mode": "fit", "role": role, "style": "speech", "size": 36, "src_glyph": 44,
                                                                       "font": os.path.basename(font or "Medium.ttf"), "stroke_px": 2.4, "src_stroke_px": 2.3, "lines": ["Thanks."]}]}))
    return str(d)


def test_a_line_that_was_given_a_face_of_its_own_is_asked_about(tmp_path):
    P = [faced(tmp_path, "p001", None, "dialogue"), faced(tmp_path, "p002", "../fonts/Regular.ttf", "../fonts/Regular.ttf")]
    got = samesize.asked_once(str(tmp_path), P)
    assert list(got) == ["p002"] and got["p002"][0][0] == "face@b1"
    assert "Regular.ttf" in got["p002"][0][1] and "Medium.ttf everywhere else" in got["p002"][0][1]
    assert samesize.asked_once(str(tmp_path), P) == {}


def test_a_face_that_comes_in_while_something_else_is_mended_is_asked_about_too(tmp_path):
    """The question was spent on the first look, when all was well; the lighter cut came with the first mending and stayed."""
    P = [faced(tmp_path, "p001", None, "dialogue"), faced(tmp_path, "p002", None, "dialogue")]
    assert samesize.asked_once(str(tmp_path), P) == {}
    (tmp_path / "p002").rename(tmp_path / "old")
    P[1] = faced(tmp_path, "p002", "../fonts/Light.ttf", "../fonts/Light.ttf")
    got = samesize.asked_once(str(tmp_path), P)
    assert list(got) == ["p002"] and "Light.ttf" in got["p002"][0][1]
    assert samesize.asked_once(str(tmp_path), P) == {}, "once for a face"


def test_the_face_of_the_style_named_as_a_file_is_the_same_face(tmp_path):
    assert samesize.asked_once(str(tmp_path), [faced(tmp_path, "p001", "../fonts/Medium.ttf", "../fonts/Medium.ttf")]) == {}


def test_a_line_with_its_own_face_still_counts_for_the_size(tmp_path):
    assert [e["size"] for e in samesize.lines(faced(tmp_path, "p001", "../fonts/Regular.ttf", "../fonts/Regular.ttf"))] == [36.0]
