"""The review loop on made-up pages: notes, free fixes by the real typesetter, the agent lane with a stand-in agent.
No model, no paid call."""
import json
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(os.path.dirname(TOOLS), "..", "..", "examples"))
import review  # noqa: E402
from demo_pages import B1, B2, S1, make_page  # noqa: E402,F401



@pytest.fixture()
def rv(tmp_path):
    for name in ("p001", "p002"):
        make_page(str(tmp_path / "ch1" / name))
    r = review.Review(str(tmp_path / "run"))
    r.index([str(tmp_path / "ch1" / "p001"), str(tmp_path / "ch1" / "p002")])
    return r


def final(rv, pid="ch1/p001"):
    return review.rgb(rv.at(rv.page(pid), "final"))


def test_a_new_wording_is_reset_for_free_and_changes_only_its_balloon(rv):
    before = final(rv)
    n = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING", say="she is greeting him")
    assert rv.lane(rv.note(n["id"]), rv.regions(rv.page("ch1/p001"))["b1"]) == "free"
    assert rv.apply(n["id"]) == "applied"
    ev = rv.note(n["id"])["evidence"]
    assert ev["outside_px"] == 0 and ev["changed_px"] > 0 and ev["size"]
    assert np.array_equal(final(rv), before), "nothing replaces the page until the reviewer accepts"
    assert os.path.exists(os.path.join(rv.cand_dir(n["id"]), "before.png"))
    sha = rv.page("ch1/p001")["sha256"]
    rv.accept(n["id"])
    after = final(rv)
    changed = (after != before).any(axis=2)
    ys, xs = np.nonzero(changed)
    assert changed.any() and xs.min() >= B1[0] and xs.max() <= B1[2] and ys.min() >= B1[1] and ys.max() <= B1[3]
    d = rv.at(rv.page("ch1/p001"), "dir")
    assert json.load(open(os.path.join(d, "job.json")))["regions"][0]["text"] == "GOOD MORNING"
    assert json.load(open(os.path.join(d, "inventory.json")))["regions"][0]["text"] == "GOOD MORNING"
    assert rv.page("ch1/p001")["sha256"] != sha and rv.note(n["id"])["status"] == "accepted"
    kept = os.path.join(rv.dir, "versions", "ch1-p001", sha[:12])
    assert sorted(os.listdir(kept)) == ["final.png", "final.png.letter.json", "inventory.json", "job.json"]


def test_an_approval_lapses_when_the_page_changes_and_is_refused_while_notes_are_open(rv):
    rv.approve("ch1/p001")
    assert rv.approved(rv.page("ch1/p001"))
    n = rv.new_note("ch1/p001", "wording", "b1", replace="HI")
    with pytest.raises(review.Refused, match=n["id"]):
        rv.approve("ch1/p001")
    rv.apply(n["id"])
    rv.accept(n["id"])
    assert not rv.approved(rv.page("ch1/p001")), "the approval was given to another image"


def test_two_fixes_on_one_page_both_land(rv):
    a = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    b = rv.new_note("ch1/p001", "wording", "b2", replace="HE IS LATE")
    assert rv.apply(a["id"]) == "applied" and rv.apply(b["id"]) == "applied"
    before = final(rv)
    rv.accept(a["id"])
    rv.accept(b["id"])
    after = final(rv)
    for box in (B1, B2):
        assert (after[box[1]:box[3], box[0]:box[2]] != before[box[1]:box[3], box[0]:box[2]]).any()
    assert [r["text"] for r in json.load(open(os.path.join(rv.at(rv.page("ch1/p001"), "dir"), "job.json")))["regions"]] == ["GOOD MORNING", "HE IS LATE"]


def test_a_note_about_a_line_that_has_since_changed_is_stale(rv):
    n = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    jp = os.path.join(rv.at(rv.page("ch1/p001"), "dir"), "job.json")
    job = json.load(open(jp))
    job["regions"][0]["text"] = "SOMETHING ELSE"
    json.dump(job, open(jp, "w"))
    assert rv.apply(n["id"]) == "stale"


