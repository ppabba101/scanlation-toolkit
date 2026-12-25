#!/usr/bin/env python3
"""The run's library: finished chapters as reader archives, laid out and labelled for reader apps.

  library.py status [RUN_DIR]             every chapter: its archive, what its label says, or why it is not packed
  library.py pack [RUN_DIR] [--force]     pack what is ready now, without starting any agent (the runner does the same
                                          on every pass); --force packs every finished chapter again, e.g. after
                                          changing a [pack] setting
  library.py migrate [RUN_DIR] [--dry-run]   move archives lying flat in library/ into library/<series>/, the folder
                                          per series that reader apps such as Mihon need. Nothing moves until you ask.

  e.g.  python rig/library.py status runs/my-series

What the runner does with `[pack]` in run.toml once every group of a chapter is done:
  - packs out/<chapter>/ with tools/pack.py into library/<series>/<chapter>.cbz when `series` is set (and a cover.jpg
    beside the archives, from `cover` or the first page of the first chapter), else library/<chapter>.cbz;
  - fills ComicInfo.xml from the settings and the run's own records: nothing is guessed, an empty setting is left out;
  - writes a provenance record (how the pages were made, how many a person approved, your rights statement) into the
    archive, and the IPTC "edited with generative AI" source type into each re-encoded page;
  - checks the new archive against the finished pages (`pack.py verify`) before it takes the archive's name.
A chapter is packed again when its pages change, and when what its label says about review stops being true.
`require = "sampled"` or `"approved"` holds a chapter back until a person has checked its review sample, or approved
every page; `status` says what each held chapter is waiting for.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import notes as tn  # noqa: E402  (the translator's notes page)
REPO = os.path.dirname(HERE)
ARCHIVES = (".cbz", ".zip", ".cbt", ".tar", ".cb7", ".7z", ".cbr", ".rar")
IMAGES = (".png", ".jpg", ".jpeg", ".webp")
SOURCE_TYPE = "compositeWithTrainedAlgorithmicMedia"      # IPTC: "edited using generative AI"
REQUIRE = ("none", "sampled", "approved")
REVIEWED = {"approved": "every page approved by a person", "sampled": "a sample of 1 page in {rate} checked by a person",
            "some": "some pages approved by a person", "none": "not reviewed by a person"}


class Problem(Exception):
    """A [pack] setting that cannot be followed; the message says what to change."""


def nat(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def dump(obj, path):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def version():
    try:
        with open(os.path.join(REPO, "pyproject.toml"), "rb") as f:
            return str(tomllib.load(f)["project"]["version"])
    except (OSError, ValueError, KeyError):
        return "unknown"


def folder_name(title):
    """A series title as a folder name: reader apps show the folder's name, so only what a file system refuses goes."""
    return " ".join(re.sub(r'[\x00-\x1f/\\:*?"<>|]+', " ", title).split()).strip(". ") or "series"


def flat_archives(lib):
    try:
        return sorted((f for f in os.listdir(lib) if f.lower().endswith(ARCHIVES) and not f.startswith(".")
                       and os.path.isfile(os.path.join(lib, f))), key=nat)
    except OSError:
        return []


def layout(run):
    """-> (the folder archives go into, a notice or None). A library that already lies flat stays flat until its
    owner moves it: a reader pointed at library/ must not find half a series in one place and half in another."""
    cfg, lib = run.cfg["pack"], os.path.join(run.root, "library")
    if cfg["layout"] not in ("series", "flat"):
        raise Problem(f'[pack] layout is {cfg["layout"]!r}: it must be "series" or "flat"')
    series = str(cfg["series"]).strip()
    if cfg["layout"] == "flat" or not series:
        return lib, None
    old = flat_archives(lib)
    if old:
        return lib, (f"library/ already holds {len(old)} archive(s) outside a series folder ({', '.join(old[:3])}{', ...' if len(old) > 3 else ''}), "
                     f"so new chapters are packed beside them. Reader apps such as Mihon need library/{folder_name(series)}/: "
                     f"`python {os.path.join(HERE, 'library.py')} migrate {run.root}` moves them there (--dry-run shows what would move). "
                     'To keep the library flat and stop this notice, set [pack] layout = "flat".')
    return os.path.join(lib, folder_name(series)), None


