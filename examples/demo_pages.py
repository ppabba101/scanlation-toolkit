#!/usr/bin/env python3
"""Made-up pages for trying the review loop with no manga, no model and no paid call.

  python examples/demo_pages.py [FOLDER]     three drawn pages, lettered by the real typesetter, listed for review
  python skills/manga-localize/tools/review.py serve FOLDER/run

Each page has two balloons the typesetter set (click one, type a new line: it is re-set on the spot) and one piece
of "drawn" lettering the job file does not own (a note on it goes to an agent). The tests use the same pages.
"""
import json
import os
import subprocess
import sys

from PIL import Image, ImageDraw

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
B1, B2, S1 = (60, 60, 340, 240), (330, 420, 570, 600), (60, 560, 260, 740)


def make_page(d, text1="HELLO THERE", text2="KOUSAKU IS LATE AGAIN", tone=255):
    """A page with two balloons, some art and one 'drawn effect' the job file does not typeset; lettered for real."""
    os.makedirs(os.path.join(d, "masks"))
    page = Image.new("RGB", (640, 800), (255, 255, 255))
    g = ImageDraw.Draw(page)
    for x in range(0, 640, 9):
        g.line([(x, 300), (x + 40, 400)], fill=(0, 0, 0))            # art between the balloons
    for i, b in enumerate((B1, B2), 1):
        g.ellipse(b, fill=(tone,) * 3 if i == 1 else (255, 255, 255), outline=(0, 0, 0), width=4)
        m = Image.new("L", page.size, 0)
        ImageDraw.Draw(m).ellipse((b[0] + 8, b[1] + 8, b[2] - 8, b[3] - 8), fill=255)
        m.save(os.path.join(d, "masks", f"b{i}.int.png"))
    g.text((80, 600), "BOOM", fill=(0, 0, 0))
    page.save(os.path.join(d, "source.png"))
    regions = [{"id": "b1", "ja": "こんにちは", "text": text1, "shape": {"mask": "masks/b1.int.png"}},
               {"id": "b2", "ja": "耕作がまた遅い", "text": text2, "shape": {"mask": "masks/b2.int.png"}}]
    json.dump({"source": "source.png", "defaults": {"min_size": 12, "max_size": 30}, "regions": regions}, open(os.path.join(d, "job.json"), "w"))
    json.dump({"regions": [{"id": "b1", "box": list(B1), "ja": "こんにちは", "text": text1, "kind": "balloon"},
                           {"id": "b2", "box": list(B2), "ja": "耕作がまた遅い", "text": text2, "kind": "balloon"}],
               "sfx": [{"id": "s1", "box": list(S1), "ja": "ドン", "text": "KOUSAKU!", "kind": "sound effect"}]},
              open(os.path.join(d, "inventory.json"), "w"), ensure_ascii=False)
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "mt.py"), "letter", os.path.join(d, "source.png"), "--job", os.path.join(d, "job.json"),
                        "--out", os.path.join(d, "final.png")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "review-demo")
    dirs = [os.path.join(out, "ch1", f"p00{i}") for i in (1, 2, 3)]
    for d in dirs:
        make_page(d)
    subprocess.run([sys.executable, os.path.join(TOOLS, "review.py"), "index", os.path.join(out, "run")] + dirs, check=True)
    print(f"now: python {os.path.join(TOOLS, 'review.py')} serve {os.path.join(out, 'run')}")
