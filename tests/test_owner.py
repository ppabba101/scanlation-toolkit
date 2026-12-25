"""One agent owns its pages: the chapter's script before, the look at the pages after. Every agent here is a shell or Python stand-in: no model, no paid call."""
import json
import os
import re
import subprocess
import sys
import time

import cv2
import numpy as np
import pytest
from PIL import Image

from test_runner import make_run, queue, rig

import chapter  # noqa: E402  (rig/ is on the path once test_runner is imported)
import eyes  # noqa: E402
import gate  # noqa: E402
import owner  # noqa: E402

PAGE = r'''
for d in p[0-9]*/; do cp "$d/source.png" "$d/final.png"; echo '{"regions": []}' > "$d/job.json"; done
echo '{"characters": []}' > proposals.json
'''
# The reader: names a dark square for as long as it stands on the page (or always, with "stubborn").
READER = r'''
import json, os, re, sys
import cv2
out = {}
for p in sorted({re.match(r"p\d+", f)[0] for f in os.listdir(".") if re.match(r"p\d+-page\.png", f)}):
    dark = (cv2.imread(p + "-page.png", 0) < 90).mean() > 0.002
    out[p] = [{"box": [20, 30, 32, 42], "what": "a smudge", "better": "clean it", "size": "stops"}] if dark or "stubborn" in sys.argv else []
json.dump(out, open("answer.json", "w"))
'''
MENDER = r'''
import cv2, glob, json, re
spots = re.findall(r"(p\d+): .*\[key ([^\]]+)\]", open("brief.txt").read())
assert spots
for p, key in spots:
    im = cv2.imread(p + "/final.png"); im[:] = 255; cv2.imwrite(p + "/final.png", im)
    json.dump({key: "fixed: cleaned"}, open(p + "/work/answers.json", "w"))
'''


def owned(tmp_path, reader=READER, mender=MENDER, extra="", script=False, chapters=(("ch1", 2),), smudge=True, **settings):
    root = make_run(tmp_path, agent=PAGE, chapters=chapters, owner=True, mode='"dialogue"', chapter_script=str(script).lower(), **settings)
    for name, text in (("reader.py", reader), ("mender.py", mender)):
        (root / name).write_text(text)
    cfg = (root / "run.toml").read_text()
    cfg = cfg.replace('reader_command = ""', f"reader_command = '{sys.executable} {root}/reader.py {extra}'").replace('mend_command = ""', f"mend_command = '{sys.executable} {root}/mender.py'")
    (root / "run.toml").write_text(cfg)
    for name, n in chapters:
        for f in sorted((tmp_path / "pages" / name).iterdir()):
            im = np.full((900, 600, 3), 255, np.uint8)
            if smudge:
                im[300:420, 200:320] = 0
            Image.fromarray(im).save(f)
    return root


def group(root, i=0):
    return root / "groups" / queue(root)[i]["id"]


def test_what_the_reader_names_is_mended_and_the_group_is_clean(tmp_path):
    root = owned(tmp_path)
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "done" and g["gate"] == {"clean": True, "rounds": 1, "left": 0}
    out = sorted((root / "out" / "ch1").glob("*.png"))
    assert len(out) == 2 and all(np.asarray(Image.open(p)).min() == 255 for p in out), "the mended pages are the ones that are filed"


def test_a_spot_that_stays_is_sent_three_times_and_then_left_to_a_person(tmp_path):
    root = owned(tmp_path, mender=MENDER.replace("im[:] = 255", "im[0, 0] = im[0, 0] // 2"), extra="stubborn", rounds=6)
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "done" and not g["gate"]["clean"] and g["gate"]["rounds"] == gate.TWICE
    assert "after 3 tries" in json.dumps(queue(root), ensure_ascii=False) and "a smudge" in json.dumps(queue(root), ensure_ascii=False)


