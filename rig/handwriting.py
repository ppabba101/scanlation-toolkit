"""Handwritten lines are read a second time, enlarged, before the chapter's English is written.

A page is read once, whole, and small handwriting is where that reading goes wrong: "a kind postman" (우체부가) in a letter was typed as "a kind cook"
(요리사). Whoever wrote the English had seen the picture and had it right; the editor after them saw the typed words only and changed it, and the account of
the story that every later reader is given said "cook" as well. The reader's own remark says which lines are written by hand.
"""
from __future__ import annotations

import difflib
import os
import re

HAND = re.compile(r"hand-?writ|handlett|scrawl|scribbl|cursive", re.I)
MOST = 40                                                                       # lines in one job

BRIEF = """These lines of a comic are written by hand, and somebody read them from the whole page, where they are small. Each picture is one of them, enlarged,
straight from the page. Open every picture and read it letter by letter before you look at what was read; then compare. What a letter could be is settled by its
strokes first and by the sentence second: a word that is likelier but not what is written is the usual mistake here.

{rows}

Write lines.json, a list with an entry for each line whose words are not what is written, and nothing else in the file ([] if all are right):
[{{"n": "008.1", "ja": "the whole line as it is written", "why": "which letters"}}]
Leave out differences of spacing and dots alone. Where a stroke can't be made out even enlarged, keep the earlier reading."""


def flat(t):
    return re.sub(r"[\W_]+", "", str(t or ""))


def by_hand(lines: list) -> list:
    return [x for x in lines if HAND.search(str(x.get("note") or "")) and x.get("box") and len(flat(x.get("ja"))) >= 3]


def correct(lines: list, answers: list, asked: list) -> list:
    """Puts the answers into `lines`; returns [(line number, old, new)]. An answer that shares next to nothing with the first reading is about another line."""
    by, done = {x["n"]: x for x in asked}, []
    for a in answers:
        x, ja = by.get(str(a.get("n"))), re.sub(r"\s+", " ", str(a.get("ja") or "")).strip()
        if x is None or not flat(ja) or flat(ja) == flat(x["ja"]) or difflib.SequenceMatcher(None, flat(ja), flat(x["ja"])).ratio() < 0.34:
            continue
        done.append((x["n"], x["ja"], ja))
        x["first_read"], x["ja"] = x["ja"], ja
    return done


def settle(run, d, lines, picture, ask, listed_json, say) -> None:
    """`picture(line, path)` writes the enlarged line; `ask` is chapter.ask."""
    L = by_hand(lines)
    for k in range(0, len(L), MOST):
        part, step = L[k:k + MOST], "handwriting" + (f"-{k // MOST + 1}" if k else "")
        os.makedirs(os.path.join(d, step), exist_ok=True)
        for x in part:
            picture(x, os.path.join(d, step, x["n"] + ".png"))
        rows = "\n".join(f"{x['n']}.png | read as: {x['ja']}" for x in part)
        for n, old, new in correct(lines, listed_json(ask(run, d, step, BRIEF.format(rows=rows), {}, "lines.json")), part):
            say(f"handwriting: {n} says {new} (read at first as {old})")
