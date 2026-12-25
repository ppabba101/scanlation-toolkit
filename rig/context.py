"""What a page agent is told about the story before its pages, and the skim that writes it.

  run.py skim [RUN_DIR]     one agent per chapter, in chapter order: it looks through the chapter's pages at low
                            resolution and leaves the carry-in for the NEXT chapter, plus cast entries it proposes

  example:  python rig/run.py skim runs/my-series
            ch-001: 18 pages skimmed in 4 min; carry-in 131 words -> context/ch-002.md; +3 glossary

A chapter is cut into groups of a few pages and each group goes to an agent that knows nothing of the pages before
it. Japanese drops subjects, and when the agent picks the wrong person the English still reads well. The carry-in is
the small remedy: RUN_DIR/context/<chapter>.md, about 150 words on what has just happened, who is on stage, what
"he" or "that" points back to, and what the story is withholding. When the file exists the runner puts it in the
brief of every group of that chapter, marked as background. Without the file nothing changes.

The file is plain text and yours to write or correct; the skim never replaces one that exists, and does not skim
a chapter whose following chapter already has its file. Chapters already skimmed are not skimmed again (to have
one redone, remove skim/<chapter>/ and the following chapter's file). The skim stops at the first chapter whose
agent leaves no carry-in, because every later one would be built on a gap.

Only the first `max_words` words of a carry-in reach the agents ([context] in run.toml); a longer file is cut there
and the run log says so. Short is the point: the one controlled study of manga translation this rests on found that
a short running summary helped and that more context than that did not.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import time

COMMENT = re.compile(r"<!--.*?-->", re.S)
_warned = set()


def plain(text):
    """A notes file as the agents get it: comments (<!-- ... -->) are the operator's own and are taken out."""
    return COMMENT.sub("", text).strip()


def decisions(run):
    """What was settled for this series: series.md without its comments; "" when there is nothing."""
    name = run.cfg["series"]["notes"]
    try:
        with open(run.path(name), encoding="utf-8", errors="replace") as f:
            return plain(f.read()) if name else ""
    except OSError:
        return ""


def count(text):
    return len(re.findall(r"\S+", text))


def path(run, chapter):
    return os.path.join(run.root, "context", chapter + ".md")


def carry_in(run, chapter):
    """(the chapter's carry-in as it will be given, its length in words before any cut). ("", 0) when there is none."""
    try:
        with open(path(run, chapter), encoding="utf-8", errors="replace") as f:
            text = plain(f.read())
    except OSError:
        return "", 0
    n, cap = count(text), int(run.cfg["context"]["max_words"])
    if cap > 0 and n > cap:
        end = list(re.finditer(r"\S+", text))[cap - 1].end()
        text = text[:end] + f"\n[cut here by the runner: the file is {n} words and the limit is {cap}]"
    return text, n


def block(run, chapter):
    """The carry-in as a paragraph of the brief; empty when the chapter has no file, so the brief is as it was."""
    text, n = carry_in(run, chapter)
    if not text:
        return ""
    cap = int(run.cfg["context"]["max_words"])
    if cap > 0 and n > cap and (run.root, chapter, n) not in _warned:
        _warned.add((run.root, chapter, n))
        run.say(f"WARNING: context/{chapter}.md is {n} words; only the first {cap} reach the agents. Shorten it "
                "(or raise [context] max_words, which the evidence does not favour).")
    return ("\nBackground to this chapter (the operator's file context/" + chapter + ".md: a short note on the pages that came "
            "before yours, written by a reader of them and perhaps corrected by a person). It is here so that you know who is on "
            "stage and what a \"he\", \"she\" or \"that\" points back to. None of it is on your pages: letter none of it and do "
            "not borrow its wording. It is a summary and can be wrong; where a page plainly shows otherwise the page wins, and "
            "you say so in your report.\n" + text + "\n")


# ---- the skim

