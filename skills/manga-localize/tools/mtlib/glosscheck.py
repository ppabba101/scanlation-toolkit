"""`mt glosscheck`: for a series that keeps its drawn effects and sets a small English word beside each.

Placing by the tool cannot tell a face from empty paper, and the letterer's glance misses its own slips: of 26 kept effects on
the eight trial pages of 2026-12-21 about seven words stood on a neighbour's balloon, on hair or far from their kana. A second reader looks at the finished
page beside its source and reads the page itself, not the agent's list, so an effect nobody listed is found as well.
Model output is evidence: it says where to look, it does not decide."""
from __future__ import annotations

import json
import re

import cv2
import numpy as np
from PIL import Image

from . import way
from .read import _ask

PROMPT = """LEFT: part of a Japanese manga page. RIGHT of the red bar: the same part of the finished English page. In this edition every hand-drawn sound effect stays in Japanese as the artist drew it, and a small English word is set beside it. Speech, captions, signs and asides are replaced by English.
Find every drawn sound effect (large or small kana drawn on the art outside balloons that stand for a noise or a felt effect; not words somebody says or thinks, not signs, not signatures). Every effect needs its own English word, also when the same effect is drawn again in a column beside it; only kana that run on in one line (コン and under it コン again) are one effect with one word. LOOK FOR THE FAINT ONES: laughter and murmurs are often written in thin loose strokes that look like stray dashes (ハハ is pairs of short slanted strokes, アハハ the same after a thin hooked ア); read such marks as kana before you pass them over. Only marks that are no kana at all (sweat drops, speed lines) need none. Read the kana letter by letter.
List as well every handwritten word or sound somebody makes that still stands in Japanese in the RIGHT picture, however small: they are easily taken for motion marks, a へー ("huh...", へ with a slanting stroke under it) or えっ or あ beside a head, a muttered word in a corner. Those should have been put into English: give them with "english": "" and the English in "better".
Answer with a JSON list only, one entry for each effect, [] if there is none:
{"ja": "the kana", "box": [left, top, right, bottom] of the kana in the RIGHT picture as fractions 0-1 of that picture's own width and height, "english": "the small English word that belongs to it" or "" if none stands there, "repeat": true if it has no word of its own because it stands right beside the same effect that has one,
 "word": "good", "loose" or "wrong" (tells the reader of another sound than the kana), "better": "a fitting word" or "",
 "place": "good" (beside or just under its kana, on background, on the empty margin or on plain dark or white ground) or what is wrong: on the kana, on a face, head, hair, hand or foot, on or inside a balloon, nearer to another effect, so far off that it does not belong to its kana, too small to read,
 "free": [x, y] the middle of the nearest empty spot beside the kana where the word would sit well, as fractions like box,
 "art": "whole" or what is damaged on the kana or the drawing round it compared with the LEFT}"""


# What only Japanese has, and what stands in its place for a comic in another language.
FAINT = {"Korean": "laughter, breaths and murmurs are often thin loose strokes of a pen (ㅋㅋ, ㅎㅎ, 하아, 흐흑), and small pale letters lie half hidden in smoke, sparks and speed lines, or run along a limb or a blade",
         "Chinese": "breaths and murmurs are often thin loose strokes of a pen (哈, 呼, 嗯), and small pale characters lie half hidden in smoke, sparks and speed lines"}


def prompt() -> str:
    """PROMPT for the language of these pages. Asked about kana, a reader looks for the wrong thing on a Korean page and gives what it finds in Japanese."""
    lang = way.language()
    if lang == "Japanese":
        return PROMPT
    p = PROMPT.replace('{"ja": "the kana", "box"', f'{{"{way.FIELD}": "the {lang} as it is drawn there, copied in its own letters and never translated", "box"')
    p = p.replace("Japanese manga page", f"{lang} comic, a piece of a long strip or a page").replace("large or small kana drawn", "large or small letters drawn")
    p = p.replace(" (コン and under it コン again)", "")
    a, b = p.index("laughter and murmurs are often"), p.index("; read such marks as kana")
    p = p[:a] + FAINT.get(lang, "laughter, breaths and murmurs are often thin loose strokes of a pen") + p[b:]
    a, b = p.index(", a へー ("), p.index(", a muttered word in a corner")
    p = p[:a] + ", a small word beside a head" + p[b:]
    return p.replace("letter by letter", "@@").replace("kana", "letters").replace("the letters letter", "the letters").replace("@@", "one by one")


def _gap(a: list, b: list) -> float:
    return float(np.hypot(max(0, a[0] - b[2], b[0] - a[2]), max(0, a[1] - b[3], b[1] - a[3])))