def test_a_line_that_cannot_fit_fails_with_the_reason_and_a_rejection_reopens_the_note(rv):
    jp = os.path.join(rv.at(rv.page("ch1/p001"), "dir"), "job.json")
    job = json.load(open(jp))
    job["regions"][0]["min_size"] = 28                               # this balloon's lettering may not go below 28 px
    json.dump(job, open(jp, "w"))
    n = rv.new_note("ch1/p001", "wording", "b1", replace=" ".join(["EXTRAORDINARILY"] * 8))
    assert rv.apply(n["id"]) == "failed"
    assert "does not fit" in rv.note(n["id"])["history"][-1]["say"]
    m = rv.new_note("ch1/p001", "wording", "b2", replace="HE IS LATE")
    rv.apply(m["id"])
    assert rv.reject(m["id"], "too blunt") == "open"
    got = rv.note(m["id"])
    assert got["round"] == 2 and got["history"][-1]["say"] == "too blunt" and not os.path.exists(rv.cand_dir(m["id"]))


def test_size_notes_reset_the_region_smaller(rv):
    n = rv.new_note("ch1/p001", "size", "b1", size="smaller")
    assert rv.apply(n["id"]) == "applied"
    ev = rv.note(n["id"])["evidence"]
    assert ev["size"] < ev["size_was"]


def test_without_the_kept_plate_a_white_balloon_is_still_free_and_art_goes_to_an_agent(tmp_path):
    make_page(str(tmp_path / "ch1" / "p001"))
    make_page(str(tmp_path / "ch1" / "p002"), tone=150)             # its first balloon is filled with tone
    for p in ("p001", "p002"):
        os.remove(tmp_path / "ch1" / p / "final.png.letter.json")
    rv = review.Review(str(tmp_path / "run"))
    rv.index([str(tmp_path / "ch1" / "p001"), str(tmp_path / "ch1" / "p002")])
    a = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    assert rv.apply(a["id"]) == "applied"
    b = rv.new_note("ch1/p002", "wording", "b1", replace="GOOD MORNING")
    assert rv.apply(b["id"]) == "open"
    got = rv.note(b["id"])
    assert got["lane"] == "agent" and "plain white balloon" in got["history"][-1]["say"]


def test_a_rule_locks_the_glossary_and_finds_the_rendering_on_every_page(rv):
    rid, free, drawn = rv.rule("Kosaku", was=["Kousaku"], section="characters")
    assert (free, drawn) == (2, 2)
    gl = json.load(open(rv.glossary_path()))
    assert gl["characters"] == [{"ja": "", "en": "Kosaku", "was": ["Kousaku"], "locked": True, "by": "reviewer"}]
    notes = [n for n in rv.notes().values() if n["by"] == "sweep:" + rid]
    typeset = [n for n in notes if n["status"] == "open"]
    assert sorted(n["page"] for n in typeset) == ["ch1/p001", "ch1/p002"] and all(n["replace"] == "KOSAKU IS LATE AGAIN" for n in typeset)
    assert all(n["kind"] == "effect" for n in notes if n["status"] == "proposed"), "drawn lettering costs calls: proposed only"
    assert rv.rule("Kosaku", was=["Kousaku"], section="characters")[1:] == (0, 0), "the same rule twice files nothing new"
    assert rv.apply(typeset[0]["id"]) == "applied"


