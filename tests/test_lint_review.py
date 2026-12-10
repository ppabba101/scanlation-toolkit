"""What `mt lint` found reaches the reviewer as proposed notes. Made-up pages, the real typesetter; no model."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(ROOT, "examples"))
import review  # noqa: E402
from demo_pages import make_page  # noqa: E402
from mtlib import lint  # noqa: E402

MT = [sys.executable, os.path.join(TOOLS, "mt.py")]
FACE = "ComicNeue-Bold.ttf"


def lint_page(d):
    """The page as an agent leaves it: bundled face, the layer kept, `mt lint` run last."""
    job = json.load(open(os.path.join(d, "job.json")))
    job["defaults"]["font"] = FACE
    json.dump(job, open(os.path.join(d, "job.json"), "w"), ensure_ascii=False)
    os.makedirs(os.path.join(d, "work"), exist_ok=True)
    r = subprocess.run(MT + ["letter", "source.png", "--job", "job.json", "--out", "final.png", "--layer-out", "work/letters.png"], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return subprocess.run(MT + ["lint", "job.json", "--page", "final.png", "--no-spell", "--json", "work/lint.json"], cwd=d, capture_output=True, text=True)


def run_with(tmp_path, **texts):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d, **texts)
    r = lint_page(d)
    rv = review.Review(str(tmp_path / "run"))
    return d, r, rv


def test_a_text_finding_becomes_one_proposed_note_whose_confirmation_resets_the_line_for_free(tmp_path):
    d, r, rv = run_with(tmp_path, text1="HELLO THERE....  WHO IS IT !?")
    assert r.returncode == 1 and "ellipsis" in r.stdout
    assert rv.index([d]) == (1, 1), "three faults on one line are one question for the reviewer"
    (n,) = rv.notes().values()
    assert (n["region"], n["status"], n["by"], n["kind"]) == ("b1", "proposed", "check:lint", "wording")
    assert n["replace"] == "HELLO THERE... WHO IS IT?!" and all(c in n["say"] for c in ("ellipsis", "interrobang-order", "double-space"))
    rv.status(n["id"], "open")                                      # confirm, as the viewer does
    assert rv.lane(rv.note(n["id"]), rv.regions(rv.page("ch1/p001"))["b1"]) == "free"
    assert rv.apply(n["id"]) == "applied"
    rv.accept(n["id"])
    assert json.load(open(os.path.join(d, "job.json")))["regions"][0]["text"] == "HELLO THERE... WHO IS IT?!"
    assert rv.index([d])[1] == 0, "the line was reworded: the finding left in lint.json is out of date and is not asked again"


def test_a_dismissed_finding_stays_dismissed_and_a_clean_page_files_nothing(tmp_path):
    d, r, rv = run_with(tmp_path, text1="HELLO THERE....")
    assert rv.index([d])[1] == 1
    (n,) = rv.notes().values()
    rv.drop(n["id"])
    assert rv.index([d])[1] == 0 and rv.note(n["id"])["status"] == "dismissed"
    d2 = str(tmp_path / "ch1" / "p002")
    make_page(d2)
    assert lint_page(d2).returncode == 0
    assert rv.index([d2])[1] == 0


def test_a_layout_finding_is_a_question_about_the_region_with_no_wording(tmp_path):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d)
    job = json.load(open(os.path.join(d, "job.json")))
    job["regions"][0]["scale_x"] = 0.75
    json.dump(job, open(os.path.join(d, "job.json"), "w"), ensure_ascii=False)
    r = lint_page(d)
    assert r.returncode == 1 and "squeezed" in r.stdout, r.stdout
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([d])[1] == 1
    (n,) = rv.notes().values()
    assert (n["region"], n["kind"], n["status"], n["by"]) == ("b1", "size", "proposed", "check:lint") and "replace" not in n and "75%" in n["say"]
    assert n["box"] == rv.regions(rv.page("ch1/p001"))["b1"]["box"], "the note points at the whole region, so a fix may change all of it"


def test_the_flags_written_for_the_reviewer():
    regs = [{"id": "b1", "en": "A  B", "forced": False, "typeset": True}, {"id": "b2", "en": "WAIT....", "forced": False, "typeset": True},
            {"id": "s1", "en": "<b>BAM</b>", "forced": False, "typeset": False}]
    found = [{"code": "double-space", "level": "error", "region": "b1", "reason": "two spaces together", "replace": "A B"},
             {"code": "ellipsis", "level": "error", "region": "b2", "reason": "4 dots", "replace": "WAIT..."},
             {"code": "number-missing", "level": "question", "region": "b2", "reason": "the Japanese has 3"},
             {"code": "markup-leak", "level": "error", "region": "s1", "reason": "an HTML tag"},
             {"code": "size-spread", "level": "question", "region": "b2", "reason": "sizes differ"}]
    got = lint.review_flags(found, regs)
    assert [(f["region"], f["kind"], f.get("replace")) for f in got] == [
        ("b2", "wording", "WAIT..."), ("b2", "wording", None), ("s1", "effect", None), ("b2", "size", None)], \
        "a doubled space the typesetter never draws is not worth a person's look"
    assert all(f["by"] == "lint" for f in got) and got[1]["say"].startswith("question, number-missing") and got[0]["en"] == "WAIT...."
