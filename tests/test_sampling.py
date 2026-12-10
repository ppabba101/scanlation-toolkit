"""Acceptance sampling for review: a reproducible draw, what counts as passed and as a defect, the report by chapter
and by agent lane. The page list is made up here; no page image, no model, no paid call."""
import json
import math
import os
import subprocess
import sys
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
import review  # noqa: E402
from mtlib import sampling  # noqa: E402

CHAPTERS = (("ch1", 20, "codex"), ("ch2", 7, "claude"), ("ch3", 1, "codex"))


@pytest.fixture()
def rv(tmp_path):
    """A run with three chapters of 20, 7 and 1 finished pages, done by two agent lanes."""
    root = tmp_path / "run"
    (root / "review").mkdir(parents=True)
    pages, queue = [], []
    for ch, n, agent in CHAPTERS:
        queue.append({"id": f"{ch}-01", "chapter": ch, "agent": agent, "status": "done"})
        pages += [{"id": f"{ch}/{i:03d}", "chapter": ch, "stem": f"{i:03d}", "group": f"{ch}-01", "dir": f"groups/{ch}-01/p{i:03d}",
                   "final": f"out/{ch}/{i:03d}.png", "source": None, "sha256": f"{ch}{i:03d}".ljust(64, "0"), "flags": []} for i in range(1, n + 1)]
    json.dump(pages, open(root / "review" / "pages.json", "w"))
    json.dump(queue, open(root / "queue.json", "w"))
    return review.Review(str(root))


def cli(rv, *args):
    return subprocess.run([sys.executable, os.path.join(TOOLS, "review.py"), "sample", rv.root] + [str(a) for a in args], capture_output=True, text=True)


def drawn(rv):
    return sorted(i for i, p in sampling.state(rv.root)["pages"].items() if p["sampled"])


def test_the_same_seed_and_rate_always_choose_the_same_pages_and_every_chapter_is_represented(rv):
    assert cli(rv, "--rate", 10, "--seed", 7).returncode == 0
    first = drawn(rv)
    by = {ch: [i for i in first if i.startswith(ch + "/")] for ch, _, _ in CHAPTERS}
    assert {ch: len(v) for ch, v in by.items()} == {"ch1": 2, "ch2": 1, "ch3": 1}, "one in ten, rounded up, and never none"
    again = sampling.draw(rv.pages(), 10, "7")
    assert sorted(i for ids in again.values() for i in ids) == first
    assert sorted(i for ids in sampling.draw(list(reversed(rv.pages())), 10, "7").values() for i in ids) == first, "the order of the list plays no part"
    others = {tuple(sorted(i for ids in sampling.draw(rv.pages(), 10, str(s)).values() for i in ids)) for s in range(12)}
    assert len(others) > 6, "another seed is another sample"
    for rate, want in ((1, 28), (3, 7 + 3 + 1), (100, 3)):
        assert sum(len(v) for v in sampling.draw(rv.pages(), rate, "7").values()) == want
    for ch, n, _ in CHAPTERS:
        assert len(sampling.draw(rv.pages(), 4, "x")[ch]) == math.ceil(n / 4)


def test_the_draw_does_not_depend_on_what_was_found_on_the_pages(rv):
    before = sampling.draw(rv.pages(), 5, "seed")
    rv.new_note("ch1/003", "wording", box=[0, 0, 10, 10], say="wrong")
    rv.approve("ch1/004")
    pages = rv.pages()
    for p in pages:
        p["flags"] = [{"kind": "size", "by": "letter"}]
    assert sampling.draw(pages, 5, "seed") == before


def test_a_sampled_page_passes_when_a_person_approves_it_and_is_a_defect_when_they_confirm_a_problem(rv):
    cli(rv, "--rate", 10, "--seed", 7)
    a, b = [i for i in drawn(rv) if i.startswith("ch1/")]
    row = lambda: sampling.state(rv.root)["chapters"]["ch1"]          # noqa: E731
    assert (row()["sampled"], row()["passed"], row()["defect"], row()["unchecked"], row()["open"]) == (2, 0, 0, 2, [a, b])
    rv.approve(a)
    assert (row()["passed"], row()["defect"], row()["unchecked"], row()["open"]) == (1, 0, 1, [b])
    n = rv.new_note(b, "wording", box=[0, 0, 10, 10], say="she is apologising")
    assert (row()["passed"], row()["defect"], row()["unchecked"], row()["open"]) == (1, 1, 0, [b]), "noted but not yet settled"
    rv.status(n["id"], "applied")
    rv.status(n["id"], "accepted")
    rv.approve(b)
    assert (row()["passed"], row()["defect"], row()["unchecked"], row()["open"]) == (1, 1, 0, []), "fixed and approved, and still a defect the agent delivered"
    assert sampling.state(rv.root)["pages"][b]["defects"] == [f"{n['id']} wording"]