def test_a_rule_for_a_rendering_already_in_the_glossary_updates_that_entry(rv):
    """The same rule run twice, or a second wrong rendering of a name, appended a second entry with the same English."""
    rv.rule("Kosaku", was=["Kousaku"], section="characters")
    rv.rule("Kosaku", was=["Kousaku"], section="characters")
    gl = json.load(open(rv.glossary_path()))
    assert gl["characters"] == [{"ja": "", "en": "Kosaku", "was": ["Kousaku"], "locked": True, "by": "reviewer"}]
    gl["characters"][0].update({"ja": "耕作", "note": "the farmer's son", "variants": ["KOSAKU-KUN"]})
    review.dump(gl, rv.glossary_path())
    rv.rule("kosaku", was=["Kosakku"], section="characters")                # a second wrong rendering, the name typed in lower case
    gl = json.load(open(rv.glossary_path()))
    assert gl["characters"] == [{"ja": "耕作", "en": "kosaku", "was": ["Kousaku", "Kosakku"], "locked": True, "by": "reviewer",
                                 "note": "the farmer's son", "variants": ["KOSAKU-KUN"]}], "one entry per name; what was not asked about stays"
    # two people with one English name are two entries: --ja says which, and without it the rule is refused
    gl["characters"].insert(0, {"ja": "幸作", "en": "Kosaku", "note": "another man of the same name"})
    review.dump(gl, rv.glossary_path())
    rv.rule("Kosaku", was=["Kosaku-san"], ja="耕作", section="characters")
    gl = json.load(open(rv.glossary_path()))
    assert gl["characters"][0] == {"ja": "幸作", "en": "Kosaku", "note": "another man of the same name"} and len(gl["characters"]) == 2
    assert gl["characters"][1]["was"] == ["Kousaku", "Kosakku", "Kosaku-san"] and gl["characters"][1]["note"] == "the farmer's son"
    with pytest.raises(review.Refused, match="--ja"):
        rv.rule("Kosaku", was=["Kosak"], section="characters")
    assert json.load(open(rv.glossary_path())) == gl, "a refused rule changes nothing"


def test_check_findings_become_proposed_notes_once(rv):
    pages = rv.pages()
    pages[0]["flags"] = [{"kind": "effect", "by": "readback", "region": "s1", "say": "reads OTS / OMP by position"}]
    review.dump(pages, rv.manifest)
    assert rv.index([])[1] == 1 and rv.index([])[1] == 0
    n = next(iter(rv.notes().values()))
    assert n["status"] == "proposed" and n["by"] == "check:readback" and n["box"] == list(S1)
    rv.status(n["id"], "dismissed")
    assert rv.index([])[1] == 0, "a dismissed finding does not come back"


AGENT_OK = "from PIL import Image, ImageDraw\nim = Image.open('p001/previous.png').convert('RGB')\nImageDraw.Draw(im).rectangle((90, 590, 200, 700), fill=(0, 0, 0))\nim.save('p001/final.png')\n"


def run_agent(jd, code, result):
    subprocess.run([sys.executable, "-c", code], cwd=jd, check=True)
    json.dump(result, open(os.path.join(jd, "p001", "fix-result.json"), "w"))


def test_an_agent_fix_inside_its_box_becomes_a_candidate(rv):
    n = rv.new_note("ch1/p001", "effect", "s1", say="letters out of order")
    assert rv.lane(rv.note(n["id"]), rv.regions(rv.page("ch1/p001"))["s1"]) == "agent"
    jid, jd = rv.stage()
    fix = json.load(open(os.path.join(jd, "p001", "fix.json")))
    assert fix["notes"][0]["id"] == n["id"] and fix["notes"][0]["box"] == list(S1)
    assert "<" not in open(os.path.join(jd, "brief.txt")).read().split("Deliver")[0].replace("<id>", "")
    assert rv.note(n["id"])["status"] == "staged"
    run_agent(jd, AGENT_OK, {"notes": [{"id": n["id"], "what_changed": "redrew the effect", "image_calls": 1}]})
    assert rv.ingest(jid) == {n["id"]: "applied"}
    before = final(rv)
    rv.accept(n["id"])
    assert (final(rv)[590:700, 90:200] != before[590:700, 90:200]).any()


def test_an_agent_that_touches_anything_else_loses_the_whole_page(rv):
    n = rv.new_note("ch1/p001", "effect", "s1", say="letters out of order")
    jid, jd = rv.stage()
    run_agent(jd, AGENT_OK.replace("(90, 590, 200, 700)", "(400, 100, 420, 120)"), {"notes": [{"id": n["id"], "what_changed": "x"}]})
    assert rv.ingest(jid) == {n["id"]: "failed"}
    assert "outside the notes' boxes" in rv.note(n["id"])["history"][-1]["say"]


