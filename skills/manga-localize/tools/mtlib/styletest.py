"""`mt styletest STYLES.json PIECES.json`: is the style sheet clear enough that people who cannot see each other pick the same entry?

A sheet that names speakers ("the narrator", "the ghost") or feelings reads well and is applied in three ways by three agents. Whether
it does cannot be seen by reading it. So awkward pieces of lettering from the book are shown to the reader several times, each time
without the other answers, and what is counted is how often they agree, and how often with you.

PIECES.json: [{"image": "scans/ch-001/012.png", "box": [x0, y0, x1, y1], "meant": "narration-loose"}, ...], ten or so. Take the doubtful
ones: loose text that may be thought or narration, a balloon in an unusual face. After a change to the sheet, test on NEW pieces: the old
ones had their part in writing it."""
from __future__ import annotations

import collections
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from . import chat
from .common import die

ASK = """Numbered pieces of one comic; the lettering in the red frame is meant. A letterer will set its translation in one of the styles below. For each number pick the style whose description fits best, going by the picture.

{styles}

Answer with JSON only: {{"1": "style-name", "2": "..."}}"""


def tile(piece: dict, number: int, base: str, size: int = 560) -> np.ndarray:
    a = cv2.imread(os.path.join(base, piece["image"]))
    if a is None:
        die(f"piece {number}: no picture at {piece['image']}")
    x0, y0, x1, y1 = map(int, piece["box"])
    s = max(24, int(max(x1 - x0, y1 - y0) * 0.95))
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    cv2.rectangle(a, (x0, y0), (x1, y1), (0, 0, 230), max(2, a.shape[1] // 400))
    a = cv2.copyMakeBorder(a, s, s, s, s, cv2.BORDER_CONSTANT, value=(200, 200, 200))
    c = cv2.resize(a[cy:cy + 2 * s, cx:cx + 2 * s], (size, size), interpolation=cv2.INTER_AREA)
    cv2.rectangle(c, (0, 0), (64, 46), (0, 0, 0), -1)
    cv2.putText(c, str(number), (6, 35), 0, 1.1, (255, 255, 255), 3)
    return c


def sheet(pieces: list, base: str, across: int = 5) -> np.ndarray:
    T = [tile(p, i, base) for i, p in enumerate(pieces, 1)]
    T += [np.full_like(T[0], 200)] * (-len(T) % min(across, len(T)))
    n = min(across, len(T))
    return np.vstack([np.hstack(T[i:i + n]) for i in range(0, len(T), n)])


def score(pieces: list, answers: list) -> dict:
    """{"rows": [(number, meant, {style: votes})], "agree": pieces on which all said the same, "meant": answers that were yours, "of": answers in all}"""
    rows, agree, meant, of = [], 0, 0, 0
    for i, p in enumerate(pieces, 1):
        votes = collections.Counter(str(a[str(i)]) for a in answers if a.get(str(i)))
        agree += len(votes) == 1 and sum(votes.values()) == len(answers)
        if p.get("meant"):
            meant, of = meant + votes[p["meant"]], of + len(answers)
        rows.append((i, p.get("meant"), dict(votes)))
    return {"rows": rows, "agree": agree, "meant": meant, "of": of}


def cmd_styletest(a) -> None:
    with open(a.styles, encoding="utf-8") as f:
        styles = json.load(f)
    styles = {k: v for k, v in (styles.get("styles") or styles).items() if isinstance(v, dict) and v.get("when")}
    with open(a.pieces, encoding="utf-8") as f:
        pieces = json.load(f)
    if not styles or not pieces:
        die("no styles with a \"when\", or no pieces")
    unknown = {p["meant"] for p in pieces if p.get("meant")} - set(styles)
    if unknown:
        die(f"meant, but not on the sheet: {', '.join(sorted(unknown))}")
    im = sheet(pieces, os.path.dirname(os.path.abspath(a.pieces)))
    if a.sheet:
        cv2.imwrite(a.sheet, im)
    jpeg = cv2.imencode(".jpg", im, [1, 90])[1].tobytes()
    prompt = ASK.format(styles="\n".join(f"- {k}: {v['when']}" for k, v in styles.items()))

    def ask(_):
        try:
            return json.loads(re.search(r"\{.*\}", chat.text_of(chat.ask(a.model, prompt, jpeg, a.timeout, "styletest")[0]), re.S)[0])
        except (chat.ChatError, ValueError, TypeError) as e:
            print("no answer:", str(e)[:200])
            return None
    with ThreadPoolExecutor(4) as ex:
        answers = [x for x in ex.map(ask, range(a.times)) if isinstance(x, dict)]
    if len(answers) < 2:
        die("fewer than two answers: nothing to compare")
    s = score(pieces, answers)
    for i, meant, votes in s["rows"]:
        print(f"{i:3} {'' if len(votes) == 1 else 'SPLIT '}{votes}" + (f"   meant: {meant}" if meant else ""))
    print(f"{s['agree']} of {len(pieces)} pieces: all {len(answers)} answers the same" + (f"; {s['meant']} of {s['of']} answers as you meant" if s["of"] else ""))
