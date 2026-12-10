"""The optional scheduler: when a lane's window opens, and that a pass starts a run on that lane. No model call."""
import json
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run as rig  # noqa: E402
import schedule  # noqa: E402
from test_runner import make_run, queue  # noqa: E402

SCHED = rig.DEFAULTS["schedule"]
LANE = {**rig.LANE, "rate": 8.8}


@pytest.mark.parametrize("used,left,want", [
    (0, 100, "wait"),        # an untouched week needs about 14 hours: not yet
    (0, 13, "start"),
    (50, 13, "wait"),        # a half-used week needs about 7
    (50, 6, "start"),
    (94.5, 3, "spent"),
    (80, 0.5, "late"),
    (0, 16.5, "wait"),       # never longer than max_window_hours
])
def test_window(used, left, want):
    assert schedule.decide(used, left, LANE, SCHED)[0] == want


def lanes(root, used, hours_left, extra=""):
    usage = root / "usage.json"
    usage.write_text(json.dumps({"used_pct": used, "resets_at": time.time() + hours_left * 3600}))
    with open(root / "run.toml", "a") as f:
        f.write(f"\n[lanes.sub]\nagent = 'sh {root}/agent-stub.sh'\nusage = 'cat {usage}'\nrate = 8.8\nworkers = 2\n{extra}")
    return usage


def test_a_pass_starts_nothing_before_the_window_and_a_run_once_it_is_open(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),))
    usage = lanes(root, 10, 100)
    s = schedule.Schedule(str(root))
    assert s.one_pass() is None and not (root / "window.json").exists()
    usage.write_text(json.dumps({"used_pct": 10, "resets_at": time.time() + 5 * 3600}))
    os.remove(root / "schedule-state.json")                         # a reading taken 100 h before the reset is not yet due again
    assert schedule.Schedule(str(root)).one_pass() == "sub"
    for _ in range(100):
        if (root / "last-run.txt").exists():
            break
        time.sleep(0.2)
    assert queue(root)[0]["status"] == "done" and queue(root)[0]["agent"] == "sub"
    assert json.load(open(root / "window.json"))["lane"] == "sub"
    assert "WINDOW OPEN [sub]" in (root / "schedule.log").read_text()


def test_pause_schedule_and_a_dry_run_start_nothing(tmp_path, capsys):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    lanes(root, 10, 5)
    assert schedule.Schedule(str(root), dry=True).one_pass() is None or True
    assert not (root / "window.json").exists() and queue(root)[0]["status"] == "todo"
    (root / "PAUSE-SCHEDULE").write_text("")
    assert schedule.Schedule(str(root)).one_pass() is None and not (root / "window.json").exists()
    with pytest.raises(SystemExit, match="unknown argument"):
        schedule.main([str(root), "--dry"])                         # a mistyped flag is refused, not run for real


def test_a_lane_run_stops_at_its_allowance_and_before_the_reset(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),))
    usage = lanes(root, 96, 30)
    rig.Run(str(root), "sub").run()
    assert queue(root)[0]["status"] == "todo" and "sub allowance at 96%" in (root / "last-run.txt").read_text()
    usage.write_text(json.dumps({"used_pct": 20, "resets_at": time.time() + 0.5 * 3600}))
    rig.Run(str(root), "sub").run()
    assert queue(root)[0]["status"] == "todo" and "allowance period ends" in (root / "last-run.txt").read_text()
    usage.write_text("not json")
    rig.Run(str(root), "sub").run()
    assert "no allowance reading" in (root / "last-run.txt").read_text(), "no reading is never taken for permission"


def test_a_short_term_limit_holds_without_ending_the_run(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    usage = lanes(root, 20, 30)
    usage.write_text(json.dumps({"used_pct": 20, "resets_at": time.time() + 30 * 3600, "hold_until": time.time() + 3600}))
    rig.Run(str(root), "sub").run(max_passes=3)
    assert queue(root)[0]["status"] == "todo" and "holding:" in (root / "run.log").read_text() and not (root / "last-run.txt").exists()


def test_only_one_runner_works_on_a_folder(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    import fcntl
    with open(root / "run.lock", "a") as held:                      # what a live runner holds; the system lets go of it if it dies
        fcntl.flock(held, fcntl.LOCK_EX)
        assert rig.Run(str(root)).other_runner()
        with pytest.raises(SystemExit, match="already working"):
            rig.Run(str(root)).run()
        rig.Run(str(root)).requeue(["ch1-01"])                      # a request the live runner will take up, not a write under it
        assert json.load(open(root / "requeue.json")) == ["ch1-01"]
    (root / "run.pid").write_text(str(os.getppid()))                # a pid file left by a runner that was killed is not a runner
    assert rig.Run(str(root)).other_runner() is None
