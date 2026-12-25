"""`mt look`: a look worked out on one page is there, with its picture, for everybody lettering the series."""
import json
import os
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import looks  # noqa: E402

WINDOW = {"font": "system", "caps": False, "fill": "#ffffff", "glow": {"color": "#d8f4ff", "width": 3}}


def mt(cwd, *args, series=None):
    env = {k: v for k, v in os.environ.items() if k != "MT_SERIES_STYLES"}
    if series:
        env["MT_SERIES_STYLES"] = str(series)
    return subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), *args], cwd=cwd, capture_output=True, text=True, env=env)


@pytest.fixture
def run(tmp_path):
    """A series sheet and two groups with a page each, laid out as the runner does it."""
    series = tmp_path / "styles.json"
    series.write_text(json.dumps({"styles": {"speech": {"when": "balloons", "font": "dialogue"}}}))
    for g in ("g1", "g2"):
        page = tmp_path / "groups" / g / "p1"
        page.mkdir(parents=True)
        (tmp_path / "groups" / g / "styles.json").write_text(series.read_text())
        Image.new("RGB", (400, 200), (30, 120, 230)).save(page / "source.png")
        (page / "job.json").write_text(json.dumps({"source": "source.png", "regions": [
            {"id": "b1", "text": "You have received 100 coins.", "shape": {"box": [40, 40, 360, 160]}, "max_size": 30, **WINDOW}]}))
    return tmp_path, series


def letter(page, series):
    r = mt(page, "letter", "source.png", "--job", "job.json", "--out", "final.png", series=series)
    assert r.returncode == 0, r.stderr
    return r.stdout, np.asarray(Image.open(page / "final.png"))


SAVE = ("look", "save", "system-window", "--job", "job.json", "--region", "b1", "--page", "final.png", "--when", "white text in a blue window")


def test_a_look_saved_by_one_group_is_there_for_the_other_at_once(run):
    root, series = run
    one, two = (root / "groups" / g / "p1" for g in ("g1", "g2"))
    said, before = letter(one, series)
    assert "a look of its own" in said and "mt look save" in said
    r = mt(one, *SAVE, series=series)
    assert r.returncode == 0, r.stderr
    region = json.loads((one / "job.json").read_text())["regions"][0]
    assert region["style"] == "system-window" and "glow" not in region and region["max_size"] == 30
    said, after = letter(one, series)
    assert "a look of its own" not in said and np.array_equal(before, after)      # naming it changes nothing on the page
    listed = mt(two, "look", "--out", "looks.png", series=series)
    assert "new from others" in listed.stdout and "system-window" in listed.stdout and (two / "looks.png").exists()
    job = json.loads((two / "job.json").read_text())
    job["regions"][0] = {k: v for k, v in job["regions"][0].items() if k not in WINDOW} | {"style": "system-window"}
    (two / "job.json").write_text(json.dumps(job))
    assert np.array_equal(letter(two, series)[1], after)


def test_a_second_one_like_it_is_refused_and_a_different_one_is_not(run):
    root, series = run
    one, two = (root / "groups" / g / "p1" for g in ("g1", "g2"))
    letter(one, series), letter(two, series)
    assert mt(one, *SAVE, series=series).returncode == 0
    r = mt(two, *SAVE, series=series)
    assert r.returncode and "already" in r.stderr
    r = mt(two, *("status-text" if x == "system-window" else x for x in SAVE), series=series)
    assert r.returncode and "system-window" in r.stderr
    assert not looks.same(WINDOW, {**WINDOW, "fill": "#ff2020"}) and not looks.same(WINDOW, {**WINDOW, "font": "serif"})
    assert looks.same(WINDOW, {**WINDOW, "fill": "#f4fbff"})
    assert set(json.loads(series.read_text())["styles"]) == {"speech", "system-window"}


def test_a_drawn_effect_goes_along_as_a_picture(run):
    root, series = run
    one, two = (root / "groups" / g / "p1" for g in ("g1", "g2"))
    letter(one, series)
    r = mt(one, "look", "save", "ding", "--page", "final.png", "--box", "20,20,200,120", "--en", "DING", "--when", "chime", series=series)
    assert r.returncode == 0, r.stderr
    os.environ["MT_SERIES_STYLES"] = str(series)
    try:
        picture, words = looks.reference("ding", str(two))
        assert Image.open(picture).size == (180, 100) and "reference" in words
        with pytest.raises(SystemExit):
            looks.reference("dong", str(two))
    finally:
        del os.environ["MT_SERIES_STYLES"]
    assert "speech" in json.loads(series.read_text())["styles"]                    # nothing lost beside it


def test_without_a_run_it_is_kept_beside_the_chapter(run):
    root, _ = run
    page = root / "groups" / "g1" / "p1"
    letter(page, None)
    assert mt(page, *SAVE).returncode == 0
    assert "system-window" in json.loads((root / "groups" / "g1" / "styles.json").read_text())["styles"]
    assert (root / "groups" / "g1" / "looks" / "system-window.png").exists()
