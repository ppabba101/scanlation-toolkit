"""What `mt secondread` leaves in a page folder reaches the reviewer: lettering the inventory lacks, and lettering
still in Japanese on the finished page, each as a question with its box. Drawn pages and a stand-in reader on
127.0.0.1 only: no model, no paid call."""
import argparse
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import review  # noqa: E402
from demo_pages import B1, S1, make_page  # noqa: E402
from mtlib import read  # noqa: E402
from test_translation_check import reader  # noqa: E402,F401

MISSED = [400, 120, 520, 260]                                       # open space the drawn page's inventory says nothing about
LEFT = [420, 640, 560, 760]


def saved(d, name, *pieces):
    os.makedirs(d / "work", exist_ok=True)
    json.dump({"model": "reader-x", "pieces": list(pieces)}, open(d / "work" / name, "w"), ensure_ascii=False)


def indexed(tmp_path, d):
    rv = review.Review(str(tmp_path / "run"))
    rv.index([str(d)])
    return rv, [n for n in rv.notes().values() if n["by"] == "check:secondread"]


def test_a_piece_the_inventory_lacks_and_one_left_in_japanese_become_questions_with_their_boxes(tmp_path):
    d = tmp_path / "ch1" / "p001"
    make_page(str(d))
    saved(d, "secondread.json",
          {"kind": "dialogue", "box": [B1[0] + 20, B1[1] + 20, B1[2] - 20, B1[3] - 20], "ja": "こんにちは"},        # a balloon the inventory has
          {"kind": "effect", "box": [S1[0] - 10, S1[1], S1[2], S1[3] + 10], "ja": "ドン"},                          # its drawn effect
          {"kind": "effect", "box": MISSED, "ja": "ワー", "note": "hollow, cut by the panel edge"},
          {"kind": "effect", "box": "nowhere", "ja": "?"})
    saved(d, "secondread-final.json",
          {"kind": "sign", "box": LEFT, "ja": "営業中", "note": "a shop sign"},
          {"kind": "dialogue", "box": list(B1), "ja": "HELLO THERE"})                                              # the new English: not a leftover
    before = review.rgb(str(d / "final.png"))
    rv, notes = indexed(tmp_path, d)
    assert sorted(n["box"] for n in notes) == sorted([MISSED, LEFT])
    assert all(n["status"] == "proposed" and n["kind"] == "japanese-left" and n["region"] is None for n in notes)
    missed = next(n for n in notes if n["box"] == MISSED)
    assert "the inventory does not list" in missed["say"] and "ワー" in missed["say"] and "hollow" in missed["say"] and "reader-x" in missed["say"]
    left = next(n for n in notes if n["box"] == LEFT)
    assert "finished page" in left["say"] and "営業中" in left["say"]
    assert np.array_equal(review.rgb(str(d / "final.png")), before), "a finding changes nothing by itself"
    # confirmed, it is an agent's job (there is no line to re-set); dismissed, it does not come back
    rv.status(missed["id"], "open")
    assert rv.lane(rv.note(missed["id"]), None) == "agent"
    rv.status(left["id"], "dismissed")
    assert rv.index([])[1] == 0, "a finding already acted on is not filed again"


def test_two_pieces_that_read_the_same_in_different_places_are_two_questions(tmp_path):
    d = tmp_path / "ch1" / "p001"
    make_page(str(d))
    saved(d, "secondread.json", {"kind": "effect", "box": MISSED, "ja": "?"}, {"kind": "effect", "box": LEFT, "ja": "?"})
    _, notes = indexed(tmp_path, d)
    assert sorted(n["box"] for n in notes) == sorted([MISSED, LEFT])


def test_a_piece_missed_and_still_on_the_finished_page_is_asked_about_once(tmp_path):
    d = tmp_path / "ch1" / "p001"
    make_page(str(d))
    saved(d, "secondread.json", {"kind": "effect", "box": MISSED, "ja": "ワー"})
    saved(d, "final.read.json", {"kind": "effect", "box": [MISSED[0] + 6, MISSED[1], MISSED[2], MISSED[3] - 4], "ja": "ワー"})
    _, notes = indexed(tmp_path, d)
    assert len(notes) == 1 and "finished page" in notes[0]["say"]


def test_a_page_whose_reads_found_nothing_new_and_one_with_no_reads_raise_nothing(tmp_path):
    d, e = tmp_path / "ch1" / "p001", tmp_path / "ch1" / "p002"
    make_page(str(d))
    make_page(str(e))
    saved(d, "secondread.json", {"kind": "dialogue", "box": list(B1), "ja": "こんにちは"})
    saved(d, "secondread-final.json")
    (e / "work").mkdir()
    (e / "work" / "secondread.json").write_text("not json")
    rv = review.Review(str(tmp_path / "run"))
    rv.index([str(d), str(e)])
    assert not [n for n in rv.notes().values() if n["by"] == "check:secondread"]


def test_the_file_the_command_writes_is_the_file_the_review_reads(tmp_path, reader):  # noqa: F811
    d = tmp_path / "ch1" / "p001"
    make_page(str(d))
    reader.content = json.dumps([{"kind": "effect", "box": MISSED, "ja": "ワー", "note": "big hollow shapes"},
                                 {"kind": "dialogue", "box": list(B1), "ja": "こんにちは"}], ensure_ascii=False)
    read.cmd_secondread(argparse.Namespace(image=str(d / "source.png"), out=str(d / "work" / "secondread.json"), inventory=[str(d / "inventory.json")],
                                           model="reader-x", scale=1.0, min_overlap=0.15, timeout=20))
    _, notes = indexed(tmp_path, d)
    assert [n["box"] for n in notes] == [MISSED]
