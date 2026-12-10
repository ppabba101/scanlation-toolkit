#!/usr/bin/env python3
"""Chapter runner: keeps a fixed number of page agents busy over a folder of chapters, files what they finish,
and stops by itself. No model watches it.

  run.py init RUN_DIR --pages DIR    make a run folder: run.toml to fill in, an empty glossary, series.md to answer
  run.py run [RUN_DIR] [--lane NAME] work through the queue; safe to stop and start again (state is in queue.json).
                                     --lane: with that [lanes.NAME] agent, stopping by its allowance (see schedule.py)
  run.py status [RUN_DIR]            what is done, running, failed; pace; pages flagged for a look
  run.py skim [RUN_DIR]              before a run: one agent per chapter, in order, writes the next chapter's
                                     background note (context/<chapter>.md, given to every group of it); context.py
  run.py status RUN_DIR --json       the same as JSON; --html writes RUN_DIR/status.html, one static page to open in a
                                     browser. A working runner rewrites status.json and status.html on every pass
  run.py cost [RUN_DIR]              tokens each group's agent used, by group, chapter and lane; money only if the
                                     run folder has your own prices.toml (docs/operations.md). e.g. run.py cost runs/my-series
  run.py requeue [RUN_DIR] ID...     put groups back in the queue (a failed group, or one to be done again)
  touch RUN_DIR/PAUSE                no new group is started; the running ones finish; remove the file to carry on

A chapter is a folder that holds page images directly; pages are taken in file-name order and cut into groups of
`group_pages`. Each group gets a folder under RUN_DIR/groups with one sub-folder per page (source.png and an `mt`
launcher), the series glossary, and brief.txt; the agent command from run.toml is started there. A group is over
when its command exits. Finished pages are copied to RUN_DIR/out/<chapter>/, and RUN_DIR/review/pages.json lists
them for the review tool.

New groups stop being started when: a PAUSE file exists; free disk falls under `min_free_gb`; the `[stop]` command
says so (an allowance or budget check of your own); five groups in a row end within five minutes with no page; or
the queue is empty. The run ends once nothing is running. A group whose agent has written nothing for
`idle_minutes` is reported, and stopped if `idle_stop` is set; `[notify] heartbeat` lets a monitor elsewhere notice
that the runner itself has stopped (docs/operations.md).
"""
from __future__ import annotations

import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shutil
import shlex
import signal
import subprocess
import sys
import time
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
sys.path.insert(0, HERE)
import ledger  # noqa: E402  (rig/ledger.py: what the agents' own output says they used)
import watch  # noqa: E402  (rig/watch.py: when an agent last wrote anything; the heartbeat)
import statuspage  # noqa: E402  (rig/statuspage.py: status.json and status.html)
GLOSSARY_KEYS = ("characters", "terms", "signs", "effects")
DEFAULTS = {
    "pages": {"dir": "", "only": [], "rights_confirmed": False},
    "run": {"group_pages": 4, "workers": 2, "max_minutes": 150, "min_free_gb": 6.0, "keep_for_review": True,
            "poll_seconds": 30, "python": "", "max_paid_calls": 0, "translation_check": 0},
    "agent": {"command": "", "name": ""},
    "series": {"mode": "full", "glossary": "glossary.json", "styles": "styles.json", "notes": "series.md", "brief": "",
               "skill": ""},
    "restore": {"backend": "local", "local_slots": 0, "local_max_px": 0},
    "stop": {"command": "", "every_seconds": 300},
    "pack": {"preset": "", "format": "cbz", "series": "", "layout": "series", "cover": "", "translator": "machine translation",
             "language": "en", "tags": ["machine translated"], "summary": "", "web": "", "count": 0, "date": "finished", "notes": "",
             "rights": "", "require": "none"},
    "notify": {"command": ""},
    "schedule": {"stop_at": 95.0, "margin": 1.25, "min_hours_left": 0.75, "end_before_reset_minutes": 45},
    "context": {"max_words": 150, "skim_command": "", "skim_height": 1400},
}
# Run operations (docs/operations.md). Kept apart from the table above so each setting is added in one place.
DEFAULTS["run"].update(max_usd=0.0, idle_minutes=0.0, idle_stop=False)
DEFAULTS["notify"].update(heartbeat="", digest_hours=0.0)
LANE = {"agent": "", "name": "", "usage": "", "rate": 5.0, "workers": 0, "max_window_hours": 16.0, "stop_at": 0.0}
MODES = {
    "full": ("FULL MODE: every balloon, caption, loose line, aside and story-carrying sign is translated and lettered, AND "
             "every sound effect is replaced with an English one drawn like the source. Finished quality; do not cut steps "
             "to be fast, and do not repeat paid calls that a free re-composite (`--reuse`) would settle.",
             "agent-brief-full-page.md"),
    "dialogue": ("DIALOGUE MODE: every balloon, caption, loose line, aside and story-carrying sign is translated and "
                 "lettered. Drawn sound effects are left exactly as drawn. Finished quality; do not cut steps to be fast.",
                 "agent-brief-bubbles.md"),
}
TEMPLATE = '''# One run of the chapter runner. Paths are relative to this folder unless they start with / or ~.

[pages]
dir = {pages}            # every folder under it that holds page images is one chapter
only = []                  # e.g. ["v03*", "ch-012"]: chapter names to take; empty = all
rights_confirmed = false   # set to true to confirm you have the right to work on these pages; the runner will not
                           # start without it, and every agent is told that you, not it, answer for that

[run]
group_pages = 4            # pages one agent does in one job
workers = 2                # agents at a time
max_minutes = 150          # a group still running after this is stopped and filed as failed
min_free_gb = 6            # no new group is started with less free disk than this
keep_for_review = true     # keep each page's source, cleaned plate and raw image replies so a reviewer's fix is free
max_paid_calls = 0         # stop starting groups once this run's agents have made this many image-model and
                           # reader calls (they cost money); 0 = no cap. Agent tokens are not counted here.
translation_check = 0      # 0 = off. N = on every Nth page of a chapter (1 = every page) a second model, which should be
                           # from another family than the page agent, is asked whether the English says what the
                           # Japanese says: one paid reader call a page, findings go to the reviewer. See docs/review.md
max_usd = 0                # stop starting groups once this run's agents have used this much money in tokens, by
                           # the prices YOU put in prices.toml in this folder; 0 = no cap, and with no price file
                           # it is not enforced. `run.py cost` shows the tokens either way. See docs/operations.md
idle_minutes = 0           # report a group whose agent has written nothing (no line of output, no file changed in
                           # its folder) for this long; 0 = off. Read docs/operations.md before choosing a figure
idle_stop = false          # true = also stop such a group and file it as failed, instead of only reporting it

[agent]
# Started in the group folder, where brief.txt is the whole task. Any agent CLI that takes a prompt and can run
# shell commands works. See rig/agent-commands.md for tested lines.
command = \'\'\'codex exec --skip-git-repo-check -C "$PWD" "$(cat brief.txt)"\'\'\'
name = "codex"

[series]
mode = "full"              # "full" = dialogue and sound effects; "dialogue" = sound effects left as drawn
glossary = "glossary.json" # names, terms, signs and effects every agent must follow; grows from agents' proposals
styles = "styles.json"     # optional style sheet shared by every group; left out if the file does not exist
notes = "series.md"        # optional: rules particular to this series, added to every brief

[context]
max_words = 150            # context/<chapter>.md, when you or `run.py skim` wrote one, is given to every group of
                           # that chapter as background; only its first max_words words are, and the log says so
skim_command = ""          # the agent `run.py skim` starts, one per chapter in order; empty = the [agent] command
skim_height = 1400         # the skim agent gets the pages shrunk to this height in pixels

[restore]
backend = "local"          # where art is restored: "local", "http" (a GPU box running restore_server.py), "modal",
                           # or a list in order of preference such as "http,local". See docs/compute.md

[stop]
command = ""               # optional: run every few minutes; a non-zero exit stops new groups and its first output
                           # line is the reason (e.g. a subscription-allowance or budget check)

# Optional: one [lanes.NAME] per subscription or budget, for rig/schedule.py, which starts a run by itself when a
# weekly allowance is about to reset with some of it unspent. See docs/scheduling.md.
# [lanes.codex]
# agent = \'\'\'codex exec --skip-git-repo-check -C "$PWD" "$(cat brief.txt)"\'\'\'
# usage = "python3 /path/to/rig/extras/codex_allowance.py json"   # prints {{"used_pct": 41.0, "resets_at": 1765500000}}
# rate = 8.8               # points of the weekly allowance this run spends an hour (measure it once: last-run.txt)
# workers = 8

[pack]
preset = ""                # e.g. "lossless": pack each finished chapter into a reader archive under library/; empty = off
series = ""                # the series title as a reader app should show it. With it, archives go to
                           # library/<series>/<chapter>.cbz with a cover.jpg; without it, to library/<chapter>.cbz
translator = "machine translation"   # shown by reader apps beside every chapter; the runner adds whether a person
                           # reviewed the pages. Change the words if a person translated; "" leaves the tag out
tags = ["machine translated"]        # reader apps can filter on these
rights = ""                # one sentence of your own on your right to these pages; kept in each archive's record of
                           # how it was made. More settings (language, summary, count, cover...): docs/library.md
require = "none"           # "sampled": pack a chapter only once a person has approved every page of its review sample
                           # (`review.py sample`); "approved": only once every page is approved; "none": when it is done

[notify]
command = ""               # optional: run when the run ends or pauses itself, with the message in $RIG_MESSAGE
heartbeat = ""             # optional: a URL fetched, or a command run, on every pass of the runner, so that a
                           # monitor outside this machine notices when it stops coming (runner killed, machine
                           # asleep). A URL is fetched as given; nothing about the run is sent with it
digest_hours = 0           # optional: every this many hours, one line of progress through the command above
'''


