"""A name the glossary misread by one character is found and corrected before a chapter is written (rig/spelling.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "rig"))
import spelling  # noqa: E402

L = lambda *t: [{"n": f"001.{i}", "p": "001", "ja": x} for i, x in enumerate(t, 1)]  # noqa: E731


def book():
    return {"characters": [{"ja": "김민준", "en": "Kim Min-jun", "variants": ["Min-jun", "Curls"], "note": "Boy with curly hair."}, {"ja": "이서연", "en": "Lee Seo-yeon"}],
            "terms": [{"ja": "안경", "en": "Curls", "note": "Used of Min-jun by the others."}]}


def test_found_when_only_a_near_name_stands_there():
    got = spelling.near(book(), L("우리 반 김만준, 별명은 안경.", "이서연 봤어?"))
    assert [(c["en"], w) for c, w, _ in got] == [("Kim Min-jun", "김만준")]


def test_quiet_when_the_name_or_the_given_name_is_there():
    assert spelling.near(book(), L("김민준! 김만준?")) == []
    assert spelling.near(book(), L("민준아, 김만준이 왔어")) == []
    assert spelling.near(book(), L("아무도 없다")) == []


def test_the_page_wins_and_the_nickname_stays():
    g = book()
    asked = spelling.near(g, L("우리 반 김만준"))
    a = {"glossary": "김민준", "page": "김만준", "same": True, "ja": "김만준", "en": "Kim Man-jun", "variants": ["Man-jun"]}
    assert spelling.correct(g, [a], asked) == [("Kim Min-jun", "Kim Man-jun")]
    c = g["characters"][0]
    assert (c["ja"], c["en"], c["variants"]) == ("김만준", "Kim Man-jun", ["Man-jun", "Curls"]) and c["was"] == ["Kim Min-jun", "Min-jun"]
    assert g["terms"][0]["note"] == "Used of Man-jun by the others."


def test_an_answer_that_was_not_asked_for_changes_nothing():
    g = book()
    asked = spelling.near(g, L("우리 반 김만준"))
    for a in ({"glossary": "이서연", "page": "이서현", "same": True, "ja": "이서현", "en": "X"}, {"glossary": "김민준", "page": "김만준", "same": False, "en": ""},
              {"glossary": "김민준", "page": "김만준", "same": True, "ja": "박만준", "en": "X"}):
        assert spelling.correct(g, [a], asked) == []
    assert g == book()


def test_ordinary_words_and_titles_are_not_names():
    g = {"characters": [{"ja": "田中律", "en": "Tanaka Ritsu"}, {"ja": "かつら", "en": "Katsura"}, {"ja": "耕ちゃん", "en": "Ko-chan"}]}
    assert spelling.near(g, L("田中さんでしょうか", "田中家の人", "行ったのかしら", "お姉ちゃん")) == []
    assert [w for _, w, _ in spelling.near(g, L("田中津です"))] == ["田中津"]
