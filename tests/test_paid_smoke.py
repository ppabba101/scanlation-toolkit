"""One real call to the image model, to prove an endpoint works end to end. OFF unless you ask for it.

  MT_PAID_SMOKE=1 pytest -q -s tests/test_paid_smoke.py

It costs ONE image edit on whatever endpoint `mt doctor` reports (set MT_IMAGE_BASE_URL and MT_IMAGE_API_KEY
first). The page is drawn here, so nothing but a made-up panel leaves the machine. Set MT_PAID_SMOKE_KEEP to a
folder to keep the pictures and look at them.

What it checks is the plumbing, not the drawing: the call is made once and logged once, the reply is saved with a
receipt, lettering is found and lands only inside the crop that was sent, and doing it again with `--reuse` costs
nothing. Whether the word is spelled right is for your eyes (or `mt readback`, a second paid call).
"""
import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "manga-localize")
MT = [sys.executable, os.path.join(SKILL, "tools", "mt.py")]
JA_FONT = os.path.join(SKILL, "fonts", "shipporimincho", "ShipporiMincho-Regular.ttf")
W, H = 900, 640
BOX = (150, 60, 790, 560)          # the crop the model sees
HULL = (300, 170, 640, 450)        # where the lettering is expected

pytestmark = pytest.mark.skipif(os.environ.get("MT_PAID_SMOKE") != "1",
                                reason="makes one paid image call; run with MT_PAID_SMOKE=1 to allow it")

PROMPT = """This is a crop of a black-and-white manga panel. In the middle, over the diagonal speed lines, is a large
Japanese sound effect in heavy black strokes, "ドン". Replace it with the English sound effect BOOM

Requirements:
1. Remove every stroke of the Japanese sound effect completely.
2. Hand-letter BOOM exactly once in its place, in heavy solid black brush strokes about as tall as the Japanese.
3. Size and placement: the word covers the ground the Japanese covers, reading left to right, and stays clear of
   the panel border.
4. Where the Japanese strokes covered the speed lines, continue those lines across the cleared area.
5. Change nothing else in the picture. No outline, no box, no caption, no other text.
"""


def panel(effect: bool) -> Image.Image:
    """A made-up panel: a border, speed lines, and (on the source only) a Japanese sound effect."""
    page = Image.new("RGB", (W, H), (255, 255, 255))
    g = ImageDraw.Draw(page)
    for x in range(-400, W, 46):
        g.line([(x, H - 30), (x + 420, 30)], fill=(0, 0, 0), width=1)
    for edge in ((0, 0, W, 24), (0, H - 24, W, H), (0, 0, 24, H), (W - 24, 0, W, H)):
        g.rectangle(edge, fill=(255, 255, 255))                       # the lines stop at the panel border
    g.rectangle((24, 24, W - 24, H - 24), outline=(0, 0, 0), width=5)
    if effect:
        f = ImageFont.truetype(JA_FONT, 190)
        g.text(((HULL[0] + HULL[2]) // 2, (HULL[1] + HULL[3]) // 2), "ドン", font=f, fill=(0, 0, 0), anchor="mm",
               stroke_width=7, stroke_fill=(0, 0, 0))
    return page


def lines(path) -> list:
    return [json.loads(x) for x in open(path)] if os.path.exists(path) else []


def test_one_paid_edit_from_request_to_composited_page(tmp_path):
    d = str(tmp_path)
    panel(True).save(os.path.join(d, "source.png"))
    plate = panel(False)
    plate.save(os.path.join(d, "plate.png"))
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rectangle(HULL, fill=255)
    m.save(os.path.join(d, "hull.png"))
    with open(os.path.join(d, "prompt.txt"), "w") as fh:
        fh.write(PROMPT)
    log = os.path.join(d, "image-calls.jsonl")
    edit = ["edit", "source.png", "--onto", "plate.png", "--box", ",".join(map(str, BOX)), "--mask", "hull.png",
            "--prompt-file", "prompt.txt", "--tag", "boom", "--work", "work"]

    r = subprocess.run(MT + edit + ["--out", "final.png"], cwd=d, capture_output=True, text=True,
                       env={**os.environ, "MT_USAGE_LOG": log})
    print(r.stdout + r.stderr)
    assert r.returncode == 0, "the edit failed: read the message above, then `mt doctor`"

    calls = lines(log)
    assert len(calls) == 1, f"one edit must be logged as exactly one paid call, not {len(calls)}"
    rec = json.load(open(os.path.join(d, "work", "boom.receipt.json")))[0]
    assert rec["source"] == "model" and rec["model"] == calls[0]["model"]
    assert os.path.getsize(os.path.join(d, "work", "boom.v1.raw.png")) > 0, "the model's reply is kept beside its receipt"
    assert rec["letters_px"] > 0, "the reply came back, but no new lettering was found in it: look at work/boom.v1.raw.png"

    out = np.array(Image.open(os.path.join(d, "final.png")).convert("RGB")).astype(int)
    was = np.array(plate).astype(int)
    assert out.shape == was.shape, "the page keeps its size"
    changed = np.abs(out - was).max(axis=2) > 0
    x0, y0, x1, y1 = BOX
    inside = np.zeros(changed.shape, bool)
    inside[y0:y1, x0:x1] = True
    assert not changed[~inside].any(), "nothing outside the crop that was sent may change"
    assert changed[inside].sum() >= rec["letters_px"] // 2, "the lettering found in the reply is on the page"

    # Again, from the saved reply: no endpoint, no call, the same page.
    dead = {"MT_IMAGE_BASE_URL": "http://127.0.0.1:9/v1", "MT_IMAGE_API_KEY": "none", "MT_USAGE_LOG": log}
    r2 = subprocess.run(MT + edit + ["--reuse", "--out", "again.png"], cwd=d, capture_output=True, text=True,
                        env={**os.environ, **dead})
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert len(lines(log)) == 1, "--reuse must not be logged as a paid call"
    assert (np.array(Image.open(os.path.join(d, "again.png")).convert("RGB")) == out).all(), "a reused reply gives the same page"

    keep = os.environ.get("MT_PAID_SMOKE_KEEP")
    if keep:
        shutil.copytree(d, keep, dirs_exist_ok=True)
        print(f"kept in {keep}: source.png, final.png, work/boom.v1.raw.png")
    print(f"spent: 1 image edit on {calls[0]['model']} ({calls[0].get('size')}, {calls[0].get('seconds')} s)")