def pack_tool(run):
    """pack.py from the skill this run uses, or this repository's when that copy is from before `verify`."""
    for tools in (os.path.join(run.skill, "tools"), os.path.join(REPO, "skills", "manga-localize", "tools")):
        path = os.path.join(tools, "pack.py")
        if os.path.exists(path) and "def cmd_verify(" in open(path, encoding="utf-8").read():
            return path
    raise Problem("the skill folder's tools/pack.py has no `verify`: update the skill folder named in [series] skill")


def sampling(run):
    """The review tool's own reading of who approved what (standard library only), from the skill this run uses, or
    this repository's when that copy is from before sampling."""
    for tools in (os.path.join(run.skill, "tools"), os.path.join(REPO, "skills", "manga-localize", "tools")):
        if os.path.exists(os.path.join(tools, "mtlib", "sampling.py")):
            if tools not in sys.path:
                sys.path.append(tools)
            from mtlib import sampling as mod
            return mod
    raise Problem("the skill folder has no tools/mtlib/sampling.py: the review state cannot be read")


def reviewed(sample, row):
    """How far a person's review of a chapter has gone, as a key of REVIEWED."""
    if row["pages"] and row["approved"] == row["pages"]:
        return "approved"
    if sample and row["sampled"] and not row["open"]:
        return "sampled"
    return "some" if row["approved"] else "none"


def held(run, sample, row):
    """Why [pack] require keeps this chapter out of the library for now, naming what to do; None when it may be packed."""
    need = run.cfg["pack"]["require"]
    tool = f"python {os.path.join(os.path.dirname(pack_tool(run)), 'review.py')}"
    if need == "none" or (row["pages"] and row["approved"] == row["pages"]):
        return None
    if not row["pages"]:
        return f'[pack] require = "{need}" and the review has no page list for it: `{tool} index {run.root}`'
    if need == "approved":
        return (f'[pack] require = "approved": {row["pages"] - row["approved"]} of its {row["pages"]} pages are not approved by a person yet '
                f"(`{tool} serve {run.root}`)")
    if not sample:
        return f'[pack] require = "sampled" and no sample has been drawn: `{tool} sample {run.root} --rate 10 --seed 7`'
    if row["open"]:
        return (f'[pack] require = "sampled": {len(row["open"])} of its {row["sampled"]} sampled page(s) are not approved yet '
                f"({' '.join(row['open'][:6])}{' ...' if len(row['open']) > 6 else ''}); read them in the viewer (`{tool} serve {run.root}`)")
    return None


def paid_calls(run, groups):
    """What the tools' own log says the chapter's agents called: image-model edits and reader (vision) calls."""
    out = {"image": {"calls": 0, "models": set()}, "reader": {"calls": 0, "models": set()}, "unsorted": 0}
    for g in groups:
        try:
            with open(os.path.join(run.gdir(g), "image-calls.jsonl")) as f:
                lines = [json.loads(line) for line in f if line.strip()]
        except (OSError, ValueError):
            out["unsorted"] += int(g.get("paid_calls") or 0)        # the group folder is gone: only the count was kept
            continue
        for c in lines:
            k = out["reader" if isinstance(c, dict) and c.get("kind") else "image"]
            k["calls"] += 1
            if isinstance(c, dict) and c.get("model"):
                k["models"].add(str(c["model"]))
    return out


