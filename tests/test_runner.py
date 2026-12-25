"""The chapter runner, driven by a stand-in agent (a shell script): no model, no paid call."""
import json
import os
import sys
import time

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "rig"))
import run as rig  # noqa: E402

AGENT = r'''
for d in p[0-9]*/; do
  cp "$d/source.png" "$d/work/plate.png"
  cp "$d/source.png" "$d/final.png"
  printf '{"image": "%s/%swork/plate.png", "regions": [{"id": "b1", "status": "ok"}, {"id": "b2", "status": "overflow"}]}' "$PWD" "$d" > "$d/final.png.letter.json"
  echo x > "$d/model/s1.v1.raw.png"; echo x > "$d/model/s1.letters.png"; echo x > "$d/model/s1.crop.png"
  echo x > "$d/views/grid.png"; echo '{}' > "$d/job.json"
done
grep -q "Rules particular to this series" brief.txt && echo notes-seen > notes.txt
echo '{"characters": [{"ja": "A", "en": "Ay"}]}' > proposals.json
echo "The  First Step" > chapter-title.txt
'''


def make_run(tmp_path, agent=AGENT, chapters=(("ch1", 5), ("ch2", 2)), owner=False, **settings):
    pages = tmp_path / "pages"
    for name, n in chapters:
        (pages / name).mkdir(parents=True)
        for i in range(n):
            Image.new("RGB", (60, 90), (255, 255, 255)).save(pages / name / f"{i + 1:03d}.{'jpg' if i == 1 else 'png'}")
    root = tmp_path / "run"
    rig.init(str(root), str(pages))
    (root / "agent-stub.sh").write_text(agent)
    cfg = (root / "run.toml").read_text()
    cfg = cfg.replace("command = '''codex exec --web-search live --skip-git-repo-check -C \"$PWD\" \"$(cat brief.txt)\"'''", f"command = 'sh {root}/agent-stub.sh'")
    cfg = cfg.replace("workers = 2", "workers = 3\npoll_seconds = 0.2")
    cfg = cfg.replace("rights_confirmed = false", "rights_confirmed = true")
    if not owner:                                                   # the long step-by-step brief; test_owner.py has the other way
        assert "[owner]\non = true" in cfg
        cfg = cfg.replace("[owner]\non = true", "[owner]\non = false")
    for k, v in settings.items():
        old = [line for line in cfg.splitlines() if line.startswith(k + " =")][0]
        cfg = cfg.replace(old, f"{k} = {v}")
    (root / "run.toml").write_text(cfg)
    assert "agent-stub.sh" in cfg
    return root


def queue(root):
    if not (root / "queue.json").exists():                          # cut when the run first starts
        rig.Run(str(root)).queue()
    return json.load(open(root / "queue.json"))


def test_a_run_files_every_page_and_ends_by_itself(tmp_path):
    root = make_run(tmp_path, group_pages=3)
    (root / "series.md").write_text("- The heroine's name is never shortened.\n")
    assert [g["id"] for g in queue(root)] == ["ch1-01", "ch1-02", "ch2-01"]
    rig.Run(str(root)).run()
    q = queue(root)
    assert all(g["status"] == "done" for g in q), q
    assert sorted(os.listdir(root / "out" / "ch1")) == [f"{i:03d}.png" for i in range(1, 6)]
    assert json.load(open(root / "glossary.json"))["characters"] == [{"ja": "A", "en": "Ay", "from": "ch1-01"}]
    assert json.load(open(root / "titles.json"))["ch1"] == "The First Step"
    assert (root / "groups" / "ch1-01" / "notes.txt").exists(), "the series notes reach the brief"
    assert json.load(open(root / "mt-restore.json"))["backend"] == "local"
    assert "queue empty" in (root / "last-run.txt").read_text()