@pytest.mark.parametrize("broken", ["reader", "mender"])
def test_a_look_that_broke_is_not_a_clean_page(tmp_path, broken):
    root = owned(tmp_path, **{broken: "import glob, cv2\nfor f in glob.glob('p*/final.png'):\n    cv2.imwrite(f, cv2.imread(f) // 2)\nraise SystemExit(3)\n"})
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "done" and not g["gate"]["clean"]
    assert "not looked at to the end" in json.dumps(queue(root), ensure_ascii=False)
    out = next((root / "out" / "ch1").glob("*.png"))
    assert np.asarray(Image.open(out)).max() == 255, "pages of a mending that failed are the ones from before it"


def test_a_mender_whose_program_fails_at_the_very_end_keeps_its_work(tmp_path):
    root = owned(tmp_path, mender=MENDER + "\nraise SystemExit(1)\n")
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["gate"] == {"clean": True, "rounds": 1, "left": 0}
    assert all(np.asarray(Image.open(p)).min() == 255 for p in (root / "out" / "ch1").glob("*.png"))


@pytest.mark.parametrize("half", ["\nopen('p001/work/answers.json', 'w').write('{}')\nraise SystemExit(1)\n", "\nimport os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n"])
def test_a_mender_that_stopped_half_way_is_undone(tmp_path, half):
    root = owned(tmp_path, mender=MENDER + half)
    rig.Run(str(root)).run()
    assert "not looked at to the end" in json.dumps(queue(root), ensure_ascii=False)
    assert all(np.asarray(Image.open(p)).min() == 0 for p in (root / "out" / "ch1").glob("*.png")), "the pages from before it"


def test_the_brief_leaves_no_mark_open_and_carries_what_the_run_knows(tmp_path):
    for i, mode in enumerate(("full", "notes", "dialogue")):
        root = owned(tmp_path / str(i), chapters=(("ch1", 5),))
        cfg = (root / "run.toml").read_text().replace('mode = "dialogue"', f'mode = "{mode}"')
        (root / "run.toml").write_text(cfg)
        (root / "series.md").write_text("- The heroine's name is never shortened.\n")
        r = rig.Run(str(root))
        g = r.queue()[0]
        r.stage(g)
        gd = root / "groups" / g["id"]
        text = (gd / "brief.txt").read_text()
        assert not re.search(r"<[A-Z][A-Z0-9_]+>", text) and "never shortened" in text and "the right to work on these pages" in text
        assert "chapter-script.json" not in text and "--fresh" in text, "no chapter script: the brief offers the other way to the English"
        assert (gd / "context" / "after-005.jpg").exists() == (g["last"] < 5)
        (gd / "chapter-script.json").write_text("{}")
        assert "mt prep" not in text and "mt secondread source.png" in text
        text = owner.brief(r, g, [str(gd / p) for p in g["folders"]])
        assert "p001/mt prep p001" in text and "--chapter chapter-script.json > prep.txt" in text, "with a script the errands are one command"
        assert not re.search(r"<[A-Z][A-Z0-9_]+>", text) and "mt secondread source.png" not in text and "--fresh" not in text


def test_a_mark_nobody_fills_in_stops_the_job():
    assert owner.fill("<N> pages", n=3) == "3 pages"
    with pytest.raises(ValueError, match="WHO"):
        owner.fill("<N> pages for <WHO>", n=3)


def test_everybody_who_worked_on_a_group_is_in_its_cost(tmp_path):
    say = "\nopen('claude-result.json', 'w').write('{\"type\": \"result\", \"modelUsage\": {\"m\": {\"inputTokens\": 10, \"outputTokens\": %d}}}')\n"
    root = owned(tmp_path, reader=READER + say % 100, mender=MENDER + say % 1000)
    with open(root / "agent-stub.sh", "a") as f:
        f.write("""echo '{"type": "result", "modelUsage": {"m": {"inputTokens": 10, "outputTokens": 1}}}' > claude-result.json\n""")
    rig.Run(str(root)).run()
    u = queue(root)[0]["usage"]["models"]["m"]
    assert (u["output"], u["input"]) == (1 + 1000 + 2 * 100, 40), "one that made the pages, one that mended them and two readings"