def nat(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def slug(s):
    """A chapter folder's name as a file-safe id. Letters of any script are kept: Japanese folder names are common."""
    return re.sub(r"[^\w.-]+", "-", s).strip("-") or "chapter"


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def dump(obj, path):
    tmp = f"{path}.{os.getpid()}.tmp"                               # review.py writes some of the same files
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def locked(path):
    """An exclusive lock on PATH.lock, let go when the returned file is closed. Shared with review.py."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def copy_whole(src, dst):
    """A copy that is either complete or not there: a full disk must not leave half a page under the real name."""
    tmp = f"{dst}.{os.getpid()}.part"
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def count_lines(path):
    """The lines of a log that hold something; 0 for a log that is not there."""
    try:
        with open(path) as f:
            return sum(1 for line in f if line.strip())
    except OSError:
        return 0


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class Run:
    def __init__(self, root, lane=None):
        self.root = os.path.abspath(root)
        cfg_path = os.path.join(self.root, "run.toml")
        if not os.path.exists(cfg_path):
            sys.exit(f"no run.toml in {self.root}: make one with `run.py init {root} --pages DIR`")
        with open(cfg_path, "rb") as f:
            given = tomllib.load(f)
        self.cfg = {k: {**v, **(given.get(k) or {})} for k, v in DEFAULTS.items()}
        unknown = [f"[{k}] {x}" for k, v in given.items() if k != "lanes" for x in (v if isinstance(v, dict) else [k])
                   if k not in DEFAULTS or x not in DEFAULTS[k]]
        self.lanes = {}
        for name, v in (given.get("lanes") or {}).items():          # [lanes.NAME]: one subscription or budget each, for schedule.py
            unknown += [f"[lanes.{name}] {x}" for x in v if x not in LANE]
            self.lanes[name] = {**LANE, **v}
        if unknown:
            sys.exit("run.toml has settings this runner does not know: " + ", ".join(unknown))
        if int(self.cfg["run"]["group_pages"]) < 1 or int(self.cfg["run"]["workers"]) < 1:
            sys.exit("[run] group_pages and workers must be at least 1")
        if not isinstance(self.cfg["run"]["translation_check"], int) or self.cfg["run"]["translation_check"] < 0:
            sys.exit("[run] translation_check must be 0 (off) or a whole number N: every Nth page of a chapter is checked")
        self.lane = lane
        if lane:
            if lane not in self.lanes:
                sys.exit(f"run.toml has no [lanes.{lane}]")
            ln = self.lanes[lane]
            self.cfg["agent"] = {"command": ln["agent"] or self.cfg["agent"]["command"], "name": ln["name"] or lane}
            if ln["workers"]:
                self.cfg["run"]["workers"] = ln["workers"]
        self._use = {"at": 0.0, "last": None, "hit": False}
        self.skill = self.path(self.cfg["series"]["skill"]) if self.cfg["series"]["skill"] else os.path.join(REPO, "skills", "manga-localize")
        self.python = self.cfg["run"]["python"] or sys.executable
        self.out = os.path.join(self.root, "out")
        self.queue_path = os.path.join(self.root, "queue.json")
        self._stop = {"at": 0.0, "why": None}
        self._lock = None
        self._pack_failed = set()
        self._said = {}                                             # things said once a run, not every pass
        self.now = time.time                                        # the clock of the idle watchdog and the digest (tests set it)
        self._pass_at = self._digest_at = None
        self._awake = 0.0                                           # when the runner last came back from not running

    # ---- small things
    def path(self, p):
        p = os.path.expanduser(p)
        return p if os.path.isabs(p) else os.path.join(self.root, p)

    def say(self, *a):
        try:
            with open(os.path.join(self.root, "run.log"), "a") as f:
                f.write(time.strftime("%m-%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
        except OSError:                                             # a full disk must not take the runner down with it
            pass

    def free_gb(self):
        s = os.statvfs(self.root)
        return s.f_bavail * s.f_frsize / 1e9

    def gdir(self, g):
        return os.path.join(self.root, "groups", g["id"])

    def notify(self, message):
        cmd = self.cfg["notify"]["command"]
        if cmd:
            try:
                subprocess.run(cmd, shell=True, cwd=self.root, env=dict(os.environ, RIG_MESSAGE=message), capture_output=True, timeout=60)
            except (OSError, subprocess.TimeoutExpired):
                pass

    # ---- the queue
    def chapters(self):
        """[(name, [page paths])]: every folder under the pages folder that holds images directly, in natural order."""
        top = self.path(self.cfg["pages"]["dir"])
        if not os.path.isdir(top):
            sys.exit(f"[pages] dir is not a folder: {top}")
        found = []
        for d, subs, files in os.walk(top):
            subs[:] = sorted((s for s in subs if not s.startswith(".")), key=nat)
            pages = sorted((f for f in files if f.lower().endswith(IMAGES) and not f.startswith(".")), key=nat)
            if pages:
                rel = os.path.relpath(d, top)
                name = slug(os.path.basename(top) if rel == "." else rel.replace(os.sep, "-"))
                found.append((name, [os.path.join(d, f) for f in pages]))
        only = self.cfg["pages"]["only"]
        if only:
            found = [c for c in found if any(fnmatch.fnmatch(c[0], pat) for pat in only)]
        names = [c[0] for c in found]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            sys.exit("two chapter folders come out with the same name: " + ", ".join(twice))
        return found

    def build(self):
        n, q = int(self.cfg["run"]["group_pages"]), []
        for name, pages in self.chapters():
            stems = [os.path.splitext(os.path.basename(p))[0] for p in pages]
            if len(set(stems)) != len(stems):
                sys.exit(f"chapter {name}: two pages share a name apart from the extension")
            for i in range(0, len(pages), n):
                part = pages[i:i + n]
                q.append({"id": f"{name}-{i // n + 1:02d}", "chapter": name, "first": i + 1, "last": i + len(part), "total": len(pages),
                          "pages": part, "folders": [f"p{i + k + 1:03d}" for k in range(len(part))], "status": "todo"})
        if not q:
            sys.exit("no page images found under " + self.path(self.cfg["pages"]["dir"]))
        return q

    def queue(self):
        q = load(self.queue_path, None)
        if q is None:
            q = self.build()
            dump(q, self.queue_path)
        return q

    # ---- one group
    def brief(self, g, folders):
        from PIL import Image
        sizes = []
        for d in folders:
            with Image.open(os.path.join(d, "source.png")) as im:
                sizes.append(im.size)
        w, h = sizes[0]
        k = max(1.0, h / 1170.0)
        odd = [f"{os.path.basename(d)} is {x} x {y} px (multiply by {max(1.0, y / 1170.0):.1f})" for d, (x, y) in zip(folders, sizes)
               if abs(y - h) > 0.1 * h or abs(x - w) > 0.3 * w]
        s = self.cfg["series"]
        if s["mode"] not in MODES:
            sys.exit(f'[series] mode must be one of {", ".join(MODES)}')
        mode, body = MODES[s["mode"]]
        body = self.path(s["brief"]) if s["brief"] else os.path.join(self.skill, "prompts", body)
        import context
        notes = ""
        if s["notes"] and os.path.exists(self.path(s["notes"])):
            with open(self.path(s["notes"])) as f:
                text = context.plain(f.read())                      # without its comments: the unanswered questions of the template
            if text:
                notes = "\nRules particular to this series (they outrank the general brief where the two differ):\n" + text + "\n"
        notes += context.block(self, g["chapter"])                  # what came before this chapter, when a file says
        with open(os.path.join(HERE, "brief-head.txt")) as f:
            head = f.read()
        every = int(self.cfg["run"]["translation_check"])               # 0 = off; N = every Nth page of the chapter
        check = [os.path.basename(d) for i, d in enumerate(folders, g["first"]) if every and i % every == 0]
        head = re.sub(r"(?m)^\[translation_check\] (.*\n)", r"\1" if check else "", head)   # that line only when switched on
        with open(body) as f:
            body = f.read()
        for mark, text in (("<PAGE_FOLDERS>", ", ".join(folders)), ("<PAGE_FOLDER>", "each page folder listed above"),
                           ("<CHAPTER_FOLDER>", self.gdir(g)), ("<GROUP>", self.gdir(g)), ("<SKILL>", self.skill)):
            body = body.replace(f"`{mark}`", text).replace(mark, text)
        head = head.format(n=len(folders), g=self.gdir(g), folders=", ".join(folders), first=g["first"], last=g["last"], total=g["total"],
                           chapter=g["chapter"], skill=self.skill, w=w, h=h, k=k, minsize=int(round(8 * k)), gscale=round(min(1.0, 1400.0 / h), 2),
                           gstep=int(round(100 * k / 50.0)) * 50 or 100, mode=mode, series="@@SERIES@@", odd="@@ODD@@", check_pages=", ".join(check))
        odd = (" NOT EVERY PAGE IS THAT SIZE: " + "; ".join(odd) + ". A wide page may be a double-page spread: letter it as one image.") if odd else ""
        return head.replace("@@SERIES@@", notes).replace("@@ODD@@", odd) + body

    def stage(self, g):
        from PIL import Image
        gd, folders = self.gdir(g), []
        for src, name in zip(g["pages"], g["folders"]):
            d = os.path.join(gd, name)
            for sub in ("masks", "model", "work", "views", "prompts"):
                os.makedirs(os.path.join(d, sub), exist_ok=True)
            dst = os.path.join(d, "source.png")
            if src.lower().endswith(".png"):
                shutil.copy2(src, dst)
            else:
                from PIL import ImageOps
                with Image.open(src) as im:
                    ImageOps.exif_transpose(im).convert("RGB").save(dst)    # a scan saved turned, with the turn only in its metadata
            launcher = os.path.join(d, "mt")
            with open(launcher, "w") as f:
                f.write("#!/bin/sh\nexport MT_USAGE_LOG=" + shlex.quote(os.path.join(gd, "image-calls.jsonl")) + self.budget_exports(g) + "\nexec "
                        + shlex.quote(self.python) + " " + shlex.quote(os.path.join(self.skill, "tools", "mt.py")) + ' "$@"\n')
            os.chmod(launcher, 0o755)
            folders.append(d)
        s = self.cfg["series"]
        gl = self.path(s["glossary"])
        if os.path.exists(gl):
            shutil.copy2(gl, os.path.join(gd, "glossary.json"))
        else:
            dump({k: [] for k in GLOSSARY_KEYS}, os.path.join(gd, "glossary.json"))
        if s["styles"] and os.path.exists(self.path(s["styles"])):
            shutil.copy2(self.path(s["styles"]), os.path.join(gd, "styles.json"))
        for old in ("proposals.json", "image-calls.jsonl", "chapter-title.txt"):   # an earlier attempt's, when a group is run again
            if os.path.exists(os.path.join(gd, old)):
                os.remove(os.path.join(gd, old))
        with open(os.path.join(gd, "brief.txt"), "w") as f:
            f.write(self.brief(g, folders))
        return gd

    def launch(self, g):
        cmd = self.cfg["agent"]["command"].strip()
        if not cmd:
            sys.exit("[agent] command is empty in run.toml")
        self.carry_paid(g)                                          # before staging removes an earlier attempt's log
        gd = self.stage(g)
        for old in ("run.end", "agent.log", "agent.pid"):          # a group run again still has its last attempt's files
            try:
                os.remove(os.path.join(gd, old))
            except OSError:
                pass
        with open(os.path.join(gd, "agent.sh"), "w") as f:
            f.write(cmd + "\n")
        p = subprocess.Popen(["sh", "-c", 'sh agent.sh </dev/null > agent.log 2>&1; echo "exit $?" >> agent.log; date +%s > run.end'],
                             cwd=gd, env=dict(os.environ, RIG_RUN=self.root, RIG_GROUP=gd, RIG_PYTHON=self.python), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        with open(os.path.join(gd, "agent.pid"), "w") as f:
            f.write(str(p.pid))
        g.update(status="running", started=int(time.time()), agent=self.cfg["agent"]["name"] or cmd.split()[0])
        for k in ("ended", "missing", "why", "flags", "new_glossary", "paid_calls", "title"):
            g.pop(k, None)

    def pid(self, g):
        try:
            with open(os.path.join(self.gdir(g), "agent.pid")) as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return None

    def alive(self, g):
        pid = self.pid(g)
        if not pid:
            return False
        try:                                                        # an agent this runner started and that has ended is collected here
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass
        try:
            os.killpg(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def kill(self, g):
        """Stop a group's agent and everything it started (it runs in its own process group)."""
        pid = self.pid(g)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if not pid:
                break
            try:
                os.killpg(pid, sig)
            except (ProcessLookupError, PermissionError):
                break
            for _ in range(20):
                if not self.alive(g):
                    break
                time.sleep(0.1)
        end = os.path.join(self.gdir(g), "run.end")
        if not os.path.exists(end):
            with open(end, "w") as f:
                f.write(str(int(time.time())))

    def page_flags(self, d):
        """What the page's own checks left behind that a person should look at. Evidence, not verdicts."""
        flags = []
        ck = load(os.path.join(d, "work", "check.json"), None)
        if isinstance(ck, dict) and (ck.get("largest_blob_px") or 0) > 150:
            flags.append({"kind": "japanese-left", "by": "check", "say": f"largest leftover {ck.get('largest_blob_px')} px"})
        lt = load(os.path.join(d, "final.png.letter.json"), None)
        num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None    # noqa: E731
        for r in (lt or {}).get("regions", []) if isinstance(lt, dict) else []:
            if r.get("status") == "overflow":
                flags.append({"kind": "size", "by": "letter", "region": r.get("id"), "say": "did not fit at its smallest size"})
            if r.get("perspective_note"):
                flags.append({"kind": "placement", "by": "letter", "region": r.get("id"), "say": "sign set flat on a tilted surface"})
            # Two things the typesetter prints a warning about and an agent can still deliver: a line far smaller
            # than the lettering it replaces, and one squeezed in width. The report holds what the first is worked
            # out from (the typesetter's own UNDERSIZED test, repeated here) and names the second in its "like" text;
            # a field that states either outright is believed first.
            if r.get("status") != "set":
                continue
            if r.get("subtitled"):
                # A gloss (`"mode": "gloss"`): the lettering was left as drawn and the English set beside it. That is
                # the agent's stated choice, never a failure; it is a question for the reviewer, louder where the gloss
                # lies on the Japanese, leaves its panel, or sits on art (over the 2% of line or tone that `letter`
                # itself calls OVER ART).
                said = f"left as drawn with an English gloss beside it: {r.get('why') or 'no reason given'}"
                ink = num(r.get("ink_under"))
                worse = ((["it lies on the Japanese it glosses"] if r.get("over_japanese") is True else [])
                         + (["it crosses out of its panel"] if r.get("out_of_panel") is True else [])
                         + ([f"{ink:.0%} of the ground under it is line or tone (OVER ART)"] if ink is not None and ink > 0.02 else []))
                flags.append({"kind": "placement" if worse else "japanese-left", "by": "letter", "region": r.get("id"), "gloss": True,
                              "say": ("LOOK AT THIS GLOSS: " + ", ".join(worse) + "; " + said) if worse else said})
            size, glyph, wh = num(r.get("size")), num(r.get("src_glyph")), r.get("shape_wh")
            sw, sh = (num(wh[0]) or 0, num(wh[1]) or 0) if isinstance(wh, (list, tuple)) and len(wh) == 2 else (0, 0)
            small = r.get("undersized")
            if small is None:
                small = bool(size and glyph and not r.get("rotated")
                             and (size < 0.5 * glyph or (sh > 2.2 * sw and size < 0.65 * glyph)))
            sx = next((v for v in (num(r.get(k)) for k in ("scale_x", "squeeze", "sx")) if v), None)    # scale_x is the name the typesetter writes
            if sx is None:
                m = re.search(r"condensed to (\d+(?:\.\d+)?)% width", str(r.get("like") or ""))
                sx = float(m.group(1)) if m else None
            if sx is not None and sx > 1.5:                         # given as a percentage
                sx /= 100
            said = []
            if small:
                said.append(f"set at {size:g} px where the source lettering was about {glyph:.0f} px (UNDERSIZED)" if size and glyph
                            else "marked UNDERSIZED by the typesetter")
            if sx is not None and sx < 0.90:
                said.append(f"squeezed to {sx:.0%} of its width")
            if said:
                flags.append({"kind": "size", "by": "letter", "region": r.get("id"), "say": " and ".join(said)})
        rb = load(os.path.join(d, "work", "readback.json"), None)
        for e in (rb or {}).get("effects", []) if isinstance(rb, dict) else []:
            if e.get("verdict") == "OUT OF ORDER":
                flags.append({"kind": "effect-order", "by": "readback", "region": e.get("id"), "box": e.get("box"),
                              "say": f"{e.get('word')} reads as {' / '.join(e.get('rows') or [])} by position"})
        return flags

    def keep(self, d):
        """Trim a finished page folder. Previews always go. With keep_for_review the cleaned plate the typesetter ran on,
        the raw image replies and the page's source stay, so a later fix to one region needs no model call: the
        typesetter reads the source again for any line that is set like its source lettering."""
        keep_all = bool(self.cfg["run"]["keep_for_review"])
        underlay = (load(os.path.join(d, "final.png.letter.json"), {}) or {}).get("image") if keep_all else None
        underlay = os.path.realpath(underlay) if underlay else None
        job = load(os.path.join(d, "job.json"), {}) if keep_all else {}
        source = (job.get("source") if isinstance(job, dict) and isinstance(job.get("source"), str) else "") or "source.png"
        kept = {underlay, os.path.realpath(os.path.join(d, source))} if keep_all else set()   # (join leaves an absolute path as it is)
        for sub in ("views", "prompts"):
            shutil.rmtree(os.path.join(d, sub), ignore_errors=True)
        for sub in ("model", "work"):
            for name in os.listdir(os.path.join(d, sub)) if os.path.isdir(os.path.join(d, sub)) else []:
                f = os.path.join(d, sub, name)
                if not os.path.isfile(f) or name.endswith(".json") or "letters" in name:
                    continue
                if keep_all and (name.endswith(".raw.png") or os.path.realpath(f) in kept):
                    continue
                os.remove(f)
        for name in ("source.png", "final.png", "final@2x.png"):    # the original is in the pages folder, the result in out/
            f = os.path.join(d, name)
            if os.path.exists(f) and os.path.realpath(f) not in kept:
                os.remove(f)

    def finish(self, g):
        gd = self.gdir(g)
        self.alive(g)                                               # collect the ended agent process
        dest = os.path.join(self.out, g["chapter"])
        os.makedirs(dest, exist_ok=True)
        missing, flagged, entries = [], {}, []
        for src, name in zip(g["pages"], g["folders"]):
            stem, d = os.path.splitext(os.path.basename(src))[0], os.path.join(gd, name)
            final, filed = os.path.join(d, "final.png"), os.path.join(dest, stem + ".png")
            if os.path.exists(final):
                copy_whole(final, filed)
            elif not (os.path.exists(filed) and os.path.getmtime(filed) >= g.get("started", 0)):
                missing.append(stem)                                # (a page filed by this attempt's own interrupted finish is not
                continue                                            # missing; one left in out/ by an earlier attempt is)
            flags = self.page_flags(d)
            if flags:
                flagged[stem] = flags
            self.keep(d)
            entries.append({"id": f"{g['chapter']}/{stem}", "chapter": g["chapter"], "stem": stem, "group": g["id"],
                            "dir": os.path.relpath(d, self.root), "final": os.path.relpath(filed, self.root), "source": src,
                            "sha256": sha256(filed), "flags": flags})
        new = self.merge_glossary(gd, g["id"])
        self.merge_styles(gd)
        end = os.path.join(gd, "run.end")
        try:
            with open(end) as f:
                g["ended"] = int(f.read().strip())
        except (OSError, ValueError):
            g["ended"] = int(time.time())
        try:
            with open(os.path.join(gd, "chapter-title.txt")) as f:
                title = " ".join(f.read().split())
            if title:
                titles = load(os.path.join(self.root, "titles.json"), {})
                titles[g["chapter"]] = title
                dump(titles, os.path.join(self.root, "titles.json"))
                g["title"] = title
        except OSError:
            pass
        g["paid_calls"] = count_lines(os.path.join(gd, "image-calls.jsonl"))
        g["usage"] = ledger.read_group(gd)                          # tokens, from whatever the agent's tool wrote; "unknown" if nothing
        g.pop("idle_minutes", None)
        g.update(status="failed" if missing else "done", missing=missing, new_glossary=new, flags=flagged)
        if entries:
            mp = os.path.join(self.root, "review", "pages.json")
            with locked(os.path.join(self.root, "review", "pages.lock")):
                pages = {p["id"]: p for p in load(mp, [])}
                pages.update({e["id"]: e for e in entries})
                dump(sorted(pages.values(), key=lambda p: (nat(p["chapter"]), nat(p["stem"]))), mp)
        if flagged:
            self.say(g["id"], "TO LOOK AT:", "; ".join(f"{s} ({', '.join(sorted({x['kind'] for x in fl}))})" for s, fl in flagged.items()))
        self.say(g["id"], g["status"], f"{(g['ended'] - g['started']) / 60:.0f} min", ("missing " + ",".join(missing)) if missing else "",
                 f"+{new} glossary" if new else "")

    def merge_glossary(self, gd, gid):
        """Agents' proposals join the series glossary. An entry that exists (whoever wrote it) is never replaced, a
        rendering the reviewer has ruled out is never taken, and an agent cannot mark its own entry as the reviewer's.
        A character's entry that is not locked may gain the cast-sheet fields it lacks (cast.py)."""
        import cast
        gp = self.path(self.cfg["series"]["glossary"])
        prop = load(os.path.join(gd, "proposals.json"), None)
        if not isinstance(prop, dict):
            return 0
        key = lambda x: "".join(str(x.get("ja") or x.get("name") or "").split()) or json.dumps(x, ensure_ascii=False, sort_keys=True)  # noqa: E731
        new = 0
        with locked(gp + ".lock"):
            gl = load(gp, None)
            if not isinstance(gl, dict):
                gl = {k: [] for k in GLOSSARY_KEYS}
            for k in GLOSSARY_KEYS:
                rows = gl.get(k) if isinstance(gl.get(k), list) else []
                gl[k] = rows
                have = {key(x) for x in rows if isinstance(x, dict)}
                ruled_out = {str(w).lower() for x in rows if isinstance(x, dict) and x.get("locked") for w in x.get("was") or []}
                for x in prop.get(k) if isinstance(prop.get(k), list) else []:
                    if not isinstance(x, dict) or str(x.get("en") or "").lower() in ruled_out:
                        continue
                    if key(x) in have:
                        if k == "characters":
                            new += cast.fill(next(r for r in rows if isinstance(r, dict) and key(r) == key(x)), x, gid, self.say)
                        continue
                    rows.append({**{f: v for f, v in x.items() if f not in ("locked", "by", "was") + cast.REVIEWER}, "from": gid})
                    have.add(key(x))
                    new += 1
            if new:
                dump(gl, gp)
        return new

    def merge_styles(self, gd):
        """A style an agent added to its copy of the style sheet joins the series sheet; existing styles are never changed."""
        s = self.cfg["series"]["styles"]
        theirs = load(os.path.join(gd, "styles.json"), None)
        if not s or not isinstance(theirs, dict):
            return
        sp = self.path(s)
        with locked(sp + ".lock"):
            sheet = load(sp, None)
            if not isinstance(sheet, dict):
                return                                              # no series sheet: one group's sheet is not made everyone's
            mine = sheet["styles"] if isinstance(sheet.get("styles"), dict) else sheet
            add = {k: v for k, v in (theirs.get("styles") if isinstance(theirs.get("styles"), dict) else theirs).items()
                   if isinstance(v, dict) and k not in mine}
            if add:
                mine.update(add)
                dump(sheet, sp)

    def pack(self, q):
        """Pack every chapter whose groups are all done and whose archive is missing or out of date. The layout, the
        labels a reader app shows and the record inside each archive are rig/library.py's."""
        import library
        library.pack_ready(self, q)

    # ---- the loop
    def stop_command(self):
        """The operator's own check (an allowance, a budget). Asked at most every `every_seconds`; a non-zero exit means stop."""
        cmd = self.cfg["stop"]["command"]
        if not cmd:
            return None
        if time.time() - self._stop["at"] >= float(self.cfg["stop"]["every_seconds"]):
            self._stop["at"] = time.time()
            try:
                r = subprocess.run(cmd, shell=True, cwd=self.root, capture_output=True, text=True, timeout=120)
                why = (r.stdout.strip().splitlines() or [f"exit code {r.returncode}"])[0] if r.returncode else None
            except subprocess.TimeoutExpired:
                why = "the stop command did not answer in two minutes"
            except OSError as e:
                why = f"the stop command could not be run: {e}"
            self._stop["why"] = ("stop command: " + why) if why else None
        return self._stop["why"]

    def usage(self, lane=None):
        """A lane's allowance as its `usage` command reports it: {"used_pct", "resets_at", "hold_until"?} or None.
        The command prints one JSON object; anything else is no reading."""
        cmd = self.lanes[lane or self.lane]["usage"]
        if not cmd:
            return None
        try:
            r = subprocess.run(cmd, shell=True, cwd=self.root, capture_output=True, text=True, timeout=600)
            o = json.loads(r.stdout.strip().splitlines()[-1])
            return {"used_pct": float(o["used_pct"]), "resets_at": float(o["resets_at"]) if o.get("resets_at") else None,
                    "hold_until": float(o["hold_until"]) if o.get("hold_until") else None, "read_at": time.time()}
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError, TypeError):
            return None

    def lane_stop(self):
        """(why no group may start and the run should end, why to hold for now) for a run on one allowance.
        The last good reading is kept: a pass with no reading must never be taken for "nothing says stop"."""
        if not self.lane or not self.lanes[self.lane]["usage"]:
            return None, None
        u, s = self._use, self.cfg["schedule"]
        if time.time() - u["at"] >= float(self.cfg["stop"]["every_seconds"]):
            u["at"] = time.time()
            r = self.usage()
            if r:
                u["last"] = r
        r = u["last"]
        if r is None:
            return "no allowance reading from the lane's usage command", None
        if time.time() - r["read_at"] > max(1800.0, 4 * float(self.cfg["stop"]["every_seconds"])):
            return f"no allowance reading for {(time.time() - r['read_at']) / 60:.0f} min (the lane's usage command is failing)", None
        cap = float(self.lanes[self.lane]["stop_at"] or s["stop_at"])
        if r["used_pct"] >= cap:
            u["hit"] = True
        elif r["used_pct"] < cap - 10:                              # once hit it stays hit, unless the allowance has plainly refilled
            u["hit"] = False
        if u["hit"]:
            return f"{self.lane} allowance at {r['used_pct']:.0f}%", None
        ends = (load(os.path.join(self.root, "window.json"), {}) or {}).get("resets_at")
        if not ends or ends < time.time():                          # a window file left from an earlier period says nothing about this one
            ends = r["resets_at"]
        if ends and ends > time.time() and time.time() >= ends - 60 * float(s["end_before_reset_minutes"]):
            return f"the {self.lane} allowance period ends {time.strftime('%a %H:%M', time.localtime(ends))}", None   # never roll into the next one
        if r["hold_until"] and time.time() < r["hold_until"]:
            return None, f"a short-term limit: holding until {time.strftime('%H:%M', time.localtime(r['hold_until']))}"
        return None, None

    def other_runner(self):
        """Is another runner working on this folder? Its pid if so."""
        if self._lock:
            return None
        with open(os.path.join(self.root, "run.lock"), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return None
            except OSError:
                try:
                    with open(os.path.join(self.root, "run.pid")) as p:
                        return int(p.read().strip())
                except (OSError, ValueError):
                    return -1

    def run(self, max_passes=None):
        if not self.cfg["pages"]["rights_confirmed"]:
            sys.exit("run.toml: set [pages] rights_confirmed = true to confirm you have the right to work on these pages")
        lock = open(os.path.join(self.root, "run.lock"), "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            sys.exit(f"a runner (pid {self.other_runner()}) is already working on {self.root}")
        self._lock = lock
        with open(os.path.join(self.root, "run.pid"), "w") as f:
            f.write(str(os.getpid()))
        try:
            self._run(max_passes)
        finally:
            try:
                os.remove(os.path.join(self.root, "run.pid"))
            except OSError:
                pass
            self._lock = None
            lock.close()

    def paid_calls(self, q, t0):
        """Image-model and reader calls this run's agents have made so far, from the tools' own log. An attempt that
        ended in this run and has since been put back in the queue made its calls all the same."""
        n = sum(g.get("paid_calls", 0) for g in q if g.get("ended", 0) >= t0 and g["status"] != "running")
        n += sum(self.earlier_paid(g, t0) for g in q)
        for g in q:
            if g["status"] == "running":
                n += count_lines(os.path.join(self.gdir(g), "image-calls.jsonl"))
        return n

    def carry_paid(self, g):
        """Before a group is done again: the paid calls of the attempt it replaces stay on its queue entry, with when
        that attempt ended, so they still count toward [run] max_paid_calls and still show in `status`."""
        n, log = g.get("paid_calls"), os.path.join(self.gdir(g), "image-calls.jsonl")
        ended = g.get("ended")
        if n is None and os.path.exists(log):                       # an attempt that was never filed: its runner died with it
            n, ended = count_lines(log), ended or int(os.path.getmtime(log))
        if n:
            g.setdefault("earlier_paid", []).append({"ended": int(ended or time.time()), "calls": int(n)})
        g.pop("paid_calls", None)

    @staticmethod
    def earlier_paid(g, since=0):
        """Paid calls made by attempts of this group that have been set aside or run again, ended at or after `since`."""
        return sum(int(a.get("calls") or 0) for a in g.get("earlier_paid") or [] if isinstance(a, dict) and (a.get("ended") or 0) >= since)

    def take_requeues(self, q):
        """Groups asked back into the queue with `run.py requeue` while a runner holds the queue."""
        path = os.path.join(self.root, "requeue.json")
        ids = load(path, None)
        if not isinstance(ids, list):
            return
        os.remove(path)
        for g in q:
            if g["id"] in ids and g["status"] in ("done", "failed"):
                self.reset(g)
                self.say(g["id"], "back in the queue (requeued)")

    def reset(self, g):
        """A group goes back to be done again. What its last attempt left is set aside, not deleted, so a page being
        redone never mixes with the working files of the page it replaces."""
        gd = self.gdir(g)
        self.carry_paid(g)
        if os.path.isdir(gd):
            old = os.path.join(self.root, "groups", ".old")
            os.makedirs(old, exist_ok=True)
            os.replace(gd, os.path.join(old, f"{g['id']}.{time.strftime('%Y%m%d-%H%M%S')}"))
        g["status"] = "todo"
        for k in ("started", "ended", "missing", "why", "flags", "new_glossary", "paid_calls", "title"):
            g.pop(k, None)

    def _run(self, max_passes=None):
        q = self.queue()
        r = self.cfg["restore"]
        dump({k: v for k, v in r.items()}, os.path.join(self.root, "mt-restore.json"))   # page tools read it; agents cannot override it
        for g in q:                                                 # after a restart: an agent that died with the driver goes back in the queue
            if g["status"] == "running" and not os.path.exists(os.path.join(self.gdir(g), "run.end")) and not self.alive(g):
                g["status"] = "todo"
                self.say(g["id"], "was running when the runner stopped and its agent is gone: back in the queue")
        dump(q, self.queue_path)
        self.say("runner start:", sum(g["status"] == "todo" for g in q), "groups to do,", sum(g["status"] == "done" for g in q), "done" + (f"; lane {self.lane}" if self.lane else ""))
        t0, why_was, hold_was, quick, passes = int(time.time()), None, None, [], 0   # whole seconds, as groups' end times are
        workers, limit = int(self.cfg["run"]["workers"]), float(self.cfg["run"]["max_minutes"]) * 60
        cap = int(self.cfg["run"]["max_paid_calls"])
        pause = os.path.join(self.root, "PAUSE")
        self._paid_now = lambda: self.paid_calls(q, t0)             # for the figures a group's launcher hands its agent
        while True:
            passes += 1
            try:
                self.take_requeues(q)
                self.pulse(q, t0)
                for g in q:
                    if g["status"] != "running":
                        continue
                    if not os.path.exists(os.path.join(self.gdir(g), "run.end")) and not self.alive(g) \
                            and not os.path.exists(os.path.join(self.gdir(g), "run.end")):
                        self.kill(g)                                # its shell was killed from outside (out of memory, a
                        self.finish(g)                              # signal) and never wrote its end: do not wait out the limit
                        g["why"] = "its agent ended without finishing (killed from outside?)"
                        self.say(g["id"], g["status"] + ":", g["why"])
                        dump(q, self.queue_path)
                    elif os.path.exists(os.path.join(self.gdir(g), "run.end")):
                        self.finish(g)
                        dump(q, self.queue_path)                    # on disk at once: a restart must not file a group twice
                        fast = g["status"] == "failed" and g["ended"] - g["started"] < 300 and len(g["missing"]) == len(g["pages"])
                        quick = quick + [g["id"]] if fast else []
                        if len(quick) >= 5:                         # agents ending at once with nothing: a broken command, an expired login
                            for x in q:
                                if x["id"] in quick:
                                    x["status"] = "todo"
                            msg = f"five groups in a row ended within five minutes with no page ({', '.join(quick)}); read an agent.log under groups/ before removing this file"
                            with open(pause, "w") as f:
                                f.write("runner: " + msg + "\n")
                            self.say("PAUSED:", msg)
                            self.notify("Run paused: agents are ending at once with no page")
                            quick = []
                    elif time.time() - g["started"] > limit:
                        self.kill(g)
                        self.finish(g)
                        g["why"] = f"stopped after {self.cfg['run']['max_minutes']} min"
                        self.say(g["id"], "stopped: ran past the time limit")
                    elif (quiet := self.idle(g)):
                        self.kill(g)
                        self.finish(g)
                        g["why"] = quiet
                        self.say(g["id"], quiet)
                running = [g for g in q if g["status"] == "running"]
                todo = [g for g in q if g["status"] == "todo"]
                if os.path.exists(pause):
                    why = "PAUSE file"
                elif self.free_gb() < float(self.cfg["run"]["min_free_gb"]):
                    why = f"disk: {self.free_gb():.1f} GB free"
                elif not todo:
                    why = "queue empty"
                elif cap and self.paid_calls(q, t0) >= cap:
                    why = f"[run] max_paid_calls reached ({self.paid_calls(q, t0)} image-model and reader calls this run)"
                elif (over := self.over_budget(q, t0)):
                    why = over
                else:
                    why = self.stop_command()
                hold = None
                if not why:
                    why, hold = self.lane_stop()
                if why != why_was:
                    self.say("no new groups:" if why else "starting groups again", why or "")
                    why_was = why
                if hold != hold_was:
                    self.say("holding:" if hold else "hold over", hold or "")
                    hold_was = hold
                if not why and not hold:
                    for g in todo[:max(0, workers - len(running))]:
                        self.launch(g)
                        dump(q, self.queue_path)                    # at once: a runner that dies now must not start it twice
                        self.say(g["id"], "started", f"({len(g['pages'])} pages)")
                dump(q, self.queue_path)
                self.pack(q)
                self.write_status(q, why, hold)
                if why and not any(g["status"] == "running" for g in q):
                    self.summary(q, t0, why)
                    break
            except Exception as e:  # noqa: BLE001
                self.say("runner pass failed, carrying on:", repr(e)[:300])
            if max_passes and passes >= max_passes:
                break
            time.sleep(float(self.cfg["run"]["poll_seconds"]))

    def summary(self, q, t0, why):
        mine = [g for g in q if g.get("ended", 0) >= t0 and g["status"] in ("done", "failed")]
        pages = sum(len(g["pages"]) - len(g.get("missing", [])) for g in mine)
        lines = [f"Run {time.strftime('%a %b %d %H:%M', time.localtime(t0))} to {time.strftime('%a %b %d %H:%M')} "
                 f"({(time.time() - t0) / 3600:.1f} h); stopped because: {why}",
                 f"pages lettered: {pages} in {len(mine)} groups; failed groups: {sum(g['status'] == 'failed' for g in mine)}; "
                 f"paid image and reader calls: {self.paid_calls(q, t0)}",
                 f"left in the queue: {sum(len(g['pages']) for g in q if g['status'] == 'todo')} pages in {sum(g['status'] == 'todo' for g in q)} groups"]
        lines += self.token_lines(mine)
        with open(os.path.join(self.root, "last-run.txt"), "w") as f:
            f.write("\n".join(lines) + "\n")
        with open(os.path.join(self.root, "runs.log"), "a") as f:
            f.write("\n".join(lines) + "\n\n")
        self.say("runner end:", why)
        self.notify(f"Run finished: {pages} pages lettered; {why}")

    def write_status(self, q, why, hold):
        """status.json and status.html, whole, once a pass. A page that cannot be written must not hold the run up."""
        try:
            statuspage.write(self.root, statuspage.snapshot(self, q, why, hold, live=True))
        except Exception as e:  # noqa: BLE001
            if not self._said.get("status page"):
                self._said["status page"] = True
                self.say("the status page could not be written (the run carries on):", repr(e)[:200])

    def status(self, forms=()):
        q = self.queue()
        if forms:
            snap = statuspage.snapshot(self, q, live=bool(self.other_runner()))
            if "--html" in forms:
                path = statuspage.write(self.root, snap, also_json=False)
                if "--json" not in forms:
                    print(path)
            if "--json" in forms:
                print(json.dumps(snap, indent=1, ensure_ascii=False))
            return
        by = lambda s: [g for g in q if g["status"] == s]  # noqa: E731
        done, fail, runn, todo = by("done"), by("failed"), by("running"), by("todo")
        got = sum(len(g["pages"]) - len(g.get("missing", [])) for g in done + fail)
        print(f"groups: {len(done)} done, {len(runn)} running, {len(fail)} failed, {len(todo)} to do   |   pages finished: {got} of {sum(len(g['pages']) for g in q)}")
        earlier = sum(self.earlier_paid(g) for g in q)             # by attempts since put back in the queue: made all the same
        calls = self.paid_calls(q, 0)                               # every call made, failed groups' too, as the cap and the status page count them
        aside = (", all by attempts that were set aside" if earlier == calls else f", {earlier} of them by attempts that were set aside") if earlier else ""
        if done:
            mins = sorted((g["ended"] - g["started"]) / 60 for g in done)
            print(f"minutes a group: median {mins[len(mins) // 2]:.0f}, longest {mins[-1]:.0f}   |   paid calls: {calls} ({calls / max(1, got):.1f} a page)" + aside)
        elif calls:
            print(f"paid calls: {calls}" + aside)
        t = ledger.total(self.tokens_of(g) for g in done + fail + runn)
        if t:
            print(f"agent tokens: input {t['input']:,}, cached input {t['cache_read']:,}, output {t['output']:,}   |   breakdown: run.py cost")
        print(f"free disk: {self.free_gb():.1f} GB; PAUSE file: {'yes' if os.path.exists(os.path.join(self.root, 'PAUSE')) else 'no'}")
        flagged = [f"{g['chapter']}/{s}" for g in q for s in (g.get("flags") or {})]
        if flagged:
            print(f"pages with something to look at ({len(flagged)}):", ", ".join(flagged[:20]) + (" ..." if len(flagged) > 20 else ""))
        quiet = [f"{g['id']} ({g['idle_minutes']} min)" for g in runn if g.get("idle_minutes")]
        if quiet:
            print("running but written nothing lately:", ", ".join(quiet))
        if fail:
            print("failed:", ", ".join(f"{g['id']} ({g.get('why') or 'missing ' + ','.join(g.get('missing', []))})" for g in fail[:12]))
        log = os.path.join(self.root, "run.log")
        if os.path.exists(log):
            with open(log) as f:
                print("last log lines:\n" + "".join("  " + line for line in f.readlines()[-5:]), end="")

    # ---- run operations: what the agents used (docs/operations.md)
    def tokens_of(self, g):
        """A group's token usage: read now while it runs (or for a group filed before the ledger existed), else as filed."""
        if g["status"] != "running" and isinstance(g.get("usage"), dict):
            return g["usage"]
        return ledger.read_group(self.gdir(g))

    def over_budget(self, q, t0):
        """Why no group may start: [run] max_usd is set and this run's agents have reached it by the operator's prices."""
        cap = float(self.cfg["run"]["max_usd"])
        if not cap:
            return None
        try:
            prices = ledger.load_prices(self.root)
        except ValueError as e:
            return f"[run] max_usd cannot be checked: {e}"
        if not prices:
            if not self._said.get("no prices"):
                self._said["no prices"] = True
                self.say("[run] max_usd is set but the run folder has no prices.toml: it is not enforced")
            return None
        mine = [g for g in q if g["status"] == "running" or (g["status"] in ("done", "failed") and g.get("ended", 0) >= t0)]
        spent = sum(ledger.money(self.tokens_of(g), prices, g.get("agent") or "")[0] or 0.0 for g in mine)
        return f"[run] max_usd reached (${spent:,.2f} of agent tokens this run, by prices.toml)" if spent >= cap else None

    def token_lines(self, groups):
        """A line for the end-of-run summary: tokens, and money when the operator gave prices."""
        t = ledger.total(self.tokens_of(g) for g in groups)
        if t is None:
            return []
        line = f"agent tokens: input {t['input']:,}, cached input {t['cache_read']:,}, cache write {t['cache_write']:,}, output {t['output']:,}"
        try:
            prices = ledger.load_prices(self.root)
        except ValueError:
            prices = None
        if prices:
            usd = [ledger.money(self.tokens_of(g), prices, g.get("agent") or "")[0] for g in groups]
            line += f"; ${sum(x for x in usd if x is not None):,.2f} by prices.toml"
        return [line]

    # ---- run operations: what the launcher tells the agent (mtlib/runline.py prints it after every mt command)
    def budget_exports(self, g):
        """More variables for the `mt` launcher's export line: when the group started, its time limit, the run's
        paid calls so far and their cap, and the pages in the group."""
        paid = getattr(self, "_paid_now", lambda: 0)()
        return (f" MT_RIG_STARTED={int(time.time())} MT_RIG_MAX_MINUTES={float(self.cfg['run']['max_minutes']):g}"
                f" MT_RIG_PAID_CAP={int(self.cfg['run']['max_paid_calls'])} MT_RIG_PAID_BEFORE={paid} MT_RIG_PAGES={len(g['pages'])}")

    # ---- run operations: a stuck agent, a dead runner (docs/operations.md)
    def idle(self, g):
        """Report a running group whose agent has written nothing for [run] idle_minutes. Returns the reason to stop
        it when [run] idle_stop is set, else None. Time the runner itself was not running is not the agent's."""
        mins = float(self.cfg["run"]["idle_minutes"])
        if mins <= 0:
            g.pop("idle_minutes", None)
            return None
        quiet = (self.now() - max(watch.last_activity(self.gdir(g)), g.get("started", 0), self._awake)) / 60
        if quiet < mins:
            if g.pop("idle_minutes", None) is not None:
                self.say(g["id"], "is writing again")
            return None
        why = f"its agent wrote nothing for {quiet:.0f} min ([run] idle_minutes = {mins:g})"
        if self.cfg["run"]["idle_stop"]:
            return "stopped: " + why
        if "idle_minutes" not in g:                                 # said once for each quiet spell, not every pass
            self.say(g["id"], "IDLE:", why)
            self.notify(f"Group {g['id']} may be stuck: {why}")
        g["idle_minutes"] = round(quiet)
        return None

    def pulse(self, q, t0):
        """Once a pass: notice that the runner itself was not running, send the heartbeat, send the digest when due."""
        now = self.now()
        if self._pass_at is None:
            self._awake = now                                       # a runner just started cannot say what its agents did before it
        elif now - self._pass_at > max(300.0, 10 * float(self.cfg["run"]["poll_seconds"])):
            self._awake = now
            self.say(f"the runner made no pass for {(now - self._pass_at) / 60:.0f} min (the machine slept, or a pass was held up); "
                     "the agents' quiet time is counted from now")
        self._pass_at = now
        target = str(self.cfg["notify"]["heartbeat"]).strip()
        if target:
            err = watch.beat(target, self.root)
            if bool(err) != bool(self._said.get("heartbeat")):
                self.say("heartbeat failing (the run carries on):" if err else "heartbeat answering again", err or "")
            self._said["heartbeat"] = err
        hours = float(self.cfg["notify"]["digest_hours"])
        if self._digest_at is None:
            self._digest_at = now
        if hours > 0 and now - self._digest_at >= hours * 3600:
            self._digest_at = now
            text = self.digest(q, t0, now)
            self.say(text)
            self.notify(text)

    def digest(self, q, t0, now):
        mine = [g for g in q if g.get("ended", 0) >= t0 and g["status"] in ("done", "failed")]
        running = [g for g in q if g["status"] == "running"]
        text = (f"Run digest after {(now - t0) / 3600:.1f} h: {sum(len(g['pages']) - len(g.get('missing', [])) for g in mine)} pages lettered "
                f"in {len(mine)} groups, {sum(g['status'] == 'failed' for g in mine)} failed; {len(running)} groups running, "
                f"{sum(g['status'] == 'todo' for g in q)} to do; {self.paid_calls(q, t0)} paid calls")
        quiet = [g["id"] for g in running if g.get("idle_minutes")]
        if quiet:
            text += f"; written nothing lately: {', '.join(quiet)}"
        t = ledger.total(self.tokens_of(g) for g in mine + running)
        if t:
            text += f"; agent tokens: input {t['input']:,}, cached input {t['cache_read']:,}, output {t['output']:,}"
        return text

    def cost(self):
        """Tokens per group, chapter and lane, for every attempt of every group that has started; money only with prices."""
        q = load(self.queue_path, None) or []
        known = {g["id"]: g for g in q}
        rows = [{"id": g["id"], "chapter": g["chapter"], "agent": g.get("agent") or "?", "status": g["status"], "usage": self.tokens_of(g)}
                for g in q if g["status"] in ("running", "done", "failed")]
        old = os.path.join(self.root, "groups", ".old")              # attempts set aside by `requeue`: their tokens were used too
        for name in sorted(os.listdir(old), key=nat) if os.path.isdir(old) else []:
            g = known.get(name.rsplit(".", 1)[0], {})
            rows.append({"id": name.rsplit(".", 1)[0] + " (earlier attempt)", "chapter": g.get("chapter", "?"), "agent": g.get("agent") or "?",
                         "status": "set aside", "usage": ledger.read_group(os.path.join(old, name))})
        if not rows:
            print("no group has started yet: nothing to count")
            return
        try:
            prices = ledger.load_prices(self.root)
        except ValueError as e:
            sys.exit(str(e))
        print(ledger.report(rows, prices))

    def requeue(self, ids):
        q = self.queue()
        known = {g["id"]: g for g in q}
        for i in ids:
            g = known.get(i)
            if not g:
                sys.exit(f"no group {i} in the queue")
            if g["status"] == "running" and self.alive(g):
                sys.exit(f"{i} is running; stop it first (touch PAUSE and wait, or end its agent)")
        if self.other_runner():                                     # the live runner holds the queue: leave it a request
            path = os.path.join(self.root, "requeue.json")
            dump(sorted(set(load(path, []) or []) | set(ids)), path)
            print("a runner is working here; it takes these back into the queue on its next pass:", ", ".join(ids))
            return
        for i in ids:
            self.reset(known[i])
            print("back in the queue:", i, "(its last attempt's files are under groups/.old/)")
        dump(q, self.queue_path)


def init(root, pages):
    root = os.path.abspath(root)
    os.makedirs(root, exist_ok=True)
    cfg = os.path.join(root, "run.toml")
    if os.path.exists(cfg):
        sys.exit(f"{cfg} exists already")
    with open(cfg, "w") as f:
        f.write(TEMPLATE.format(pages=json.dumps(os.path.abspath(os.path.expanduser(pages)), ensure_ascii=False)))
    if not os.path.exists(os.path.join(root, "glossary.json")):
        dump({k: [] for k in GLOSSARY_KEYS}, os.path.join(root, "glossary.json"))
    notes = os.path.join(root, "series.md")
    if not os.path.exists(notes):                                   # the decisions to make once, as questions in comments:
        template = os.path.join(REPO, "skills", "manga-localize", "prompts", "series.template.md")   # nothing reaches a brief until answered
        with open(notes, "w") as f, open(template) as t:
            f.write(t.read())
    q = Run(root).build()                                           # counted, not saved: the queue is cut when the run first starts,
    print(f"{root}: {len({g['chapter'] for g in q})} chapter(s), {sum(len(g['pages']) for g in q)} pages in {len(q)} groups "
          f"of {DEFAULTS['run']['group_pages']}.")                   # so group_pages and only can still be changed
    print("Next, in run.toml: confirm [pages] rights_confirmed, set [agent] command. Answer the questions in series.md (the series' own rules). Then `run.py run " + root + "`.")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, rest = argv[0], argv[1:]
    if cmd == "init":
        if len(rest) != 3 or rest[1] != "--pages":
            sys.exit("usage: run.py init RUN_DIR --pages DIR")
        return init(rest[0], rest[2])
    if cmd == "requeue":
        root = rest[0] if rest and os.path.exists(os.path.join(rest[0], "run.toml")) else "."
        return Run(root).requeue(rest[1:] if root != "." else rest)
    if cmd == "skim":
        import context
        if rest and rest[0] in ("-h", "--help"):
            print(context.__doc__)
            return
        root = rest[0] if rest and os.path.exists(os.path.join(rest[0], "run.toml")) else "."
        return context.skim(Run(root), rest[1:] if root != "." else rest)
    if cmd == "cost":
        if len(rest) > 1 or any(x.startswith("-") for x in rest):
            sys.exit("usage: run.py cost [RUN_DIR]     e.g. run.py cost runs/my-series")
        return Run(rest[0] if rest else ".").cost()
    if cmd in ("run", "status"):
        lane = None
        for i, x in enumerate(rest):
            if x == "--lane" and i + 1 < len(rest):
                lane, rest = rest[i + 1], rest[:i] + rest[i + 2:]
                break
            if x.startswith("--lane="):
                lane, rest = x.split("=", 1)[1], rest[:i] + rest[i + 1:]
                break
        forms = [x for x in rest if cmd == "status" and x in ("--json", "--html")]
        rest = [x for x in rest if x not in forms]
        if len(rest) > 1 or any(x.startswith("-") for x in rest):
            sys.exit(f"usage: run.py {cmd} [RUN_DIR] [--lane NAME]" + (" [--json] [--html]     e.g. run.py status runs/my-series --html" if cmd == "status" else ""))
        run = Run(rest[0] if rest else ".", lane)
        return run.run() if cmd == "run" else run.status(forms)
    sys.exit(f"unknown command {cmd}; see run.py --help")


if __name__ == "__main__":
    main(sys.argv[1:])
