"""What a chapter run tells its agent at the end of every `mt` command: the minutes the job has used of its time
limit and the paid calls made so far. An agent cannot tell the time, and it runs past limits it cannot see.

The chapter runner's launcher (`./mt` in a page folder) sets these; with none of them set, as when `mt` is run by
hand, nothing here prints or writes anything:

  MT_RIG_STARTED       when the group's agent was started, epoch seconds
  MT_RIG_MAX_MINUTES   the group is stopped after this many minutes
  MT_RIG_PAID_CAP      the run's cap on image-model and reader calls (0 = none)
  MT_RIG_PAID_BEFORE   how many such calls the run had made when this group started
  MT_RIG_PAGES         pages in this group
  MT_USAGE_LOG         this group's log of paid calls (one line each)

Under a run it also warns when the same command line has been run three times in a row in one folder with nothing
it reads changed, which is the usual sign of an agent going round in a circle.
"""
import atexit
import hashlib
import json
import os
import sys
import time

PREFIX = "[run]"
REPEATS = 3


def _num(env, key):
    try:
        return float(env.get(key) or 0)
    except ValueError:
        return 0.0


def line(env, now=None):
    """The one line, or None when no chapter run set the variables."""
    try:
        started = float(env["MT_RIG_STARTED"])
    except (KeyError, ValueError):
        return None
    used = max(0.0, ((time.time() if now is None else now) - started) / 60)
    limit = _num(env, "MT_RIG_MAX_MINUTES")
    if limit <= 0:
        t = f"{used:.0f} min used"
    elif used >= limit:
        t = f"{used:.0f} of {limit:g} min used (PAST THE LIMIT: this job is being stopped)"
    elif limit - used <= max(10.0, 0.15 * limit):
        t = f"{int(used)} of {limit:g} min used (only {limit - used:.0f} left: the job is stopped at the limit)"
    else:
        t = f"{int(used)} of {limit:g} min used ({limit - used:.0f} left)"
    mine = 0
    try:
        with open(env.get("MT_USAGE_LOG") or "") as f:
            mine = sum(1 for x in f if x.strip())
    except OSError:
        pass
    cap, pages = int(_num(env, "MT_RIG_PAID_CAP")), int(_num(env, "MT_RIG_PAGES"))
    paid = f"paid calls: {mine} in this group" + (f", {int(_num(env, 'MT_RIG_PAID_BEFORE')) + mine}+ of {cap} in the run" if cap > 0 else "")
    return f"{PREFIX} {t} | {paid}" + (f" | {pages} page{'' if pages == 1 else 's'} in this group" if pages else "")


def signature(argv):
    """The command line and the content of every file it names, except the one it writes with --out. Taken before
    the command runs: the same signature again means the same command over the same inputs."""
    h, skip = hashlib.sha1(), False
    for a in argv:
        h.update(a.encode("utf-8", "replace") + b"\0")
        if skip or a.startswith("--out="):
            skip = False
            continue
        if a == "--out":
            skip = True
            continue
        path = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        try:
            if os.path.isfile(path):
                if os.path.getsize(path) > 64 << 20:
                    h.update(f"{os.path.getsize(path)}:{os.stat(path).st_mtime_ns}".encode())
                else:
                    with open(path, "rb") as f:
                        h.update(hashlib.sha1(f.read()).digest())
        except OSError:
            pass
    return h.hexdigest()


def repeated(argv, env):
    """Count this command against the last one run in this folder; the warning once it has run REPEATS times
    unchanged, else None. The count is kept beside the group's paid-call log and starts again with each attempt."""
    log = env.get("MT_USAGE_LOG")
    if not log:
        return None
    path = os.path.join(os.path.dirname(log), "mt-repeat.json")
    try:
        with open(path) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict) or state.get("started") != env.get("MT_RIG_STARTED"):
        state = {"started": env.get("MT_RIG_STARTED"), "folders": {}, "warnings": 0}
    sig, here = signature(argv), os.getcwd()
    last = state["folders"].get(here) or {}
    n = last.get("n", 0) + 1 if last.get("sig") == sig else 1
    state["folders"][here] = {"sig": sig, "n": n}
    if n >= REPEATS:
        state["warnings"] = state.get("warnings", 0) + 1
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)
    if n < REPEATS:
        return None
    return (f"{PREFIX} REPEATED: this exact command has now run {n} times in a row in this folder and nothing it reads has changed, so it "
            "gives the same result again. Look at what it made, or change the mask, box, job or prompt before running it again.")


def _end(warning, env):
    try:
        sys.stdout.flush()                                          # the line comes after the command's own output
    except Exception:  # noqa: BLE001
        pass
    try:
        text = "\n".join(x for x in (warning, line(env)) if x)
        if text:
            print(text, file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001
        pass


def begin(argv, env=None):
    """Called by mt before anything else. Under a chapter run the line is printed when the command ends, however
    it ends (a usage error and a failed command included). Never fails the command."""
    env = os.environ if env is None else env
    if "MT_RIG_STARTED" not in env:
        return
    try:
        warning = repeated(argv, env)
    except Exception:  # noqa: BLE001
        warning = None
    atexit.register(_end, warning, env)
