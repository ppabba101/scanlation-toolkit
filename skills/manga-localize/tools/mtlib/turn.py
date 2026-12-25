"""Many page agents on one machine: whose turn it is, and what each command cost.

An agent thinks most of the time and then letters four pages at once. Twenty agents doing that in the same second ask for more memory and
processor than there is, everything is swapped to disk, and all of them get slower. So the commands that work on whole pages take a place first
(`place`): as many run at a time as MT_SLOTS says, by default three quarters of the processor's cores, and the rest wait the second or two that takes. Commands
that wait for a model take none. A place is a lock on a file: a command that dies gives it back.

`receipt` adds one line per command to mt-cost.jsonl beside the group's log of paid calls: seconds, processor seconds, largest memory, time waited.
Memory is what the system charges the process with, compressed and swapped parts included; what `ps` calls RSS leaves those out, and showed a
restore that took 8 GB as 3."""
from __future__ import annotations

import atexit
import json
import os
import resource
import sys
import time

HEAVY = {"balloons", "letter", "check", "lint", "tiles", "whiten", "deyellow", "inpaint", "lift", "diff"}      # local work on whole pages; `restore` has a queue of its own (lama.py)
FOLDER = os.path.expanduser(os.environ.get("MT_CACHE") or "~/.cache/manga-localize")       # every process of this computer has to use the same one
_held = None
_waited = 0.0


def place(cmd: str) -> None:
    """Wait for one of the machine's places, and keep it until this process ends. Does nothing where files cannot be locked."""
    global _held, _waited
    slots = int(os.environ.get("MT_SLOTS") or max(2, (os.cpu_count() or 4) * 3 // 4))
    if cmd not in HEAVY or slots <= 0:
        return
    try:
        import fcntl
        os.makedirs(FOLDER, exist_ok=True)
    except (ImportError, OSError):
        return
    t0, first = time.time(), os.getpid() % slots
    while time.time() - t0 < 300:                         # never a reason to stand still: after five minutes it goes ahead
        for k in range(slots):
            try:
                f = open(os.path.join(FOLDER, f"place.{(first + k) % slots}.lock"), "w")
            except OSError:
                return
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close()
                continue
            _held, _waited = f, time.time() - t0
            return
        time.sleep(0.1)
    _waited = time.time() - t0


def _memory_mb() -> float:
    if sys.platform == "darwin":
        try:
            import ctypes
            buf = (ctypes.c_uint64 * 64)()
            if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 4, ctypes.byref(buf)) == 0:
                return buf[2 + 28] / 2**20                # ri_lifetime_max_phys_footprint
        except Exception:  # noqa: BLE001
            pass
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def receipt(cmd: str) -> None:
    """Under a chapter run, write this command's line when it ends."""
    log, t0 = os.environ.get("MT_USAGE_LOG"), time.time()
    if not log:
        return

    def end():
        try:
            u, c = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
            with open(os.path.join(os.path.dirname(log), "mt-cost.jsonl"), "a") as fh:
                fh.write(json.dumps({"t": int(t0), "cmd": cmd, "in": os.path.basename(os.getcwd()), "s": round(time.time() - t0, 1), "cpu_s": round(u.ru_utime + u.ru_stime, 2),
                                     "helpers_cpu_s": round(c.ru_utime + c.ru_stime, 2), "mb": round(_memory_mb()), "waited_s": round(_waited, 1)}) + "\n")
        except Exception:  # noqa: BLE001
            pass
    atexit.register(end)
