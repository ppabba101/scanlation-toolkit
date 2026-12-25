"""The finished book as words (rig/book.py). All lines are invented; every agent is a Python stand-in."""
import json
import os
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from test_owner import owned, queue, rig

import book  # noqa: E402  (rig/ is on the path once test_runner is imported)
import chapter  # noqa: E402

LINES = {"ch1": {"p001": [("b1", "橋の下で待っているぞ", "I'll be waiting under the bridge."), ("b2", "おはよう", "Morning.")],
                 "p002": [("b1", "灯台守は帰らなかった", "The lighthouse keeper never came back.")]},
         "ch2": {"p001": [("b1", "橋の下で待っているぞ、と言った", "He said he'd wait by the river."), ("b2", "おはよう", "Good morning!")],
                 "p002": [("b1", "灯台守を見たよ", "I saw the watchman.")]}}

FIRST = r'''
import glob, json, os, subprocess, sys
for i in range(1, 9):
    out = subprocess.run([sys.executable, "next.py"], capture_output=True, text=True).stdout
    if os.path.exists("notebook.json"):
        break
    open(f"notes-{i}.txt", "w").write("NOW\nthe keeper is a stranger; I saw " + str(out.count(" | ")) + " lines")
'''
EDITOR = r'''
import json
t = open("chapter.txt").read()
assert "I saw" in open("reader-english.txt").read() and "I saw" in open("reader-original.txt").read()
n = next(l.split(" | ")[0] for l in t.splitlines() if "灯台守を" in l)
json.dump([{"n": [n], "kind": "link", "truth": "it is the lighthouse keeper of chapter 1", "reader": "some watchman", "sure": "sure", "weight": "story", "look": "",
            "fix": [{"n": n, "en": "I saw the lighthouse keeper."}]}], open("findings.json", "w"))
'''
MENDER = r'''
import cv2, glob, json, os, re
t = open("brief.txt").read()
spots = re.findall(r"(p\d+): .*\[key ([^\]]+)\]", t)
assert spots and "lighthouse keeper" in t
for p, key in spots:
    assert os.path.exists(p + "/source.png")
    j = json.load(open(p + "/job.json")); j["regions"][0]["text"] = "I saw the lighthouse keeper."; json.dump(j, open(p + "/job.json", "w"))
    im = cv2.imread(p + "/final.png"); im[5:9, 5:9] = 0; cv2.imwrite(p + "/final.png", im)
    json.dump({key: "fixed: set"}, open(p + "/work/answers.json", "w"))
'''


@pytest.fixture
def done(tmp_path):
    """Two finished chapters of two pages, one page to a group."""
    root = owned(tmp_path, reader="import json\njson.dump({}, open('answer.json', 'w'))\n", mender=MENDER, chapters=(("ch1", 2), ("ch2", 2)), smudge=False, group_pages=1, end_read="false")
    (root / "first.py").write_text(FIRST)
    (root / "editor.py").write_text(EDITOR)
    cfg = (root / "run.toml").read_text()
    for key, name in (("novice_command", "first.py"), ("editor_command", "editor.py")):
        cfg = cfg.replace(f'{key} = ""', f"{key} = '{sys.executable} {root}/{name}'")
    (root / "run.toml").write_text(cfg)
    rig.Run(str(root)).run()
    for g in queue(root):
        for p in g["folders"]:
            d = root / "groups" / g["id"] / p
            (d / "work").mkdir(exist_ok=True)
            Image.new("RGB", (600, 900), "white").save(d / "work" / "clean.png")
            (d / "final.png.letter.json").write_text('{"image": "work/clean.png"}')
            (d / "job.json").write_text(json.dumps({"regions": [{"id": i, "ja": j, "text": e} for i, j, e in LINES[g["chapter"]][p]] + [{"id": "s1", "ja": "ザッ", "text": "SKFF", "mode": "gloss"}]}))
    return root


def test_the_finished_lines_in_reading_order(done):
    L = book.finished(rig.Run(str(done)))
    assert [(x["c"], x["p"], x["id"]) for x in L] == [("ch1", "p001", "b1"), ("ch1", "p001", "b2"), ("ch1", "p002", "b1"), ("ch2", "p001", "b1"), ("ch2", "p001", "b2"), ("ch2", "p002", "b1")]


def test_a_chapters_writer_hears_the_line_it_comes_back_to_and_not_the_greeting(done):
    r = rig.Run(str(done))
    text = book.earlier(r, "ch2", [{"ja": j} for p in LINES["ch2"].values() for _, j, _ in p])
    assert "I'll be waiting under the bridge." in text and "never came back" in text and "Morning." not in text
    assert book.earlier(r, "ch1", [{"ja": "橋の下で待っているぞ"}]) == "", "nothing comes before the first chapter"


