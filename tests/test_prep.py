"""`mt prep --chapter`: a page is set up from the reader's list and the chapter's script, and nobody is asked anything.
Synthetic pages only; no model, no network, no paid call."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import balloons, prep  # noqa: E402

DEAD = {"MT_IMAGE_BASE_URL": "http://127.0.0.1:9/v1", "MT_IMAGE_API_KEY": "none", "MT_READER_CMD": "false"}


def column(page, x, y, n, size=20, ink=0, pen=3):
    """A column of marks about as big and as dark as printed characters. Returns its box."""
    for k in range(n):
        t = y + k * (size + 4)
        cv2.rectangle(page, (x, t), (x + size, t + size), ink, pen)
        cv2.line(page, (x + 3, t + size // 2), (x + size - 3, t + size // 2), ink, pen)
    return [x - 2, y - 2, x + size + 2, y + n * (size + 4)]


def test_a_white_strip_on_a_dark_or_toned_panel_is_not_light_lettering():
    for ground in (15, 150):
        page = np.full((500, 400), ground, np.uint8)
        page[110:300, 180:222] = 255                                   # hardly wider than the text on it
        column(page, 192, 120, 7, size=17, pen=1)
        box = [178, 108, 224, 302]                                     # a reader's box, round the strip and not only its text
        interior, text, info = balloons._find_balloon(page, box)
        assert not info["light_on_dark"] and info["ground"] > 235, (ground, info)
        assert interior[116:294, 185:218].mean() > 0.95                # the strip is the balloon ...
        assert interior[:, :170].sum() == 0 and interior[:, 232:].sum() == 0      # ... and the panel is not


def test_white_lettering_on_black_is_still_light_on_dark():
    page = np.full((500, 400), 10, np.uint8)
    box = column(page, 190, 120, 7, ink=255)
    assert balloons._find_balloon(page, box)[2]["light_on_dark"]


def test_pages_are_set_up_from_the_chapter_script(tmp_path):
    d = tmp_path / "p007"
    (d / "work").mkdir(parents=True)
    page = np.full((900, 700), 255, np.uint8)
    pieces = []
    for (cx, cy), ja, n in (((520, 200), "もう行くの？", 6), ((180, 220), "……", 0), ((350, 650), "外は雨だよ", 5)):
        cv2.ellipse(page, (cx, cy), (110, 150), 0, 0, 360, 0, 3)
        if n:
            box = column(page, cx - 10, cy - 70, n)
        else:
            [cv2.circle(page, (cx, cy - 30 + 12 * k), 3, 0, -1) for k in range(6)]
            box = [cx - 8, cy - 38, cx + 8, cy + 38]
        pieces.append({"kind": "dialogue", "box": [int(v) for v in box], "ja": ja, "note": ""})
    cv2.imwrite(str(d / "source.png"), cv2.cvtColor(page, cv2.COLOR_GRAY2BGR))
    (d / "work" / "secondread.json").write_text(json.dumps({"pieces": pieces}))
    (tmp_path / "chapter-script.json").write_text(json.dumps({"lines": [
        {"p": "v01_006", "n": "006.1", "ja": "もう行くの？", "who": "Wrong page", "en": "No."},
        {"p": "v01_007", "n": "007.1", "ja": "もう行くの？", "who": "Ken", "en": "Leaving already?"},
        {"p": "v01_007", "n": "007.2", "ja": "……", "who": "Aya", "en": "......"},
        {"p": "v01_007", "n": "007.4", "ja": "外は雨だよ", "who": "Ken", "en": "It's raining out.",
         "voice": {"voice": "Ken on the telephone", "also": ["009.2"], "style": "phone", "why": "angular balloons"}}]}))
    (tmp_path / "styles.json").write_text(json.dumps({"styles": {"phone": {"when": "a voice from the telephone", "font": "narration"}}}))
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "prep", "p007", "--chapter", "chapter-script.json"], cwd=tmp_path, capture_output=True, text=True, env={**os.environ, **DEAD})
    assert r.returncode == 0, r.stderr
    R = {x["id"]: x for x in json.load(open(d / "job.json"))["regions"]}
    assert {k: v.get("text") for k, v in R.items()} == {"b1": "Leaving already?", "b2": "", "b4": "It's raining out."}, r.stdout     # called after the script's lines; silence stays as drawn
    assert R["b4"].get("style") == "phone" and R["b1"].get("style") != "phone", r.stdout                                                      # one voice, one look on every page
    who = {e["id"]: e.get("speaker") for e in json.load(open(d / "inventory.json"))["items"]}
    assert who == {"b1": "Ken", "b2": "Aya", "b4": "Ken"}
    assert (d / "work" / "draft.png").exists() and not (d / "final.png").exists(), r.stdout


def test_a_line_the_script_does_not_have_gets_a_free_name(tmp_path):
    (tmp_path / "work").mkdir()
    P = [{"kind": "dialogue", "box": [0, 0, 9, 9], "ja": ja} for ja in ("おはよう", "知らない声だ")]
    (tmp_path / "work" / "secondread.json").write_text(json.dumps({"pieces": P}))
    got = prep.draft(str(tmp_path), [{"n": "007.1", "ja": "全然ちがう話", "en": "x"}, {"n": "007.2", "ja": "おはよう", "who": "Aya", "en": "Morning."}])
    assert [r["id"] for r in got["regions"]] == ["b2", "b3"]
