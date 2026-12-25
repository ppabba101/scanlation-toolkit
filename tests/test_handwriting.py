"""Handwritten lines are read a second time, enlarged (rig/handwriting.py). All lines are invented."""
import json

from test_runner import rig  # noqa: F401  (puts rig/ on the path)

import handwriting


def lines():
    return [{"n": "001.1", "p": "p001", "ja": "친절한 요리사 한명 만났어", "note": "first handwritten line on ruled paper", "box": [0, 0, 90, 20]},
            {"n": "001.2", "p": "p001", "ja": "친절한 요리사 한명 만났어", "note": "round balloon", "box": [0, 40, 90, 60]},
            {"n": "001.3", "p": "p001", "ja": "아아", "note": "handwritten sigh", "box": [0, 80, 90, 95]}]


def run_it(L, answers, tmp_path):
    seen, said = [], []

    def ask(run, d, step, brief, files, answer):
        seen.append(brief)
        return json.dumps(answers, ensure_ascii=False)
    handwriting.settle(None, str(tmp_path), L, lambda x, out: open(out, "w").close(), ask, json.loads, said.append)
    return seen, said


def test_only_what_is_written_by_hand_is_read_again_and_put_right(tmp_path):
    L = lines()
    seen, said = run_it(L, [{"n": "001.1", "ja": "친절한 우체부가 한명 만났어"}, {"n": "001.2", "ja": "친절한 우체부가 한명 만났어"}], tmp_path)
    assert L[0]["ja"] == "친절한 우체부가 한명 만났어" and L[0]["first_read"] == "친절한 요리사 한명 만났어"
    assert L[1]["ja"] == "친절한 요리사 한명 만났어", "nobody asked about a printed line"
    assert len(seen) == 1 and "001.1.png" in seen[0] and "001.2" not in seen[0] and len(said) == 1


def test_an_answer_about_another_line_or_about_spaces_is_not_taken(tmp_path):
    L = lines()
    run_it(L, [{"n": "001.1", "ja": "오늘은 비가 온다"}], tmp_path)
    assert L[0]["ja"] == "친절한 요리사 한명 만났어"
    run_it(L, [{"n": "001.1", "ja": "친절한 요리사한명 만났어..."}], tmp_path)
    assert "first_read" not in L[0]


def test_no_job_without_handwriting(tmp_path):
    assert run_it([lines()[1]], [], tmp_path) == ([], [])
