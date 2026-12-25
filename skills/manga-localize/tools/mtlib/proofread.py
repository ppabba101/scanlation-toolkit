"""`mt proofread`: somebody reads the finished page as a reader will and names everything that would be sent back.

The other checks each look for one thing (strokes left behind, small words beside effects, a balloon's fit) and a fault that is none of these passes them
all: a letter with its top wiped off stood on a page that every check had passed. So this one is asked for any fault, with the source beside it. The page is
read in tiles near full size, because a clipped letter cannot be seen on a page made small.
Model output is evidence: it says where to look, it does not decide."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
from PIL import Image

from .read import _ask

PROMPT = """LEFT: part of a Japanese manga page. RIGHT of the red bar: the same part of the finished English page. You are the last proofreader before print. {series}Look at every balloon, caption and sound effect one after another, then at the drawing, and list what a careful letterer would send back:
- lettering: a letter cut off (on a sign or in an effect that the panel's edge cuts off in the original too, that is right), half wiped, missing or doubled; words touching or crossing a balloon's edge or each other; text clearly off the middle of its balloon although there is room; text far smaller than its neighbours for no reason; text hard to read against what is behind it
- language: a balloon or caption left empty or left in Japanese; a typing mistake; words that make no sense where they stand; a line given to the wrong balloon
- drawing: strokes of erased Japanese still there; smeared, dirty or blank patches where the left shows drawing; a balloon's outline broken where it is whole on the left
Things that are right and must NOT be listed: English shorter or longer than the Japanese; capitals; a different font for thoughts or asides; anything that is the same on the left; where the lines break (that is measured elsewhere: never list a short word alone on a line, a narrow stack or a hyphen); text that merely could be a little nicer; parts cut by the edge of this picture.
Answer with a JSON list only, [] if nothing is wrong. One entry a fault:
{{"box": [left, top, right, bottom] in the RIGHT picture as fractions 0-1 of that picture's own width and height, "text": "the English there", "kind": "lettering" or "language" or "drawing", "what": "what is wrong, at most 15 words", "size": "clear" (a reader would notice it) or "slight"}}"""
KEEPS = "In this edition the hand-drawn sound effects stay in Japanese and a small English word stands beside each: that is right. "


def look(src: np.ndarray, fin: np.ndarray, model: str, timeout: int = 180, series: str = "", rows: int = 3, cols: int = 1, workers: int = 3, keep: str | None = None) -> list:
    """`keep`: a folder of answers (read._ask): a tile that has not changed by a pixel since it was read is not read again."""
    h, w = fin.shape[:2]
    if src.shape != fin.shape:
        src = cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA)
    lap, tiles = 0.06, []
    for r in range(rows):
        for c in range(cols):
            tiles.append((max(0, int((c / cols - lap * (c > 0)) * w)), max(0, int((r / rows - lap) * h)), min(w, int(((c + 1) / cols + lap * (c < cols - 1)) * w)), min(h, int(((r + 1) / rows + lap) * h)), r, c))

    def one(t):
        x0, y0, x1, y1, r, c = t
        two = np.hstack([src[y0:y1, x0:x1], np.full((y1 - y0, 20, 3), (255, 0, 0), np.uint8), fin[y0:y1, x0:x1]])
        z = min(1.0, 3000 / two.shape[1])
        m = re.search(r"\[.*\]", _ask(model, PROMPT.format(series=series), Image.fromarray(cv2.resize(two, None, fx=z, fy=z, interpolation=cv2.INTER_AREA)), timeout, "proofread", keep), re.S)
        if not m:
            raise ValueError("the reader gave no list")
        out = []
        for e in json.loads(m.group(0)):
            b = e.get("box")
            if not (isinstance(b, list) and len(b) == 4):
                continue
            box = [int(x0 + b[0] * (x1 - x0)), int(y0 + b[1] * (y1 - y0)), int(x0 + b[2] * (x1 - x0)), int(y0 + b[3] * (y1 - y0))]
            mx, my = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            if min(rows - 1, int(my / h * rows)) == r and min(cols - 1, int(mx / w * cols)) == c:       # each tile answers for its own part
                out.append({**e, "box": box})
        return out
    with ThreadPoolExecutor(workers) as ex:
        return [e for part in ex.map(one, tiles) for e in part]


def key(e: dict) -> str:
    return f"proof@{e['box'][0]},{e['box'][1]}"


def cmd_proofread(a) -> None:
    from .common import load_rgb, write_json
    from .read import _source_beside, kept_beside
    try:
        found = look(load_rgb(a.source or _source_beside(a.image)), load_rgb(a.image), a.model, a.timeout, KEEPS if a.keeps_effects else "", keep=kept_beside(a.image))
    except Exception as e:  # noqa: BLE001
        write_json({"model": a.model, "error": str(e)[:200], "faults": []}, a.out)
        print(f"proofread: UNCHECKED, the reader did not answer ({str(e)[:120]}). Run it once more; then read the page yourself at 2x.")
        return
    write_json({"model": a.model, "faults": found}, a.out)
    for e in found:
        print(f"  {e.get('size')} {e.get('kind')} at {e['box']} \"{e.get('text') or ''}\": {e.get('what')}  [{key(e)}]")
    print(f"proofread: {len(found)} spots, {sum(e.get('size') == 'clear' for e in found)} clear. Open each at 3x beside the source; the reader can be wrong.")
