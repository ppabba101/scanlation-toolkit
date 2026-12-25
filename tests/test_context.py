"""The chapter carry-in and the skim that writes it, with a stand-in agent (a shell script): no model, no paid call."""
import json
import os
import subprocess
import sys

import pytest
from PIL import Image

from test_runner import make_run, rig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import context  # noqa: E402  (rig/ is on the path once test_runner is imported)

NOTE = "Just happened: Aya left the shop. On stage: Aya, the baker. Open referents: 'he' is the baker. Withheld: nothing."
# What a skim agent does: it is started in its chapter's folder, reads brief.txt, and leaves carry-in.md there.
SKIMMER = r'''
echo "$(basename "$PWD") $(ls pages | wc -l | tr -d ' ')" >> "$RIG_RUN/order.txt"
grep -c "Background to this chapter" brief.txt >> "$RIG_RUN/given.txt"
printf 'Just happened: the end of %s. On stage: Aya. Open referents: none. Withheld: nothing.\n' "$(basename "$PWD")" > carry-in.md
echo '{"characters": [{"ja": "アヤ", "en": "Aya", "note": "the heroine, p1"}]}' > proposals.json
'''


def brief(root, group=0):
    r = rig.Run(str(root))
    g = r.queue()[group]
    r.stage(g)
    return open(root / "groups" / g["id"] / "brief.txt").read()


def skim(root, script=SKIMMER):
    (root / "skim-stub.sh").write_text(script)
    cfg = (root / "run.toml").read_text()
    if "skim-stub.sh" not in cfg:
        (root / "run.toml").write_text(cfg.replace('skim_command = ""', f"skim_command = 'sh {root}/skim-stub.sh'"))
    return context.skim(rig.Run(str(root)), [])


def test_without_a_carry_in_the_brief_is_what_it_was(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 2),))
    plain = brief(root)
    assert "Background to this chapter" not in plain
    (root / "context").mkdir()
    (root / "context" / "ch1.md").write_text("  \n<!-- nothing decided yet -->\n")
    assert brief(root) == plain, "an empty file, or one that is all comment, is no carry-in"
    (root / "context" / "ch2.md").write_text(NOTE)
    assert brief(root) == plain, "another chapter's file is not this chapter's"


def test_a_carry_in_reaches_every_group_of_its_chapter_marked_as_background(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 5), ("ch2", 2)), group_pages=3)
    (root / "context").mkdir()
    (root / "context" / "ch1.md").write_text(NOTE + "\n<!-- checked against the book -->\n")
    for group in (0, 1):
        text = brief(root, group)
        assert NOTE in text and "letter none of it" in text and "checked against the book" not in text
        assert text.index("Background to this chapter") < text.index("----- BRIEF -----")
    assert NOTE not in brief(root, 2)


def test_a_carry_in_over_the_limit_is_cut_and_the_log_says_so(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    (root / "context").mkdir()
    (root / "context" / "ch1.md").write_text(" ".join(f"w{i}" for i in range(1, 201)))
    text = brief(root)
    assert "w150\n[cut here by the runner: the file is 200 words and the limit is 150]" in text and "w151" not in text
    log = (root / "run.log").read_text()
    assert "context/ch1.md is 200 words" in log and log.count("WARNING") == 1
    (root / "run.toml").write_text((root / "run.toml").read_text().replace("max_words = 150", "max_words = 40"))
    assert "w40\n[cut here" in brief(root) and "w41" not in brief(root)


def test_the_skim_runs_one_agent_a_chapter_in_order_and_files_the_next_chapters_note(tmp_path, capsys):
    root = make_run(tmp_path, chapters=(("ch2", 2), ("ch10", 1), ("ch1", 3)))
    assert skim(root) == 0
    assert (root / "order.txt").read_text().split("\n")[:3] == ["ch1 3", "ch2 2", "ch10 1"]
    assert (root / "given.txt").read_text().split() == ["0", "1", "1"], "each agent after the first is given the note before it"
    assert sorted(os.listdir(root / "context")) == ["ch10.md", "ch2.md"], "the first chapter has no carry-in unless a person writes one"
    assert "the end of ch1" in (root / "context" / "ch2.md").read_text() and "the end of ch2" in (root / "context" / "ch10.md").read_text()
    assert (root / "skim" / "ch10" / "carry-in.md").exists(), "the last chapter's note waits for a chapter to give it to"
    assert json.load(open(root / "glossary.json"))["characters"] == [{"ja": "アヤ", "en": "Aya", "note": "the heroine, p1", "from": "skim:ch1"}]
    out = capsys.readouterr().out
    assert "ch1: 3 pages skimmed" in out and "-> context/ch2.md" in out and "+1 glossary" in out
    assert "3 chapter(s) skimmed, 0 already done, 2 carry-in file(s) written" in out
    with Image.open(root / "skim" / "ch1" / "pages" / "001.jpg") as im:
        assert im.size == (60, 90)
    text = open(root / "skim" / "ch2" / "brief.txt").read()
    for mark in ("<SKIM_FOLDER>", "<CHAPTER>", "<NEXT>", "<N>", "<HEIGHT>", "<MAX_WORDS>", "<BEFORE>"):
        assert mark not in text, mark
    assert 'chapter "ch2"' in text and "the first pages of ch10" in text and "the end of ch1" in text
    assert "has confirmed that they have the right" in text
    assert "the end of ch1" in brief(root, 1) and "Background" not in brief(root, 0)     # queue order: ch1-01, ch2-01, ch10-01


def test_a_second_skim_redoes_nothing_and_never_replaces_a_note_a_person_wrote(tmp_path, capsys):
    root = make_run(tmp_path, chapters=(("ch1", 1), ("ch2", 1), ("ch3", 1)))
    (root / "context").mkdir()
    (root / "context" / "ch3.md").write_text(NOTE)                  # the operator wrote chapter 3's note by hand
    assert skim(root) == 0
    assert (root / "order.txt").read_text().split() == ["ch1", "1", "ch3", "1"], "chapter 2 is not skimmed: its note exists"
    assert (root / "context" / "ch3.md").read_text() == NOTE
    (root / "context" / "ch2.md").write_text("Just happened: corrected by the reviewer.")
    capsys.readouterr()
    assert skim(root) == 0
    assert (root / "order.txt").read_text().split() == ["ch1", "1", "ch3", "1"], "nothing is skimmed twice"
    assert "corrected by the reviewer" in (root / "context" / "ch2.md").read_text()
    out = capsys.readouterr().out
    assert "0 chapter(s) skimmed, 2 already done, 0 carry-in file(s) written" in out and "ch2: not skimmed" in out


def test_big_pages_are_shrunk_for_the_skim(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    Image.new("RGB", (2000, 2800), (255, 255, 255)).save(root.parent / "pages" / "ch1" / "001.png")
    assert skim(root) == 0
    with Image.open(root / "skim" / "ch1" / "pages" / "001.jpg") as im:
        assert im.size == (1000, 1400)


def test_the_skim_stops_at_a_chapter_whose_agent_leaves_nothing_and_says_what_to_do(tmp_path, capsys):
    root = make_run(tmp_path, chapters=(("ch1", 1), ("ch2", 1), ("ch3", 1)))
    fails_on_2 = SKIMMER.replace("printf", '[ "$(basename "$PWD")" = ch2 ] && exit 3\nprintf')
    with pytest.raises(SystemExit, match="agent.log.*run.py skim.*again"):
        skim(root, fails_on_2)
    assert (root / "order.txt").read_text().split() == ["ch1", "1", "ch2", "1"], "chapter 3 is not started on a gap"
    assert "ch2: FAILED: its agent left no carry-in.md" in capsys.readouterr().out
    assert os.listdir(root / "context") == ["ch2.md"] and "exit 3" in (root / "skim" / "ch2" / "agent.log").read_text()
    assert skim(root) == 0                                          # the command mended: only what is left is done
    assert (root / "order.txt").read_text().split() == ["ch1", "1", "ch2", "1", "ch2", "1", "ch3", "1"]


def test_a_skim_agent_past_the_time_limit_is_stopped_with_its_children(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),), max_minutes="0.01")
    with pytest.raises(SystemExit):
        skim(root, "sleep 60 & wait\n")
    assert "was stopped after" in (root / "run.log").read_text()
    left = subprocess.run(["pgrep", "-f", f"sh {root}/skim-stub.sh"], capture_output=True, text=True).stdout.split()
    assert not left, left


