"""A name that would be set too small is broken once, not shrunk; and a warning the typesetter left standing on a
finished page reaches the reviewer. Pages are drawn here; no model, no network."""
import json
import collections
import os
import subprocess
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "manga-localize")
MT = [sys.executable, os.path.join(SKILL, "tools", "mt.py")]
sys.path.insert(0, os.path.join(ROOT, "rig"))
import run as rig  # noqa: E402

RULE = ("A person's name or a one-word shout goes on ONE line where it fits there at a readable size, unsqueezed. "
        "Where one line would be undersized (the typesetter prints UNDERSIZED), break it ONCE at a syllable boundary "
        "with a hyphen: a four-syllable name in a tall narrow balloon is set as two lines, "
        "`\"lines\": [\"TAKA-\", \"HASHI\"]`. It is never squeezed and never delivered undersized.")


def words(path):
    """A file's text as one line: the same sentence is wrapped differently in each file, and indented in a list."""
    return " ".join(open(path, encoding="utf-8").read().split())


# ------------------------------------------------------------------------------------------------ the name rule

def test_the_name_rule_is_the_same_sentence_wherever_an_agent_reads_it():
    """The brief said a name is NEVER hyphenated and is set smaller instead, while the typesetter said of the
    result "Do NOT deliver it this small". The agent obeyed the brief."""
    for path in (os.path.join(ROOT, "rig", "brief-head.txt"), os.path.join(SKILL, "SKILL.md"), os.path.join(SKILL, "BUBBLES.md"),
                 os.path.join(SKILL, "prompts", "agent-brief-bubbles.md")):
        text = words(path)
        assert RULE in text, path
        # The rule used to tell the agent to hold a name at full width with "scale_x": 1, because a name broken by
        # hand was still narrowed to 75%. The typesetter now stops at 90% of its own accord, so the clause is gone.
        assert "holds it at full width" not in text, path
    for top in ("rig", "skills", "docs"):                          # and nowhere is the old rule still given
        for folder, _, names in os.walk(os.path.join(ROOT, top)):
            for name in names:
                if name.endswith((".md", ".txt")):
                    text = words(os.path.join(folder, name))
                    assert "never hyphenated" not in text and "NEVER hyphenate" not in text and "smaller on one line" not in text, name
    rig_brief = open(os.path.join(ROOT, "rig", "brief-head.txt"), encoding="utf-8").read()
    rig_brief.format_map(collections.defaultdict(float))           # the rule's quotes and brackets are not placeholders


