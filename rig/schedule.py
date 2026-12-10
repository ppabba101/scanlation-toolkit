#!/usr/bin/env python3
"""Starts a run by itself when a subscription's weekly allowance is about to reset with some of it unspent.
Optional. Meant to be run by a timer every 15 minutes; no model is involved in the decision.

  schedule.py RUN_DIR                 one pass: start a run if a lane's window is open (what the timer runs)
  schedule.py RUN_DIR --dry-run       say what it would do and why; start nothing, take no reading
  schedule.py RUN_DIR --force LANE    start that lane's run now (the runner still obeys every one of its own stops)
  schedule.py install RUN_DIR [--every 900]   macOS: a launchd agent; elsewhere: prints the cron line to add
  schedule.py uninstall RUN_DIR
  touch RUN_DIR/PAUSE-SCHEDULE        nothing is started until the file is removed

Each [lanes.NAME] in run.toml is one allowance: the agent command that spends it, a `usage` command that prints
{"used_pct": 41.0, "resets_at": <epoch seconds>} without spending much of it, and `rate`, the points of the
allowance a run spends an hour at that lane's worker count. Lanes are tried in the order written.

WHEN. A lane's window is as long as its remaining allowance needs: (stop_at - used) / rate hours, times `margin`
for slow stretches, capped at `max_window_hours`. It opens when the time left to the reset is no more than that,
so a week you used yourself is left alone and an untouched one is spent just before it would be lost.
LATE START. Each pass asks only "is a window open now", so a machine that was off when the window opened starts
on its first pass after waking, unless less than `min_hours_left` remains.
THE END OF THE PERIOD. The runner stops starting groups `end_before_reset_minutes` before the reset, so a run does
not roll into the next period's allowance. One run at a time.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run as rig  # noqa: E402


def decide(used, hours_left, lane, sched):
    """("start" | "wait" | "spent" | "late", hours of window a run from here needs)."""
    stop_at = float(lane["stop_at"] or sched["stop_at"])
    need = min(float(lane["max_window_hours"]), max(1.5, (stop_at - used) / float(lane["rate"]) * float(sched["margin"]) + 0.5))
    if used >= stop_at - 1:
        return "spent", need
    if hours_left > need:
        return "wait", need
    if hours_left < float(sched["min_hours_left"]):
        return "late", need
    return "start", need


class Schedule:
    def __init__(self, root, dry=False):
        self.run, self.dry = rig.Run(root), dry
        self.root = self.run.root
        self.state_path = os.path.join(self.root, "schedule-state.json")

    def say(self, *a):
        line = time.strftime("%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
        if self.dry:
            print(line)
        else:
            with open(os.path.join(self.root, "schedule.log"), "a") as f:
                f.write(line + "\n")

    def reading(self, name):
        """The lane's last reading, refreshed when it is due: never read, the period has turned over, a day old, or
        an hour old with under 20 hours to the reset. A spent allowance is not read again before its reset (for some
        subscriptions the reading itself costs a call)."""
        state = rig.load(self.state_path, {})
        st, now = state.get(name), time.time()
        rolled = bool(st) and st.get("resets_at") and now > st["resets_at"]
        age = now - st["read_at"] if st else 1e9
        left = (st["resets_at"] - now) / 3600 if st and st.get("resets_at") else 0
        due = not st or rolled or age > 86400 or (left <= 20 and age > 3600)
        if due and not (st and st["used_pct"] >= 99 and not rolled):
            if self.dry:
                self.say(f"[{name}] a fresh reading is due; deciding on the last known one")
            else:
                r = self.run.usage(name)
                if r and r.get("resets_at"):
                    state[name] = st = r
                    rig.dump(state, self.state_path)
        return st

    def one_pass(self, force=None):
        if os.path.exists(os.path.join(self.root, "PAUSE-SCHEDULE")):
            return self.say("PAUSE-SCHEDULE present: nothing started") if self.dry else None
        if self.run.other_runner():
            return self.say("a run is already in progress") if self.dry else None
        q = self.run.queue()
        if any(g["status"] == "running" and self.run.alive(g) for g in q):
            return self.say("agents of an earlier run are still working: nothing started") if self.dry else None
        todo = sum(g["status"] == "todo" for g in q)
        if not todo:
            return self.say("nothing left in the queue") if self.dry else None
        if not self.run.lanes:
            return self.say("run.toml has no [lanes.NAME] section")
        for name, lane in self.run.lanes.items():
            if force and name != force:
                continue
            st = self.reading(name)
            if not st or not st.get("resets_at"):
                self.say(f"[{name}] no allowance reading yet")
                if not force:
                    continue
                st = {"used_pct": 0.0, "resets_at": time.time() + 3600 * float(lane["max_window_hours"])}
            used, left = st["used_pct"], (st["resets_at"] - time.time()) / 3600
            verdict, need = ("start", 0.0) if force else decide(used, left, lane, self.run.cfg["schedule"])
            when = time.strftime("%a %b %d %H:%M", time.localtime(st["resets_at"]))
            if self.dry:
                opens = time.strftime("%a %b %d %H:%M", time.localtime(st["resets_at"] - need * 3600))
                self.say(f"[{name}] {used:.0f}% used; resets {when} ({left:.1f} h from now); a run from here needs {need:.1f} h; " +
                         {"start": "WINDOW OPEN: would start now", "wait": f"not yet: the window opens {opens}",
                          "spent": "already at the stop: nothing to do this period", "late": "too close to the reset for a group to finish"}[verdict])
            if verdict != "start":
                continue
            if not self.dry:
                self.start(name, st, used, left, when, todo)
            return name
        return None

    def start(self, name, st, used, left, when, todo):
        rig.dump({"lane": name, "resets_at": st["resets_at"], "opened_at": int(time.time()), "used_at_open": used}, os.path.join(self.root, "window.json"))
        cmd = [self.run.python, os.path.join(HERE, "run.py"), "run", self.root, "--lane", name]
        if shutil.which("caffeinate"):                              # macOS: no idle sleep while the run lasts
            cmd = ["caffeinate", "-i"] + cmd
        with open(os.path.join(self.root, "runner.out"), "a") as out:
            subprocess.Popen(cmd, cwd=self.root, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        self.say(f"WINDOW OPEN [{name}]: run started; {used:.0f}% used, {left:.1f} h to the reset ({when}), {todo} groups waiting")
        self.run.notify(f"Run started on {name}: {used:.0f}% used, {left:.0f} h to the reset")


LABEL = "io.scanlation-toolkit.schedule."


def plist(root, every):
    name = LABEL + rig.slug(os.path.basename(root))
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{name}</string>
  <key>ProgramArguments</key><array><string>{sys.executable}</string><string>{os.path.abspath(__file__)}</string><string>{root}</string></array>
  <key>WorkingDirectory</key><string>{root}</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>{os.environ.get("PATH", "/usr/bin:/bin")}</string></dict>
  <key>StartInterval</key><integer>{every}</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{root}/schedule.out</string>
  <key>StandardErrorPath</key><string>{root}/schedule.out</string>
</dict></plist>
"""
    return name, os.path.expanduser(f"~/Library/LaunchAgents/{name}.plist"), body


