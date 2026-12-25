"""`mt prep`: what is the same for every group of pages, done before anybody capable (and paid by the minute) opens them.

An agent given four pages begins with the same half hour of errands: ask a reader what is written where, type the boxes and the Japanese into a
list, measure and clear the plain balloons, send the scene to the translator and wait for it. None of that needs its judgement, all of it can
be looked over at a glance afterwards, and it can run while the agents are busy with the pages before.

For every page: the reader's list of the lettering (work/secondread.json) -> a draft inventory.json and work/regions.json -> `balloons`
(masks/, work/clean0.png, job.json) -> how much English each balloon holds -> the scene translated anew from the Japanese (`script --fresh`)
-> a first lettering (work/draft.png). prep.json says what was done and names the places it is unsure of. It never writes final.png: a draft
is a suggestion, made without having understood the story, and the page is the agent's. Files that are already there are left alone.

With `--chapter chapter-script.json` nobody is asked to translate: the English is there already, and each region gets its line, its speaker and the
number it has in the script (line 080.7 is b7). Every agent that started from a chapter script wrote this program for itself, in 4,000 to 19,000
tokens; it is the same program each time."""
from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

SPOKEN = ("dialogue",)


def _mt(page: str, *args, timeout: int = 900) -> tuple[int, str]:
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mt.py")
    cmd = ["./mt"] if os.path.exists(os.path.join(page, "mt")) else [sys.executable, here]
    r = subprocess.run([*cmd, *args], cwd=page, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + ("" if r.returncode == 0 else r.stderr[-600:])


def _load(f, d=None):
    try:
        with open(f) as h:
            return json.load(h)
    except (OSError, ValueError):
        return d


def _save(o, f) -> None:
    from .common import write_json
    write_json(o, f)


def _same_word(parts: list) -> list:
    """The reader lists a drawn effect piece by piece (ド, ー, ン). Pieces that follow one another and stand close together are one sound."""
    out: list = []
    for p in parts:
        b = p["box"]
        if out:
            q = out[-1]["parts"][-1]["box"]
            gap = max(max(b[0], q[0]) - min(b[2], q[2]), max(b[1], q[1]) - min(b[3], q[3]), 0)
            whole = re.sub(r"\W", "", str(p.get("ja") or ""))
            if gap < 0.35 * max(b[2] - b[0], b[3] - b[1], q[2] - q[0], q[3] - q[1]) and len(whole) <= 1 and out[-1]["n1"]:
                out[-1]["parts"].append(p)
                continue
        out.append({"parts": [p], "n1": len(re.sub(r"\W", "", str(p.get("ja") or ""))) <= 1})
    return [{"ja": "".join(str(x.get("ja") or "?") for x in e["parts"]), "note": e["parts"][0].get("note") or "",
             "box": [min(x["box"][0] for x in e["parts"]), min(x["box"][1] for x in e["parts"]), max(x["box"][2] for x in e["parts"]), max(x["box"][3] for x in e["parts"])]} for e in out]


def _lines(chapter: str | None, page: str) -> list:
    """The chapter script's lines of this page (pages are known by their number, whatever stands around it)."""
    if not chapter:
        return []
    n = lambda x: re.sub(r"\D", "", str(x).split("_")[-1]).lstrip("0")                         # noqa: E731
    return [x for x in (_load(chapter) or {}).get("lines") or [] if n(x.get("p")) == n(os.path.basename(os.path.abspath(page)))]


def draft(page: str, lines: list = ()) -> dict:
    """The reader's list turned into regions and an inventory. {regions, unsure}. With the lines of a chapter script, a region is called after its line."""
    P = (_load(page + "/work/secondread.json") or {}).get("pieces") or []
    regions, inv, unsure = [], [], []
    from .script import place
    spoken = [p for p in P if p.get("kind") in SPOKEN]
    got = place([{"id": k, "ja": str(p.get("ja") or "")} for k, p in enumerate(spoken)], list(lines))[0] if lines else {}
    line = {id(spoken[int(k)]): x for k, x in got.items()}
    name = lambda x: "b" + str(x.get("n")).split(".")[-1]                                        # noqa: E731
    taken = {name(x) for x in lines}
    free = (f"b{n}" for n in range(1, 10 ** 6) if f"b{n}" not in taken)
    for p in P:
        ja = str(p.get("ja") or "").strip()
        if p.get("kind") not in SPOKEN:
            continue
        x = line.get(id(p))
        i = name(x) if x else next(free)
        inv.append({"id": i, "kind": "dialogue", "box": p["box"], "ja": ja, "note": p.get("note") or "", **({"speaker": x["who"]} if x and x.get("who") else {})})
        if not re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u3040-\u30ff\u3400-\u9fff!！?？…]", ja):
            unsure.append(f"{i} {p['box']}: the reader could not read it ({ja or 'nothing'})")
            continue
        regions.append({"id": i, "box": p["box"], "ja": ja, "text": ja})            # the Japanese stands in until the translator has been: nobody can take it for done
    for k, kind in (("s", "effect"), ("g", "sign")):
        for n, e in enumerate(_same_word([p for p in P if p.get("kind") == kind]), 1):
            inv.append({"id": f"{k}{n}", "kind": "sfx" if kind == "effect" else "sign", "box": e["box"], "ja": e["ja"], "note": e["note"]})
            if "?" in e["ja"]:
                unsure.append(f"{k}{n} {e['box']}: lettering or drawing? ({e['note']})")
    return {"regions": regions, "inventory": inv, "unsure": unsure}