def test_a_finding_nobody_confirmed_and_a_note_that_was_withdrawn_are_not_defects(rv):
    cli(rv, "--rate", 10, "--seed", 7)
    a, b = [i for i in drawn(rv) if i.startswith("ch1/")]
    f = rv.add({"ev": "note", "page": a, "region": None, "box": [0, 0, 5, 5], "kind": "size", "say": "did not fit", "by": "check:letter", "status": "proposed"})
    assert sampling.state(rv.root)["chapters"]["ch1"]["defect"] == 0, "a check's finding is evidence, not a verdict"
    rv.status(f["id"], "dismissed")
    n = rv.new_note(b, "other", box=[0, 0, 5, 5], say="looked wrong")
    rv.drop(n["id"], "my mistake")
    rv.approve(a)
    rv.approve(b)
    st = sampling.state(rv.root)["chapters"]["ch1"]
    assert (st["passed"], st["defect"]) == (2, 0)
    g = rv.add({"ev": "note", "page": a, "region": None, "box": [0, 0, 5, 5], "kind": "size", "say": "too small", "by": "check:letter", "status": "proposed"})
    rv.status(g["id"], "open")                                        # the reviewer confirms it
    assert sampling.state(rv.root)["chapters"]["ch1"]["defect"] == 1


def test_an_approval_of_an_image_that_has_since_changed_does_not_count(rv):
    cli(rv, "--rate", 10, "--seed", 7)
    a = [i for i in drawn(rv) if i.startswith("ch2/")][0]
    rv.approve(a)
    assert sampling.state(rv.root)["chapters"]["ch2"]["passed"] == 1
    rv.set_page(a, sha256="f" * 64)                                   # the page was done again
    st = sampling.state(rv.root)["chapters"]["ch2"]
    assert (st["passed"], st["unchecked"], st["open"]) == (0, 1, [a])


def test_the_report_counts_by_chapter_and_by_lane_and_prints_no_percentage(rv):
    assert cli(rv, "--rate", 4, "--seed", "lot-1").returncode == 0
    ids = drawn(rv)
    for i in ids[:4]:
        rv.approve(i)
    rv.new_note(ids[4], "effect", box=[0, 0, 9, 9], say="letters out of order")
    r = cli(rv)
    assert r.returncode == 0 and "%" not in r.stdout, r.stdout
    assert "sample: 1 page in 4 of every chapter, seed lot-1" in r.stdout and "8 of 28 finished pages" in r.stdout
    st = sampling.state(rv.root, ranges=True)
    for name, row in list(st["chapters"].items()) + list(st["lanes"].items()):
        line = [x for x in r.stdout.splitlines() if x.split() and x.split()[0] == name][0].split()
        assert [int(v) for v in line[1:6]] == [row["pages"], row["sampled"], row["passed"], row["defect"], row["unchecked"]], line
    lanes = st["lanes"]
    assert set(lanes) == {"codex", "claude"} and lanes["codex"]["pages"] == 21 and lanes["claude"]["pages"] == 7
    assert lanes["codex"]["sampled"] == 6 and lanes["claude"]["sampled"] == 2
    assert sum(x["passed"] for x in lanes.values()) == 4 and sum(x["defect"] for x in lanes.values()) == 1
    assert f"sampled pages with a confirmed defect: {ids[4]} (n1 effect)" in r.stdout
    assert "sampled pages still to approve: " + " ".join(ids[4:]) in r.stdout
    assert "Few pages checked means a wide range" in r.stdout
    out = json.loads(cli(rv, "--json").stdout)
    assert out["sample"]["rate"] == 4 and out["chapters"]["ch1"]["sampled"] == 5 and out["pages"][ids[4]]["state"] == "defect"