def test_an_agent_question_comes_back_to_the_reviewer(rv):
    n = rv.new_note("ch1/p001", "other", box=[10, 10, 50, 50], say="fix this")
    jid, jd = rv.stage()
    run_agent(jd, "import shutil; shutil.copy('p001/previous.png', 'p001/final.png')", {"notes": [{"id": n["id"], "unclear": "what is wrong here?"}]})
    assert rv.ingest(jid) == {n["id"]: "needs-info"}
    assert rv.note(n["id"])["history"][-1]["say"] == "what is wrong here?"


def test_the_viewer_server_makes_a_free_fix_as_the_note_is_saved(rv):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), review.make_handler(rv))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return r.read() if path.startswith("/img") or path == "/" else json.load(r)
    try:
        assert b"Page review" in call("/")
        assert [p["id"] for p in call("/api/pages")["pages"]] == ["ch1/p001", "ch1/p002"]
        st = call("/api/page?id=ch1/p001")
        assert {r["id"]: r["typeset"] for r in st["regions"]} == {"b1": True, "b2": True, "s1": False}
        got = call("/api/note", {"page": "ch1/p001", "kind": "wording", "region": "b1", "replace": "GOOD MORNING"})
        assert got["status"] == "applied"
        assert call(f"/img?note={got['id']}&which=after")[:4] == b"\x89PNG" and call("/img?page=ch1/p001&which=source")[:4] == b"\x89PNG"
        assert call("/api/act", {"id": got["id"], "act": "accept"})["status"] == "accepted"
        call("/api/verdict", {"page": "ch1/p001", "verdict": "approved"})
        assert call("/api/pages")["pages"][0]["approved"]
        with pytest.raises(urllib.error.HTTPError):
            call("/img?note=../../etc&which=after")
    finally:
        srv.shutdown()


def test_prune_drops_the_kept_plate_of_approved_pages_only(rv, tmp_path):
    for p in ("p001", "p002"):
        d = tmp_path / "ch1" / p
        os.makedirs(d / "model")
        (d / "model" / "s1.v1.raw.png").write_bytes(b"x" * 1000)
    rv.approve("ch1/p001")
    assert rv.prune() >= 1000
    assert not (tmp_path / "ch1" / "p001" / "model" / "s1.v1.raw.png").exists() and (tmp_path / "ch1" / "p002" / "model" / "s1.v1.raw.png").exists()


# ---- found by review of the tool itself

def test_without_a_plate_art_inside_the_region_is_never_wiped(tmp_path):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d)
    lt = json.load(open(os.path.join(d, "final.png.letter.json")))
    lt["image"] = os.path.join(d, "gone.png")                       # the plate was not kept
    json.dump(lt, open(os.path.join(d, "final.png.letter.json"), "w"))
    im = review.rgb(os.path.join(d, "final.png"))
    im[75:79, 150:250] = 0                                          # a drawn line inside the balloon, away from the lettering
    review.save_page(im, os.path.join(d, "final.png"))
    rv = review.Review(str(tmp_path / "run"))
    rv.index([d])
    n = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    assert rv.apply(n["id"]) == "open" and rv.note(n["id"])["lane"] == "agent"


def test_a_placed_region_keeps_its_size_and_centre_when_reworded(tmp_path):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d)
    job = json.load(open(os.path.join(d, "job.json")))
    job["regions"].append({"id": "c1", "text": "LATER", "size": 22, "center": [450, 250]})
    json.dump(job, open(os.path.join(d, "job.json"), "w"))
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "letter", os.path.join(d, "source.png"), "--job", os.path.join(d, "job.json"),
                        "--out", os.path.join(d, "final.png")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    rv = review.Review(str(tmp_path / "run"))
    rv.index([d])
    n = rv.new_note("ch1/p001", "wording", "c1", replace="SOON")
    assert rv.apply(n["id"]) == "applied", rv.note(n["id"])["history"]
    got = next(x for x in json.load(open(os.path.join(rv.cand_dir(n["id"]), "job.json")))["regions"] if x["id"] == "c1")
    assert got["size"] == 22 and got["center"] == [450, 250] and got["text"] == "SOON"


