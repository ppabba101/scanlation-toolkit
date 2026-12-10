#!/usr/bin/env python3
"""The Gemini subscription's allowance as the Antigravity CLI (`agy`) reports it, and how a page agent's run ended.

  agy_usage.py                   print the reading (weekly and five-hour limits)
  agy_usage.py stop --at 95      for the runner's [stop] command: exit 1 with a reason once the weekly figure reaches 95%
  agy_usage.py json [--hold-at 90]   for a [lanes.NAME] usage command: {"used_pct", "resets_at", "hold_until"}; the
                                 runner starts no group while the five-hour limit is that far spent
  agy_usage.py ended FILE        how the agent whose event stream is FILE ended: ok | weekly | wait5h SECONDS | error

The reading costs no model call: `agy -p /usage` returns the account's quota screen. The Gemini model group has two
limits that both stop an agent, a weekly one and a five-hour one; each comes as the fraction remaining and the time
of its next refill.
"""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time

GROUP = os.environ.get("AGY_USAGE_GROUP", "Gemini Models")


def _epoch(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _one(d):
    out = subprocess.run(["agy", "-p", "/usage", "--output-format", "json", "--print-timeout", "90s"], cwd=d, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=150).stdout
    groups = json.loads(out)["command"]["data"]["groups"]
    b = {x["window"]: x for g in groups if g["name"] == GROUP for x in g["buckets"]}
    w, h = b["weekly"], b["5h"]
    return {"weekly_used": round(100 * (1 - float(w["remaining_fraction"])), 3), "weekly_reset": _epoch(w["reset_time"]),
            "h5_used": round(100 * (1 - float(h["remaining_fraction"])), 3), "h5_reset": _epoch(h["reset_time"]), "read_at": time.time()}


def read(samples=4):
    """{"weekly_used", "weekly_reset", "h5_used", "h5_reset", "read_at"} (percent used, epoch seconds), or None.
    Several readings, the highest kept: the quota screen is served by more than one backend and one can be minutes
    behind. Use only rises inside a window, so of readings with the same refill time the highest is the current one."""
    d = os.path.join(tempfile.gettempdir(), "agy-usage")           # a folder of its own: agy keeps a project per folder
    os.makedirs(d, exist_ok=True)
    got = []
    for _ in range(samples + 2):
        if len(got) >= samples:
            break
        try:
            got.append(_one(d))
        except Exception:  # noqa: BLE001
            time.sleep(4)
    if not got:
        return None
    wr, hr = max(g["weekly_reset"] for g in got), max(g["h5_reset"] for g in got)   # a reading from before a refill is the stale one
    r = dict(got[-1], weekly_reset=wr, h5_reset=hr)
    r["weekly_used"] = max(g["weekly_used"] for g in got if abs(g["weekly_reset"] - wr) < 900)
    r["h5_used"] = max(g["h5_used"] for g in got if abs(g["h5_reset"] - hr) < 900)
    return r


def last_result(path):
    """(status, conversation id, error text) of the newest result event in an agy event stream."""
    status = conv = err = None
    try:
        with open(path, errors="replace") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get("event") == "init":
                    conv = o.get("conversation_id") or conv
                elif o.get("event") == "result":
                    r = o.get("result") or {}
                    status, conv = r.get("status"), r.get("conversation_id") or conv
                    err = None if status == "SUCCESS" else json.dumps(r)[:600]
    except OSError:
        pass
    return status, conv, err


def ended(path):
    status, _, err = last_result(path)
    if status == "SUCCESS":
        return "ok"
    r = read()
    if r is None:
        return "error"
    if r["weekly_used"] >= 98.5:
        return "weekly"
    said_quota = re.search(r"quota|rate.?limit|resource.?exhausted|429", err or "", re.I)
    if r["h5_used"] >= 97 or (said_quota and r["h5_used"] >= 50):
        return "wait5h %d" % max(60, int(r["h5_reset"] - time.time()) + 120)
    return "error"


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["ended"] and len(a) == 2:
        print(ended(a[1]))
    elif a[:1] == ["conversation"] and len(a) == 2:
        print(last_result(a[1])[1] or "")
    else:
        r = read()
        if not r:
            sys.exit("no reading (is agy signed in?)")
        f = lambda e: time.strftime("%a %b %d %H:%M", time.localtime(e))  # noqa: E731
        if a[:1] == ["json"]:
            hold = float(a[2]) if a[1:2] == ["--hold-at"] and len(a) == 3 else 90.0
            print(json.dumps({"used_pct": r["weekly_used"], "resets_at": r["weekly_reset"],
                              "hold_until": r["h5_reset"] if r["h5_used"] >= hold and time.time() < r["h5_reset"] else None}))
            sys.exit(0)
        if a[:2] == ["stop", "--at"] and len(a) == 3:
            if r["weekly_used"] >= float(a[2]):
                print(f"Gemini weekly allowance at {r['weekly_used']:.0f}% (resets {f(r['weekly_reset'])})")
                sys.exit(1)
            sys.exit(0)
        print(f"Gemini models: weekly {r['weekly_used']:.1f}% used, resets {f(r['weekly_reset'])}; "
              f"five-hour {r['h5_used']:.1f}% used, resets {f(r['h5_reset'])}")