def test_a_page_not_lettered_yet_stands_with_its_scripts_lines(done):
    r = rig.Run(str(done))
    q = queue(done)
    q[-1]["status"] = "todo"
    (done / "queue.json").write_text(json.dumps(q))
    d = done / "script" / "ch2"
    d.mkdir(parents=True)
    (d / "script.json").write_text(json.dumps({"lines": [{"p": "p001", "n": "001.1", "ja": "x", "en": "from the script"}, {"p": "p002", "n": "002.1", "ja": "灯台守を見たよ", "en": "Saw the keeper."}]}))
    L = [x for x in book.finished(rig.Run(str(done))) if x["c"] == "ch2"]
    assert [x["en"] for x in L] == ["He said he'd wait by the river.", "Good morning!", "Saw the keeper."] and L[-1]["g"] == ""
    with pytest.raises(SystemExit, match="not finished"):
        book.read(r, "ch2")


def test_a_page_where_nothing_had_to_be_set_is_finished_all_the_same(done):
    run = rig.Run(str(done))
    g = next(g for g in run.queue() if g["chapter"] == "ch2" and "p002" in g["folders"])
    job = os.path.join(run.gdir(g), "p002", "job.json")
    with open(job, "w") as f:
        json.dump({"regions": []}, f)
    d = chapter.folder(run, "ch2")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "script.json"), "w") as f:
        json.dump({"lines": [{"p": "p002", "n": "002.1", "ja": "3707", "en": "3707"}]}, f)
    assert all(x["g"] for x in book.finished(run, {"ch2"})), "a door number that stays as drawn is not a page left to letter"


def test_what_is_said_in_two_ways_is_listed(done):
    B = book.apart(book.finished(rig.Run(str(done))), "ch2")
    said = json.dumps(B, ensure_ascii=False, default=list)
    assert "under the bridge" in said and "by the river" in said and "Good morning!" not in said


def test_a_longer_spelling_is_not_another_word():
    same = lambda a, b: book.heard_as(a) == book.heard_as(b)      # noqa: E731
    assert same("Eee", "Eeee!") and same("Knock", "Knock knock") and same("Ha ha...", "HAHAHA") and same("Bzz", "Bzzz")
    assert not same("Eee", "Eeek") and not same("Creak", "Crack") and not same("Thud", "Boom")


def test_one_drawn_sound_with_two_words_is_listed_and_the_editor_hears_of_it(done, capsys):
    r = rig.Run(str(done))
    assert book.sounds(book.finished(r, notes=True)) == [], "the same word everywhere"
    f = next((done / "groups").glob(f"{queue(done)[-1]['id']}/p*/job.json"))
    f.write_text(f.read_text().replace("SKFF", "Shuffle").replace(json.dumps("ザッ")[1:-1], json.dumps("ザーッ…")[1:-1]))
    assert [list(e["words"]) for e in book.sounds(book.finished(r, notes=True), "ch2")] == [["SKFF", "Shuffle"]]
    assert book.main(r, ["apart", "ch2"]) == 0 and '[sound] ザッ: "SKFF"' in capsys.readouterr().out
    _, by = book.read(r, "ch2")
    assert "SKFF (1.s1); Shuffle (2.s1)" in (done / "endread" / "ch2" / "editor" / "sounds.txt").read_text() and by["2.s1"]["en"] == "Shuffle"