def provenance(run, ch, groups, sample, row, pages, when):
    """The record that goes into the archive. Only what the run's own files say; no path, no account."""
    cfg, calls = run.cfg, paid_calls(run, groups)
    agents = sorted({str(g.get("agent")) for g in groups if g.get("agent")})
    models = [{"kind": "language-model agent", "names": agents,
               "did": "read each page, wrote the English unless the brief supplied it, and ran the lettering tools"}]
    if calls["image"]["calls"]:
        models.append({"kind": "image model", "names": sorted(calls["image"]["models"]), "calls": calls["image"]["calls"],
                       "did": "redrew lettering that is part of the art, such as sound effects"})
    if calls["reader"]["calls"]:
        models.append({"kind": "vision model", "names": sorted(calls["reader"]["models"]), "calls": calls["reader"]["calls"],
                       "did": "read finished lettering back as a check"})
    if calls["unsorted"]:
        models.append({"kind": "image or vision model", "calls": calls["unsorted"], "did": "paid calls whose log was not kept"})
    models.append({"kind": "inpainting network", "backend": str(cfg["restore"]["backend"]),
                   "did": "was available to the agents for restoring art under erased lettering; which pages used it is not recorded"})
    rec = {"about": "How the pages in this archive were made. Written by the chapter runner when it packed them.",
           "made_with": {"name": "scanlation-toolkit", "version": version()},
           "packed_at": when, "chapter": ch,
           "process": {"mode": cfg["series"]["mode"], "brief": "the operator's own" if cfg["series"]["brief"] else "the toolkit's",
                       "lettering": "typeset by a program from the agent's job file; sound effects, where replaced, composited from image-model output"},
           "models": models,
           "digital_source_type": "http://cv.iptc.org/newscodes/digitalsourcetype/" + SOURCE_TYPE,
           "review": {"pages": row["pages"], "approved_by_a_person": row["approved"], "as_of": when, "required_before_packing": cfg["pack"]["require"],
                      "sample": {"rate": sample["rate"], "seed": sample["seed"], "pages": row["sampled"], "passed": row["passed"],
                                 "had_a_confirmed_defect": row["defect"], "not_checked": row["unchecked"]} if sample else None},
           "rights": {"confirmed_by_the_operator": bool(cfg["pages"]["rights_confirmed"]), "statement": str(cfg["pack"]["rights"]).strip() or None},
           "pages": [{"page": i + 1, "file": os.path.basename(p["final"]), "sha256": p.get("sha256"), "approved": p["approved"], "in_sample": p["sampled"]}
                     for i, p in enumerate(pages)]}
    if str(cfg["pack"]["series"]).strip():
        rec["series"] = str(cfg["pack"]["series"]).strip()
    return rec


def make_cover(run, folder, info):
    """cover.jpg beside the archives: [pack] cover, else the first page of the first packed chapter. A cover.jpg this
    tool did not write is yours and is left alone."""
    from PIL import Image
    dst, rec = os.path.join(folder, "cover.jpg"), info.get("cover") or {}
    if os.path.exists(dst) and sha256(dst) != rec.get("sha256"):
        return
    src = run.path(run.cfg["pack"]["cover"]) if run.cfg["pack"]["cover"] else None
    if not src:
        chapters = sorted((c for c, v in info["chapters"].items() if os.path.dirname(v.get("archive", "")) == os.path.relpath(folder, run.root)), key=nat)
        for ch in chapters[:1]:
            names = sorted((f for f in os.listdir(os.path.join(run.out, ch)) if f.lower().endswith(IMAGES) and not f.startswith(".")), key=nat)
            src = os.path.join(run.out, ch, names[0]) if names else None
    if not src or not os.path.isfile(src):
        return
    key = sha256(src)
    if rec.get("from") == key and os.path.exists(dst):
        return
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)        # a cover is a thumbnail in every reader
        im.save(dst + ".part", "JPEG", quality=90)
    os.replace(dst + ".part", dst)
    info["cover"] = {"from": key, "sha256": sha256(dst), "source": os.path.relpath(src, run.root) if src.startswith(run.root) else "[pack] cover"}