def _shrink(pages, dest, height):
    from PIL import Image, ImageOps
    os.makedirs(dest, exist_ok=True)
    for i, src in enumerate(pages):
        out = os.path.join(dest, f"{i + 1:03d}.jpg")
        if os.path.exists(out):
            continue
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            if height > 0 and im.size[1] > height:
                im = im.resize((max(1, round(im.size[0] * height / im.size[1])), height), Image.LANCZOS)
            im.save(out + ".part.jpg", quality=85)
        os.replace(out + ".part.jpg", out)


def _brief(run, name, nxt, n_pages, d):
    with open(os.path.join(run.skill, "prompts", "agent-brief-series-skim.md"), encoding="utf-8") as f:
        body = f.read()
    before = block(run, name).strip() or ("There is no note on what came before this chapter (it is the first, or nobody "
                                           "wrote one): read it cold.")
    for mark, text in (("<SKIM_FOLDER>", d), ("<CHAPTER>", name), ("<NEXT>", nxt or "the chapter after this one"),
                       ("<N>", str(n_pages)), ("<HEIGHT>", str(int(run.cfg["context"]["skim_height"]))),
                       ("<MAX_WORDS>", str(int(run.cfg["context"]["max_words"]))), ("<BEFORE>", before)):
        body = body.replace(f"`{mark}`", text).replace(mark, text)
    return body


def _stage(run, name, nxt, pages, d):
    os.makedirs(d, exist_ok=True)
    for old in ("carry-in.md", "proposals.json", "agent.log"):     # an earlier attempt's
        if os.path.exists(os.path.join(d, old)):
            os.remove(os.path.join(d, old))
    _shrink(pages, os.path.join(d, "pages"), int(run.cfg["context"]["skim_height"]))
    s = run.cfg["series"]
    try:
        with open(run.path(s["glossary"]), encoding="utf-8") as f:
            gl = f.read()
    except OSError:
        gl = json.dumps({k: [] for k in ("characters", "terms", "signs", "effects")})
    with open(os.path.join(d, "glossary.json"), "w", encoding="utf-8") as f:
        f.write(gl)
    notes = ""
    if s["notes"] and os.path.exists(run.path(s["notes"])):
        with open(run.path(s["notes"]), encoding="utf-8", errors="replace") as f:
            notes = plain(f.read())
    if notes:
        with open(os.path.join(d, "series.md"), "w", encoding="utf-8") as f:
            f.write(notes + "\n")
    with open(os.path.join(d, "brief.txt"), "w", encoding="utf-8") as f:
        f.write(_brief(run, name, nxt, len(pages), d))


