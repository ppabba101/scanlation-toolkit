"""A whole group in another size than the groups before it: nobody inside it can see that. Invented lines, no model."""
import json
import os
import sys
import time

from PIL import Image

from test_owner import owned, rig

import gate  # noqa: E402

sys.path.append(os.path.join(os.path.dirname(rig.HERE), "skills", "manga-localize", "tools"))
from mtlib import samesize  # noqa: E402


def page(d, sizes, src=30, style="thought", w=600):
    os.makedirs(d, exist_ok=True)
    Image.new("RGB", (w, 900)).save(os.path.join(d, "source.png"))
    R = [{"id": f"b{i}", "status": "set", "mode": "fit", "role": "thought", "style": style, "size": z, "src_glyph": src, "lines": ["a line of", "calm talk"]} for i, z in enumerate(sizes)]
    json.dump({"regions": R}, open(os.path.join(d, "final.png.letter.json"), "w"))
    json.dump({"regions": [{"id": r["id"], "ja": "これは普通の台詞です", "text": "x"} for r in R]}, open(os.path.join(d, "job.json"), "w"))
    return str(d)


def test_a_group_that_is_small_as_a_whole_is_told_once(tmp_path):
    others = [page(tmp_path / "g1" / f"p00{i}", (34, 35)) for i in (1, 2)]
    ours = [page(tmp_path / "g2" / f"p00{i}", (30, 30)) for i in (3, 4)]
    said = samesize.against(str(tmp_path / "g2"), ours, others)
    (key, words), = said["p003"]
    assert key == "sizes@thought" and "about 30 px" in words and "about 34" in words and "p004 b1" in words and "shrink" in words
    assert samesize.against(str(tmp_path / "g2"), ours, others) == {}, "an answer ends the matter"


def test_where_the_original_differs_or_too_little_is_known_nothing_is_said(tmp_path):
    others = [page(tmp_path / "g1" / f"p00{i}", (34, 35)) for i in (1, 2)]
    say = lambda name, *a, **k: samesize.against(str(tmp_path / name), [page(tmp_path / name / f"p00{i}", *a, **k) for i in (3, 4)], others)  # noqa: E731
    assert say("printed-smaller", (30, 30), src=26) == {}
    assert say("near-enough", (33, 32)) == {}
    assert say("another-kind", (20, 20), style="caption") == {}
    assert say("twice-as-wide", (69, 68), src=60, w=1200) == {}, "sizes are held against the width of the page"
    assert samesize.against(str(tmp_path / "g9"), [page(tmp_path / "g9" / "p003", (30, 30))], others) == {}, "two lines tell nothing"


def test_only_groups_checked_earlier_are_the_measure(tmp_path):
    root = owned(tmp_path, chapters=(("ch1", 6),), group_pages=2)
    r = rig.Run(str(root))
    Q = r.queue()
    for k, g in enumerate(Q):
        for name in g["folders"]:
            page(os.path.join(r.gdir(g), name), (30, 30) if k else (34, 35))
    now = time.time()
    for k, g in enumerate(Q[:2]):
        f = os.path.join(r.gdir(g), "gate-1.json")
        open(f, "w").write("{}")
        os.utime(f, (now - 100 + k, now - 100 + k))
    seen = [{os.path.basename(os.path.dirname(d)) for d in gate.Gate(gate.settings(r), r.gdir(g)).before_us()} for g in Q]
    assert seen == [set(), {Q[0]["id"]}, {Q[0]["id"], Q[1]["id"]}], "two groups that looked at each other would trade sizes"
