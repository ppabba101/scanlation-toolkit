"""One agent owns a group of pages, from reading them to the finished page: the way of working that `[owner] on = true` in run.toml
switches on. This file writes the group's brief and lays out what goes with it; the rest of the way is

  chapter.py   before the pages: the whole chapter's English is written in one piece, and every group is handed its part
  gate.py      after the agent: the pages are looked at by somebody who did not make them, and what that reader names goes back
  eyes.py      that reader

Why it is done like this is in docs/one-owner.md. Every job here (writer, reader, mender) is a folder with a brief.txt in which an
agent command is started, exactly as for a group of pages, so any agent that can read a picture and run a command can do any of them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {"on": False, "chapter_script": True, "end_read": False, "notes_page": True, "script_command": "", "reader_command": "", "mend_command": "", "novice_command": "", "editor_command": "", "rounds": 4,
            "reader_pages": 2, "translator": "", "direction": "rtl", "language": "Japanese"}
EFFECTS = {"full": "series-effects-replaced.md", "notes": "series-effects-kept.md", "dialogue": "series-effects-left.md"}
RUNNING: set = set()


def prompt(skill, name):
    with open(os.path.join(skill, "prompts", name), encoding="utf-8") as f:
        return f.read()


def speak(cfg, root):
    """What the tools, the prompts and the jobs round a group need to know, into the environment where they look for it."""
    os.environ.update(MT_DIRECTION=cfg["owner"]["direction"], MT_LANGUAGE=cfg["owner"]["language"],
                      RIG_RUN=root, RIG_MAX_AGENTS=str(int(cfg["run"]["max_agents"])))


def shell(script):
    """The command that runs an agent's script: at once, or as soon as one of the run's places is free ([run] max_agents)."""
    n = os.environ.get("RIG_MAX_AGENTS") or "0"
    first = [sys.executable, os.path.join(HERE, "places.py"), os.environ["RIG_RUN"], n] if int(n) > 0 else []
    return [*first, "sh", script]


def fill(text, **marks):
    """<NAME> marks in a prompt. One that is left over is a mistake in the prompt or the caller, and stops the job before it costs anything."""
    known = {k.upper(): str(v) for k, v in marks.items()}
    if os.environ.get("MT_DIRECTION") == "ltr":                  # (the readers of a Korean chapter had been told that the right half of a joined balloon comes first)
        text = text.replace("right to left", "left to right").replace("the right half comes first", "the left half comes first")
        text = text.replace("these pages keep their Japanese direction, so whoever reads them", "whoever reads these pages")
    if (lang := os.environ.get("MT_LANGUAGE") or "Japanese") != "Japanese":
        text = re.sub(r"\bJapanese\b", lang, text)
        if "mt " in text:                                    # a field called "ja" has made a reader translate a Korean page into Japanese
            text = text.rstrip("\n") + f'\n\nThe tools have one name for the words on the page, `ja`, whatever the language: here it holds the {lang}, as it is written there.\n'
    text = re.sub(r"<([A-Z][A-Z0-9_]*)>", lambda m: known.get(m[1], m[0]), text)
    left = sorted(set(re.findall(r"<([A-Z][A-Z0-9_]*)>", text)) - {"IMAGE"})
    if left and not any(f"<{x}>" in v for x in left for v in known.values()):
        raise ValueError(f"the brief has marks nobody filled in: {left}")
    return text


def command(cfg, key):
    """The agent command for one of the jobs: its own, or the one that does the pages."""
    return (cfg["owner"].get(key) or cfg["agent"]["command"]).strip()


def agent(cmd, d, log, env=None, minutes=60.0):
    """Start `cmd` in the folder and wait. Returns (did it end by itself with exit 0, seconds)."""
    t0 = time.time()
    script = os.path.join(d, os.path.splitext(log)[0] + ".sh")
    with open(script, "w") as f:
        f.write(cmd + "\n")
    with open(os.path.join(d, log), "w") as out:
        p = subprocess.Popen(shell(script), cwd=d, env={**os.environ, **(env or {}), "RIG_GROUP": d}, stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=True)
        RUNNING.add(p.pid)
        try:
            code = p.wait(timeout=minutes * 60)
        except subprocess.TimeoutExpired:
            code = f"stopped after {minutes:g} min"
        except BaseException:
            end(p.pid)
            raise
        finally:
            if p.poll() is None:
                end(p.pid)
                p.wait()
            RUNNING.discard(p.pid)
        out.write(f"\nexit {code}\n")
    return code == 0, round(time.time() - t0)


def end(pid):
    """Stop an agent and everything it started: each runs in a process group of its own."""
    for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 0.0)):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(wait)


def end_all(*_):
    """For a process that is being stopped itself, and has only a moment: whoever stops it does not wait long."""
    for sig, wait in ((signal.SIGTERM, 0.7), (signal.SIGKILL, 0.0)):
        for pid in list(RUNNING):
            try:
                os.killpg(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(wait)
    os._exit(1)


def is_strip(sizes):
    """Pieces of a long strip: all of one width, and cut to different heights or very tall."""
    H, w = sorted(y for _, y in sizes), sizes[0][0]
    return len({x for x, _ in sizes}) == 1 and (H[len(H) // 2] > 2.2 * w or len(H) > 2 and H[-1] > 1.25 * H[0])


def smallest(w, h, sizes):
    """The smallest type in pixels: of a page seen whole, by its height; of a strip, which fills the width of the screen and is cut anywhere, by its width."""
    if is_strip(sizes):
        return max(8, round(12 * w / 690))
    return max(8, round(h * 16 / 2400)) if h >= 1800 else max(8, round(8 * h / 1170))


def brief(run, g, folders):
    """The whole task of a group's agent."""
    from PIL import Image
    s, o = run.cfg["series"], run.cfg["owner"]
    gd, names = run.gdir(g), [os.path.basename(d) for d in folders]
    with Image.open(os.path.join(folders[0], "source.png")) as im:
        w, h = im.size
    import context
    notes = fill(prompt(run.skill, EFFECTS[s["mode"]]), min=smallest(w, h, [Image.open(os.path.join(d, "source.png")).size for d in folders]))
    if s["notes"] and os.path.exists(run.path(s["notes"])):
        with open(run.path(s["notes"]), encoding="utf-8") as f:
            own = context.plain(f.read())
        notes += "\nWhat is particular to this series (it outranks the rest where the two differ):\n" + own + "\n" if own else ""
    notes += context.block(run, g["chapter"])
    Z = usual_sizes(run, w)
    told = "; ".join(f"`{kind}` mostly {z[1]:.0f} to {z[2]:.0f} px, {z[0]:.0f} in the middle" for kind, z in sorted(Z.items(), key=lambda x: x[0] != "speech"))
    notes += "\n" + (f"On the pages of this series already finished, for pages {w} px wide: {told}. The reader turns from those pages to yours, so aim there, for each kind by itself"
                     + (" (a kind that is not named has too few lines yet to tell: go by how large the original prints it beside the others)" if Z else "")
                     + ": a full balloon may be smaller and a loud line larger, but a page of calm talk in another size looks like another book.\n" if Z else
                     "Other agents letter other pages of this series and cannot see yours. The size the tool chooses is what you have in common: a full balloon may be smaller, "
                     "but if you would set a whole page smaller or larger than the tool does, the pages will not match.\n")
    parts = dict(re.findall(r"(?ms)^\[(\w+)\]\n(.*?)(?=\n\n\[|\Z)", prompt(run.skill, "agent-brief-owner-english.md")))
    how = "script" if os.path.exists(os.path.join(gd, "chapter-script.json")) else "helper"      # with a script the errands are one command, `mt prep`
    marks = dict(n=len(folders), folders=" ".join(names), first=g["first"], last=g["last"], total=g["total"], chapter=g["chapter"], w=w, h=h,
                 p1=names[0], pages=" ".join(names), jobs=" ".join(n + "/job.json" for n in names), skill=run.skill, series=notes.strip(),
                 minutes=int(run.cfg["run"]["max_minutes"]), keeps=" --keeps-effects" if s["mode"] == "notes" else "",
                 translator=o["translator"])
    if g.get("revise"):
        return f"Group folder: {gd}\n\n" + fill(prompt(run.skill, "agent-brief-revise.md"), **marks)
    text = fill(prompt(run.skill, "agent-brief-owner.md"), english=fill(parts[how], **marks), start=fill(parts[how + "_start"], **marks), way=fill(parts[how + "_way"], **marks), **marks)
    return f"Group folder: {gd}\n\n" + text


