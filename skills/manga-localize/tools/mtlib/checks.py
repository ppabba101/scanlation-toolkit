"""`mt checks`: every reader's look at every finished page of a group, all at the same time, and only what they found.

An agent with four pages has nine to twelve checks to run after each round of mending. Every one wrote its own little script for it, ran the
pages two at a time for fear of the time limit, and read back pages of "OK" (three to four minutes a round on a group with twenty effects,
2026-12-22). This runs them side by side, leaves out a check that is newer than what it looks at, and prints the findings and nothing else."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor


def _newer(out: str, *inputs) -> bool:
    try:
        t = os.path.getmtime(out)
        return all(not os.path.exists(f) or os.path.getmtime(f) <= t for f in inputs) and not (json.load(open(out)) or {}).get("error")
    except (OSError, ValueError, AttributeError):
        return False


def _drawn(page: str) -> bool:
    """Has this page effects or signs that were lettered anew (so that strokes can have been left behind)?"""
    from .read import _effects
    try:
        got: list = []
        _effects(json.load(open(page + "/inventory.json")), got)
        return bool(got)
    except (OSError, ValueError):
        return False


def cmd_checks(a) -> None:
    t0, todo = time.time(), []
    for p in a.pages:
        if not os.path.exists(p + "/final.png"):
            print(f"{p}: no final.png yet")
            continue
        run = [("secondread-final", ["secondread", "final.png"]), ("proofread", ["proofread", "final.png"] + (["--keeps-effects"] if a.keeps_effects else []))]
        if a.keeps_effects:
            run.append(("glosscheck", ["glosscheck", "final.png"]))
        elif _drawn(p):
            run.append(("readback", ["readback", "final.png", "--inventory", "inventory.json"]))
        if os.path.exists(p + "/job.json"):
            run.append(("lint", ["lint", "job.json", "--page", "final.png"]))
        todo += [(p, n, c) for n, c in run]

    def one(t):
        p, n, c = t
        out = f"{p}/work/{n}.json"
        if not a.again and n != "lint" and _newer(out, p + "/final.png", *([p + "/inventory.json"] if n == "readback" else [])):
            return "unchanged"
        cmd = (["./mt"] if os.path.exists(p + "/mt") else [sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mt.py")]) + c
        try:
            r = subprocess.run(cmd + ["--json" if n == "lint" else "--out", f"work/{n}.json"], cwd=p, capture_output=True, text=True, timeout=a.timeout)
            return r.stdout if n == "lint" or r.returncode == 0 else "FAILED: " + (r.stderr or r.stdout)[-300:]
        except subprocess.TimeoutExpired:
            return f"FAILED: no answer in {a.timeout} s"
    with ThreadPoolExecutor(16) as ex:
        said = dict(zip([(p, n) for p, n, _ in todo], ex.map(one, todo)))
    for p in dict.fromkeys(p for p, _, _ in todo):
        L = []
        for (q, n), text in said.items():
            if q != p:
                continue
            if text.startswith("FAILED"):
                L.append(f"{n}: {text}")
            elif n == "secondread-final":                    # Japanese a reader still sees
                for x in (json.load(open(f"{p}/work/{n}.json")).get("pieces") or []):
                    ja = str(x.get("ja") or "")
                    if not a.keeps_effects or x.get("kind") != "effect":
                        if re.search("[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u3040-\u30ff\u3400-\u9fff]", ja):
                            L.append(f"still Japanese: {x.get('kind')} {x['box']} {ja} {str(x.get('note') or '')[:80]}")
            elif n == "proofread":
                d = json.load(open(f"{p}/work/{n}.json"))
                L += [f"proofread ({e.get('size')}, {e.get('kind')}) {e['box']} \"{e.get('text') or ''}\": {e.get('what')}  [proof@{e['box'][0]},{e['box'][1]}]" for e in d.get("faults") or []]
                L += ["proofread: NOT READ, run it again"] if d.get("error") else []
            else:                                            # readback, glosscheck, lint: their own lines, without the ones that say all is well
                L += [f"{n}: {l.strip()[:420]}" for l in ("" if text == "unchanged" else text).splitlines()
                      if l.startswith("  ") and l.strip() and not re.search(r": OK$|view |not confirmed\. The reader sees|^\s+not run: ", l)]
        try:                                                 # no reader sees that a line lies 7 px from an outline; a ruler does
            from .ruler import measured
            L += [f"measured: {e['kind']} at {e['box']} \"{e['text']}\": {e['what']}" for e in measured(p)]
        except Exception as x:  # noqa: BLE001
            L.append(f"measured: could not measure ({x!r})"[:200])
        old = [n for (q, n), t in said.items() if q == p and t == "unchanged"]
        print(f"== {p}: {len(L)} to look at" + (f"   (not changed since: {', '.join(old)})" if old else ""))
        for x in L:
            print("  " + x)
    print(f"checks: {len(a.pages)} pages in {time.time() - t0:.0f} s. The readers can be wrong and they miss things: look for yourself at what they name.")
