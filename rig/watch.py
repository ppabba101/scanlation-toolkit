#!/usr/bin/env python3
"""Liveness for an unattended run: when a group's agent last wrote anything, and a heartbeat that lets a monitor
outside this machine notice that the runner has stopped.

  watch.py GROUP_DIR       print how many minutes ago anything under a group folder was last written,
                           e.g. watch.py runs/my-series/groups/ch-001-01

Used by rig/run.py for `[run] idle_minutes` and `[notify] heartbeat` (docs/operations.md).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import urllib.request


def last_activity(gd):
    """Epoch seconds of the newest change under a group folder: a line added to the agent's output, a file written
    or replaced, a file made or removed. 0.0 for a folder that is not there."""
    newest, stack = 0.0, [gd]
    while stack:
        d = stack.pop()
        try:
            newest = max(newest, os.stat(d).st_mtime)
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            newest = max(newest, e.stat(follow_symlinks=False).st_mtime)
                    except OSError:
                        pass
        except OSError:
            pass
    return newest


def beat(target, cwd, timeout=10):
    """One heartbeat: fetch TARGET if it is an http(s) URL, else run it as a shell command in CWD. None when it
    worked, else a short reason. Never raises: a monitor that is down must not stop a run.

    A URL is fetched exactly as given, by GET, with no query, body or header about the run added to it."""
    try:
        if re.match(r"https?://", target, re.I):
            req = urllib.request.Request(target, headers={"User-Agent": "heartbeat"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                r.read(1)
            return None
        r = subprocess.run(target, shell=True, cwd=cwd, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        return None if r.returncode == 0 else f"the heartbeat command ended with exit code {r.returncode}"
    except Exception as e:  # noqa: BLE001
        return repr(e)[:200]


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    at = last_activity(sys.argv[1])
    print(f"last written {(time.time() - at) / 60:.1f} min ago" if at else "no such folder")