def test_two_fixes_on_one_page_do_not_undo_each_other_and_an_accept_can_be_reverted(rv):
    a = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    b = rv.new_note("ch1/p001", "wording", "b2", replace="HE IS LATE")
    assert rv.apply(a["id"]) == rv.apply(b["id"]) == "applied"
    start = final(rv)
    rv.accept(a["id"])
    mid = final(rv)
    rv.accept(b["id"])
    end = final(rv)
    in_b1 = np.zeros(end.shape[:2], bool)
    in_b1[B1[1]:B1[3], B1[0]:B1[2]] = True
    assert np.array_equal(end[in_b1], mid[in_b1]) and (end != mid).any() and (mid != start).any()
    with pytest.raises(review.Refused, match="revert n2 first"):
        rv.revert(a["id"])
    rv.revert(b["id"])
    assert np.array_equal(final(rv), mid) and rv.note(b["id"])["status"] == "wontfix"
    d = rv.at(rv.page("ch1/p001"), "dir")
    assert json.load(open(os.path.join(d, "job.json")))["regions"][1]["text"] == "KOUSAKU IS LATE AGAIN"
    rv.revert(a["id"])
    assert np.array_equal(final(rv), start)


def test_a_fix_made_before_another_changed_the_same_spot_goes_stale(rv):
    a = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    b = rv.new_note("ch1/p001", "size", "b1", size="smaller")
    assert rv.apply(a["id"]) == rv.apply(b["id"]) == "applied"
    rv.accept(a["id"])
    assert rv.accept(b["id"]) == "stale"
    assert json.load(open(os.path.join(rv.at(rv.page("ch1/p001"), "dir"), "job.json")))["regions"][0]["text"] == "GOOD MORNING"


def test_every_state_has_a_way_out(rv):
    n = rv.new_note("ch1/p001", "art", box=[400, 300, 500, 380], say="a white patch")
    jid, _ = rv.stage()
    assert rv.note(n["id"])["status"] == "staged"
    with pytest.raises(review.Refused):
        rv.approve("ch1/p001")
    assert rv.reopen(n["id"]) == "open"                             # the job will not be run
    rv.stage()
    out = rv.ingest(rv.note(n["id"])["job"])                        # nobody ran it
    assert out[n["id"]] == "failed"
    rv.reopen(n["id"], "try once more")
    assert rv.note(n["id"])["status"] == "open" and rv.note(n["id"])["history"][-1]["say"] == "try once more"
    rv.drop(n["id"])
    rv.approve("ch1/p001")
    free = rv.new_note("ch1/p002", "wording", "b1", replace="GOOD MORNING")
    rv.apply(free["id"])
    assert rv.reject(free["id"], "still stiff") == "open"
    assert rv.note(free["id"])["lane"] == "agent", "a rejected free fix does not come back unchanged for ever"


def test_a_finding_about_the_whole_page_and_one_with_an_unknown_kind_are_listed(tmp_path):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d)
    rv = review.Review(str(tmp_path / "run"))
    rv.index([d])
    rv.set_page("ch1/p001", flags=[{"kind": "japanese-left", "by": "check", "say": "largest leftover 236 px"},
                                    {"kind": "effect-order", "by": "readback", "region": "s1", "box": None, "say": "BOOM reads as OB / OM"}])
    assert rv.index([])[1] == 2 and rv.index([])[1] == 0
    whole, order = sorted(rv.notes().values(), key=lambda n: n["kind"] != "japanese-left")
    assert whole["box"] == [0, 0, 640, 800] and whole["whole_page"] and order["kind"] == "effect" and order["box"] == list(S1)
    rv.status(order["id"], "open")
    jid, jd = rv.stage()                                            # staging and checking it must not trip on either
    assert set(rv.ingest(jid).values()) == {"failed"}


def test_a_dismissed_finding_is_asked_again_only_when_its_line_has_changed(rv):
    rv.set_page("ch1/p001", flags=[{"kind": "size", "by": "letter", "region": "b1", "say": "did not fit at its smallest size"}])
    assert rv.index([])[1] == 1
    f = next(iter(rv.notes().values()))
    rv.drop(f["id"])
    assert rv.note(f["id"])["status"] == "dismissed" and rv.index([])[1] == 0
    n = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING TO YOU")
    rv.apply(n["id"])
    rv.accept(n["id"])
    assert rv.index([])[1] == 1