def test_the_skim_is_refused_without_the_right_to_the_pages_or_beside_a_runner(tmp_path):
    import fcntl
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    with open(root / "run.lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(SystemExit, match="a runner is working"):
            skim(root)
    (root / "run.toml").write_text((root / "run.toml").read_text().replace("rights_confirmed = true", "rights_confirmed = false"))
    with pytest.raises(SystemExit, match="rights_confirmed"):
        skim(root)
    assert not (root / "skim").exists()


def test_the_skim_command_has_help_with_an_example(tmp_path):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "rig", "run.py"), "skim", "--help"], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0 and "example:" in r.stdout and "context/<chapter>.md" in r.stdout
    assert "run.py skim" in subprocess.run([sys.executable, os.path.join(ROOT, "rig", "run.py"), "--help"], capture_output=True, text=True).stdout


# ---- the decisions file that `init` writes

def test_init_writes_the_series_decisions_as_questions_that_reach_no_brief_until_answered(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    template = (root / "series.md").read_text()
    for decision in ("HONORIFICS", "NAME ORDER", "ROMANISATION", "ADDRESS TERMS", "INTERJECTIONS, LAUGHS AND STUTTERS", "DIALECT", "NOTES",
                     "WORDPLAY", "UNITS"):
        assert f"<!-- {decision}" in template, decision
    assert context.plain(template) == "", "every line of the template is inside a comment"
    fresh = brief(root)
    assert "Rules particular to this series" not in fresh and "HONORIFICS" not in fresh
    answered = template.replace('is "Doctor" on its own. -->', 'is "Doctor" on its own. -->\n-san is dropped; -chan is kept.')
    assert answered != template
    (root / "series.md").write_text(answered)
    text = brief(root)
    assert "Rules particular to this series (they outrank the general brief where the two differ):\n-san is dropped; -chan is kept.\n" in text
    assert "HONORIFICS" not in text and "NAME ORDER" not in text
    (root / "series.md").write_text("")
    assert brief(root) == fresh, "an empty notes file and an unanswered template give the same brief"


def test_init_leaves_a_series_file_that_is_already_there(tmp_path):
    (tmp_path / "pages" / "ch1").mkdir(parents=True)
    Image.new("RGB", (60, 90), (255, 255, 255)).save(tmp_path / "pages" / "ch1" / "001.png")
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "series.md").write_text("mine\n")
    rig.init(str(tmp_path / "run"), str(tmp_path / "pages"))
    assert (tmp_path / "run" / "series.md").read_text() == "mine\n"


def test_a_note_that_is_not_valid_text_does_not_stop_a_group_from_starting(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    (root / "context").mkdir()
    (root / "context" / "ch1.md").write_bytes(b"On stage: Aya \xff\xfe and the baker.")
    assert "On stage: Aya" in brief(root)