def install(root, every, remove=False):
    root = os.path.abspath(root)
    if sys.platform != "darwin":
        line = f"*/{max(1, every // 60)} * * * * {sys.executable} {os.path.abspath(__file__)} {root}"
        print(("Remove this line from your crontab (crontab -e):\n  " if remove else "Add this line to your crontab (crontab -e):\n  ") + line)
        return
    name, path, body = plist(root, every)
    subprocess.run(["launchctl", "unload", path], capture_output=True)
    if remove:
        if os.path.exists(path):
            os.remove(path)
        print(f"removed {path}")
        return
    rig.Run(root)                                                   # refuse a folder with no run.toml before installing a timer on it
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    r = subprocess.run(["launchctl", "load", path], capture_output=True, text=True)
    print(f"installed {path}: a pass every {every} s" + (f"\nlaunchctl said: {r.stderr.strip()}" if r.returncode else "") +
          "\nmacOS may refuse a background program access to Desktop, Documents, Downloads or a cloud-drive folder: keep the pages and the run folder elsewhere.")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    if argv[0] in ("install", "uninstall"):
        if len(argv) < 2:
            sys.exit(f"usage: schedule.py {argv[0]} RUN_DIR [--every 900]")
        return install(argv[1], int(argv[argv.index("--every") + 1]) if "--every" in argv else 900, remove=argv[0] == "uninstall")
    root, dry = argv[0], "--dry-run" in argv
    unknown = [a for i, a in enumerate(argv[1:], 1) if a not in ("--dry-run", "--force") and argv[i - 1] != "--force"]
    if unknown:                                                     # a mistyped flag must never start a run
        sys.exit("unknown argument: " + " ".join(unknown))
    force = argv[argv.index("--force") + 1] if "--force" in argv else None
    lock = os.path.join(os.path.abspath(root), "schedule.lock")
    if not dry:
        if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 600:
            return                                                  # another pass is still at work (a reading can take minutes)
        with open(lock, "w") as f:
            f.write(str(os.getpid()))
    try:
        Schedule(root, dry).one_pass(force)
    finally:
        if not dry:
            try:
                os.remove(lock)
            except OSError:
                pass


if __name__ == "__main__":
    main(sys.argv[1:])
