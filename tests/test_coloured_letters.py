"""Lettering that is all but gone in grey (dark red on black, yellow on white) is found by its colour and wiped."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

MT = Path(__file__).resolve().parents[1] / "skills/manga-localize/tools/mt.py"


@pytest.mark.parametrize("ink,paper", [((170, 0, 0), (0, 0, 0)), ((255, 245, 60), (255, 255, 255))])
def test_coloured_lettering_is_found_and_wiped(tmp_path, ink, paper):
    im = Image.new("RGB", (500, 300), paper)
    ImageDraw.Draw(im).text((120, 120), "WARNING", font=ImageFont.load_default(44), fill=ink)
    im.save(tmp_path / "source.png")
    a = np.array(im)
    ys, xs = np.nonzero((a != np.array(paper)).any(axis=2))
    box = [int(xs.min()) - 6, int(ys.min()) - 6, int(xs.max()) + 6, int(ys.max()) + 6]
    (tmp_path / "r.json").write_text(json.dumps([{"id": "b1", "box": box, "ja": "경고", "text": "Warning"}]))
    r = subprocess.run([sys.executable, str(MT), "balloons", "source.png", "--regions", "r.json", "--job", "job.json", "--out", "clean.png"],
                       cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "NO LETTERING FOUND" not in r.stdout
    left = np.abs(np.array(Image.open(tmp_path / "clean.png").convert("RGB")).astype(int) - np.array(paper)).max()
    assert left < 30, left