def test_stopping_a_group_stops_its_reader(tmp_path):
    root = owned(tmp_path, reader="import os, time\nopen(os.environ['RIG_RUN'] + '/reader.pid', 'w').write(str(os.getpid()))\ntime.sleep(60)\n")
    r = rig.Run(str(root))
    g = r.queue()[0]
    r.launch(g)
    end = time.time() + 30
    while not (root / "reader.pid").exists() or not (root / "reader.pid").read_text():
        assert time.time() < end, "the reader never started"
        time.sleep(0.1)
    r.kill(g)
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(int((root / "reader.pid").read_text()), 0)


# ---------------------------------------------------------------- the chapter's script
LINES = {"p001": ["やあ", "明日また来るよ"], "p002": ["だれ？"], "p005": ["明日また来るよ"]}
WRITER = r'''
import json, os, re
step = os.path.basename(os.getcwd())
if step == "write":
    n = re.findall(r"(?m)^(\d+\.\d+) \| (.*?) \|", open("lines.txt").read())
    said = {"やあ": "Hey.", "明日また来るよ": "I'll be back tomorrow.", "だれ？": "Who is she?"}
    open("script.txt", "w").write("CAST\nAya | the baker | plain\nLINES\n" + "\n".join(f"{i} | Aya | {said[j]}" for i, j in n)
        + '\nSHARED\n[{"ja": "明日また来るよ", "en": "I\'ll be back tomorrow.", "at": ["001.2", "005.1"], "why": "a promise"}, {"voice": "the caller", "at": ["002.1", "005.1"], "style": "phone", "why": "angular balloons"}]\n')
elif step == "edit":
    json.dump([{"n": "001.1", "en": "Oh, hey.", "why": "warmer"}], open("edits.json", "w"))
else:
    json.dump([{"what": "the visitor is a man", "until": "005.1", "at": ["002.1"], "how": "no he or she", "fix": [{"n": "002.1", "en": "Who's that?"}]}], open("story.json", "w"))
'''


@pytest.fixture
def scripted(tmp_path, monkeypatch):
    def read_page(run, src, d):
        os.makedirs(d + "/ahead", exist_ok=True)
        p = os.path.basename(d)
        Image.new("RGB", (60, 90)).save(d + "/small.jpg")
        open(d + "/ahead/ahead-1.json", "w").write("{}")
        json.dump({"pieces": [{"ja": t, "kind": "dialogue", "box": [0, 0, 9, 9]} for t in LINES.get(p, [])]}, open(d + "/secondread.json", "w"))
    monkeypatch.setattr(chapter, "read_page", read_page)
    root = owned(tmp_path, chapters=(("ch1", 5),), script=True, smudge=False, group_pages=3)
    (root / "writer.py").write_text(WRITER)
    cfg = (root / "run.toml").read_text().replace('script_command = ""', f"script_command = '{sys.executable} {root}/writer.py'")
    (root / "run.toml").write_text(cfg)
    return root


def test_a_chapter_is_written_edited_and_handed_out(scripted):
    r = rig.Run(str(scripted))
    assert not chapter.ready(r, "ch1")
    assert chapter.main(r, []) == 0 and chapter.ready(r, "ch1")
    s = json.load(open(scripted / "script" / "ch1" / "script.json"))
    assert {x["n"]: x["en"] for x in s["lines"]} == {"001.1": "Oh, hey.", "001.2": "I'll be back tomorrow.", "002.1": "Who's that?", "005.1": "I'll be back tomorrow."}
    g = r.queue()[0]
    r.stage(g)
    gd = scripted / "groups" / g["id"]
    mine = json.load(open(gd / "chapter-script.json"))
    by = {x["n"]: x for x in mine["lines"]}
    assert "005.1" not in by, "a group gets its own lines"
    assert by["001.2"]["returns"][0]["n"] == "005.1", "and hears which of them come back elsewhere"
    assert "visitor is a man" in json.dumps(by["002.1"]["story"]) and "visitor is a man" in " ".join(mine["whole_story"])
    assert (gd / "p001" / "work" / "ahead-1.json").exists(), "the reading of a page is paid for once"