def test_a_chapter_added_later_joins_the_queue_and_an_unbegun_one_can_leave_it(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2), ("ch2", 2), ("ch3", 2)), only='["ch1"]')
    rig.Run(str(root)).run()
    assert [(g["id"], g["status"]) for g in queue(root)] == [("ch1-01", "done")]
    cfg = root / "run.toml"
    cfg.write_text(cfg.read_text().replace('only = ["ch1"]', 'only = ["ch2", "ch3"]'))
    r = rig.Run(str(root))
    q = r.queue()
    r.follow_only(q)
    assert [(g["id"], g["status"]) for g in q] == [("ch1-01", "done"), ("ch2-01", "todo"), ("ch3-01", "todo")], "what was done stays"
    cfg.write_text(cfg.read_text().replace('only = ["ch2", "ch3"]', 'only = ["ch2"]'))
    rig.Run(str(root)).run()
    assert [(g["id"], g["status"]) for g in queue(root)] == [("ch1-01", "done"), ("ch2-01", "done")]
    assert (root / "out" / "ch2" / "001.png").exists() and "ch3 left the queue" in (root / "run.log").read_text()


def test_a_finished_page_keeps_what_a_free_fix_needs_and_is_listed_for_review(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),))
    rig.Run(str(root)).run()
    d = root / "groups" / "ch1-01" / "p001"
    assert (d / "work" / "plate.png").exists() and (d / "model" / "s1.v1.raw.png").exists() and (d / "model" / "s1.letters.png").exists()
    assert not (d / "views").exists() and not (d / "model" / "s1.crop.png").exists() and not (d / "final.png").exists()
    assert (d / "source.png").exists(), "a line set like its source lettering is measured on the source again when it is re-set"
    pages = json.load(open(root / "review" / "pages.json"))
    assert [p["id"] for p in pages] == ["ch1/001", "ch1/002"]
    p = pages[0]
    assert os.path.exists(root / p["final"]) and os.path.exists(p["source"]) and len(p["sha256"]) == 64
    assert p["flags"] == [{"kind": "size", "by": "letter", "region": "b2", "say": "did not fit at its smallest size"}]


def test_without_keep_for_review_the_working_images_go(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),), keep_for_review="false")
    rig.Run(str(root)).run()
    d = root / "groups" / "ch1-01" / "p001"
    assert not (d / "work" / "plate.png").exists() and not (d / "model" / "s1.v1.raw.png").exists() and not (d / "source.png").exists()
    assert (d / "model" / "s1.letters.png").exists() and (d / "job.json").exists()


def test_a_group_with_no_final_page_is_failed_and_can_be_requeued(tmp_path):
    root = make_run(tmp_path, agent="true\n", chapters=(("ch1", 2),))
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "failed" and g["missing"] == ["001", "002"]
    rig.Run(str(root)).requeue(["ch1-01"])
    assert queue(root)[0]["status"] == "todo"


def test_five_quick_failures_pause_the_run_and_requeue_the_groups(tmp_path):
    root = make_run(tmp_path, agent="exit 1\n", chapters=(("ch1", 24),), workers="1")
    rig.Run(str(root)).run()
    q = queue(root)
    assert (root / "PAUSE").exists() and "five groups in a row" in (root / "PAUSE").read_text()
    assert all(g["status"] == "todo" for g in q), [g["status"] for g in q]


def test_a_pause_file_and_a_stop_command_hold_new_groups(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),))
    (root / "PAUSE").write_text("by hand\n")
    rig.Run(str(root)).run()
    assert queue(root)[0]["status"] == "todo" and "PAUSE file" in (root / "last-run.txt").read_text()
    os.remove(root / "PAUSE")
    cfg = (root / "run.toml").read_text().replace('[stop]\ncommand = ""', '[stop]\ncommand = "echo weekly allowance at 96%; exit 1"')
    (root / "run.toml").write_text(cfg)
    rig.Run(str(root)).run()
    assert queue(root)[0]["status"] == "todo" and "weekly allowance at 96%" in (root / "last-run.txt").read_text()


def test_an_agent_past_the_time_limit_is_stopped_with_its_children(tmp_path):
    root = make_run(tmp_path, agent="sleep 60 & wait\n", chapters=(("ch1", 1),), max_minutes="0.01")
    t = time.time()
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "failed" and "stopped after" in g["why"] and time.time() - t < 20
    assert not rig.Run(str(root)).alive(g)