def plan(run, q):
    """Every chapter of the queue and what packing would do with it now.
    -> [{"chapter", "state": "unfinished" | "packed" | "ready" | "held", "why", "archive", "stamp", "key", "sample", "row", "pages"}]"""
    packed = load(os.path.join(run.root, "packed.json"), {}) or {}
    info = load(os.path.join(run.root, "library.json"), {}) or {}
    folder, _ = layout(run)
    if run.cfg["pack"]["require"] not in REQUIRE:
        raise Problem(f'[pack] require is {run.cfg["pack"]["require"]!r}: it must be "none", "sampled" or "approved"')
    st = sampling(run).state(run.root)
    listed = load(os.path.join(run.root, "review", "pages.json"), []) or []
    blank = {"approved": False, "sampled": False}
    out = []
    for ch in sorted({g["chapter"] for g in q}, key=nat):
        gs = [g for g in q if g["chapter"] == ch]
        row = st["chapters"].get(ch) or {"pages": 0, "approved": 0, "sampled": 0, "passed": 0, "defect": 0, "unchecked": 0, "open": []}
        was = (info.get("chapters") or {}).get(ch)
        c = {"chapter": ch, "groups": gs, "sample": st["sample"], "row": row, "key": reviewed(st["sample"], row), "was": was,
             "pages": [{**p, **st["pages"].get(p["id"], blank)} for p in listed if p.get("chapter") == ch],
             "archive": os.path.join(folder, f"{ch}.{run.cfg['pack']['format']}"), "stamp": max([g.get("ended", 0) for g in gs] + [os.path.getmtime(p) for p in [tn.path(run, ch)] if os.path.exists(p)])}
        if any(g["status"] != "done" for g in gs):
            left = sum(g["status"] != "done" for g in gs)
            c.update(state="unfinished", why=f"{left} of its {len(gs)} group(s) are not done")
        elif packed.get(ch) == c["stamp"] and (was is None or was.get("review") == c["key"]):
            c.update(state="packed", why="", archive=os.path.join(run.root, was["archive"]) if was and was.get("archive") else c["archive"])
        elif ch not in packed and was is None:
            c.update(state="ready", why="not packed yet")
        elif packed.get(ch) != c["stamp"]:                          # redone by the runner, or a fix accepted in review
            c.update(state="ready", why="its pages changed since it was packed")
        else:
            c.update(state="ready", why=f'its archive says "{was.get("label")}", which is no longer so')
        wait = held(run, st["sample"], row) if c["state"] == "ready" else None
        if wait:                                                    # an archive already in the library is left as it is
            c.update(state="held", why=wait + ("; the archive in the library is from before " + ("its pages changed" if packed.get(ch) != c["stamp"] else "that")
                                               if ch in packed else ""))
        out.append(c)
    return out


def pack_one(run, c, titles):
    """Pack one chapter, check the archive against the finished pages, and only then give it its name. -> error or None."""
    cfg, ch, out = run.cfg["pack"], c["chapter"], c["archive"]
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    os.makedirs(os.path.dirname(out), exist_ok=True)
    os.makedirs(os.path.join(run.root, "provenance"), exist_ok=True)
    prov = os.path.join(run.root, "provenance", f"{ch}.json")
    dump(provenance(run, ch, c["groups"], c["sample"], c["row"], c["pages"], when), prov)
    row, said = c["row"], REVIEWED[c["key"]].format(rate=(c["sample"] or {}).get("rate"))
    agents = ", ".join(sorted({str(g.get("agent")) for g in c["groups"] if g.get("agent")})) or "not recorded"
    notes = " ".join(x for x in (
        str(cfg["notes"]).strip(),
        f"Lettered with scanlation-toolkit {version()} ({run.cfg['series']['mode']} mode; agent: {agents}). "
        f"When packed on {when[:10]}, a person had approved {row['approved']} of {row['pages']} pages"
        + (f"; of the {row['sampled']} sampled, {row['passed']} passed and {row['defect']} had a confirmed defect" if c["sample"] else "")
        + ". provenance.json in this archive is the full record.") if x)
    date = time.strftime("%Y-%m-%d", time.localtime(c["stamp"])) if cfg["date"] == "finished" else str(cfg["date"]).strip()
    tags = cfg["tags"] if isinstance(cfg["tags"], str) else ", ".join(str(t).strip() for t in cfg["tags"] if str(t).strip())
    meta = {"--series": str(cfg["series"]).strip(), "--title": titles.get(ch), "--language": str(cfg["language"]).strip(), "--tags": tags,
            "--translator": f"{str(cfg['translator']).strip()} ({said})" if str(cfg["translator"]).strip() else "",
            "--summary": str(cfg["summary"]).strip(), "--web": str(cfg["web"]).strip(), "--date": date, "--notes": notes,
            "--count": str(int(cfg["count"])) if int(cfg["count"] or 0) > 0 else ""}
    tool = pack_tool(run)
    new = os.path.join(os.path.dirname(out), f".{ch}.unverified.{cfg['format']}")     # hidden: a reader app must not list it
    stage = tempfile.TemporaryDirectory(prefix="pack-notes-")
    pages = tn.staged(run, ch, os.path.join(stage.name, ch))         # its pages, and its translator's notes after them
    make = [run.python, tool, "make", pages, "--out", new, "--preset", cfg["preset"], "--format", cfg["format"],
            "--manga", "--force", "--provenance", prov, "--source-type", SOURCE_TYPE] + [x for k, v in meta.items() if v for x in (k, v)]
    check = [run.python, tool, "verify", new, "--pages", pages, "--preset", cfg["preset"]]
    try:
        for what, cmd in (("packing", make), ("checking the archive against the finished pages", check)):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            except subprocess.TimeoutExpired:
                return f"{what} took over 30 minutes"
            if r.returncode:
                return f"{what} failed: " + (r.stderr or r.stdout).strip()[-600:]
        os.replace(new, out)
    finally:
        stage.cleanup()
        if os.path.exists(new):
            os.remove(new)
    return None