def test_a_voice_with_a_look_of_its_own_gets_one_style(scripted):
    """Two agents once lettered the same caller, one in the speech face and one in a serif."""
    (scripted / "styles.json").write_text(json.dumps({"styles": {"phone": {"when": "a voice from the telephone", "font": "narration"}}}))
    r = rig.Run(str(scripted))
    assert chapter.main(r, []) == 0
    assert "- phone: a voice from the telephone" in (scripted / "script" / "ch1" / "write" / "brief.txt").read_text()
    a, b = r.queue()[:2]
    for g in (a, b):
        r.stage(g)
    here = {x["n"]: x for g in (a, b) for x in json.load(open(scripted / "groups" / g["id"] / "chapter-script.json"))["lines"]}
    assert here["002.1"]["voice"]["style"] == here["005.1"]["voice"]["style"] == "phone" and here["002.1"]["voice"]["also"] == ["005.1"]
    assert "returns" not in here["002.1"], "a voice is no wording that has to come back"
    assert "voice" not in here["001.1"]
    (scripted / "styles.json").write_text("{}")
    r.stage(a)
    assert "style" not in {x["n"]: x for x in json.load(open(scripted / "groups" / a["id"] / "chapter-script.json"))["lines"]}["002.1"]["voice"], "a style the sheet does not have is not passed on"


def test_a_group_waits_for_its_script_and_not_for_one_that_cannot_be_had(scripted):
    r = rig.Run(str(scripted))
    todo = r.queue()
    r._writer = type("Busy", (), {"poll": lambda self: None})()
    assert r.scripted(todo) == []
    os.makedirs(scripted / "script" / "ch1")
    (scripted / "writer.py").write_text("raise SystemExit(1)")
    assert chapter.main(r, ["ch1"]) == 1 and "agent.log" in (scripted / "script" / "ch1" / "failed.txt").read_text()
    assert r.scripted(todo) == todo


def test_the_reading_handed_on_is_a_copy(tmp_path, monkeypatch):
    """`mt secondread` uses an answer made ahead once, so the look for the script must not eat the group's."""
    root = owned(tmp_path, script=True)
    r = rig.Run(str(root))

    def mt(cmd, cwd, **_):
        a = os.path.join(cwd, "work", "ahead-7.json")
        if "--ahead" in cmd:
            open(a, "w").write("{}")
        else:
            os.replace(a, a + ".used")
            open(os.path.join(cwd, "secondread.json"), "w").write('{"pieces": []}')
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(chapter.subprocess, "run", mt)
    d = root / "script" / "ch1" / "read" / "p001"
    chapter.read_page(r, r.chapters()[0][1][0], str(d))
    assert (d / "ahead" / "ahead-7.json").exists() and not (d / "source.png").exists()


# ---------------------------------------------------------------- the reader's folder, and which way the pages are read
def test_the_reader_gets_pictures_and_a_brief_and_the_pictures_go_again(tmp_path):
    root = owned(tmp_path, reader="import os\nopen('answer.json', 'w').write('{\"p001\": []}')\nopen('seen.txt', 'w').write(' '.join(sorted(os.listdir('.'))))\n")
    r = rig.Run(str(root))
    g = r.queue()[0]
    r.stage(g)
    gd = str(root / "groups" / g["id"])
    cv2.imwrite(gd + "/p001/final.png", cv2.imread(gd + "/p001/source.png"))
    assert eyes.read(gate.settings(r), gd, ["p001"]) == {"p001": []}
    to = next((root / "eyes").iterdir())
    seen = (to / "seen.txt").read_text()
    assert "p001-page.png" in seen and "zoom.py" in seen and not list(to.glob("*.png"))
    assert not re.search(r"<[A-Z][A-Z0-9_]+>", (to / "brief.txt").read_text())


def test_a_reader_that_ends_well_without_an_answer_is_asked_once_more(tmp_path):
    """It said "Wrote answer.json" and had not; its page then stood in the report as not looked at."""
    root = owned(tmp_path, reader="import os\nif os.path.exists('agent.log') and os.path.exists('once'): open('answer.json', 'w').write('{\"p001\": []}')\nopen('once', 'w').close()\n")
    r = rig.Run(str(root))
    g = r.queue()[0]
    r.stage(g)
    gd = str(root / "groups" / g["id"])
    cv2.imwrite(gd + "/p001/final.png", cv2.imread(gd + "/p001/source.png"))
    assert eyes.read(gate.settings(r), gd, ["p001"]) == {"p001": []}