def usual_sizes(run, width):
    """What size each ordinary kind of line has on the pages this run has finished, for a page `width` px wide: {style: (middle, low, high)}, only kinds
    with lines enough to tell. Groups lettered at different times cannot see each other, and each finds its own idea of the right size: 26 px on one page
    and 34 on the next were both well set, and wrong together. Every kind is named: told of speech alone, an agent set a chapter's thoughts to the size of
    its speech, a seventh smaller than on the pages before."""
    done = [q for q in run.queue() if q["status"] == "done"][-12:]
    got = {}
    for q in done:
        for name in q["folders"]:
            try:
                with open(os.path.join(run.gdir(q), name, "final.png.letter.json"), encoding="utf-8") as f:
                    rep = json.load(f)
                with open(os.path.join(run.gdir(q), name, "source.png"), "rb") as f:
                    w = int.from_bytes(f.read(24)[16:20], "big")
            except (OSError, ValueError):
                continue
            for r in rep.get("regions") or []:
                if w and r.get("status") == "set" and r.get("mode") == "fit" and r.get("role") in ("dialogue", "thought", "narration") and isinstance(r.get("size"), (int, float)):
                    kind = r.get("style") or ("speech" if r["role"] == "dialogue" else r["role"])
                    got.setdefault(kind, []).append(r["size"] * width / w)
    out = {}
    for kind, L in got.items():
        if len(L) >= (6 if kind == "speech" else 4):
            L.sort()
            out[kind] = (L[len(L) // 2], L[len(L) // 5], L[-1 - len(L) // 5])
    return out


def lay_out(run, g):
    """What a group's folder gets beside its pages: its part of the chapter's script, the neighbouring pages small, and the switches of the tools."""
    import chapter
    gd = run.gdir(g)
    if run.cfg["owner"]["chapter_script"]:
        chapter.hand_out(run, g)
    if g.get("revise"):
        chapter.compare(run, g)
    earlier(run, g)
    shutil.rmtree(os.path.join(gd, "context"), ignore_errors=True)
    os.makedirs(os.path.join(gd, "context"))
    chapters = run.chapters()
    pages = next((p for name, p in chapters if name == g["chapter"]), [])
    i, j = g["first"] - 1, g["last"]
    past = [("", src) for src in pages[max(0, i - 4):i]]
    at = next((k for k, (name, _) in enumerate(chapters) if name == g["chapter"]), 0)
    if at and len(past) < 4:                                         # a chapter often goes on where the last one broke off
        name, those = chapters[at - 1]
        past = [(name + "-", src) for src in those[len(past) - 4:]] + past
    for where, some in (("before", past), ("after", [("", src) for src in pages[j:j + 2]])):
        for of, src in some:
            stem = os.path.splitext(os.path.basename(src))[0]
            small(src, os.path.join(gd, "context", f"{where}-{of}{stem}.jpg"), 1100)
    with open(os.path.join(gd, "keep-answers"), "w") as f:           # a check is not asked, and paid, again about a picture that has not changed
        f.write("mtlib/read.py: kept_beside\n")
    with open(os.path.join(gd, "room-early"), "w") as f:             # lines with little room are named while the page is being made, not only afterwards
        f.write("mtlib/ruler.py: EARLY\n")


def earlier(run, g):
    """earlier.json: where the pages before this group's stand, of every chapter up to here, for `mt earlier`. Places only: what is there is read when it is asked for."""
    import chapter
    groups, out = {}, []
    for x in run.queue():
        groups.setdefault(x["chapter"], []).append([run.gdir(x), x["first"], x["last"]])
    for name, pages in run.chapters():
        mine = name == g["chapter"]
        some = pages[:g["first"] - 1] if mine else pages
        if some:
            out.append({"name": name, "from": os.path.dirname(os.path.abspath(some[0])), "pages": [os.path.basename(p) for p in some], "out": os.path.join(run.out, name),
                        "groups": groups.get(name, []), "script": os.path.join(chapter.folder(run, name), "script.json")})
        if mine:
            break
    with open(os.path.join(run.gdir(g), "earlier.json"), "w", encoding="utf-8") as f:
        json.dump({"chapter": g["chapter"], "chapters": out}, f, ensure_ascii=False)


def small(src, dst, height):
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if im.height > height:
            im = im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS)
        im.save(dst, quality=82)


def set_anew(gd: str, pages: list) -> list:
    """Finished pages lettered again by today's typesetter where an older one set them: every line keeps its words, size, breaks and place, and gets the
    better drawing. Otherwise a chapter that is gone over would show two kinds of lettering, new on the lines somebody changed and old beside them.
    A page where anything moves by it is put back as it was. Returns the pages that were set anew."""
    from mtlib.typeface import TYPESETTER_VERSION
    done = []
    for p in pages:
        d = os.path.join(gd, p)
        files = [os.path.join(d, f) for f in ("final.png", "final.png.letter.json", "job.json", os.path.join("work", "letters.png"), os.path.join("work", "letter-report.json"))]
        try:
            with open(files[1]) as f:
                was = json.load(f)
        except (OSError, ValueError):
            continue
        by = (was.get("typesetter") or {}).get("version")
        if not by or by >= TYPESETTER_VERSION or not was.get("regions") or not os.path.exists(os.path.join(d, "mt")):
            continue
        kept = {f: open(f, "rb").read() for f in files if os.path.exists(f)}
        try:
            ok = subprocess.run([os.path.join(d, "mt"), "mend", "-", p], cwd=gd, input="{}", capture_output=True, text=True, timeout=600).returncode == 0
            with open(files[1]) as f:
                now = {str(r["id"]): r for r in json.load(f)["regions"]}
            ok = ok and len(now) == len(was["regions"]) and all(_stands(r, now.get(str(r["id"])) or {}) for r in was["regions"])
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            ok = False
        if ok:
            done.append(p)
            continue
        for f, b in kept.items():
            with open(f, "wb") as out:
                out.write(b)
    return done


def _stands(a: dict, b: dict) -> bool:
    """The same setting in the same place, give or take the pixel that a finer drawing moves an edge by."""
    if any(a.get(k) != b.get(k) for k in ("status", "size", "lines")) or bool(a.get("ink_bbox")) != bool(b.get("ink_bbox")):
        return False
    return all(abs(x - y) <= 2 for x, y in zip(a.get("ink_bbox") or [], b.get("ink_bbox") or []))