def test_japanese_left_in_the_english_is_found_from_the_text_alone(tmp_path):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d, text1="HELLO こんにちは")
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([d])[1] == 1
    n = next(iter(rv.notes().values()))
    assert (n["region"], n["status"], n["by"]) == ("b1", "proposed", "check:text")


def test_the_proofreading_sheet_round_trip(rv, tmp_path):
    text = rv.sheet("ch1")
    assert "## ch1/p001" in text and "[b1] こんにちは\nHELLO THERE" in text and "[s1] (drawn: a change goes to an agent) ドン" in text
    assert rv.read_sheet(text) == ([], []), "an unchanged sheet files nothing"
    edited = text.replace("HELLO THERE", "GOOD\nMORNING", 1).replace("KOUSAKU!", "KOSAKU!", 1)
    made, skipped = rv.read_sheet(edited)
    assert len(made) == 2 and not skipped
    a, b = (rv.note(i) for i in made)
    assert (a["kind"], a["replace"], a["by"]) == ("wording", "GOOD\nMORNING", "sheet") and (b["kind"], b["say"]) == ("effect", "should read KOSAKU!")
    assert rv.apply(a["id"]) == "applied" and rv.note(a["id"])["evidence"]["lines"] == ["GOOD", "MORNING"]
    assert rv.read_sheet(edited) == ([], []), "reading the same sheet twice files nothing new"
    with pytest.raises(review.Refused):
        rv.read_sheet("## ch9/p001\n[b1]\nX")
    assert rv.accept_free() == [a["id"]]


def test_a_style_note_offers_the_sheets_styles_and_drops_the_regions_own_overrides(tmp_path):
    d = str(tmp_path / "ch1" / "p001")
    make_page(d)
    json.dump({"note": "x", "styles": {"shout": {"max_size": 40, "min_size": 30}, "speech": {"max_size": 20}}}, open(str(tmp_path / "ch1" / "styles.json"), "w"))
    job = json.load(open(os.path.join(d, "job.json")))
    job["regions"][0]["max_size"] = 14
    json.dump(job, open(os.path.join(d, "job.json"), "w"))
    rv = review.Review(str(tmp_path / "run"))
    rv.index([d])
    assert rv.page_state("ch1/p001")["styles"] == ["shout", "speech"]
    n = rv.new_note("ch1/p001", "style", "b1", style="shout")
    assert rv.apply(n["id"]) == "applied", rv.note(n["id"])["history"]
    assert rv.note(n["id"])["evidence"]["size"] >= 30


def test_a_re_letter_uses_a_style_sheet_that_sits_at_the_review_root(tmp_path):
    """The review page offered the styles of a sheet at the review root, but the typesetter looked only beside the
    job and one folder up, so a reviewer's re-letter in such a style stopped with "cannot find"."""
    import hashlib
    d = str(tmp_path / "ch1" / "p001")
    make_page(d)
    os.makedirs(str(tmp_path / "run"))
    sheet = tmp_path / "run" / "styles.json"
    sheet.write_text(json.dumps({"styles": {"shout": {"font": "ComicNeue-Bold.ttf", "max_size": 40, "min_size": 30}}}))
    rv = review.Review(str(tmp_path / "run"))
    rv.index([d])
    assert rv.page_state("ch1/p001")["styles"] == ["shout"]
    n = rv.new_note("ch1/p001", "style", "b1", style="shout")
    assert rv.apply(n["id"]) == "applied", rv.note(n["id"])["history"]
    assert rv.note(n["id"])["evidence"]["size"] >= 30
    rv.accept(n["id"])
    used = {"file": "styles.json", "where": "given with --styles", "sha256": hashlib.sha256(sheet.read_bytes()).hexdigest()}
    assert used in json.load(open(os.path.join(d, "final.png.letter.json")))["style_sheets"], "the page records the sheet it was set with"
    w = rv.new_note("ch1/p001", "wording", "b1", replace="HEY!")     # the region now names a style only the root sheet has
    assert rv.apply(w["id"]) == "applied", rv.note(w["id"])["history"]