def test_a_comic_read_from_left_to_right_says_so(monkeypatch):
    sys.path.append(os.path.join(os.path.dirname(rig.HERE), "skills", "manga-localize", "tools"))
    from mtlib import way
    assert way.words("(read right to left)") == "(read right to left)"
    monkeypatch.setenv("MT_DIRECTION", "ltr")
    assert way.words("(read right to left)") == "(read left to right)"
    said = owner.fill(owner.prompt(os.path.join(os.path.dirname(rig.HERE), "skills", "manga-localize"), "agent-brief-fresh-reader.md"),
                      n=1, b=3, keeps="", shape="", names="p1")
    assert "from left to right" in said and "the left half comes first" in said and "right to left" not in said and "right half comes" not in said


def test_what_was_decided_for_the_series_reaches_the_writer_and_the_readers(tmp_path):
    import eyes
    import gate
    root = make_run(tmp_path, chapters=(("ch1", 1),), owner=True)
    (root / "series.md").write_text("<!-- a question -->\nThe signature stays as drawn.\n")
    r = rig.Run(str(root))
    S = gate.settings(r)
    assert S["own"] == "The signature stays as drawn."
    assert "The signature stays as drawn." in eyes.told(S, str(tmp_path)) and "a question" not in eyes.told(S, str(tmp_path))
    assert "signature" not in eyes.told({**S, "own": ""}, str(tmp_path))


def test_a_strip_is_told_from_pages_by_its_pieces():
    assert owner.is_strip([(690, 900), (690, 1500), (690, 2100)]) and owner.is_strip([(690, 1900)])
    assert not owner.is_strip([(800, 1170)] * 4) and not owner.is_strip([(1700, 2400), (3400, 2400), (1700, 2400)])


def test_the_smallest_type_goes_by_the_page_or_by_the_width_of_a_strip():
    assert owner.smallest(800, 1170, [(800, 1170)] * 4) == 8
    assert owner.smallest(690, 900, [(690, 900), (690, 1500), (690, 2100)]) == owner.smallest(690, 2100, [(690, 2100), (690, 900), (690, 1500)]) == 12


def test_the_source_language_reaches_the_briefs_the_tools_and_the_checks(tmp_path, monkeypatch):
    sys.path.append(os.path.join(os.path.dirname(rig.HERE), "skills", "manga-localize", "tools"))
    from mtlib import lint, way
    monkeypatch.setenv("MT_LANGUAGE", "Japanese")
    monkeypatch.setenv("MT_DIRECTION", "rtl")
    root = make_run(tmp_path, chapters=(("ch1", 1),), owner=True, language='"Korean"', direction='"ltr"', chapter_script="false")
    r = rig.Run(str(root))
    g = r.queue()[0]
    r.stage(g)
    gd = root / "groups" / g["id"]
    brief = (gd / "brief.txt").read_text()
    assert "Korean" in brief and "Japanese" not in brief
    assert "MT_LANGUAGE=Korean" in (gd / g["folders"][0] / "mt").read_text()
    assert way.words("a Japanese page, right to left") == "a Korean page, left to right"
    assert len(lint._CJK.findall("\uc548\ub155 OK")) == 2, "hangul counts as lettering that is not English yet"