def name_page(d, lines, **more):
    """A tall narrow space, 128 px wide, whose source lettering was a column of 38 px characters."""
    src = np.full((400, 400, 3), 255, np.uint8)
    for i in range(6):
        src[40 + i * 48:78 + i * 48, 181:219] = 0
    Image.fromarray(src).save(d / "source.png")
    Image.fromarray(((src[..., 0] < 128) * 255).astype(np.uint8)).save(d / "glyph.png")
    Image.new("RGB", (400, 400), "white").save(d / "clean.png")
    json.dump({"source": "source.png", "defaults": {"font": "ComicNeue-Bold.ttf", "min_size": 7, "fill": "#111", "line_spacing": 1.14,
                                                    "margin": 5, "caps": True},
               "regions": [{"id": "n", "text": "TAKAHASHI", "like": "glyph.png", "shape": {"box": [136, 20, 264, 380]}, "lines": lines, **more}]},
              open(d / "job.json", "w"))
    r = subprocess.run(MT + ["letter", "clean.png", "--job", "job.json", "--out", "final.png"], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout, json.load(open(d / "final.png.letter.json"))["regions"][0]


def test_the_undersized_warning_tells_a_name_to_be_broken_once(tmp_path):
    out, one = name_page(tmp_path, ["TAKAHASHI"])
    assert "UNDERSIZED" in out and "Do NOT deliver it this small" in out, out
    assert "A person's NAME or a one-word line: break it ONCE at a syllable boundary with a hyphen" in out and "never squeeze it" in out, out
    assert "condensed to" in one["like"], "the one-line name is squeezed as well as small"
    out, two = name_page(tmp_path, ["TAKA-", "HASHI"], scale_x=1)
    assert "UNDERSIZED" not in out and "condensed to" not in two["like"] and two["size"] >= 1.3 * one["size"], (out, one["size"], two["size"])


# ------------------------------------------------------------------------------------------------ what reaches the reviewer

def a_run(tmp_path):
    pages = tmp_path / "pages" / "ch1"
    pages.mkdir(parents=True)
    Image.new("RGB", (60, 90), "white").save(pages / "001.png")
    root = tmp_path / "run"
    rig.init(str(root), str(tmp_path / "pages"))
    return rig.Run(str(root))


def flags_for(tmp_path, regions):
    d = tmp_path / "page"
    d.mkdir(exist_ok=True)
    json.dump({"image": "plate.png", "regions": regions}, open(d / "final.png.letter.json", "w"))
    return a_run(tmp_path).page_flags(str(d))


def test_an_undersized_or_squeezed_line_left_standing_is_put_to_the_reviewer(tmp_path):
    """A name was delivered at 22 px, squeezed to 75%, against source lettering of 42 px. The typesetter had printed
    its warning, the agent gave it one line of its report, and the page was filed with nothing for the reviewer."""
    fit = {"status": "set", "mode": "fit", "rotated": False}
    got = flags_for(tmp_path, [
        {**fit, "id": "name", "size": 22.0, "src_glyph": 42, "shape_wh": [128, 330], "like": "source characters 42.0px, weight heavy, condensed to 75% width"},
        {**fit, "id": "narrow", "size": 30.0, "src_glyph": 32, "shape_wh": [200, 150], "like": "source characters 32.0px, condensed to 85% width"},
        {**fit, "id": "tiny", "size": 12.0, "src_glyph": 40, "shape_wh": [300, 200], "like": "source characters 40.0px"},
        {**fit, "id": "fine", "size": 30.0, "src_glyph": 32, "shape_wh": [128, 330], "like": "source characters 32.0px"},
        {**fit, "id": "wide", "size": 22.0, "src_glyph": 42, "shape_wh": [300, 200], "like": "source characters 42.0px"},
        {**fit, "id": "turned", "size": 12.0, "src_glyph": 40, "shape_wh": [60, 300], "rotated": True},
        {"id": "sign", "status": "set", "mode": "surface", "size": 14},
        {"id": "skipped", "status": "skipped"},
    ])
    assert got == [
        {"kind": "size", "by": "letter", "region": "name",
         "say": "set at 22 px where the source lettering was about 42 px (UNDERSIZED) and squeezed to 75% of its width"},
        {"kind": "size", "by": "letter", "region": "narrow", "say": "squeezed to 85% of its width"},
        {"kind": "size", "by": "letter", "region": "tiny", "say": "set at 12 px where the source lettering was about 40 px (UNDERSIZED)"},
    ], got


def test_a_figure_the_report_states_outright_is_read_before_its_wording(tmp_path):
    fit = {"status": "set", "mode": "fit", "size": 30.0, "src_glyph": 32, "shape_wh": [200, 150]}
    got = flags_for(tmp_path, [
        {**fit, "id": "a", "squeeze": 0.8, "like": "condensed to 95% width"},
        {**fit, "id": "b", "squeeze": 0.92, "like": "condensed to 75% width"},
        {**fit, "id": "c", "sx": 0.9},
        {**fit, "id": "d", "undersized": True},
        {**fit, "id": "e", "size": 12.0, "undersized": False},
    ])
    assert [(f["region"], f["say"]) for f in got] == [
        ("a", "squeezed to 80% of its width"),
        ("d", "set at 30 px where the source lettering was about 32 px (UNDERSIZED)")], got


def test_the_typesetters_own_report_of_an_undersized_name_is_flagged(tmp_path):
    """The runner works from the report the typesetter really writes, not from a report made up for the test."""
    out, _ = name_page(tmp_path, ["TAKAHASHI"])
    assert "UNDERSIZED" in out
    run = a_run(tmp_path)
    flags = run.page_flags(str(tmp_path))
    assert len(flags) == 1 and flags[0]["region"] == "n" and flags[0]["kind"] == "size", flags
    assert "(UNDERSIZED)" in flags[0]["say"] and "squeezed" not in flags[0]["say"], flags
    # The typesetter narrows type to 90% of its width at most on its own, and that is not put to the reviewer:
    # broken once, the name is no longer undersized and nothing is left standing.
    _, row = name_page(tmp_path, ["TAKA-", "HASHI"])
    assert row["scale_x"] >= 0.9 and run.page_flags(str(tmp_path)) == [], row
    # Under 90% only happens when the job asks for it on the region, and that does reach the reviewer.
    _, row = name_page(tmp_path, ["TAKA-", "HASHI"], scale_x=0.75)
    assert row["scale_x"] == 0.75 and [f["say"] for f in run.page_flags(str(tmp_path))] == ["squeezed to 75% of its width"]
    name_page(tmp_path, ["TAKA-", "HASHI"], scale_x=1)             # held at full width
    assert run.page_flags(str(tmp_path)) == []


def test_the_brief_says_a_page_with_an_undersized_line_is_not_finished():
    assert "A page with an UNDERSIZED line standing in the typesetter's output is not finished" in words(os.path.join(ROOT, "rig", "brief-head.txt"))