def test_prune_never_deletes_the_original_page(rv):
    rv.approve("ch1/p001")
    rv.prune()
    assert os.path.exists(os.path.join(rv.at(rv.page("ch1/p001"), "dir"), "source.png"))


def test_the_viewer_refuses_a_request_that_names_another_host(rv):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), review.make_handler(rv))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/pages"
        assert json.load(urllib.request.urlopen(url))["pages"]
        for headers in ({"Host": "evil.example:8770"}, {"Origin": "http://evil.example"}):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(urllib.request.Request(url, headers=headers))
            assert e.value.code == 403
    finally:
        srv.shutdown()


def test_overlapping_agent_notes_each_own_their_pixels_and_an_agents_claims_are_limited(rv):
    small = rv.new_note("ch1/p001", "art", box=[100, 600, 140, 640], say="a white patch")
    big = rv.new_note("ch1/p001", "effect", "s1", say="letters out of order")
    jid, jd = rv.stage()
    assert review.rgb(os.path.join(jd, "p001", "allowed.png"))[620, 120, 0] == 255 and review.rgb(os.path.join(jd, "p001", "allowed.png"))[100, 500, 0] == 0
    open(os.path.join(jd, "image-calls.jsonl"), "w").write('{"op": "edit"}\n{"op": "readback"}\n')
    run_agent(jd, AGENT_OK, {"notes": [{"id": small["id"], "what_changed": "<img src=x onerror=alert(1)>", "image_calls": "<b>9</b>", "regions": ["b1"]},
                                        {"id": big["id"], "what_changed": "redrew", "regions": ["s1", "b2", "nope"]}]})
    assert rv.ingest(jid) == {small["id"]: "applied", big["id"]: "applied"}
    ev = rv.note(big["id"])["evidence"]
    assert ev["regions"] == ["s1"], "an agent cannot rewrite the job entry of a region away from its note"
    assert ev["job_paid_calls"] == 2 and rv.note(small["id"])["evidence"]["regions"] == []
    before = final(rv)
    rv.accept(big["id"])
    rv.reject(small["id"], "no")
    after = final(rv)
    assert np.array_equal(after[610:630, 110:130], before[610:630, 110:130]), "the rejected note's pixels stayed out"
    assert (after[660:690, 150:190] != before[660:690, 150:190]).any()
    lt = json.load(open(os.path.join(rv.at(rv.page("ch1/p001"), "dir"), "final.png.letter.json")))
    assert lt["no_plate"], "a later free fix here must not put the old plate back under the agent's work"


def test_the_same_japanese_given_different_english_is_asked_about_and_settled_for_free(tmp_path):
    dirs = [str(tmp_path / "ch1" / f"p00{i}") for i in (1, 2, 3)]
    make_page(dirs[0])
    make_page(dirs[1], text1="GOOD DAY")                            # a short line: these vary by context and are left alone
    make_page(dirs[2], text2="KOUSAKU IS TARDY")
    inv = json.load(open(os.path.join(dirs[2], "inventory.json")))
    inv["sfx"][0]["text"] = "BAM"                                   # the same drawn sound, another word
    json.dump(inv, open(os.path.join(dirs[2], "inventory.json"), "w"), ensure_ascii=False)
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index(dirs)[1] == 2
    notes = {n["region"]: n for n in rv.notes().values()}
    assert {n["page"] for n in notes.values()} == {"ch1/p003"} and all(n["by"] == "check:consistency" and n["status"] == "proposed" for n in notes.values())
    assert notes["b2"]["replace"] == "KOUSAKU IS LATE AGAIN" and "ch1/p001 b2" in notes["b2"]["say"]
    assert notes["s1"]["kind"] == "effect" and "replace" not in notes["s1"], "a drawn effect costs calls: it is only asked about"

    srv = ThreadingHTTPServer(("127.0.0.1", 0), review.make_handler(rv))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/act", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"id": notes["b2"]["id"], "act": "confirm"}).encode())
        with urllib.request.urlopen(req) as r:
            assert json.load(r)["status"] == "applied", "confirming a finding that came with its wording re-sets the line at once"
    finally:
        srv.shutdown()
    rv.accept(notes["b2"]["id"])
    assert rv.regions(rv.page("ch1/p003"))["b2"]["en"] == "KOUSAKU IS LATE AGAIN"
    rv.status(notes["s1"]["id"], "dismissed")
    assert rv.index([])[1] == 0, "settled and dismissed findings are not asked again"