def test_a_group_is_told_the_size_of_the_finished_pages(tmp_path):
    root = owned(tmp_path, chapters=(("ch1", 4),), group_pages=2)
    r = rig.Run(str(root))
    q = r.queue()
    assert owner.usual_sizes(r, 800) == {}
    for g in q[:1]:
        g["status"] = "done"
        for name in g["folders"]:
            d = root / "groups" / g["id"] / name
            d.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (400, 600)).save(d / "source.png")
            regions = [{"status": "set", "mode": "fit", "role": "dialogue", "style": "speech", "size": z} for z in (12, 13, 13, 14)]
            regions.append({"status": "set", "mode": "fit", "role": "shout", "style": "scream", "size": 60})
            regions += [{"status": "set", "mode": "fit", "role": "thought", "style": "thought", "size": z} for z in (15, 16)]
            (d / "final.png.letter.json").write_text(json.dumps({"regions": regions}))
    r.queue = lambda: q
    Z = owner.usual_sizes(r, 800)
    assert Z["speech"] == (26, 24, 28), "measured for a page twice as wide"
    assert Z["thought"][0] == 32 and set(Z) == {"speech", "thought"}, "each kind by itself: told of speech alone, an agent took its thoughts down to it"
    r.stage(q[1])
    text = (root / "groups" / q[1]["id"] / "brief.txt").read_text()
    assert "`speech` mostly" in text and "`thought` mostly" in text


def test_a_new_run_has_a_style_sheet_that_every_group_shares(tmp_path):
    pages = tmp_path / "pages" / "ch1"
    pages.mkdir(parents=True)
    Image.new("RGB", (60, 90)).save(pages / "1.png")
    rig.main(["init", str(tmp_path / "run"), "--pages", str(tmp_path / "pages")])
    assert "speech" in json.load(open(tmp_path / "run" / "styles.json"))["styles"]


REVISER = r'''
import glob, json, shutil
from PIL import Image
if "And now they are yours".lower() in open("brief.txt").read().lower():
    rows = open("compare.txt").read()
    assert "b1 | ALPHA | NOW: Old words. | SCRIPT (Ann): New words. | STORY: she knows | SETTLED AFTER THE SCRIPT: Ann does not know it yet." in rows and "?? | OMEGA | not found on the page | SCRIPT (Bob): Extra." in rows, rows
    im = Image.open("p001/final.png"); im.putpixel((0, 0), (1, 1, 1)); im.save("p001/final.png")
    json.dump([{"p": "p001", "id": "b1", "was": "Old words.", "now": "New words.", "why": "says it"}], open("changes.json", "w"))
else:
    for d in glob.glob("p[0-9]*"):
        shutil.copy(d + "/source.png", d + "/work/plate.png"); shutil.copy(d + "/source.png", d + "/final.png")
        json.dump({"image": "work/plate.png", "regions": []}, open(d + "/final.png.letter.json", "w"))
        json.dump({"regions": [{"id": "b1", "ja": "ALPHA", "text": "Old  words."}]}, open(d + "/job.json", "w"))
json.dump({"characters": []}, open("proposals.json", "w"))
'''


def test_a_finished_chapter_is_gone_over_and_the_old_pages_are_kept(tmp_path):
    root = owned(tmp_path, smudge=False, end_read="false")
    (root / "reviser.py").write_text(REVISER)
    cfg = (root / "run.toml").read_text()
    (root / "run.toml").write_text(cfg.replace(f"command = 'sh {root}/agent-stub.sh'", f"command = '{sys.executable} {root}/reviser.py'"))
    rig.Run(str(root)).run()
    page = root / "out" / "ch1" / "001.png"
    assert queue(root)[0]["status"] == "done" and np.asarray(Image.open(page)).min() == 255
    r = rig.Run(str(root))
    os.makedirs(chapter.folder(r, "ch1"), exist_ok=True)
    line = {"p": "p001", "n": "001.1", "ja": "ALPHA", "who": "Ann", "en": "New words."}
    json.dump({"cast": [], "shared": [], "knows": [{"what": "she knows", "until": "", "at": ["001.1"], "how": ""}], "lines": [line, {**line, "n": "001.2", "ja": "OMEGA", "who": "Bob", "en": "Extra."}]},
              open(os.path.join(chapter.folder(r, "ch1"), "script.json"), "w"))
    (root / "groups" / queue(root)[0]["id"] / "settled-lines.json").write_text(json.dumps({"p001": {"story@b1": "Ann does not\nknow it yet."}}))
    (root / "endread" / "ch1").mkdir(parents=True, exist_ok=True)
    (root / "endread" / "ch1" / "mending.json").write_text('{"said": "before"}')
    r.revise(["ch1"])
    g = queue(root)[0]
    assert g["status"] == "todo" and g["revise"]
    assert not (root / "endread" / "ch1" / "mending.json").exists(), "a chapter with new words is read as a story again"
    assert "before" in next((root / "before" / "ch1").glob("*/endread/mending.json")).read_text(), "and what the first read said is kept"
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "done" and g["changed"] == 1, (root / "groups" / g["id"] / "agent.log").read_text()
    assert Image.open(page).getpixel((0, 0)) == (1, 1, 1), "the page gone over is the one that is filed"
    old = list((root / "before" / "ch1").glob("*/001.png"))
    assert len(old) == 1 and np.asarray(Image.open(old[0])).min() == 255, "and the page from before it is kept"