def _stop(p):
    """End the agent and everything it started: it runs in its own process group, as a page agent does."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        for _ in range(20):
            p.poll()                                                # collect the shell, or the group never reads as gone
            try:
                os.killpg(p.pid, 0)
            except (ProcessLookupError, PermissionError):
                return
            time.sleep(0.1)


def _agent(run, cmd, d):
    """Run the agent command in D and wait for it; False if it ran past [run] max_minutes and was stopped."""
    with open(os.path.join(d, "agent.sh"), "w") as f:
        f.write(cmd + "\n")
    p = subprocess.Popen(["sh", "-c", 'sh agent.sh </dev/null > agent.log 2>&1; echo "exit $?" >> agent.log'], cwd=d,
                         env=dict(os.environ, RIG_RUN=run.root, RIG_GROUP=d, RIG_PYTHON=run.python), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        p.wait(timeout=float(run.cfg["run"]["max_minutes"]) * 60)
        return True
    except subprocess.TimeoutExpired:
        _stop(p)
        return False
    except KeyboardInterrupt:                                       # Ctrl-C on the skim must not leave its agent running
        _stop(p)
        raise


def _text(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return plain(f.read())
    except OSError:
        return ""


def skim(run, argv):
    if argv:
        if argv[0] in ("-h", "--help"):
            print(__doc__)
            return 0
        sys.exit("usage: run.py skim [RUN_DIR]")
    if not run.cfg["pages"]["rights_confirmed"]:
        sys.exit("run.toml: set [pages] rights_confirmed = true to confirm you have the right to work on these pages")
    cmd = (run.cfg["context"]["skim_command"] or run.cfg["agent"]["command"]).strip()
    if not cmd:
        sys.exit("no agent command: set [context] skim_command (or [agent] command) in run.toml")
    lock = open(os.path.join(run.root, "run.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        sys.exit(f"a runner is working on {run.root}: skim before the run or after it, so that every group of a chapter "
                 "is given the same background")
    try:
        return _skim(run, cmd)
    finally:
        lock.close()


def _skim(run, cmd):
    chapters = run.chapters()
    cap = int(run.cfg["context"]["max_words"])
    os.makedirs(os.path.join(run.root, "context"), exist_ok=True)
    ran = had = filed = 0
    for i, (name, pages) in enumerate(chapters):
        nxt = chapters[i + 1][0] if i + 1 < len(chapters) else None
        d = os.path.join(run.root, "skim", name)
        made, done = os.path.join(d, "carry-in.md"), os.path.join(d, "done.json")
        line = [f"{name}:"]
        if os.path.exists(done):
            had += 1
            line.append("already skimmed;")
        elif nxt and os.path.exists(path(run, nxt)) and not _text(made):
            print(f"{name}: not skimmed: context/{nxt}.md exists already (remove it to have this chapter skimmed)")
            continue
        else:
            if _text(made):                                         # interrupted between the agent and the filing
                line.append("skimmed earlier, filed now;")
            else:
                _stage(run, name, nxt, pages, d)
                t0 = time.time()
                in_time = _agent(run, cmd, d)
                if not _text(made):
                    why = "left no carry-in.md" if in_time else f"was stopped after {run.cfg['run']['max_minutes']} min"
                    run.say("skim", name, "FAILED: its agent", why)
                    print(f"{name}: FAILED: its agent {why}.")
                    sys.exit("The skim stops here, because each chapter's note is built on the one before. Read "
                             f"{os.path.join(d, 'agent.log')}, fix the agent command in run.toml, and run `run.py skim` again: "
                             "chapters already skimmed are not redone."
                             + (f" Or write {path(run, nxt)} yourself, and the skim carries on from there." if nxt else ""))
                line.append(f"{len(pages)} page{'' if len(pages) == 1 else 's'} skimmed in {(time.time() - t0) / 60:.0f} min;")
            new = run.merge_glossary(d, "skim:" + name)
            with open(done, "w") as f:
                json.dump({"pages": len(pages), "words": count(_text(made)), "new_glossary": new, "at": int(time.time())}, f)
            ran += 1
            if new:
                line.append(f"+{new} glossary;")
        n = count(_text(made))
        over = f" (OVER the {cap}-word limit: the agents get the first {cap}; shorten the file)" if 0 < cap < n else ""
        if not nxt:
            line.append(f"carry-in {n} words{over}, kept in skim/{name}/carry-in.md (no later chapter in this run)")
        elif os.path.exists(path(run, nxt)):
            line.append(f"context/{nxt}.md exists and was left as it is")
        else:
            with open(made, encoding="utf-8") as f, open(path(run, nxt) + ".part", "w", encoding="utf-8") as out:
                out.write(f.read())
            os.replace(path(run, nxt) + ".part", path(run, nxt))
            filed += 1
            line.append(f"carry-in {n} words{over} -> context/{nxt}.md")
        print(" ".join(line))
        run.say("skim", " ".join(line))
    print(f"{ran} chapter(s) skimmed, {had} already done, {filed} carry-in file(s) written under {os.path.join(run.root, 'context')}. "
          "Read them before the run: each is given to every group of its chapter, and a wrong note misleads all of them.")
    return 0
