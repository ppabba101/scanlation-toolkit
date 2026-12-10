#!/usr/bin/env python3
"""How a pi agent's last reply ended, read from its JSON event log. Used by pi-agent.sh.

  pi_log.py passing FILE    exit 0 if it ended on a passing failure: a rate limit, a timeout, a 5xx
  pi_log.py cutoff FILE     exit 0 if it ended because the conversation had filled the model's context window
"""
import json
import sys

PASSING = ("rate limit reached", "timed out", "timeout", "connection error", "econnreset", "socket hang up", "fetch failed",
           "overloaded", " 502", " 503", " 504", "server_error")


def last_reply(path):
    last = None
    try:
        with open(path, errors="replace") as f:
            for line in f:
                if '"message_end"' in line[:60] and '"assistant"' in line:
                    try:
                        m = json.loads(line).get("message") or {}
                    except ValueError:
                        continue
                    if m.get("role") == "assistant":
                        last = m
    except OSError:
        return None
    return last


def passing(path):
    """A failure worth waiting out. Never a real quota stop: that one says insufficient_quota."""
    m = last_reply(path) or {}
    err = m.get("errorMessage") or ""
    return m.get("stopReason") == "error" and any(p in err.lower() for p in PASSING) and "insufficient_quota" not in err.lower()


def cutoff(path):
    """pi compacts a conversation only after a run has ended, never during one. A page job is one long run, so it can
    grow until the window is full; replies are then cut short (stopReason "length") and the run ends with pages half
    done. By then pi has compacted the session, so resuming it works."""
    return (last_reply(path) or {}).get("stopReason") == "length"


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("passing", "cutoff"):
        sys.exit(__doc__)
    sys.exit(0 if {"passing": passing, "cutoff": cutoff}[sys.argv[1]](sys.argv[2]) else 1)