def pack_ready(run, q, force=False):
    """Pack every finished chapter whose archive is missing or out of date. Called by the runner on every pass."""
    cfg = run.cfg["pack"]
    if not cfg["preset"]:
        return []
    said = run.__dict__.setdefault("_pack_said", {})

    def once(key, text):                                            # the runner passes here every half minute
        if said.get(key) != text:
            said[key] = text
            if text:
                run.say(text)
    try:
        folder, notice = layout(run)
        chapters = plan(run, q)
    except Problem as e:
        once("problem", f"nothing is packed: {e}")
        return []
    once("problem", "")
    once("layout", notice)
    titles = load(os.path.join(run.root, "titles.json"), {}) or {}
    done = []
    for c in chapters:
        ch = c["chapter"]
        once(("held", ch), f"{ch} is finished and not packed: {c['why']}" if c["state"] == "held" else "")
        if c["state"] in ("unfinished", "held") or (c["state"] == "packed" and not force) or (ch, c["stamp"], c["key"]) in run._pack_failed:
            continue
        if c["state"] == "packed" and held(run, c["sample"], c["row"]):       # --force does not pass the gate either
            continue
        try:
            err = pack_one(run, c, titles)
        except Problem as e:
            err = str(e)
        if err:
            run.say("packing", ch, "failed (it is tried again the next time the runner starts):", err)
            run._pack_failed.add((ch, c["stamp"], c["key"]))        # not again every pass
            continue
        packed = load(os.path.join(run.root, "packed.json"), {}) or {}     # read again: the review tool drops entries from it
        packed[ch] = c["stamp"]
        dump(packed, os.path.join(run.root, "packed.json"))
        info = load(os.path.join(run.root, "library.json"), {}) or {}
        label = REVIEWED[c["key"]].format(rate=(c["sample"] or {}).get("rate"))
        info.setdefault("chapters", {})[ch] = {"archive": os.path.relpath(c["archive"], run.root), "stamp": c["stamp"], "review": c["key"], "label": label,
                                               "pages": c["row"]["pages"], "approved": c["row"]["approved"], "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if folder != os.path.join(run.root, "library"):
            try:
                make_cover(run, folder, info)
            except Exception as e:  # noqa: BLE001  (a cover is a nicety: it must not undo a packed chapter)
                run.say("cover.jpg was not written:", repr(e)[:200])
        dump(info, os.path.join(run.root, "library.json"))
        run.say("packed", ch, "->", os.path.relpath(c["archive"], run.root), f"({label}; checked against the finished pages)")
        done.append(ch)
    return done


def status(run):
    q = run.queue()
    if not run.cfg["pack"]["preset"]:
        print('packing is off: set [pack] preset in run.toml (e.g. "lossless")')
        return
    folder, notice = layout(run)
    for c in plan(run, q):
        row = c["row"]
        review = f"{row['approved']} of {row['pages']} pages approved" + (f"; sample {row['sampled'] - len(row['open'])} of {row['sampled']} approved" if c["sample"] else "")
        where = os.path.relpath(c["archive"], run.root) if c["state"] == "packed" else ""
        label = f' label: "{c["was"].get("label")}"' if c["state"] == "packed" and c["was"] else \
            " (packed before labels were recorded: `library.py pack --force` rewrites it)" if c["state"] == "packed" else ""
        print(f"{c['chapter']}: {c['state']}" + (f" ({c['why']})" if c["why"] else "") + (f" {where}" if where else "") + label + f"   [{review}]")
    if notice:
        print("\n" + notice)


def migrate(run, dry=False):
    """Move archives that lie flat in library/ into the series folder. Only on request, never over an existing file."""
    cfg, lib = run.cfg["pack"], os.path.join(run.root, "library")
    series = str(cfg["series"]).strip()
    if not series:
        sys.exit("[pack] series is empty in run.toml: set the series title first; the folder is named after it")
    if cfg["layout"] == "flat":
        sys.exit('[pack] layout = "flat" in run.toml asks for a flat library: remove that line first')
    if run.other_runner():
        sys.exit("a runner is working in this folder and may be packing: wait for it to end, or `touch PAUSE` and wait")
    old, folder = flat_archives(lib), os.path.join(lib, folder_name(series))
    if not old:
        print(f"nothing to move: {lib} holds no archive outside a series folder")
        return
    clash = [f for f in old if os.path.exists(os.path.join(folder, f))]
    if clash:
        sys.exit(f"{os.path.relpath(folder, run.root)}/ already has {', '.join(clash[:5])}: nothing was moved. Remove or rename one copy of each first")
    info = load(os.path.join(run.root, "library.json"), {}) or {}
    for f in old:
        print(("would move " if dry else "moved ") + f"library/{f} -> library/{folder_name(series)}/{f}")
        if not dry:
            os.makedirs(folder, exist_ok=True)
            os.replace(os.path.join(lib, f), os.path.join(folder, f))
            for v in (info.get("chapters") or {}).values():
                if v.get("archive") == os.path.join("library", f):
                    v["archive"] = os.path.relpath(os.path.join(folder, f), run.root)
    if dry:
        print("nothing was moved (--dry-run)")
        return
    dump(info, os.path.join(run.root, "library.json"))
    print(f"{len(old)} archive(s) moved. New chapters are packed into library/{folder_name(series)}/ from now on, and a cover.jpg is made with "
          "the next one. The moved archives keep the labels they were packed with: `library.py pack --force` writes them again.")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, rest = argv[0], argv[1:]
    flags = [x for x in rest if x.startswith("-")]
    rest = [x for x in rest if not x.startswith("-")]
    allowed = {"status": [], "pack": ["--force"], "migrate": ["--dry-run"]}
    if cmd not in allowed:
        sys.exit(f"unknown command {cmd}; see library.py --help")
    if len(rest) > 1 or any(f not in allowed[cmd] for f in flags):
        sys.exit(f"usage: library.py {cmd} [RUN_DIR]" + "".join(f" [{f}]" for f in allowed[cmd]))
    sys.path.insert(0, HERE)
    import run as rig
    run = rig.Run(rest[0] if rest else ".")
    try:
        if cmd == "status":
            return status(run)
        if cmd == "migrate":
            return migrate(run, dry="--dry-run" in flags)
        if not run.cfg["pack"]["preset"]:
            sys.exit('packing is off: set [pack] preset in run.toml (e.g. "lossless")')
        if run.other_runner():
            print("a runner is working in this folder: it packs what is ready on its next pass")
            return
        say = run.say
        run.say = lambda *a: (say(*a), print(*a))                   # the log, and the terminal that asked
        layout(run)
        done = pack_ready(run, run.queue(), force="--force" in flags)
        after = plan(run, run.queue())
        waiting = [c for c in after if c["state"] in ("unfinished", "ready")]
        kept = [c["chapter"] for c in after if c["state"] == "held"]
        print(f"{len(done)} chapter(s) packed" + (f"; {len(kept)} held back by [pack] require = \"{run.cfg['pack']['require']}\" ({' '.join(kept[:8])}{' ...' if len(kept) > 8 else ''}): see above" if kept else "")
              + (f"; {len(waiting)} not packed: " + "; ".join(f"{c['chapter']} ({c['why'] or 'packing failed, see above'})" for c in waiting[:8]) if waiting else ""))
        if any(c["state"] == "ready" for c in waiting):
            sys.exit(1)
    except Problem as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main(sys.argv[1:])