def test_lines_are_checked_against_the_glossary_and_a_rules_own_sweep_is_not_asked_twice(rv):
    review.dump({"characters": [{"ja": "耕作", "en": "Kosaku", "was": ["Kousaku"], "locked": True},
                                {"ja": "誰か", "en": "Someone", "was": ["Hello"]}],          # not locked: its `was` rules nothing out
                 "terms": [{"ja": "こんにちは", "en": "Good day", "variants": ["Hello"]}]}, rv.glossary_path())
    assert rv.index([])[1] == 4
    notes = list(rv.notes().values())
    assert all(n["by"] == "check:glossary" and n["status"] == "proposed" and "Kousaku" in n["say"] for n in notes)
    assert sorted((n["page"], n["region"], n["kind"], n.get("replace")) for n in notes) == [
        ("ch1/p001", "b2", "term", "KOSAKU IS LATE AGAIN"), ("ch1/p001", "s1", "effect", None),
        ("ch1/p002", "b2", "term", "KOSAKU IS LATE AGAIN"), ("ch1/p002", "s1", "effect", None)]

    gl = json.load(open(rv.glossary_path()))
    gl["terms"][0].pop("variants")                                  # without the accepted variant, the whole-line entry is asked about
    review.dump(gl, rv.glossary_path())
    assert rv.index([])[1] == 2
    new = [n for n in rv.notes().values() if "Good day" in n["say"]]
    assert sorted(n["page"] for n in new) == ["ch1/p001", "ch1/p002"] and all(n["replace"] == "GOOD DAY" for n in new)


def test_a_rule_made_by_the_reviewer_is_not_asked_about_again_by_the_glossary_check(rv):
    rv.rule("Kosaku", was=["Kousaku"], section="characters")
    assert rv.index([])[1] == 0


def test_a_line_set_like_its_source_names_the_source_page_when_it_is_gone(tmp_path):
    from PIL import Image, ImageDraw
    d = tmp_path / "ch1" / "p001"
    make_page(str(d))
    m = Image.new("L", (640, 800), 0)
    ImageDraw.Draw(m).rectangle((150, 120, 180, 180), fill=255)
    m.save(d / "masks" / "b1.text.png")
    job = json.load(open(d / "job.json"))
    job["regions"][0]["like"] = "masks/b1.text.png"                  # as an agent's job has it: sized from the source lettering
    json.dump(job, open(d / "job.json", "w"))
    rv = review.Review(str(tmp_path / "run"))
    rv.index([str(d)])
    os.rename(d / "source.png", tmp_path / "original.png")           # a page folder whose source was cleared away
    rv.set_page("ch1/p001", source=str(tmp_path / "original.png"))
    n = rv.new_note("ch1/p001", "wording", "b1", replace="GOOD MORNING")
    assert rv.apply(n["id"]) == "failed"
    say = rv.note(n["id"])["history"][-1]["say"]
    assert str(d / "source.png") in say and str(tmp_path / "original.png") in say and "apply the note again" in say
    Image.open(tmp_path / "original.png").save(d / "source.png")
    assert rv.apply(n["id"]) == "applied", rv.note(n["id"])["history"]


def test_prune_drops_the_page_folders_copy_of_a_source_kept_elsewhere(rv, tmp_path):
    import shutil
    d = tmp_path / "ch1" / "p001"
    shutil.copy2(d / "source.png", tmp_path / "original.png")
    rv.set_page("ch1/p001", source=str(tmp_path / "original.png"))
    rv.approve("ch1/p001")
    rv.approve("ch1/p002")
    assert rv.prune() > 0
    assert not (d / "source.png").exists() and (tmp_path / "original.png").exists()
    assert (tmp_path / "ch1" / "p002" / "source.png").exists(), "a page whose listed source IS the folder's file keeps it"