def test_a_group_whose_agent_died_with_the_runner_goes_back_in_the_queue(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    r = rig.Run(str(root))
    q = r.queue()
    q[0].update(status="running", started=int(time.time()))
    rig.dump(q, r.queue_path)
    os.makedirs(r.gdir(q[0]))
    r.run()
    assert queue(root)[0]["status"] == "done"


def test_unknown_settings_are_refused(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    (root / "run.toml").write_text((root / "run.toml").read_text().replace("workers = 3", "wrokers = 3"))
    with pytest.raises(SystemExit, match="wrokers"):
        rig.Run(str(root))


# ---- found by review of the runner itself

def test_the_runner_will_not_start_until_the_right_to_the_pages_is_confirmed(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    (root / "run.toml").write_text((root / "run.toml").read_text().replace("rights_confirmed = true", "rights_confirmed = false"))
    with pytest.raises(SystemExit, match="rights_confirmed"):
        rig.Run(str(root)).run()
    assert queue(root)[0]["status"] == "todo"


def test_chapter_folders_named_in_japanese_keep_their_names(tmp_path):
    root = make_run(tmp_path, chapters=(("プロローグ", 1), ("エピローグ", 1), ("第 3 話", 1)))
    assert sorted(g["chapter"] for g in queue(root)) == sorted(["プロローグ", "エピローグ", "第-3-話"])
    rig.Run(str(root)).run()
    assert os.path.exists(root / "out" / "プロローグ" / "001.png")


def test_an_agent_killed_from_outside_is_noticed_without_waiting_out_the_limit(tmp_path):
    root = make_run(tmp_path, agent="kill -9 0\nsleep 600\n", chapters=(("ch1", 1),))   # its shell never writes run.end
    t0 = time.time()
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "failed" and "ended without finishing" in g["why"] and time.time() - t0 < 30


def test_a_requeued_group_that_makes_nothing_does_not_pass_on_its_old_page(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    assert queue(root)[0]["status"] == "done" and os.path.exists(root / "out" / "ch1" / "001.png")
    (root / "agent-stub.sh").write_text("true\n")                   # the second attempt leaves no page
    old = time.time() - 3600
    os.utime(root / "out" / "ch1" / "001.png", (old, old))
    rig.Run(str(root)).requeue(["ch1-01"])
    assert os.listdir(root / "groups" / ".old") and not os.path.exists(root / "groups" / "ch1-01")
    rig.Run(str(root)).run()
    g = queue(root)[0]
    assert g["status"] == "failed" and g["missing"] == ["001"]


def test_proposals_cannot_replace_lock_or_revive_a_ruled_out_rendering(tmp_path):
    agent = AGENT + '''echo '{"characters": [{"ja": " A ", "en": "Eh"}, {"ja": "B", "en": "Kousaku", "locked": true, "by": "reviewer"}, {"ja": "C", "en": "See", "locked": true}], "terms": "oops", "signs": [3]}' > proposals.json\n'''
    root = make_run(tmp_path, agent=agent, chapters=(("ch1", 1),))
    json.dump({"characters": [{"ja": "A", "en": "Ay"}, {"ja": "", "en": "Kosaku", "was": ["Kousaku"], "locked": True}], "terms": {"bad": 1}},
              open(root / "glossary.json", "w"))
    rig.Run(str(root)).run()
    gl = json.load(open(root / "glossary.json"))
    assert gl["characters"] == [{"ja": "A", "en": "Ay"}, {"ja": "", "en": "Kosaku", "was": ["Kousaku"], "locked": True},
                                {"ja": "C", "en": "See", "from": "ch1-01"}]
    assert gl["terms"] == [] and gl["signs"] == []


def test_a_new_style_from_an_agent_joins_the_series_sheet_and_none_is_changed(tmp_path):
    agent = AGENT + '''echo '{"styles": {"speech": {"max_size": 99}, "whisper": {"max_size": 14}}}' > styles.json\n'''
    root = make_run(tmp_path, agent=agent, chapters=(("ch1", 1),))
    json.dump({"styles": {"speech": {"max_size": 20}}}, open(root / "styles.json", "w"))
    rig.Run(str(root)).run()
    assert json.load(open(root / "styles.json")) == {"styles": {"speech": {"max_size": 20}, "whisper": {"max_size": 14}}}


def test_a_cap_on_paid_calls_stops_new_groups(tmp_path):
    agent = AGENT + "echo '{}' >> image-calls.jsonl; echo '{}' >> image-calls.jsonl\n"
    root = make_run(tmp_path, agent=agent, chapters=(("ch1", 3),), group_pages=1, workers=1, max_paid_calls=3)
    rig.Run(str(root)).run()
    q = queue(root)
    assert [g["status"] for g in q] == ["done", "done", "todo"]
    assert "max_paid_calls" in open(root / "last-run.txt").read()


def test_the_brief_names_every_folder_and_a_page_of_another_size(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),))
    Image.new("RGB", (120, 90), (255, 255, 255)).save(root.parent / "pages" / "ch1" / "002.jpg")
    r = rig.Run(str(root))
    g = r.queue()[0]
    r.stage(g)
    text = open(root / "groups" / "ch1-01" / "brief.txt").read()
    assert "NOT EVERY PAGE IS THAT SIZE: p002 is 120 x 90" in text and "rights_confirmed" not in text
    for mark in ("<PAGE_FOLDER", "<CHAPTER_FOLDER>", "<GROUP>", "<SKILL>", "{odd}", "@@"):
        assert mark not in text, mark
    assert "has confirmed that they have the right" in text


def test_the_brief_says_how_large_a_view_is_and_when_to_lint_and_how_to_take_the_last_look(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    r = rig.Run(str(root))
    r.stage(r.queue()[0])
    text = open(root / "groups" / "ch1-01" / "brief.txt").read()        # staged: the head, a format string, still formats
    head = text.split("----- BRIEF -----")[0]
    lines = [line for line in head.splitlines() if line.startswith("- ")]
    view = next(line for line in lines if line.startswith("- HOW LARGE A VIEW IS."))
    assert "view budget" in view and "REDUCED" in view and "off the rulers" in view
    before, after = (next(i for i, line in enumerate(lines) if line.startswith(mark)) for mark in ("- LINT THE JOB BEFORE THE FIRST `letter`.", "- LINT EACH PAGE BEFORE YOU LEAVE IT."))
    assert "`./mt lint job.json` (no `--page`" in lines[before] and "interiors-overlap" in lines[before] and before < after
    last = next(line for line in lines if line.startswith("- THE LAST LOOK"))
    assert "./mt tiles source.png final.png --regions inventory.json --regions job.json --out views/tiles.png" in last and "3-4x" in last
    here = os.path.dirname(os.path.abspath(rig.__file__))
    assert "MT_VIEW_MAX" in open(os.path.join(here, "agent-commands.md")).read() and "mt tiles" in open(os.path.join(here, "agent-commands.md")).read()


PAID_AGENT = AGENT + "echo '{}' >> image-calls.jsonl; echo '{}' >> image-calls.jsonl\n"


def test_the_paid_calls_of_an_attempt_that_was_set_aside_are_still_counted(tmp_path, capsys):
    import statuspage
    root = make_run(tmp_path, agent=PAID_AGENT, chapters=(("ch1", 1),))
    t0 = int(time.time())
    rig.Run(str(root)).run()
    assert queue(root)[0]["paid_calls"] == 2
    rig.Run(str(root)).requeue(["ch1-01"])
    g = queue(root)[0]
    assert g["status"] == "todo" and "paid_calls" not in g and [a["calls"] for a in g["earlier_paid"]] == [2]
    r = rig.Run(str(root))
    assert r.paid_calls(r.queue(), t0) == 2, "they count toward the cap of the run they were made in"
    assert r.paid_calls(r.queue(), int(time.time()) + 60) == 0, "and not toward a later run's"
    capsys.readouterr()
    r.status()
    assert "paid calls: 2, all by attempts that were set aside" in capsys.readouterr().out
    assert statuspage.snapshot(r, r.queue())["paid_calls"] == 2
    rig.Run(str(root)).run()                                        # the second attempt makes two more
    g = queue(root)[0]
    assert g["status"] == "done" and g["paid_calls"] == 2 and [a["calls"] for a in g["earlier_paid"]] == [2]
    capsys.readouterr()
    r = rig.Run(str(root))
    r.status()
    assert "paid calls: 4 (4.0 a page), 2 of them by attempts that were set aside" in capsys.readouterr().out
    assert statuspage.snapshot(r, r.queue())["paid_calls"] == 4


def test_status_counts_the_paid_calls_of_failed_groups_as_the_status_page_does(tmp_path, capsys):
    """`status` added up the calls of done groups only, while the status page and the cap count every call made."""
    import statuspage
    root = make_run(tmp_path, chapters=(("ch1", 1), ("ch2", 1)))
    q = queue(root)
    now = int(time.time())
    q[0].update(status="done", started=now - 120, ended=now, paid_calls=2)
    q[1].update(status="failed", started=now - 60, ended=now, paid_calls=3, why="ended without finishing",
                earlier_paid=[{"ended": now - 600, "calls": 1}])
    json.dump(q, open(root / "queue.json", "w"))
    r = rig.Run(str(root))
    capsys.readouterr()
    r.status()
    assert "paid calls: 6 (3.0 a page), 1 of them by attempts that were set aside" in capsys.readouterr().out
    assert statuspage.snapshot(r, r.queue())["paid_calls"] == 6 == r.paid_calls(r.queue(), 0)
    q[0].update(status="todo")                                       # failed groups only: they made their calls all the same
    for k in ("started", "ended", "paid_calls"):
        q[0].pop(k)
    json.dump(q, open(root / "queue.json", "w"))
    r.status()
    assert "paid calls: 4, 1 of them by attempts that were set aside" in capsys.readouterr().out
    assert statuspage.snapshot(r, r.queue())["paid_calls"] == 4


def test_a_group_requeued_while_the_run_goes_on_cannot_be_used_to_pass_the_cap(tmp_path):
    agent = PAID_AGENT + '''case "$PWD" in *ch1-02) echo '["ch1-01"]' > "$RIG_RUN/requeue.json";; esac\n'''
    root = make_run(tmp_path, agent=agent, chapters=(("ch1", 3),), group_pages=1, workers=1, max_paid_calls=3)
    rig.Run(str(root)).run()
    assert [g["status"] for g in queue(root)] == ["todo", "done", "todo"], "the first group's two calls were made: four of a cap of three"
    last = open(root / "last-run.txt").read()
    assert "max_paid_calls reached (4 " in last and "paid image and reader calls: 4" in last


def test_an_attempt_that_died_with_its_runner_keeps_its_paid_calls_when_it_is_run_again(tmp_path):
    root = make_run(tmp_path, agent=PAID_AGENT, chapters=(("ch1", 1),))
    r = rig.Run(str(root))
    q = r.queue()
    q[0].update(status="running", started=int(time.time()) - 600)
    rig.dump(q, r.queue_path)
    os.makedirs(r.gdir(q[0]))
    (root / "groups" / "ch1-01" / "image-calls.jsonl").write_text("{}\n{}\n{}\n")
    r.run()
    g = queue(root)[0]
    assert g["status"] == "done" and g["paid_calls"] == 2 and [a["calls"] for a in g["earlier_paid"]] == [3]


def test_too_much_swap_holds_new_groups_while_others_run_and_never_stops_the_run(tmp_path, monkeypatch):
    root = make_run(tmp_path, agent=AGENT + "\nsleep 1.5\n", chapters=(("ch1", 12),), max_swap_gb="0.5")
    monkeypatch.setattr(rig.Run, "swap_gb", staticmethod(lambda: 9.0))
    rig.Run(str(root)).run()
    q = sorted(queue(root), key=lambda g: g["started"])
    assert [g["status"] for g in q] == ["done"] * 3 and "holding: memory" in (root / "run.log").read_text()
    assert q[2]["started"] - q[0]["started"] >= 2, "one after the other, though three may work at a time"


def test_groups_are_cut_evenly_and_no_page_is_left_alone():
    assert rig.even(5, 4) == [5] and rig.even(9, 4) == [5, 4] and rig.even(42, 6) == [6] * 7 and rig.even(3, 1) == [1, 1, 1]
    for n in range(1, 90):
        for size in (2, 4, 6):
            cut = rig.even(n, size)
            assert sum(cut) == n and max(cut) - min(cut) <= 1 and max(cut) <= 1.5 * size