def part_repeats(found: list) -> list:
    """A repeat shares a word only where the kana run on in one line: the next piece starts where the last one ended, no
    further off than half its length. "Glossed once a panel" left a knock on one side of a bedroom without English, and
    "glossed once side by side" a second slam in the next column. Alters `repeat` in place."""
    def runs_on(a, b):
        A, B = a["box"], b["box"]
        up = (A[3] - A[1]) + (B[3] - B[1]) >= (A[2] - A[0]) + (B[2] - B[0]); k = 1 if up else 0      # the way the kana run
        both = min(A[k + 2], B[k + 2]) - max(A[k], B[k]); long = max(A[k + 2] - A[k], B[k + 2] - B[k])
        return str(a.get("ja"))[:1] == str(b.get("ja"))[:1] and both <= .3 * min(A[k + 2] - A[k], B[k + 2] - B[k]) and _gap(A, B) <= .5 * long
    ok = [e for e in found if e.get("english")]
    for e in ok:                                    # grows as it goes: a piece that follows a covered one is covered
        ok += [x for x in found if not x.get("english") and not any(x is y for y in ok) and runs_on(x, e)]
    for e in found:
        if not e.get("english") and e.get("repeat") is True and not any(e is y for y in ok):
            e["repeat"], e["alone"] = False, True
    return found


def look(src: np.ndarray, fin: np.ndarray, model: str, timeout: int = 120, keep: str | None = None) -> list:
    """Every drawn effect the reader finds, boxes in page pixels. The page is read in two halves so that small kana stay legible."""
    h, w = fin.shape[:2]
    if src.shape != fin.shape:
        src = cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA)
    out = []
    for lower, (y0, y1) in enumerate(((0, int(.55 * h)), (int(.45 * h), h))):
        two = np.hstack([src[y0:y1], np.full((y1 - y0, 20, 3), (255, 0, 0), np.uint8), fin[y0:y1]])
        z = min(1.0, 2200 / two.shape[1])
        im = Image.fromarray(cv2.resize(two, None, fx=z, fy=z, interpolation=cv2.INTER_AREA))
        m = re.search(r"\[.*\]", _ask(model, prompt(), im, timeout, "glosscheck", keep), re.S)
        if not m:
            raise ValueError("the reader gave no list")
        for e in map(way.as_kept, json.loads(m.group(0))):
            b = e.get("box")
            if not (isinstance(b, list) and len(b) == 4):
                continue
            box = [int(b[0] * w), int(y0 + b[1] * (y1 - y0)), int(b[2] * w), int(y0 + b[3] * (y1 - y0))]
            if ((box[1] + box[3]) / 2 > .5 * h) != bool(lower):          # each half answers for its own side of the middle
                continue
            f = e.get("free")
            free = [int(f[0] * w), int(y0 + f[1] * (y1 - y0))] if isinstance(f, list) and len(f) == 2 else None
            out.append({**e, "box": box, "free": free})
    return part_repeats(out)


def faults(e: dict) -> list:
    has, out = bool(e.get("english")), []
    if not has and e.get("repeat") is not True:
        out.append("NO WORD" + (" (the same effect beside it has one; this one is drawn apart and needs its own)" if e.get("alone") else ""))
    if has and e.get("word") == "wrong":
        out.append("WRONG WORD")
    if has and str(e.get("place")).lower() != "good":
        out.append("PLACE: " + str(e.get("place")))
    if str(e.get("art")).lower() != "whole":
        out.append("ART: " + str(e.get("art")))
    return out


def cmd_glosscheck(a) -> None:
    from .common import load_rgb, write_json
    from .read import _source_beside, kept_beside
    src, fin = load_rgb(a.source or _source_beside(a.image)), load_rgb(a.image)
    try:
        found = look(src, fin, a.model, a.timeout, kept_beside(a.image))
    except Exception as e:  # noqa: BLE001
        write_json({"model": a.model, "error": str(e)[:200], "effects": []}, a.out)
        print(f"glosscheck: UNCHECKED, the reader did not answer ({str(e)[:120]}). Run it once more; then look yourself.")
        return
    write_json({"model": a.model, "effects": found}, a.out)
    bad = [e for e in found if faults(e)]
    for e in bad:
        print(f"  {e['ja']} at {e['box']} \"{e.get('english') or ''}\": {'; '.join(faults(e))}"
              + (f" | better word: {e['better']}" if e.get("better") else "") + (f" | empty spot near {e['free']}" if e.get("free") else ""))
    print(f"glosscheck: {len(found)} drawn effects, {len(bad)} to look at. The reader can be wrong: open each spot at 2x beside the source.")