def leaning(page: str) -> list[str]:
    """The pieces of writing on a page whose letters lean opposite ways at their two ends."""
    import cv2
    import numpy as np

    from . import surface
    gray, out = cv2.imread(page + "/source.png", cv2.IMREAD_GRAYSCALE), []
    inv = _load(page + "/inventory.json", {}) or {}
    for e in (inv.get("items") or []) if isinstance(inv, dict) and gray is not None else []:
        if e.get("kind") == "sfx" or len(re.findall(r"\w", str(e.get("ja") or ""))) < 8 or not e.get("box"):
            continue
        x0, y0, x1, y1 = (max(0, int(v)) for v in e["box"])
        m = np.zeros(gray.shape, np.uint8)
        m[y0:y1, x0:x1] = 1
        got = surface.leaning(gray, m)
        if got:
            out.append(f"{page} {e['id']} {e['box']}: leans {got[0]:+.0f} deg at the left, {got[1]:+.0f} at the right")
    return out


def cmd_prep(a) -> None:
    t0, T, said = time.time(), {}, {p: [] for p in a.pages}
    clock = lambda what, t: T.__setitem__(what, round(time.time() - t, 1))                       # noqa: E731
    pool = ThreadPoolExecutor(len(a.pages))
    for p in a.pages:
        [os.makedirs(f"{p}/{d}", exist_ok=True) for d in ("work", "masks", "views")]

    def read(p):
        return None if os.path.exists(p + "/work/secondread.json") else _mt(p, "secondread", "source.png", "--out", "work/secondread.json")
    t = time.time()
    list(pool.map(read, a.pages))
    clock("read", t)
    ok = [p for p in a.pages if os.path.exists(p + "/work/secondread.json") and not os.path.exists(p + "/job.json")]
    for p in set(a.pages) - set(ok):
        said[p].append("left alone: " + ("it has a job.json already" if os.path.exists(p + "/job.json") else "the reader did not answer"))

    def balloons(p):
        d = draft(p, _lines(a.chapter, p))
        said[p] += d["unsure"]
        _save(d["regions"], p + "/work/regions.json")
        if not os.path.exists(p + "/inventory.json"):
            _save({"_note": "a draft from the page reader, not looked at by anybody yet", "items": d["inventory"]}, p + "/inventory.json")
        if not d["regions"]:
            return False
        rc, text = _mt(p, "balloons", "source.png", "--regions", "work/regions.json", "--job", "job.json", "--out", "work/clean0.png", "--preview", "views/balloons.png")
        for line in text.splitlines():
            line = re.sub(r"(; )?balloon found on a wider look \([^)]*\)", "", line).replace("<-- ;", "<--").rstrip()       # found is found: nothing to look at
            if line.endswith("<--"):
                continue
            if re.search(r"<--|check it|NO LETTERING", line):
                said[p].append(" ".join(line.split())[:240])
        if rc or not os.path.exists(p + "/job.json"):
            said[p].append("balloons failed: " + text[-200:])
            return False
        _mt(p, "capacity", "work/clean0.png", "--job", "job.json", "--out", "work/capacity.json")
        room = {str(r.get("id")): r.get("chars") for r in (_load(p + "/work/capacity.json") or {}).get("regions") or []}
        job = _load(p + "/job.json")
        for r in job["regions"]:
            if room.get(str(r["id"])):
                r["room"] = max(6, round(1.3 * room[str(r["id"])]))              # a line may come down a little in size
        _save(job, p + "/job.json")
        return True
    t = time.time()
    ok = [p for p, good in zip(ok, pool.map(balloons, ok)) if good]
    clock("balloons", t)
    placed = ""
    if ok and (a.chapter or a.translator != "none"):
        t = time.time()
        here = [os.path.relpath(p + "/job.json", ".") for p in ok]
        who = ["--chapter", a.chapter] if a.chapter else ["--fresh", *(["--cmd", a.by] if a.by else ["--model", a.translator])]
        cmd = [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mt.py"), "script", *here, *who, "--apply", "--out", a.out]
        r = subprocess.run(cmd + (["--glossary", a.glossary] if a.glossary and not a.chapter else []), capture_output=True, text=True)
        placed = r.stdout if a.chapter else ""
        if r.returncode:
            said[ok[0]].append(("the script could not be placed: " if a.chapter else "the translator failed: ") + r.stderr[-200:])
        for c in (_load(a.out) or {}).get("refused") or []:
            said.get(next((p for p in ok if os.path.basename(p) == c["p"]), ok[0]), []).append(f"{c['id']}: no good English yet ({c['what']})")
        clock("translate", t)
        t = time.time()

        def letter(p):
            job = _load(p + "/job.json")
            for r in job["regions"]:
                r.pop("room", None)
                if re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u3040-\u30ff\u3400-\u9fff]", str(r.get("text"))):
                    r["text"] = ""                                              # not translated: an empty balloon is seen at once
            _save(job, p + "/job.json")
            inv, by = _load(p + "/inventory.json"), {str(r["id"]): r.get("text") for r in job["regions"]}
            for e in inv.get("items", []) if isinstance(inv, dict) else []:
                if e["id"] in by:
                    e["text"] = by[e["id"]]
            _save(inv, p + "/inventory.json")
            rc, text = _mt(p, "letter", "work/clean0.png", "--job", "job.json", "--out", "work/draft.png")
            said[p] += [" ".join(x.split())[:240] for x in text.splitlines() if "NOT LETTERED" in x or "smaller than" in x]
            if rc or not os.path.exists(p + "/work/draft.png"):
                said[p].append("no draft was lettered: " + " ".join(next((x for x in text.splitlines() if "rror" in x), text[-300:]).split())[:300])
        list(pool.map(letter, ok))
        clock("letter", t)
    _save({"pages": said, "seconds": T, "all": round(time.time() - t0, 1)}, a.report)
    for p in a.pages:
        n = len((_load(p + "/job.json") or {}).get("regions") or [])
        print(f"== {p}: {n} lines drafted, {sum(e['id'][0] != 'b' for e in (_load(p + '/inventory.json', {}) or {}).get('items', []))} effects and signs listed; look at:")
        for x in said[p]:
            print("   " + x)
    tilted = [x for one in pool.map(leaning, a.pages) for x in one]
    if tilted:
        print("writing on something that leans away from the reader (set it with \"quad\": the corners of its window or board, not straight):\n   " + "\n   ".join(tilted))
    from . import looks
    own = looks.own_sheet(a.pages[0])
    looks.pull(own)
    if any(v.get("saved") or v.get("drawn") for v in looks.entries(looks.read(own)).values()):
        print("the looks this series has for lettering that comes back (`mt look --out looks.png` shows them):")
        looks.show(own, None)
    if looks.series_sheet():
        from . import again
        t = time.time()
        with contextlib.suppress(Exception):                # a help, never a reason for the errands to fail
            run = os.path.dirname(os.path.abspath(looks.series_sheet()))
            with ThreadPoolExecutor(4) as pool:
                seen = [x for one in pool.map(lambda p: again.note(p, run), ok) for x in one]
            if seen:
                print("pictures the series has shown before, finished:\n   " + "\n   ".join(seen))
        clock("again", t)
    if placed.strip():
        print("the chapter's script, line by line:\n" + placed.rstrip())
    print("prep: " + ", ".join(f"{k} {v:.0f} s" for k, v in T.items()) + f"; {time.time() - t0:.0f} s in all")