def test_the_next_pages_are_shown_when_the_notes_are_written(tmp_path):
    L = [{"p": f"p{p:03d}", "n": f"{p}.{i}", "en": f"line {p}-{i}"} for p in range(1, 5) for i in range(40)]
    (tmp_path / "next.py").write_text(book.NEXT)
    (tmp_path / "pages.dat").write_text(book.pages_dat(L, "en"))
    show = lambda: subprocess.run([sys.executable, "next.py"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout      # noqa: E731
    assert "line 1-0" in show() and "line 3-0" not in show(), "asked twice without notes it shows the same pages"
    assert "line" not in (tmp_path / "pages.dat").read_text(), "a glance into the file gives nothing away"
    (tmp_path / "notes-1.txt").write_text("NOW\nno idea")
    assert "line 3-0" in show() and not (tmp_path / "notebook.json").exists()
    (tmp_path / "notes-2.txt").write_text("NOW\nI see")
    show()
    assert [x["to"] for x in json.loads((tmp_path / "notebook.json").read_text())] == [2, 4]


def test_a_finding_is_mended_on_its_page_and_filed_and_nothing_else_moves(done, capsys):
    r = rig.Run(str(done))
    before = {p: p.read_bytes() for p in sorted((done / "out").rglob("*.png"))}
    q = (done / "queue.json").read_text()
    assert book.main(r, ["read", "ch2"]) == 0
    assert "I saw the lighthouse keeper." in capsys.readouterr().out and before == {p: p.read_bytes() for p in before}, "without --mend it only says so"
    assert book.main(r, ["read", "ch2", "--mend"]) == 0
    assert "fixed: set" in capsys.readouterr().out
    changed = [p for p in before if p.read_bytes() != before[p]]
    assert len(changed) == 1 and changed[0].parent.name == "ch2" and np.asarray(Image.open(changed[0]))[6, 6].max() == 0
    assert "I saw the lighthouse keeper." in [x["en"] for x in book.finished(r)]
    assert (done / "queue.json").read_text() == q, "a runner may be busy with the next chapter"
    assert book.main(r, ["read", "ch2", "--mend"]) == 0 and "already" in capsys.readouterr().out


def test_the_page_readers_after_it_hear_which_line_was_settled_and_why(done, capsys):
    """Without this a reader of one page asked for the old wording again, and got it."""
    r = rig.Run(str(done))
    before = set((done / "eyes").glob("*/brief.txt"))
    book.main(r, ["read", "ch2", "--mend"])
    files = list((done / "groups").glob("*/settled-lines.json"))
    assert len(files) == 1 and "lighthouse keeper of chapter 1" in files[0].read_text(encoding="utf-8")
    new = [p.read_text(encoding="utf-8") for p in set((done / "eyes").glob("*/brief.txt")) - before if p.parent.name.startswith(files[0].parent.name)]
    assert new and all("Leave their words" in t and "lighthouse keeper of chapter 1" in t for t in new)


def test_a_mending_that_breaks_leaves_the_page_as_it_was(done, capsys):
    (done / "mender.py").write_text("import glob\nfor f in glob.glob('p*/final.png'):\n    open(f, 'w').write('broken')\nraise SystemExit(2)\n")
    before = {p: np.asarray(Image.open(p)) for p in sorted((done / "out").rglob("*.png"))}
    assert book.main(rig.Run(str(done)), ["read", "ch2", "--mend"]) == 0
    assert "as they were" in capsys.readouterr().out
    assert all((np.asarray(Image.open(p)) == before[p]).all() for p in before)


def test_the_script_writer_is_given_the_lookup(done, monkeypatch):
    seen = {}
    monkeypatch.setattr(chapter, "read_page", lambda run, src, d: (os.makedirs(d, exist_ok=True), Image.new("RGB", (60, 90)).save(d + "/small.jpg"),
                        json.dump({"pieces": [{"ja": "橋の下で待っているぞ", "kind": "dialogue"}]}, open(d + "/secondread.json", "w"))))
    monkeypatch.setattr(chapter, "write", lambda run, d, P, lines, groups, before="": seen.update(before=before) or {"lines": lines, "shared": [], "edited": [], "knows": [], "cast": [], "missing": []})
    chapter.make(rig.Run(str(done)), "ch2")
    assert "I'll be waiting under the bridge." in seen["before"]


def test_the_runner_reads_a_chapter_when_its_last_page_is_done_and_waits_for_it(tmp_path):
    page = """
for d in p[0-9]*/; do cp "$d/source.png" "$d/final.png"; mkdir -p "$d/work"; cp "$d/source.png" "$d/work/clean.png"; echo "{\\"image\\": \\"$PWD/${d}work/clean.png\\"}" > "$d/final.png.letter.json"
echo '{"regions": [{"id": "b1", "ja": "\u706f\u53f0\u5b88\u3092\u898b\u305f\u3088", "text": "I saw the watchman."}]}' > "$d/job.json"; done
"""
    root = owned(tmp_path, reader="import json\njson.dump({}, open('answer.json', 'w'))\n", mender=MENDER, chapters=(("ch1", 1), ("ch2", 1)), smudge=False, end_read="true")
    (root / "agent-stub.sh").write_text((root / "agent-stub.sh").read_text() + page)
    (root / "first.py").write_text(FIRST)
    (root / "editor.py").write_text(EDITOR)
    cfg = (root / "run.toml").read_text()
    for key, name in (("novice_command", "first.py"), ("editor_command", "editor.py")):
        cfg = cfg.replace(f'{key} = ""', f"{key} = '{sys.executable} {root}/{name}'")
    (root / "run.toml").write_text(cfg)
    r = rig.Run(str(root))
    r.run()
    for c in ("ch1", "ch2"):
        assert "fixed: set" in (root / "endread" / c / "mending.json").read_text(), (root / "endread.log").read_text()
        assert np.asarray(Image.open(next((root / "out" / c).glob("*.png"))))[6, 6].max() == 0
    log = (root / "run.log").read_text()
    assert log.count("read as a story") == 2 and log.index("read as a story") < log.index("runner end")
    r = rig.Run(str(root))
    r.run()
    assert (root / "run.log").read_text().count("read as a story") == 2, "a second start does not read them again"
