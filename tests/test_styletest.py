"""`mt styletest`: what it counts, and what it shows the reader. No model."""
import json
import os
import sys
import types

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools"))
from mtlib import styletest  # noqa: E402

STYLES = {"thought": {"when": "a cloud balloon"}, "narration": {"when": "no balloon"}}


def files(tmp_path, meant=("thought", "narration")):
    cv2.imwrite(str(tmp_path / "page.png"), np.full((900, 600, 3), 255, np.uint8))
    (tmp_path / "styles.json").write_text(json.dumps({"styles": STYLES}))
    (tmp_path / "pieces.json").write_text(json.dumps([{"image": "page.png", "box": [i * 200, 0, i * 200 + 120, 90], "meant": m} for i, m in enumerate(meant)]))
    return types.SimpleNamespace(styles=str(tmp_path / "styles.json"), pieces=str(tmp_path / "pieces.json"), sheet=str(tmp_path / "sheet.png"), model="m", times=3, timeout=5)


def test_a_split_and_a_shared_mistake_are_told_apart(tmp_path, monkeypatch, capsys):
    said = iter(['{"1": "thought", "2": "thought"}', 'Here: {"1": "narration", "2": "thought"}', '{"1": "thought", "2": "thought"}'])
    monkeypatch.setattr(styletest.chat, "ask", lambda *a, **k: (next(said), 0.0))
    monkeypatch.setattr(styletest.chat, "text_of", lambda r: r)
    styletest.cmd_styletest(files(tmp_path))
    out = capsys.readouterr().out.splitlines()
    assert "SPLIT" in out[0] and "SPLIT" not in out[1]
    assert out[-1].startswith("1 of 2 pieces") and "2 of 6 answers as you meant" in out[-1], "agreeing with each other is not agreeing with you"
    assert cv2.imread(str(tmp_path / "sheet.png")).shape == (560, 1120, 3)


def test_a_style_that_is_not_on_the_sheet_is_refused_before_anybody_is_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(styletest.chat, "ask", lambda *a, **k: pytest.fail("asked"))
    with pytest.raises(SystemExit):
        styletest.cmd_styletest(files(tmp_path, meant=("thought", "whisper")))
