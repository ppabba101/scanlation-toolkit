"""What the leftover question is told: the English that belongs at each spot."""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools"))
from mtlib import read  # noqa: E402

INV = {"items": [{"id": "s1", "kind": "sfx", "box": [10, 10, 90, 60], "text": "DUM\u2013"}, {"id": "s2", "kind": "sfx", "box": [10, 100, 90, 150]}]}


def test_the_reader_is_told_that_a_dash_belongs_to_the_word(monkeypatch, tmp_path):
    """A hold dash drawn as part of DUM\u2013 was called a Korean bar left standing seven times in one chapter: the reader had never been told the word."""
    asked = []

    def answer(model, prompt, image, timeout, kind, *a):
        asked.append((kind, prompt))
        if kind == "leftover":
            return json.dumps([{"row": 1, "leftover": True, "size": "clear", "what": "pale bar", "where": "right of the M"}])
        return json.dumps({"kind": "none", "noticeable": False, "why": "the dash of the word"})
    monkeypatch.setattr(read, "_ask", answer)
    src, fin = np.zeros((200, 100, 3), np.uint8), np.full((200, 100, 3), 200, np.uint8)
    where: list = []
    read.lettering_boxes(INV, where)
    got = read.find_leftovers("m", src, fin, where, 5, read.lettering_words(INV), str(tmp_path))
    first, second = (next(p for k, p in asked if k == n) for n in ("leftover", "leftover-confirm"))
    assert 'row 1: "DUM\u2013"' in first and "row 2" not in first and read.MARKS in first
    assert '"DUM\u2013"' in second and read.MARKS in second
    assert [x["size"] for x in got] == ["speck"]
    n = len(asked)
    read.find_leftovers("m", src, fin, where, 5, read.lettering_words(INV), str(tmp_path))
    assert len(asked) == n                                                       # the same spot with the same words is not asked twice
    INV2 = json.loads(json.dumps(INV)); INV2["items"][0]["text"] = "DUM"
    read.find_leftovers("m", src, fin, where, 5, read.lettering_words(INV2), str(tmp_path))
    assert len(asked) > n                                                        # another word is another question