def test_only_finished_pages_with_their_cleaned_pictures_are_gone_over(tmp_path, capsys):
    root = owned(tmp_path, smudge=False, end_read="false")
    rig.Run(str(root)).run()                                        # this agent leaves no cleaned picture
    for d in (root / "groups").glob("*/p[0-9]*"):                        # though it set a line
        (d / "job.json").write_text(json.dumps({"regions": [{"id": "b1", "text": "A line."}]}))
    rig.Run(str(root)).revise(["ch1"])
    assert queue(root)[0]["status"] == "done" and "requeue" in capsys.readouterr().out and not (root / "before").exists()
    with pytest.raises(SystemExit, match="no chapter"):
        rig.Run(str(root)).revise(["ch9"])


def test_a_page_with_nothing_typeset_on_it_does_not_shut_out_its_group(tmp_path):
    """Art alone, or a drawn sound: no line was set, so there is no letter report, and nothing is missing."""
    root = owned(tmp_path, smudge=False, end_read="false")
    rig.Run(str(root)).run()
    r, g = rig.Run(str(root)), queue(root)[0]
    for name in g["folders"]:
        d = root / "groups" / g["id"] / name
        if (d / "final.png.letter.json").exists():
            os.remove(d / "final.png.letter.json")
        (d / "job.json").write_text(json.dumps({"regions": []}))
    assert r.lay_open(g, g["folders"])
    (d / "job.json").write_text(json.dumps({"regions": [{"id": "b1", "text": "A line."}]}))
    assert not r.lay_open(g, g["folders"]), "a line was set here, and what lay under it is gone"


def test_a_name_lost_between_the_script_and_the_page_is_asked_about_once(tmp_path):
    """A line cut short to fit loses the name first, and it may be the only place that says who is meant."""
    sys.path.append(os.path.join(os.path.dirname(rig.HERE), "skills", "manga-localize", "tools"))
    from mtlib import lostnames
    d = tmp_path / "p007"
    d.mkdir()
    (d / "job.json").write_text(json.dumps({"regions": [
        {"id": "b1", "ja": "ミナこそ!", "text": "What about you?!"}, {"id": "b2", "ja": "行くよ ミナ", "text": "MI NA, let's go."},
        {"id": "b3", "ja": "先生は?", "text": "And you?"}, {"id": "b4", "ja": "ミナ", "text": "Hey."}, {"id": "b5", "ja": "ミナ", "text": "Hey!"}]}), encoding="utf-8")
    line = lambda ja, en: {"p": "v1_007", "ja": ja, "en": en}
    (tmp_path / "chapter-script.json").write_text(json.dumps({"cast": ["Mina | a courier | brisk", "The Professor | teaches | dry"], "lines": [
        line("ミナ こそ!", "I should ask you that, Mina!"), line("行くよ ミナ", "Let's go, Mina."), line("先生は?", "And the Professor?"), line("ミナ", "Mina.")]}), encoding="utf-8")
    out = lostnames.asked_once(str(tmp_path), [str(d)])
    assert [k for k, _ in out["p007"]] == ["name@b1"] and "names Mina here" in out["p007"][0][1]      # not b2 (it is there), b3 (a title), b4 or b5 (which of the two?)
    assert lostnames.asked_once(str(tmp_path), [str(d)]) == {}
