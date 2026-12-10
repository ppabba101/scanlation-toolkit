#!/usr/bin/env python3
"""The Codex subscription's weekly allowance, read from the logs of Codex sessions that are running (no model call).

  codex_allowance.py                 print the reading
  codex_allowance.py stop --at 95    for the runner's [stop] command: exit 1 with a reason at or above 95% used
  codex_allowance.py json [--probe MODEL]   for a [lanes.NAME] usage command: {"used_pct": .., "resets_at": ..}.
                                     With --probe and no recent reading, one minimal Codex call is made to get one.

Codex writes its rate-limit state into each session log as it works, so a reading exists only while an agent is
running or has just finished (20 minutes). With no reading the answer is "carry on": the first agent started will
produce one within a minute or two, and the runner asks again every few minutes.
"""
import glob
import json
import os
import subprocess
import sys
import time


def session_files():
    months = sorted({time.strftime("%Y/%m", time.localtime(time.time() - k * 86400)) for k in (0, 31)})
    return [f for m in months for f in glob.glob(os.path.expanduser(f"~/.codex/sessions/{m}/*/*.jsonl"))]


def reading():
    """(percent of the week used, reset time or None, timestamp) from the freshest session log, or None."""
    best = None
    for f in session_files():
        try:
            if os.path.getmtime(f) < time.time() - 1200:
                continue
            tail = subprocess.run(["tail", "-n", "400", f], capture_output=True, text=True).stdout.splitlines()
        except OSError:
            continue
        for line in reversed(tail):
            if '"rate_limits"' not in line:
                continue
            try:
                o = json.loads(line)
                rl = o["payload"]["rate_limits"]
            except (ValueError, KeyError, TypeError):
                continue
            p = (rl or {}).get("primary") or {}
            if p.get("used_percent") is not None and (best is None or o.get("timestamp", "") > best[2]):
                best = (float(p["used_percent"]), p.get("resets_at"), o.get("timestamp", ""))
            break
    return best


def probe(model):
    """One minimal Codex call in an empty folder, so a session log carries the current allowance and reset time."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        try:
            subprocess.run(["codex", "exec", "-m", model, "--skip-git-repo-check", "-C", d, "Reply with the single word OK."],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return reading()


if __name__ == "__main__":
    a, r = sys.argv[1:], reading()
    if a[:1] == ["json"]:
        if r is None and a[1:2] == ["--probe"] and len(a) == 3:
            r = probe(a[2])
        if r is None:
            sys.exit(1)
        print(json.dumps({"used_pct": r[0], "resets_at": r[1]}))
        sys.exit(0)
    if a[:2] == ["stop", "--at"] and len(a) == 3:
        if r and r[0] >= float(a[2]):
            print(f"Codex weekly allowance at {r[0]:.0f}%")
            sys.exit(1)
        sys.exit(0)
    print(f"Codex weekly allowance: {r[0]:.1f}% used (read {r[2]})" if r else "no reading: no Codex session has been active in the last 20 minutes")