def test_the_range_is_exact_for_small_lots_and_wide_for_small_samples():
    assert sampling.bounds(20, 2, 0) == (0, 16), "two clean pages of twenty rule out very little"
    assert sampling.bounds(20, 2, 1) == (1, 19)
    assert sampling.bounds(20, 20, 3) == (3, 3), "every page checked: no range left"
    assert sampling.bounds(200, 20, 0) == (0, 32) and sampling.bounds(200, 20, 2) == (3, 61)
    assert sampling.bounds(20, 0, 0) is None, "nothing checked: nothing can be said"
    for pop, n in ((5, 2), (37, 9), (120, 12)):
        for d in range(n + 1):                                        # against a plain search of every possible count
            top = pop - (n - d)
            lo = next(k for k in range(d, top + 1) if sampling._tail(pop, k, n, d, n) > 0.025)
            hi = next(k for k in range(top, d - 1, -1) if sampling._tail(pop, k, n, 0, d) > 0.025)
            assert sampling.bounds(pop, n, d) == (lo, hi), (pop, n, d)
            assert lo <= round(d / n * pop) <= hi


def test_the_command_says_what_to_do_when_there_is_nothing_to_report_or_sample(rv, tmp_path):
    r = cli(rv)
    assert r.returncode == 1 and "no sample has been drawn" in r.stderr and "--rate 10" in r.stderr
    r = cli(rv, "--seed", 3)
    assert r.returncode == 1 and "give --rate N with it" in r.stderr
    r = cli(rv, "--rate", 0)
    assert r.returncode == 1 and "N must be 1 or more" in r.stderr
    assert sampling.setting(rv.events()) is None, "a refused command sets nothing"
    empty = review.Review(str(tmp_path / "empty"))
    r = cli(empty, "--rate", 10)
    assert r.returncode == 1 and "no finished pages are listed" in r.stderr
    h = subprocess.run([sys.executable, os.path.join(TOOLS, "review.py"), "sample", "--help"], capture_output=True, text=True)
    assert h.returncode == 0 and "example: review.py sample RUN --rate 10 --seed 7" in h.stdout


def test_a_sample_without_a_seed_is_given_one_and_prints_it(rv):
    r = cli(rv, "--rate", 10)
    seed = sampling.setting(rv.events())["seed"]
    assert r.returncode == 0 and f"seed {seed}" in r.stdout and seed.isdigit()
    assert sorted(i for ids in sampling.draw(rv.pages(), 10, seed).values() for i in ids) == drawn(rv)


def test_drawing_again_is_on_the_record_and_the_same_draw_twice_changes_nothing(rv):
    cli(rv, "--rate", 10, "--seed", 7)
    first = drawn(rv)
    rv.approve(first[0])
    r = cli(rv, "--rate", 10, "--seed", 7)
    assert "already in force" in r.stdout and len([e for e in rv.events() if e["ev"] == "sample"]) == 1
    r = cli(rv, "--rate", 5, "--seed", 8)
    assert r.returncode == 0 and "this replaces the sample" in r.stdout and "had judged 1 page(s)" in r.stdout
    assert [(e["rate"], e["seed"]) for e in rv.events() if e["ev"] == "sample"] == [(10, "7"), (5, "8")], "the log keeps every draw"
    assert sampling.setting(rv.events())["rate"] == 5 and rv.approved(rv.page(first[0])), "an approval stays an approval"


def test_a_sample_drawn_before_a_chapter_was_finished_covers_its_later_pages(rv):
    cli(rv, "--rate", 4, "--seed", 7)
    assert sampling.state(rv.root)["chapters"]["ch3"]["sampled"] == 1
    pages = rv.pages() + [{"id": f"ch3/{i:03d}", "chapter": "ch3", "stem": f"{i:03d}", "group": "ch3-02", "sha256": "0" * 64, "final": "x", "dir": "x"}
                          for i in range(2, 11)]
    review.dump(pages, rv.manifest)
    row = sampling.state(rv.root)["chapters"]["ch3"]
    assert (row["pages"], row["sampled"]) == (10, 3), "the sample is worked out from the page list as it is now"


def test_the_viewer_is_told_which_pages_are_the_sample(rv):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), review.make_handler(rv))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/pages"
        assert json.load(urllib.request.urlopen(url))["sample"] is None
        cli(rv, "--rate", 10, "--seed", 7)
        got = json.load(urllib.request.urlopen(url))["sample"]
        assert got["rate"] == 10 and got["seed"] == "7" and sorted(got["pages"]) == drawn(rv)
    finally:
        srv.shutdown()
    html = open(os.path.join(TOOLS, "review.html")).read()
    assert "the sample only" in html and "read the whole page before you approve it, whatever the checks found" in html
