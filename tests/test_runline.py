"""The line `mt` ends each command with under a chapter run (time used of the limit, paid calls of the cap), and
the warning for a command repeated unchanged. By hand, with no run's variables set, `mt` prints nothing extra."""
import os
import subprocess
import sys
import time

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run as rig  # noqa: E402
from mtlib import runline  # noqa: E402
from test_runner import make_run  # noqa: E402

T = 1_800_000_000.0                                                 # a fixed "now": the line is a function of the clock it is given


def env(tmp_path, minutes_ago, calls=0, now=T, **more):
    log = tmp_path / "image-calls.jsonl"
    log.write_text("{}\n" * calls)
    e = {"MT_RIG_STARTED": str(now - 60 * minutes_ago), "MT_RIG_MAX_MINUTES": "150", "MT_RIG_PAID_CAP": "200", "MT_RIG_PAID_BEFORE": "87",
         "MT_RIG_PAGES": "4", "MT_USAGE_LOG": str(log)}
    e.update(more)
    return e


def test_the_line_gives_minutes_of_the_limit_and_paid_calls_of_the_cap(tmp_path):
    assert runline.line(env(tmp_path, 112, calls=9), T) == \
        "[run] 112 of 150 min used (38 left) | paid calls: 9 in this group, 96+ of 200 in the run | 4 pages in this group"
    assert runline.line(env(tmp_path, 0.5, MT_RIG_PAID_CAP="0", MT_RIG_PAGES="1"), T) == \
        "[run] 0 of 150 min used (150 left) | paid calls: 0 in this group | 1 page in this group"


def test_the_line_says_so_when_little_time_is_left_and_when_none_is(tmp_path):
    assert "141 of 150 min used (only 9 left: the job is stopped at the limit)" in runline.line(env(tmp_path, 141), T)
    assert "PAST THE LIMIT" in runline.line(env(tmp_path, 151), T)


def test_with_no_run_there_is_no_line(tmp_path):
    assert runline.line({}, T) is None and runline.line({"MT_RIG_STARTED": "soon"}, T) is None
    assert runline.line({"MT_RIG_STARTED": str(T - 600)}, T) == "[run] 10 min used | paid calls: 0 in this group"   # a launcher that knows only the start


def mt(cwd, *args, env=None):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("MT_RIG_") and k != "MT_USAGE_LOG"}
    return subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), *args], cwd=cwd, env={**clean, **(env or {})},
                          capture_output=True, text=True, timeout=120)


def page(tmp_path):
    d = tmp_path / "p001"
    d.mkdir()
    Image.new("RGB", (80, 120), (255, 255, 255)).save(d / "source.png")
    return d


SHAPE = ("shape", "--like", "source.png", "--rect", "10,10,40,40", "--out", "m.png")


def test_by_hand_mt_prints_nothing_extra_and_keeps_no_count(tmp_path):
    d = page(tmp_path)
    for _ in range(4):
        r = mt(d, *SHAPE)
        assert r.returncode == 0 and "[run]" not in r.stdout + r.stderr
    assert sorted(os.listdir(tmp_path)) == ["p001"] and sorted(os.listdir(d)) == ["m.png", "source.png"]


def test_in_a_run_every_command_ends_with_the_line_even_one_that_fails(tmp_path):
    d = page(tmp_path)
    e = env(tmp_path, 0, calls=2, now=time.time())                   # mt itself reads the real clock: a group started just now
    r = mt(d, *SHAPE, env=e)
    assert r.returncode == 0 and r.stderr.strip().splitlines()[-1].startswith("[run] 0 of 150 min used (150 left) | paid calls: 2 in this group, 89+")
    assert "[run]" not in r.stdout                                    # the command's own output is left as it was
    r = mt(d, "shape", "--like", "missing.png", "--out", "m.png", env=e)
    assert r.returncode != 0 and r.stderr.strip().splitlines()[-1].startswith("[run] ")
    r = mt(d, "no-such-command", env=e)
    assert r.returncode == 2 and r.stderr.strip().splitlines()[-1].startswith("[run] ")


def test_the_third_unchanged_run_of_a_command_is_warned_about(tmp_path):
    d = page(tmp_path)
    e = env(tmp_path, 0, now=time.time())
    assert "REPEATED" not in mt(d, *SHAPE, env=e).stderr
    assert "REPEATED" not in mt(d, *SHAPE, env=e).stderr
    r = mt(d, *SHAPE, env=e)
    assert "REPEATED: this exact command has now run 3 times in a row" in r.stderr and r.returncode == 0
    assert r.stderr.strip().splitlines()[-1].startswith("[run] 0 of 150 min used")   # the time line is still the last one
    assert "run 4 times" in mt(d, *SHAPE, env=e).stderr
    assert "REPEATED" not in mt(d, "shape", "--like", "source.png", "--rect", "10,10,50,50", "--out", "m.png", env=e).stderr   # another command
    assert "REPEATED" not in mt(d, *SHAPE, env=e).stderr              # which breaks the row


def test_a_command_rerun_after_its_input_changed_is_not_a_repeat(tmp_path):
    d = page(tmp_path)
    e = env(tmp_path, 0, now=time.time())
    for shade in (250, 240, 230, 220):                               # the same line each time, over a page that was edited in between
        Image.new("RGB", (80, 120), (shade,) * 3).save(d / "source.png")
        assert "REPEATED" not in mt(d, *SHAPE, env=e).stderr
    other = tmp_path / "p002"
    other.mkdir()
    Image.new("RGB", (80, 120), (220,) * 3).save(other / "source.png")
    assert "REPEATED" not in mt(other, *SHAPE, env=e).stderr          # the count is per folder
    assert "REPEATED" not in mt(d, *SHAPE, env={**e, "MT_RIG_STARTED": str(time.time() + 1)}).stderr   # and starts again with a new attempt


def test_the_runners_launcher_hands_the_figures_to_mt(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),), max_paid_calls=40, max_minutes=90)
    r = rig.Run(str(root))
    g = r.queue()[0]
    r._paid_now = lambda: 12
    r.stage(g)
    d = root / "groups" / "ch1-01" / "p001"
    text = (d / "mt").read_text()
    for want in ("MT_RIG_STARTED=", "MT_RIG_MAX_MINUTES=90", "MT_RIG_PAID_CAP=40", "MT_RIG_PAID_BEFORE=12", "MT_RIG_PAGES=2"):
        assert want in text, want
    clean = {k: v for k, v in os.environ.items() if not k.startswith("MT_")}
    out = subprocess.run(["./mt", "shape", "--like", "source.png", "--rect", "1,1,9,9", "--out", "masks/m.png"], cwd=d, env=clean,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stderr.strip().splitlines()[-1] == "[run] 0 of 90 min used (90 left) | paid calls: 0 in this group, 12+ of 40 in the run | 2 pages in this group"
    assert "TIME AND BUDGET. Every `./mt` command ends with one line starting `[run]`" in (root / "groups" / "ch1-01" / "brief.txt").read_text()
