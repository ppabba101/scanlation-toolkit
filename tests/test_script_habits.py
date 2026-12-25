"""A stretch of a chapter script that leaves out its full stops is named to the editor, and nothing else is."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rig"))
import chapter  # noqa: E402


def script(bare=(), pages=12):
    return {"lines": [{"p": f"p{p:03d}", "n": f"{p:03d}.{i}", "ja": "x", "kind": "dialogue",
                       "en": "We are going home now" + ("" if p in bare else ".")} for p in range(1, pages + 1) for i in range(1, 6)]}


def test_a_stretch_without_stops_is_named_with_its_lines():
    said = chapter.habits(script(bare=(5, 6, 7)))
    assert "p006" in said and "006.3" in said and "p001" not in said and "001.1" not in said


def test_an_even_chapter_is_left_alone():
    assert chapter.habits(script()) == ""


def test_a_chapter_that_never_uses_stops_has_chosen_so():
    assert chapter.habits(script(bare=range(1, 13))) == ""


def test_short_words_and_trailing_quotes_do_not_count():
    s = script()
    for x in s["lines"][20:40]:
        x["en"] = "Yes" if x["n"].endswith("1") else "\u201cWe are going home.\u201d"
    assert chapter.habits(s) == ""
