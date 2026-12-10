"""A name that would be set too small is broken once, not shrunk; and a warning the typesetter left standing on a
finished page reaches the reviewer. Pages are drawn here; no model, no network."""
import json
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
        "`\"lines\": [\"TAKA-\", \"HASHI\"]`. It is never squeezed (`\"scale_x\": 1` holds it at full width) and never "
        "delivered undersized.")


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
    for top in ("rig", "skills", "docs"):                          # and nowhere is the old rule still given
        for folder, _, names in os.walk(os.path.join(ROOT, top)):
            for name in names:
                if name.endswith((".md", ".txt")):
                    text = words(os.path.join(folder, name))
                    assert "never hyphenated" not in text and "NEVER hyphenate" not in text and "smaller on one line" not in text, name
    rig_brief = open(os.path.join(ROOT, "rig", "brief-head.txt"), encoding="utf-8").read()
    rig_brief.format(n=1, g="g", folders="p001", first=1, last=1, total=1, chapter="c", skill="s", mode="m", w=1, h=1, k=1.0,
                     minsize=8, gscale=1, gstep=50, odd="", series="")      # the rule's quotes and brackets are not placeholders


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
