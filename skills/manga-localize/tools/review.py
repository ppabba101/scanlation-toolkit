#!/usr/bin/env python3
"""Human review of finished pages: notes in, checked fixes out.

A reviewer marks a problem on a region of a finished page (in the browser, or from a terminal). Each note is one
line in an append-only log. The tool, not the reviewer, works out what a note costs: a change of wording, size or
style in typeset lettering is re-set on the spot with no model call; anything else is staged for an agent with a
short brief. Every fix is a candidate that may change pixels only where its note points, and nothing replaces the
finished page until the reviewer accepts it.

  review.py index RUN [PAGE_DIR...]   list the run's finished pages (or loose page folders) and import check findings
  review.py serve RUN                 the viewer, on this machine only (http://127.0.0.1:8770)
  review.py note RUN PAGE [REGION] --kind K [--replace TEXT] [--say WORDS] [--box x0,y0,x1,y1] [--size bigger|smaller] [--style NAME]
  review.py list RUN [--status S] [--page PAGE]
  review.py plan RUN                  what the open notes would cost
  review.py apply RUN [NOTE...]       run the free fixes
  review.py accept RUN NOTE... | --free   a candidate becomes part of the page (--free: every free fix that fits without a warning)
  review.py reject RUN NOTE --say WORDS    not good enough: the words go to an agent with the next attempt
  review.py reopen RUN NOTE [--say WORDS]  try a failed note again, answer an agent's question, or take a note back from a staged job
  review.py drop RUN NOTE...               the note is withdrawn
  review.py revert RUN NOTE                undo the last accepted fix on a page
  review.py confirm|dismiss RUN NOTE...    a finding a check proposed
  review.py sheet RUN [CHAPTER] --out FILE | --read FILE   the chapter's lines as a text file to proofread; read it back and
                                      every line you changed becomes a note (typeset lines are then re-set for free)
  review.py approve RUN PAGE...       the page is done; lapses by itself if the page image changes later
  review.py sample RUN [--rate N [--seed S]]   mark one page in N of every chapter, chosen by the seed, to be read in full;
                                      with no --rate: how many sampled pages passed or had a defect, by chapter and by lane
  review.py rule RUN --en RIGHT [--was WRONG]... [--ja SOURCE] [--section terms]   lock a rendering and find it on every page
  review.py stage RUN [--pages 4]     a folder and brief for an agent, from the notes that need one
  review.py ingest RUN JOB            check what the agent did and turn it into candidates
  review.py fix RUN                   stage, run the run's own agent command there, ingest
  review.py prune RUN                 drop the kept working images of approved pages

RUN is a chapter runner's folder (rig/run.py writes review/pages.json as pages finish) or any folder; with PAGE_DIR
arguments `index` lists page folders made by hand (each with final.png, job.json and inventory.json).
Everything under RUN/review holds page images and their text: keep it as private as the pages.
"""
from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mtlib import who  # noqa: E402
from mtlib import sampling  # noqa: E402
from mtlib.letter import shape_mask  # noqa: E402
from mtlib.judge import review_flags as translation_flags  # noqa: E402
from mtlib.read import review_flags as secondread_flags  # noqa: E402

KINDS = {
    "wording": "the English is wrong or reads badly",
    "term": "a name or term is rendered wrongly (fix it everywhere)",
    "size": "lettering too small or too big",
    "placement": "off-centre, bad line breaks, collides with art",
    "style": "wrong face, weight or outline",
    "japanese-left": "source lettering still on the page, or a line not translated",
    "effect": "a drawn sound effect: wrong word, letters out of order, wrong look",
    "art": "the art was damaged: a white patch, a ghost, a broken outline",
    "other": "anything else",
}
OPEN = ("open", "proposed", "applied", "staged", "needs-info", "failed", "stale")   # still wants someone's attention
FLAG_KINDS = {"effect-order": "effect"}                           # what a check calls a finding -> the reviewer's kinds
SECTIONS = ("characters", "terms", "signs", "effects")
CAST = ("pronoun", "first_person", "speech", "address", "voice", "cast_from")   # a character's typed fields (SERIES.md)


def norm(s):
    return " ".join(str(s or "").split())


def load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"                               # the runner writes some of the same files
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def fingerprint(*parts):
    return hashlib.sha256("|".join(str(x) for x in parts).encode()).hexdigest()[:12]


def hits(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


CJK = re.compile("[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff9f]")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rgb(path):
    with Image.open(path) as im:
        return np.array(im.convert("RGB"))


def save_page(arr, path):
    """Written as grey when the page has no colour in it, so a fix does not triple a black-and-white page's size."""
    grey = (arr[..., 0] == arr[..., 1]).all() and (arr[..., 1] == arr[..., 2]).all()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    (Image.fromarray(arr[..., 0], "L") if grey else Image.fromarray(arr, "RGB")).save(path + ".tmp.png")
    os.replace(path + ".tmp.png", path)


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def is_box(b):
    return isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b) and b[2] > b[0] and b[3] > b[1]


def grow(mask, px):
    if px <= 0:
        return mask
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask.astype(np.uint8), k) > 0


def rect(shape, box, pad=0):
    m = np.zeros(shape, bool)
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    m[max(0, y0 - pad):min(shape[0], y1 + pad), max(0, x0 - pad):min(shape[1], x1 + pad)] = True
    return m


def bbox(mask, pad, shape):
    ys, xs = np.nonzero(mask)
    return [max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad), min(shape[1], int(xs.max()) + 1 + pad), min(shape[0], int(ys.max()) + 1 + pad)]


class Refused(Exception):
    """Something the reviewer asked for cannot be done as asked; the message says why."""


class Review:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.dir = os.path.join(self.root, "review")
        self.log = os.path.join(self.dir, "notes.jsonl")
        self.manifest = os.path.join(self.dir, "pages.json")
        self.lock = threading.RLock()

    # ---- pages
    def pages(self):
        return load(self.manifest, []) or []

    def page(self, pid):
        for p in self.pages():
            if p["id"] == pid:
                return p
        raise Refused(f"no page {pid} in {self.manifest}")

    def at(self, p, key):
        v = p[key]
        return v if os.path.isabs(v) else os.path.join(self.root, v)

    def manifest_lock(self):
        """Held while the page list is read, changed and written: the chapter runner adds pages to the same file."""
        os.makedirs(self.dir, exist_ok=True)
        f = open(os.path.join(self.dir, "pages.lock"), "w")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f                                                    # closing it lets go

    def set_page(self, pid, **changes):
        with self.manifest_lock():
            pages = self.pages()
            for p in pages:
                if p["id"] == pid:
                    p.update(changes)
            dump(pages, self.manifest)

    def index(self, page_dirs):
        """Loose page folders join the list; then every page's check findings become proposed notes (once each)."""
        lock = self.manifest_lock()
        pages = {p["id"]: p for p in self.pages()}
        for d in page_dirs:
            d = os.path.abspath(d)
            final = os.path.join(d, "final.png")
            if not os.path.exists(final):
                raise Refused(f"{d} has no final.png")
            src = next((os.path.join(d, n) for n in ("source.png", "source.jpg") if os.path.exists(os.path.join(d, n))), None)
            chapter, stem = os.path.basename(os.path.dirname(d)) or "pages", os.path.basename(d)
            pages[f"{chapter}/{stem}"] = {"id": f"{chapter}/{stem}", "chapter": chapter, "stem": stem, "dir": d, "final": final,
                                          "source": src, "sha256": sha256(final), "flags": []}
        if page_dirs:
            dump(list(pages.values()), self.manifest)
        lock.close()
        seen = {n.get("key") for n in self.notes().values()}
        new = 0
        regs_of = {pid: self.regions(p) for pid, p in pages.items()}
        text = self.text_findings(regs_of)
        for p in pages.values():
            regs = regs_of[p["id"]]
            flags = [f for f in p.get("flags") or [] if isinstance(f, dict)]
            flags += [{"kind": "wording", "by": "text", "region": rid, "say": "Japanese characters in the English"}
                      for rid, r in regs.items() if r.get("typeset") and CJK.search(r.get("en") or "")]
            flags += text.get(p["id"], [])
            flags += translation_flags(os.path.join(self.at(p, "dir"), "work", "translation-check.json"), regs)   # `mt secondread --translation`
            if p.get("dir"):                                        # `mt secondread`: lettering the inventory lacks, or still in Japanese
                flags += secondread_flags(self.at(p, "dir"), regs)
            # what `mt lint --json work/lint.json` left in the page folder; a finding on a line reworded since is out of date
            lint = load(os.path.join(self.at(p, "dir"), "work", "lint.json")) if p.get("dir") else None
            flags += [f for f in (lint.get("flags") or [] if isinstance(lint, dict) else []) if isinstance(f, dict)
                      and ("en" not in f or norm(f["en"]) == norm((regs.get(f.get("region") or "") or {}).get("en")))]
            for f in flags:
                reg = regs.get(f.get("region") or "")
                box = f.get("box") if is_box(f.get("box")) else (reg or {}).get("box")
                whole = not is_box(box)
                if whole:                                           # a finding about the page as a whole
                    try:
                        with Image.open(self.at(p, "final")) as im:
                            box = [0, 0, im.size[0], im.size[1]]
                    except OSError:
                        continue
                # A dismissal belongs to the finding as it was made: the same finding on a line that has since been
                # reworded is a new finding and is asked about again.
                fp = fingerprint((reg or {}).get("en"), (reg or {}).get("box")) if reg else ""
                key = "|".join(str(x) for x in (p["id"], f.get("by"), f.get("region"), f.get("kind"), f.get("say"), fp))
                if f.get("each_box") and not whole:                 # several findings that say the same of different places
                    key += "|" + ",".join(str(int(v)) for v in box)
                if key in seen:
                    continue
                seen.add(key)
                kind = FLAG_KINDS.get(f.get("kind"), f.get("kind"))
                self.add({"ev": "note", "page": p["id"], "region": f.get("region") if reg else None, "box": [int(v) for v in box],
                          "kind": kind if kind in KINDS else "other", "say": norm(f.get("say")), "by": "check:" + str(f.get("by")),
                          "status": "proposed", "key": key, **({"whole_page": True} if whole else {}),
                          **({"replace": f["replace"], "en_was": reg.get("en") or ""} if f.get("replace") and reg and reg.get("typeset") else {})})
                new += 1
        return len(pages), new

    def text_findings(self, regs_of):
        """Findings that need no model and no picture, only every page's lines side by side: {page id: [finding]}.
        A rendering the glossary rules out; a line that IS a glossary entry and is not given its rendering; the same
        Japanese given different English in different places. Each is only a question for the reviewer, and on a
        typeset line it carries the wording that would settle it, so confirming it costs nothing."""
        out = {}
        squeeze = lambda s: re.sub(r"\s+", "", str(s or ""))                              # noqa: E731
        plain = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()        # noqa: E731
        has = lambda en, w: bool(plain(w)) and re.search(r"(?<![a-z0-9])" + re.escape(plain(w)) + r"(?![a-z0-9])", plain(en))  # noqa: E731
        cased = lambda new, old: norm(new).upper() if old.isupper() else norm(new)        # noqa: E731
        swept = {(n["page"], n.get("region")) for n in self.notes().values()
                 if str(n.get("by")).startswith("sweep:") and (n["status"] in OPEN or n["status"] == "dismissed")}

        def flag(pid, rid, r, by, say, new=None, kind=None):
            if (pid, rid) not in swept:                             # a rule's own sweep already asked about this line
                out.setdefault(pid, []).append({"kind": kind or (("term" if by == "glossary" else "wording") if r.get("typeset") else "effect"),
                                                "by": by, "region": rid, "say": say, "replace": new})

        gl = load(self.glossary_path()) or {}
        entries = [x for k in SECTIONS for x in (gl.get(k) if isinstance(gl.get(k), list) else []) if isinstance(x, dict) and norm(x.get("en"))]
        ruled = {squeeze(x.get("ja")) for x in entries} - {""}
        same = {}
        for pid, regs in regs_of.items():
            for rid, r in regs.items():
                en, ja = norm(r.get("en")), squeeze(r.get("ja"))
                if not en:
                    continue
                for x in entries:
                    want, good = norm(x["en"]), [x["en"]] + [v for v in x.get("variants") or [] if isinstance(v, str)]
                    bad = [w for w in x.get("was") or [] if isinstance(w, str) and plain(w)] if x.get("locked") else []
                    hit = next((w for w in bad if has(en, w)), None)
                    if hit and not any(has(en, g) for g in good):
                        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(norm(hit)) + r"(?![A-Za-z0-9])", re.I)
                        new = pat.sub(lambda m: want.upper() if m.group(0).isupper() else want, en)
                        flag(pid, rid, r, "glossary", f'the glossary rules out "{norm(hit)}": it is {want}', new if new != en else None)
                    elif ja and ja == squeeze(x.get("ja")) and not any(has(en, g) for g in good):
                        flag(pid, rid, r, "glossary", f"the glossary has {x.get('ja')} as {want}", cased(want, en))
                core = re.sub(r"[\W_ー〜～]+", "", ja)
                if ja not in ruled and len(core) >= (6 if r.get("typeset") else 2):       # short spoken lines vary by context
                    same.setdefault(core, []).append((pid, rid, r))
        for core, rows in same.items():
            said = {}
            for pid, rid, r in rows:
                said.setdefault(plain(r.get("en")), []).append((pid, rid, r))
            if len(said) < 2:
                continue
            usual = max(said.values(), key=len)                     # the commonest rendering; the earliest of equals
            first = usual[0]
            for rows2 in said.values():
                for pid, rid, r in rows2 if rows2 is not usual else []:
                    flag(pid, rid, r, "consistency", f'the same Japanese reads "{norm(first[2].get("en"))}" elsewhere (first on {first[0]} {first[1]})',
                         cased(first[2].get("en"), norm(r.get("en"))))
        worded = {(n["page"], n.get("region")) for n in self.notes().values() if n["status"] == "accepted" and n.get("replace")}
        for pid, rid, say in who.questions(regs_of, gl.get("characters")):   # an `unclear` speaker, hearer or subject; a pronoun against the cast sheet
            if (pid, rid) not in worded:                            # (a line a person has since worded is settled)
                flag(pid, rid, regs_of[pid][rid], "who", say, kind="wording")
        return out

    def sheets(self, p):
        """The style sheets this page's styles come from, in the order they count: beside the job, one folder up,
        the review root. Every re-letter passes them to `letter --styles`, so it sets with the styles offered here."""
        d = self.at(p, "dir")
        paths = (os.path.join(d, "styles.json"), os.path.join(os.path.dirname(d), "styles.json"), os.path.join(self.root, "styles.json"))
        return [x for x in dict.fromkeys(os.path.abspath(x) for x in paths) if isinstance(load(x), dict)]

    def styles(self, p):
        """The style sheet the typesetter will use for this page, found where it looks: {name: settings}."""
        d = self.at(p, "dir")
        out = dict((load(os.path.join(d, "job.json")) or {}).get("styles") or {})
        for path in self.sheets(p):
            sheet = load(path)
            for k, v in (sheet.get("styles") or sheet).items():
                if isinstance(v, dict) and not k.startswith("_"):
                    out.setdefault(k, v)
        return out

    def regions(self, p):
        """Every region of a page a note can point at: {id: {box, kind, ja, en, typeset, style, size, parts}}.
        Inventories are written by agents and differ in shape, so any object with an id and a box counts."""
        d = self.at(p, "dir")
        out = {}
        for e in walk(load(os.path.join(d, "inventory.json"))):
            if isinstance(e.get("id"), str) and is_box(e.get("box")):
                out[e["id"]] = {"id": e["id"], "box": [int(v) for v in e["box"]], "kind": str(e.get("kind") or e.get("type") or ""),
                                "ja": e.get("ja") or "", "en": e.get("text") or e.get("en") or e.get("english") or "", "typeset": False,
                                **{k: norm(e[k]) for k in who.WHO if isinstance(e.get(k), str) and norm(e[k])},
                                "parts": [[int(v) for v in x["box"]] for x in e.get("parts") or [] if isinstance(x, dict) and is_box(x.get("box"))]}
        rep = {r.get("id"): r for r in (load(os.path.join(d, "final.png.letter.json")) or {}).get("regions", []) if isinstance(r, dict)}
        for r in (load(os.path.join(d, "job.json")) or {}).get("regions", []):
            if not isinstance(r, dict) or "id" not in r or r.get("drawn"):
                continue
            o = out.setdefault(r["id"], {"id": r["id"], "kind": str(r.get("kind") or ""), "ja": "", "parts": []})
            if "box" not in o:
                b = (r.get("shape") or {}).get("box") or (rep.get(r["id"]) or {}).get("ink_bbox")
                if not is_box(b) and (r.get("shape") or {}).get("mask"):
                    try:
                        with Image.open(os.path.join(d, r["shape"]["mask"])) as im:
                            b = im.convert("L").point(lambda v: 255 if v > 127 else 0).getbbox()
                    except OSError:
                        b = None
                if not is_box(b):
                    out.pop(r["id"])
                    continue
                o["box"] = [int(v) for v in b]
            o.update(en=r.get("text") or "", ja=r.get("ja") or o.get("ja") or "", typeset=True, style=r.get("style") or "",
                     size=(rep.get(r["id"]) or {}).get("size"))
        return out

    # ---- the log
    def events(self):
        try:
            with open(self.log) as f:
                return [json.loads(line) for line in f if line.strip()]
        except OSError:
            return []

    def add(self, ev):
        """Append one event. Ids are given here, under a file lock, so the viewer and a terminal can both write."""
        os.makedirs(self.dir, exist_ok=True)
        with self.lock, open(self.log, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            if ev["ev"] in ("note", "rule") and "id" not in ev:
                n = sum(1 for line in f if f'"ev": "{ev["ev"]}"' in line)
                ev["id"] = ("n" if ev["ev"] == "note" else "r") + str(n + 1)
            ev.setdefault("at", time.strftime("%Y-%m-%dT%H:%M:%S"))
            f.seek(0, 2)
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev

    def notes(self):
        """The log folded: {note id: note with its current status, round, lane override, evidence and history}."""
        notes = {}
        for e in self.events():
            if e["ev"] == "note":
                notes[e["id"]] = {**e, "status": e.get("status") or "open", "round": 1, "history": []}
            elif e["ev"] == "status" and e.get("id") in notes:
                n = notes[e["id"]]
                n["history"].append({k: e[k] for k in ("to", "by", "at", "say") if e.get(k)})
                n["status"] = e["to"]
                for k in ("lane", "evidence", "job", "candidate"):
                    if k in e:
                        n[k] = e[k]
                if e.get("round"):
                    n["round"] += 1
        return notes

    def note(self, nid):
        n = self.notes().get(nid)
        if not n:
            raise Refused(f"no note {nid}")
        return n

    def verdicts(self):
        v = {}
        for e in self.events():
            if e["ev"] == "verdict":
                v[e["page"]] = e
        return v

    def approved(self, p, verdicts=None):
        v = (verdicts or self.verdicts()).get(p["id"])
        return bool(v and v.get("verdict") == "approved" and v.get("sha256") == p.get("sha256"))

    def status(self, nid, to, by="reviewer", **more):
        return self.add({"ev": "status", "id": nid, "to": to, "by": by, **{k: v for k, v in more.items() if v is not None}})

    # ---- notes
    def new_note(self, pid, kind, region=None, box=None, say="", replace=None, size=None, style=None, by="reviewer"):
        if kind not in KINDS:
            raise Refused(f"kind must be one of: {', '.join(KINDS)}")
        p = self.page(pid)
        reg = self.regions(p).get(region) if region else None
        if region and not reg:
            raise Refused(f"page {pid} has no region {region}")
        if not reg and not is_box(box):
            raise Refused("a note needs a region id or a box (x0,y0,x1,y1 in page pixels)")
        ev = {"ev": "note", "page": pid, "sha256": p.get("sha256"), "region": region, "box": [int(v) for v in (box or reg["box"])],
              "kind": kind, "say": norm(say), "by": by}
        if replace is not None and norm(replace):
            ev["replace"] = "\n".join(norm(line) for line in str(replace).splitlines() if norm(line))
        if reg:
            ev["en_was"] = reg.get("en") or ""
        if size:
            ev["size"] = size
        if style:
            ev["style"] = style
        return self.add(ev)

    def lane(self, n, reg):
        """What a note costs. `free` = the typesetter alone, in seconds; `agent` = staged for an agent, which may make
        paid calls. A free fix that turned out not to be possible carries its own override."""
        if n.get("lane"):
            return n["lane"]
        if reg and reg.get("typeset"):
            if n["kind"] in ("wording", "term") and n.get("replace"):
                return "free"
            if n["kind"] == "size" and n.get("size") in ("bigger", "smaller") and reg.get("size"):
                return "free"
            if n["kind"] == "style" and n.get("style"):
                return "free"
        return "agent"

    # ---- the free lane
    def cand_dir(self, nid):
        return os.path.join(self.dir, "candidates", nid)

    def apply(self, nid):
        """Re-set one typeset region from its job entry, with no model call. Returns the note's new status."""
        n = self.note(nid)
        if n["status"] not in ("open", "failed"):
            raise Refused(f"{nid} is {n['status']}, not open" + ("; `review.py reopen` it first" if n["status"] in ("stale", "needs-info", "staged") else ""))
        p = self.page(n["page"])
        d, final = self.at(p, "dir"), self.at(p, "final")
        job = load(os.path.join(d, "job.json")) or {}
        r = next((x for x in job.get("regions", []) if x.get("id") == n.get("region")), None)
        reg = self.regions(p).get(n.get("region") or "")
        if not r or self.lane(n, reg) != "free":
            raise Refused(f"{nid} is not a free fix; it goes to an agent (`review.py stage`)")
        if n["kind"] in ("wording", "term") and norm(r.get("text")) != norm(n.get("en_was")):
            self.status(nid, "stale", by="apply", say="the line has changed since the note was written")
            return "stale"
        if r.get("like"):                                           # set like its source lettering: the typesetter measures the source again
            sp = os.path.join(d, str(job.get("source") or "source.png"))
            if not os.path.exists(sp):
                orig = self.at(p, "source") if p.get("source") else None
                self.status(nid, "failed", by="apply", say=f"the page's source is not at {sp}, and this line is set like its source lettering, "
                            "which the typesetter measures there: put the source page back at that path"
                            + (f" (a PNG copy of {orig})" if orig and os.path.exists(orig) and os.path.realpath(orig) != os.path.realpath(sp) else "")
                            + " and apply the note again")
                return "failed"
        cur = rgb(final)
        hw = cur.shape[:2]
        lt = load(os.path.join(d, "final.png.letter.json")) or {}
        rep = next((x for x in lt.get("regions", []) if isinstance(x, dict) and x.get("id") == r["id"]), {})
        ink = rect(hw, rep["ink_bbox"], 2) if is_box(rep.get("ink_bbox")) else None
        foot = shape_mask(r["shape"], hw, d) if r.get("shape") else np.zeros(hw, bool)
        if ink is not None:
            foot |= ink
        if not foot.any():
            foot = rect(hw, n["box"])
        area = grow(foot, 3)
        under = lt.get("image")
        if under and not os.path.exists(under):                     # the run folder was moved since the page was lettered
            under = os.path.join(d, os.path.basename(under))
        fb = bbox(area, 0, hw)
        plate_ok = under and os.path.exists(under) and not any(is_box(b) and hits(b, fb) for b in lt.get("no_plate") or [])
        pre = cur.copy()
        if plate_ok and rgb(under).shape == cur.shape:
            pre[area] = rgb(under)[area]                            # the page as it was before lettering, under this region only
        else:
            # No plate to go back to. The one case that is still safe: a plain white balloon holding nothing but its
            # lettering. Where the typesetter recorded the lettering's box, anything dark outside it is art; where it
            # did not, dark that reaches the edge of the region is (a line crossing it, the balloon's own outline).
            darkest = cur.min(axis=2)
            v = darkest[foot]
            light = v >= 235
            plain = ((v >= 235) | (v <= 110)).mean() >= 0.97 and light.mean() >= 0.5
            if plain and ink is not None:
                wipe = foot & grow(ink, 3)
                plain = not ((darkest <= 110) & foot & ~wipe).any()
            elif plain:
                wipe = foot
                rim = foot & ~(cv2.erode(foot.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0)
                plain = not ((darkest <= 110) & rim).any()
            if not plain:
                return self.escalate(nid, "no cleaned plate was kept under this region and it is not a plain white balloon holding nothing but its lettering")
            area = foot
            pre[wipe] = np.median(cur[foot][light], axis=0).astype(np.uint8)   # the balloon's own paper tone
        new = copy.deepcopy(job)
        nr = next(x for x in new["regions"] if x.get("id") == r["id"])
        size_was = rep.get("size")
        placed = "shape" not in nr and "size" in nr                 # set at a stated size and centre, not fitted to a shape
        if n["kind"] in ("wording", "term"):
            lines = n["replace"].split("\n")
            nr["text"] = " ".join(lines)
            for k in ("lines", "text_short") + (() if placed else ("size",)):   # they were chosen for the old words
                nr.pop(k, None)
            if len(lines) > 1:
                nr["lines"] = lines
        elif n["kind"] == "size":
            f = 1.15 if n["size"] == "bigger" else 0.87
            if placed:
                nr["size"] = round(float(nr["size"]) * f, 1)
            else:
                nr.pop("size", None)
                nr["max_size"] = round(float(size_was) * f, 1)
                nr["min_size"] = round(float(size_was) * (1.05 if n["size"] == "bigger" else 0.78), 1)
        elif n["kind"] == "style":
            st = self.styles(p).get(n["style"])
            if st is None:
                raise Refused(f"the style sheet has no style {n['style']!r}")
            nr["style"] = n["style"]
            for k in st:                                            # the region's own settings would override the style's
                if k not in ("when", "note", "example"):
                    nr.pop(k, None)
        cd = self.cand_dir(nid)
        shutil.rmtree(cd, ignore_errors=True)
        os.makedirs(cd)
        tmp_job = os.path.join(d, f"job.review-{nid}.json")         # beside job.json: mask and style-sheet paths are relative to it
        dump(new, tmp_job)
        save_page(pre, os.path.join(cd, "pre.png"))
        try:
            run = subprocess.run([sys.executable, os.path.join(HERE, "mt.py"), "letter", os.path.join(cd, "pre.png"), "--job", tmp_job,
                                  "--only", r["id"], "--out", os.path.join(cd, "candidate.png"), "--report", os.path.join(cd, "report.json")]
                                 + [x for path in self.sheets(p) for x in ("--styles", path)],
                                 capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            self.status(nid, "failed", by="apply", say="the typesetter took over two minutes on this line: it is far too long for the region")
            return "failed"
        finally:
            shutil.move(tmp_job, os.path.join(cd, "job.json"))
        got = next((x for x in load(os.path.join(cd, "report.json"), []) if x.get("id") == r["id"]), {})
        if run.returncode or got.get("status") != "set":
            why = "it does not fit at a readable size: shorten the line or break it differently" if got.get("status") == "overflow" else (run.stdout + run.stderr).strip()[-300:]
            self.status(nid, "failed", by="apply", say=why, evidence={"size_was": size_was})
            return "failed"
        cand = rgb(os.path.join(cd, "candidate.png"))
        changed = (cand != cur).any(axis=2)
        outside = int((changed & ~area).sum())
        ev = {"size_was": size_was, "size": got.get("size"), "lines": got.get("lines"), "changed_px": int(changed.sum()), "outside_px": outside}
        if outside:
            self.status(nid, "failed", by="apply", say=f"the fix changed {outside} px outside its region and was not kept", evidence=ev)
            return "failed"
        if not changed.any():
            say = "nothing changed: it is already as large as fits; shorten the line" if n["kind"] == "size" else "nothing changed"
            self.status(nid, "failed", by="apply", say=say, evidence=ev)
            return "failed"
        self.candidate(cd, cur, cand, changed, sha256(final))
        if size_was and got.get("size") and float(got["size"]) < 0.75 * float(size_was):
            ev["warn"] = "fits only much smaller"
        self.status(nid, "applied", by="apply", evidence=ev)
        return "applied"

    def candidate(self, cd, cur, cand, mine, sha):
        """What judging and accepting a fix need: exactly the pixels it changes, a before and an after crop around them,
        and where that crop sits, so a later accept can tell whether the same spot has changed in the meantime."""
        Image.fromarray(mine.astype(np.uint8) * 255).save(os.path.join(cd, "area.png"))
        x0, y0, x1, y1 = bbox(mine, 40, mine.shape)
        Image.fromarray(cur[y0:y1, x0:x1]).save(os.path.join(cd, "before.png"))
        Image.fromarray(cand[y0:y1, x0:x1]).save(os.path.join(cd, "after.png"))
        dump({"crop": [x0, y0, x1, y1], "page_sha256": sha}, os.path.join(cd, "at.json"))

    def escalate(self, nid, why):
        self.status(nid, "open", by="apply", lane="agent", say="needs an agent: " + why)
        return "open"

    # ---- judging a candidate
    def version_dir(self, p, sha):
        return os.path.join(self.dir, "versions", re.sub(r"[^\w.-]+", "-", p["id"]), sha[:12])

    def repack_later(self, p):
        """A chapter archive made before this change is out of date: the runner packs the chapter again."""
        path = os.path.join(self.root, "packed.json")
        packed = load(path)
        if isinstance(packed, dict) and packed.pop(p.get("chapter"), None) is not None:
            dump(packed, path)

    def accept(self, nid):
        n = self.note(nid)
        if n["status"] != "applied":
            raise Refused(f"{nid} is {n['status']}; only an applied fix can be accepted")
        p = self.page(n["page"])
        d, final, cd = self.at(p, "dir"), self.at(p, "final"), self.cand_dir(nid)
        cur, cand = rgb(final), rgb(os.path.join(cd, "candidate.png"))
        with Image.open(os.path.join(cd, "area.png")) as im:
            mine = np.array(im.convert("L")) > 127
        at, was = load(os.path.join(cd, "at.json")) or {}, sha256(final)
        if at.get("page_sha256") != was and is_box(at.get("crop")):  # the page has changed since this fix was made
            x0, y0, x1, y1 = at["crop"]
            if cur.shape != cand.shape or ((cur[y0:y1, x0:x1] != rgb(os.path.join(cd, "before.png"))).any(axis=2) & mine[y0:y1, x0:x1]).any():
                shutil.rmtree(cd, ignore_errors=True)
                self.status(nid, "stale", by="accept", say="another accepted fix changed the same spot after this one was made; reopen it to make it again")
                return "stale"
        keep = self.version_dir(p, was)                             # everything that was the page stays, for going back
        os.makedirs(keep, exist_ok=True)
        shutil.copy2(final, os.path.join(keep, "final.png"))
        for name in ("job.json", "inventory.json", "final.png.letter.json"):
            if os.path.exists(os.path.join(d, name)):
                shutil.copy2(os.path.join(d, name), os.path.join(keep, name))
        cur[mine] = cand[mine]                                      # only the pixels this fix changed: other fixes on the page still apply
        save_page(cur, final)
        e = n.get("evidence") or {}
        job_path = os.path.join(d, "job.json")
        job, fixed = load(job_path) or {}, load(os.path.join(cd, "job.json")) or {}
        ids = [n["region"]] if n.get("region") else []
        ids += [i for i in e.get("regions") or [] if i not in ids]
        for rid in ids:
            src = next((x for x in fixed.get("regions", []) if x.get("id") == rid), None)
            if not src:
                continue
            for i, x in enumerate(job.setdefault("regions", [])):
                if x.get("id") == rid:
                    job["regions"][i] = src
                    break
            else:
                job["regions"].append(src)
            inv_path = os.path.join(d, "inventory.json")
            inv = load(inv_path)
            for x in walk(inv):
                if x.get("id") == rid:
                    for k in ("text", "en", "english"):
                        if k in x and isinstance(x[k], str):
                            x[k] = src.get("text", x[k])
            if inv is not None:
                dump(inv, inv_path)
        if ids:
            dump(job, job_path)
        lt_path = os.path.join(d, "final.png.letter.json")
        lt, got = load(lt_path), load(os.path.join(cd, "report.json"), [])
        if isinstance(lt, dict):
            if isinstance(got, list):
                new = {x.get("id"): x for x in got if isinstance(x, dict) and x.get("status") == "set"}
                lt["regions"] = [new.get(x.get("id"), x) for x in lt.get("regions", [])]
            for sh in (load(os.path.join(cd, "candidate.png.letter.json")) or {}).get("style_sheets") or []:
                if sh not in lt.setdefault("style_sheets", []):     # the sheet this region was set with is the page's too
                    lt["style_sheets"].append(sh)
            if e.get("by_agent"):
                # The agent may have erased or redrawn under lettering; the kept plate no longer shows what is under
                # this spot, so a later free fix here must not put the old plate back.
                lt.setdefault("no_plate", []).append(bbox(mine, 0, mine.shape))
            dump(lt, lt_path)
        if e.get("by_agent") and e.get("folder") and os.path.isdir(e["folder"]):
            for sub in ("masks", "model"):                          # what the agent's job entries point at
                if os.path.isdir(os.path.join(e["folder"], sub)):
                    shutil.copytree(os.path.join(e["folder"], sub), os.path.join(d, sub), dirs_exist_ok=True)
        now = sha256(final)
        self.set_page(p["id"], sha256=now)                          # an approval given to the old image no longer counts
        self.repack_later(p)
        self.status(nid, "accepted", evidence={**e, "before": was, "after": now})
        return "accepted"

    def accept_free(self, pid=None):
        """Every fix the typesetter made that fits without a warning: the ones a reviewer accepts without looking twice."""
        done = []
        for n in self.notes().values():
            e = n.get("evidence") or {}
            if n["status"] == "applied" and not e.get("by_agent") and not e.get("warn") and (pid is None or n["page"] == pid):
                if self.accept(n["id"]) == "accepted":
                    done.append(n["id"])
        return done

    def revert(self, nid):
        """Undo an accepted fix. Only the last change to a page can be undone, so undo them newest first."""
        n = self.note(nid)
        e = n.get("evidence") or {}
        if n["status"] != "accepted" or not e.get("before"):
            raise Refused(f"{nid} is {n['status']}; only an accepted fix can be reverted")
        p = self.page(n["page"])
        d, final = self.at(p, "dir"), self.at(p, "final")
        keep = self.version_dir(p, e["before"])
        if sha256(final) != e.get("after") or not os.path.exists(os.path.join(keep, "final.png")):
            later = [x["id"] for x in self.notes().values() if x["page"] == n["page"] and x["status"] == "accepted"
                     and (x.get("evidence") or {}).get("before") == e.get("after")]
            raise Refused(f"the page has changed since {nid} was accepted" + (f": revert {', '.join(later)} first" if later else ""))
        shutil.copy2(os.path.join(keep, "final.png"), final)
        for name in ("job.json", "inventory.json", "final.png.letter.json"):
            if os.path.exists(os.path.join(keep, name)):
                shutil.copy2(os.path.join(keep, name), os.path.join(d, name))
        self.set_page(p["id"], sha256=sha256(final))
        self.repack_later(p)
        self.status(nid, "wontfix", say="accepted, then reverted")
        return "wontfix"

    def reject(self, nid, say):
        """The fix is not good enough. The reviewer's words need a reader, so the next attempt is an agent's; to
        simply type a different line, write a new note on the region instead."""
        n = self.note(nid)
        if n["status"] != "applied":
            raise Refused(f"{nid} is {n['status']}; there is no fix to reject (`reopen` or `drop` it)")
        shutil.rmtree(self.cand_dir(nid), ignore_errors=True)
        self.status(nid, "open", say=norm(say) or "rejected", round=True, lane="agent")
        return "open"

    def reopen(self, nid, say=""):
        """A note that failed, went stale, came back with a question, was dropped, or sits in a staged job that will
        not be run, is open again. `say` is the reviewer's answer or extra words; the next attempt sees them."""
        n = self.note(nid)
        if n["status"] in ("open", "applied", "accepted", "proposed"):
            raise Refused(f"{nid} is {n['status']}; nothing to reopen")
        shutil.rmtree(self.cand_dir(nid), ignore_errors=True)
        self.status(nid, "open", say=norm(say) or None, round=True)
        return "open"

    def drop(self, nid, say=""):
        n = self.note(nid)
        if n["status"] not in OPEN:
            raise Refused(f"{nid} is already settled ({n['status']})")
        shutil.rmtree(self.cand_dir(nid), ignore_errors=True)
        self.status(nid, "dismissed" if n["status"] == "proposed" else "wontfix", say=norm(say) or None)
        return "dropped"

    # ---- a chapter's lines as a text file
    def sheet(self, chapter=None):
        out = ["# Proofreading sheet. Change the English under a region, then: review.py sheet RUN --read THIS_FILE",
               "# Every line you changed becomes a note; typeset lines are then re-set with no model call.",
               "# Leave the lines starting with ## and [ as they are. A line break inside the English forces that break.", ""]
        for p in self.pages():
            if chapter and p["chapter"] != chapter:
                continue
            regs = [r for r in self.regions(p).values() if r.get("en") or r.get("ja")]
            if not regs:
                continue
            out += [f"## {p['id']}", ""]
            for r in regs:
                out += [f"[{r['id']}]{'' if r['typeset'] else ' (drawn: a change goes to an agent)'} {norm(r.get('ja'))}".rstrip(), norm(r.get("en")), ""]
        return "\n".join(out)

    def read_sheet(self, text):
        blocks, page, cur_block = [], None, None
        for i, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\[([^\]]+)\]", line)
            if line.startswith("## "):
                page, cur_block = line[3:].strip(), None
                self.page(page)                                     # an unknown page stops the whole read before anything is filed
            elif line.startswith("#"):
                continue
            elif m:
                if not page:
                    raise Refused(f"line {i}: a region before any '## page' line")
                cur_block = {"page": page, "region": m.group(1), "lines": [], "at": i}
                blocks.append(cur_block)
            elif cur_block is not None and norm(line):
                cur_block["lines"].append(norm(line))
        have = {(n["page"], n.get("region"), n.get("replace") or n.get("say")) for n in self.notes().values()}
        made, skipped, regs = [], [], {}
        for b in blocks:
            if b["page"] not in regs:
                regs[b["page"]] = self.regions(self.page(b["page"]))
            reg, new = regs[b["page"]].get(b["region"]), "\n".join(b["lines"])
            if not reg:
                skipped.append(f"line {b['at']}: page {b['page']} has no region {b['region']}")
            elif not new:
                if reg.get("en"):
                    skipped.append(f"line {b['at']}: {b['page']} {b['region']} was left empty (to remove a line, write a note)")
            elif norm(new) != norm(reg.get("en")) or "\n" in new:
                want = new if reg["typeset"] else f"should read {norm(new)}"
                if (b["page"], b["region"], want) in have:
                    continue
                n = self.new_note(b["page"], "wording" if reg["typeset"] else "effect", b["region"], by="sheet",
                                  **({"replace": new} if reg["typeset"] else {"say": want}))
                made.append(n["id"])
        return made, skipped

    def approve(self, pid, undo=False):
        p = self.page(pid)
        left = [n["id"] for n in self.notes().values() if n["page"] == pid and n["status"] in OPEN]
        if left and not undo:
            raise Refused(f"{pid} still has notes to settle: {', '.join(left)}")
        self.add({"ev": "verdict", "page": pid, "sha256": p.get("sha256"), "verdict": "unapproved" if undo else "approved", "by": "reviewer"})

    # ---- a rendering fixed for the whole series
    def glossary_path(self):
        try:
            import tomllib
            with open(os.path.join(self.root, "run.toml"), "rb") as f:
                g = (tomllib.load(f).get("series") or {}).get("glossary") or "glossary.json"
        except (OSError, ValueError):
            g = "glossary.json"
        g = os.path.expanduser(g)
        return g if os.path.isabs(g) else os.path.join(self.root, g)

    def rule(self, en, was=(), ja="", section="terms", origin=None):
        """Lock a rendering in the series glossary and file a note on every page that has it otherwise."""
        if section not in SECTIONS:
            raise Refused(f"section must be one of: {', '.join(SECTIONS)}")
        was = [w for w in (norm(w) for w in was) if w and w.lower() != norm(en).lower()]
        ja_key = re.sub(r"\s+", "", ja or "")
        if not was and not ja_key:
            raise Refused("a rule needs the wrong rendering (--was) or the source text (--ja)")
        gp = self.glossary_path()
        os.makedirs(os.path.dirname(gp), exist_ok=True)
        lock = open(gp + ".lock", "w")                              # the chapter runner adds agents' proposals to the same file
        fcntl.flock(lock, fcntl.LOCK_EX)
        gl = load(gp) or {k: [] for k in SECTIONS}
        entry = {"ja": ja or "", "en": norm(en), "was": was, "locked": True, "by": "reviewer"}
        jak = lambda x: re.sub(r"\s+", "", x.get("ja") or "")     # noqa: E731
        # An entry that already reads --en is this name too (the same rule again, or another wrong rendering of it),
        # unless it is written with other Japanese: two people may share an English name.
        same = [x for x in gl.setdefault(section, []) if isinstance(x, dict) and norm(x.get("en")).lower() == norm(en).lower()
                and not (ja_key and jak(x) and jak(x) != ja_key)]
        if not ja_key and len({jak(x) for x in same if jak(x)}) > 1:
            lock.close()
            raise Refused(f"{len(same)} entries in {section} read {norm(en)!r} with different Japanese: give --ja to say which one this rule is for")
        rows = [x for x in gl[section] if not (isinstance(x, dict) and ((ja_key and jak(x) == ja_key) or any(x is y for y in same)
                                                                       or norm(x.get("en")).lower() in [w.lower() for w in was]))]
        # The entry this one replaces is the same name or term, renamed: what the rule did not state stays as it was
        # (its Japanese when --ja was not given, its note, a character's cast sheet, where it came from).
        gone = [x for x in gl[section] if not any(x is r for r in rows)]
        for x in gone:
            entry.update({k: v for k, v in x.items() if k not in ("was", "variants") and v not in (None, "", [], {}) and not entry.get(k)})
        # Renderings ruled out before stay ruled out, and a spelling that was allowed stays allowed unless this rule
        # or an earlier one rules it out.
        low = lambda w: norm(w).lower()                             # noqa: E731

        def words(key, more, barred):
            got = []
            for w in [w for x in gone for w in x.get(key) or []] + more:
                if isinstance(w, str) and norm(w) and low(w) not in barred and low(w) not in [low(g) for g in got]:
                    got.append(w)
            return got
        entry["was"] = words("was", was, {low(en)})
        variants = words("variants", [], {low(en)} | {low(w) for w in entry["was"]})
        if variants:
            entry["variants"] = variants
        gl[section] = rows + [entry]
        dump(gl, gp)
        lock.close()
        rule = self.add({"ev": "rule", "en": norm(en), "was": was, "ja": ja or "", "section": section, "origin": origin})
        pat = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(w) for w in was) + r")(?![A-Za-z])", re.I) if was else None
        free = drawn = 0
        have = {(n["page"], n.get("region"), n.get("replace") or n.get("say")) for n in self.notes().values()
                if n["status"] in OPEN or n["status"] == "dismissed"}
        for p in self.pages():
            for rid, reg in self.regions(p).items():
                old = reg.get("en") or ""
                if pat and pat.search(old):
                    new = pat.sub(lambda m: norm(en).upper() if m.group(0).isupper() else norm(en), old)
                elif ja_key and re.sub(r"\s+", "", reg.get("ja") or "") == ja_key and norm(old).lower() != norm(en).lower():
                    new = norm(en).upper() if old.isupper() else norm(en)
                else:
                    continue
                want = f"should read {norm(new)}"
                if norm(new) == norm(old) or (p["id"], rid, norm(new)) in have or (p["id"], rid, want) in have:
                    continue
                if reg.get("typeset"):
                    self.add({"ev": "note", "page": p["id"], "sha256": p.get("sha256"), "region": rid, "box": reg["box"], "kind": "term",
                              "say": f"rule {rule['id']}: {norm(en)}", "replace": norm(new), "en_was": old, "by": "sweep:" + rule["id"]})
                    free += 1
                else:                                               # drawn lettering costs image calls: proposed, for the reviewer to confirm
                    self.add({"ev": "note", "page": p["id"], "sha256": p.get("sha256"), "region": rid, "box": reg["box"], "kind": "effect",
                              "say": want, "by": "sweep:" + rule["id"], "status": "proposed"})
                    drawn += 1
        return rule["id"], free, drawn

    # ---- the agent lane
    def stage(self, max_pages=4):
        notes, by_page = self.notes(), {}
        for n in notes.values():
            if n["status"] == "open":
                p = self.page(n["page"])
                if self.lane(n, self.regions(p).get(n.get("region") or "")) == "agent":
                    by_page.setdefault(n["page"], []).append(n)
        if not by_page:
            raise Refused("no open note needs an agent")
        first = self.page(next(iter(by_page)))
        chosen = [pid for pid in by_page if self.page(pid)["chapter"] == first["chapter"]][:max_pages]
        stamp, i = "fix-" + time.strftime("%Y%m%d-%H%M%S"), 1
        jid = stamp
        while os.path.exists(os.path.join(self.dir, "jobs", jid)):  # two jobs staged in one second
            i += 1
            jid = f"{stamp}-{i}"
        jd = os.path.join(self.dir, "jobs", jid)
        skill, folders, spec = os.path.dirname(HERE), [], {"job": jid, "pages": []}
        for i, pid in enumerate(chosen):
            p = self.page(pid)
            d, pd = self.at(p, "dir"), os.path.join(jd, f"p{i + 1:03d}")
            os.makedirs(pd)
            shutil.copy2(self.at(p, "final"), os.path.join(pd, "previous.png"))
            if p.get("source") and os.path.exists(self.at(p, "source")):
                with Image.open(self.at(p, "source")) as im:
                    im.convert("RGB").save(os.path.join(pd, "source.png"))
            for name in ("job.json", "inventory.json", "final.png.letter.json"):
                if os.path.exists(os.path.join(d, name)):
                    shutil.copy2(os.path.join(d, name), os.path.join(pd, name))
            for sub in ("masks", "model", "work"):
                if os.path.isdir(os.path.join(d, sub)):
                    shutil.copytree(os.path.join(d, sub), os.path.join(pd, sub))
                else:
                    os.makedirs(os.path.join(pd, sub))
            with open(os.path.join(pd, "mt"), "w") as f:
                f.write("#!/bin/sh\nexport MT_USAGE_LOG=" + shlex.quote(os.path.join(jd, "image-calls.jsonl")) + "\nexec "
                        + shlex.quote(sys.executable) + " " + shlex.quote(os.path.join(HERE, "mt.py")) + ' "$@"\n')
            os.chmod(os.path.join(pd, "mt"), 0o755)
            fix = [{"id": n["id"], "kind": n["kind"], "region": n.get("region"), "box": n["box"], "whole_page": bool(n.get("whole_page")),
                    "say": n.get("say") or "", "replace": n.get("replace"), "size": n.get("size"), "style": n.get("style"),
                    "english_now": n.get("en_was"), "earlier_attempts": [h["say"] for h in n["history"] if h.get("say")]} for n in by_page[pid]]
            with Image.open(os.path.join(pd, "previous.png")) as im:
                pw, ph = im.size
            dump({"page": pid, "width": pw, "height": ph, "margin_px": self.margin(ph), "notes": fix}, os.path.join(pd, "fix.json"))
            ok = np.zeros((ph, pw), bool)
            for n in by_page[pid]:
                ok |= rect((ph, pw), n["box"], self.margin(ph))
            Image.fromarray(ok.astype(np.uint8) * 255).save(os.path.join(pd, "allowed.png"))
            spec["pages"].append({"page": pid, "folder": os.path.basename(pd), "sha256": sha256(self.at(p, "final")), "notes": [n["id"] for n in by_page[pid]]})
            folders.append(pd)
            for n in by_page[pid]:
                self.status(n["id"], "staged", by="stage", job=jid)
        for name in ("glossary.json", "styles.json"):
            src = self.glossary_path() if name == "glossary.json" else os.path.join(self.root, name)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(jd, name))
        with Image.open(os.path.join(folders[0], "previous.png")) as im:
            w, h = im.size
        with open(os.path.join(skill, "prompts", "agent-brief-fix.md")) as f:
            brief = f.read()
        for k, v in {"<GROUP>": jd, "<FOLDERS>": ", ".join(folders), "<SKILL>": skill, "<W>": str(w), "<H>": str(h), "<K>": f"{max(1.0, h / 1170.0):.1f}"}.items():
            brief = brief.replace(k, v)
        with open(os.path.join(jd, "brief.txt"), "w") as f:
            f.write(brief)
        dump(spec, os.path.join(jd, "spec.json"))
        return jid, jd

    @staticmethod
    def margin(h):
        return max(24, int(round(0.02 * h)))

    def ingest(self, jid):
        """What the agent did, checked by the tool: its own report is evidence, the pixels decide."""
        jd = os.path.join(self.dir, "jobs", jid)
        spec = load(os.path.join(jd, "spec.json"))
        if not spec:
            raise Refused(f"no staged job {jid}")
        out, notes = {}, self.notes()
        try:                                                        # counted from the tools' own log, not from what the agent says
            with open(os.path.join(jd, "image-calls.jsonl")) as f:
                calls = sum(1 for line in f if line.strip())
        except OSError:
            calls = 0
        for sp in spec["pages"]:
            p, pd = self.page(sp["page"]), os.path.join(jd, sp["folder"])
            mine = [notes[i] for i in sp["notes"] if notes.get(i, {}).get("status") == "staged"]
            said = {x.get("id"): x for x in (load(os.path.join(pd, "fix-result.json")) or {}).get("notes", []) if isinstance(x, dict)}

            def back(why, mine=mine):
                for n in mine:
                    self.status(n["id"], "failed", by="ingest", say=why, job=jid)
                    out[n["id"]] = "failed"
            final = os.path.join(pd, "final.png")
            if not os.path.exists(final):
                back("the agent left no final.png")
                continue
            if sha256(self.at(p, "final")) != sp["sha256"]:
                back("the page changed after this job was staged; stage it again")
                continue
            cur, cand = rgb(self.at(p, "final")), rgb(final)
            if cur.shape != cand.shape:
                back("the agent's final.png is not the page's size")
                continue
            changed = (cand != cur).any(axis=2)
            m = self.margin(cur.shape[0])
            areas = {n["id"]: rect(cur.shape[:2], n["box"], m) for n in mine}
            allowed = np.zeros(cur.shape[:2], bool)
            own = {}
            for n in sorted(mine, key=lambda n: (n["box"][2] - n["box"][0]) * (n["box"][3] - n["box"][1])):
                own[n["id"]] = areas[n["id"]] & ~allowed            # where two notes' boxes overlap, the smaller one's fix owns the pixels
                allowed |= areas[n["id"]]
            outside = int((changed & ~allowed).sum())
            if outside:
                bb = bbox(changed & ~allowed, 0, cur.shape)
                back(f"the agent changed {outside} px outside the notes' boxes (around {bb}); nothing was kept")
                continue
            theirs = self.regions({"dir": pd})
            for n in mine:
                s, got = said.get(n["id"]) or {}, changed & own[n["id"]]
                here = int(got.sum())
                if s.get("unclear") or s.get("could_not"):
                    self.status(n["id"], "needs-info", by="ingest", say=norm(s.get("unclear") or s.get("could_not")), job=jid)
                    out[n["id"]] = "needs-info"
                elif not here:
                    self.status(n["id"], "failed", by="ingest", say="nothing changed inside the note's box", job=jid)
                    out[n["id"]] = "failed"
                else:
                    cd = self.cand_dir(n["id"])
                    shutil.rmtree(cd, ignore_errors=True)
                    os.makedirs(cd)
                    shutil.copy2(final, os.path.join(cd, "candidate.png"))
                    if os.path.exists(os.path.join(pd, "job.json")):
                        shutil.copy2(os.path.join(pd, "job.json"), os.path.join(cd, "job.json"))
                    self.candidate(cd, cur, cand, got, sp["sha256"])
                    ground = bbox(areas[n["id"]], 0, cur.shape)
                    regions = [i for i in s.get("regions") or [] if isinstance(i, str) and i in theirs and hits(theirs[i]["box"], ground)]
                    self.status(n["id"], "applied", by="ingest", job=jid, say=norm(s.get("what_changed")),
                                evidence={"changed_px": here, "outside_px": 0, "job_paid_calls": calls, "regions": regions,
                                          "by_agent": True, "folder": pd})
                    out[n["id"]] = "applied"
        return out

    def fix(self):
        import tomllib
        try:
            with open(os.path.join(self.root, "run.toml"), "rb") as f:
                cfg = tomllib.load(f)
        except OSError:
            raise Refused("no run.toml here: stage the job, run your agent in its folder on brief.txt, then `review.py ingest`") from None
        cmd = (cfg.get("agent") or {}).get("command")
        if not cmd:
            raise Refused("[agent] command is empty in run.toml")
        jid, jd = self.stage()
        limit = float((cfg.get("run") or {}).get("max_minutes", 150)) * 60
        with open(os.path.join(jd, "agent.log"), "w") as lg:
            proc = subprocess.Popen(["sh", "-c", cmd], cwd=jd, stdin=subprocess.DEVNULL, stdout=lg, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                proc.wait(timeout=limit)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                try:
                    os.killpg(proc.pid, signal.SIGTERM)             # the agent and everything it started
                except ProcessLookupError:
                    pass
                proc.wait()
        return jid, self.ingest(jid)

    def prune(self):
        """Approved pages give up what was kept for fixing them: the cleaned plate, the raw image replies and the page
        folder's copy of the source (never the source the page list itself names)."""
        v, freed = self.verdicts(), 0
        for p in self.pages():
            if not self.approved(p, v):
                continue
            d = self.at(p, "dir")
            under = (load(os.path.join(d, "final.png.letter.json")) or {}).get("image")
            files = [os.path.join(d, "model", f) for f in (os.listdir(os.path.join(d, "model")) if os.path.isdir(os.path.join(d, "model")) else []) if f.endswith(".raw.png")]
            source = os.path.realpath(self.at(p, "source")) if p.get("source") else None
            if (under and os.path.realpath(under).startswith(os.path.realpath(d) + os.sep) and os.path.realpath(under) != source
                    and not os.path.basename(under).startswith(("final.", "source."))):
                files.append(under)
            copy = os.path.realpath(os.path.join(d, str((load(os.path.join(d, "job.json")) or {}).get("source") or "source.png")))
            if source and os.path.exists(source) and copy != source and copy.startswith(os.path.realpath(d) + os.sep):
                files.append(copy)                                  # the original is where the page list says: this is a copy of it
            for f in files:
                if os.path.isfile(f):
                    freed += os.path.getsize(f)
                    os.remove(f)
        return freed

    # ---- what the viewer and `plan` show
    def summary(self):
        notes, v = self.notes(), self.verdicts()
        per = {}
        for n in notes.values():
            if n["status"] in OPEN:
                per.setdefault(n["page"], []).append(n["status"])
        return [{"id": p["id"], "chapter": p["chapter"], "stem": p["stem"], "approved": self.approved(p, v),
                 "lapsed": bool((v.get(p["id"]) or {}).get("verdict") == "approved" and not self.approved(p, v)),
                 "open": len(per.get(p["id"], [])), "applied": per.get(p["id"], []).count("applied"),
                 "proposed": per.get(p["id"], []).count("proposed")} for p in self.pages()]

    def page_state(self, pid):
        p = self.page(pid)
        regs = self.regions(p)
        notes = [dict(n, lane=self.lane(n, regs.get(n.get("region") or ""))) for n in self.notes().values() if n["page"] == pid]
        return {"page": {**{k: p[k] for k in ("id", "chapter", "stem")}, "approved": self.approved(p), "has_source": bool(p.get("source")),
                         "sha256": p.get("sha256")},
                "regions": list(regs.values()), "notes": notes, "styles": sorted(self.styles(p))}

    def plan(self):
        lanes, lines = {}, []
        for n in self.notes().values():
            if n["status"] != "open":
                continue
            p = self.page(n["page"])
            ln = self.lane(n, self.regions(p).get(n.get("region") or ""))
            lanes.setdefault(ln, []).append(n)
            lines.append(f"  {n['id']:<6} {ln:<6} {n['page']} {n.get('region') or n['box']}  {n['kind']}: {n.get('replace') or n.get('say') or ''}"[:150])
        other = {}
        for n in self.notes().values():
            if n["status"] in OPEN and n["status"] != "open":
                other[n["status"]] = other.get(n["status"], 0) + 1
        head = (f"{len(lanes.get('free', []))} free (the typesetter, no model call); {len(lanes.get('agent', []))} for an agent "
                f"on {len({n['page'] for n in lanes.get('agent', [])})} page(s), which may make paid calls")
        if other:
            head += "; waiting on you: " + ", ".join(f"{v} {k}" for k, v in sorted(other.items()))
        return head, lines


# ---- the viewer's server: this machine only, and only files the page list names
def make_handler(rv):
    class Handler(BaseHTTPRequestHandler):
        def local(self):
            """A page on another site must not be able to read or change this one, whatever name it reaches it by."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            origin = self.headers.get("Origin")
            ok = host in ("127.0.0.1", "localhost", "::1") and (not origin or urllib.parse.urlparse(origin).hostname in ("127.0.0.1", "localhost", "::1"))
            if not ok:
                self.send(403, {"error": "this viewer takes requests from this machine only"})
            return ok

        def send(self, code, body, ctype="application/json", cache="no-store"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def file(self, path, keep=False):
            if not path or not os.path.isfile(path):
                return self.send(404, {"error": "no such image"})
            ctype = "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "image/webp" if path.lower().endswith(".webp") else "image/png"
            with open(path, "rb") as f:
                self.send(200, f.read(), ctype, "private, max-age=31536000, immutable" if keep else "no-store")

        def do_GET(self):  # noqa: N802
            if not self.local():
                return
            u = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    with open(os.path.join(HERE, "review.html"), "rb") as f:
                        return self.send(200, f.read(), "text/html; charset=utf-8")
                if u.path == "/favicon.ico":
                    return self.send(204, b"", "image/x-icon")
                if u.path == "/api/pages":
                    return self.send(200, {"pages": rv.summary(), "kinds": KINDS, "sections": SECTIONS, "sample": sampling.view(rv.root)})
                if u.path == "/api/page":
                    return self.send(200, rv.page_state(q["id"]))
                if u.path == "/img" and "page" in q:
                    p = rv.page(q["page"])
                    # with v= (the page's hash) the address names one image for good, so the browser may keep it
                    return self.file(rv.at(p, "source") if q.get("which") == "source" and p.get("source") else rv.at(p, "final"), keep="v" in q)
                if u.path == "/img" and re.fullmatch(r"n\d+", q.get("note", "")):
                    return self.file(os.path.join(rv.cand_dir(q["note"]), "after.png" if q.get("which") == "after" else "before.png"))
                self.send(404, {"error": "not found"})
            except (Refused, KeyError) as e:
                self.send(400, {"error": str(e)})

        def do_POST(self):  # noqa: N802
            if not self.local():
                return
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= 1 << 20:
                    return self.send(413, {"error": "request too large"})
                b = json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(b, dict):
                    raise ValueError("a JSON object is expected")
                with rv.lock:
                    if self.path == "/api/note":
                        n = rv.new_note(b["page"], b["kind"], b.get("region"), b.get("box"), b.get("say", ""), b.get("replace"), b.get("size"), b.get("style"))
                        res = {"id": n["id"], "status": "open"}
                        if rv.lane(rv.note(n["id"]), rv.regions(rv.page(b["page"])).get(b.get("region") or "")) == "free":
                            res["status"] = rv.apply(n["id"])           # a free fix is made while the reviewer is still looking at it
                        return self.send(200, res)
                    if self.path == "/api/act":
                        act, nid = b["act"], b["id"]
                        if act == "accept":
                            rv.accept(nid)
                        elif act == "reject":
                            rv.reject(nid, b.get("say", ""))
                        elif act == "confirm":
                            rv.status(nid, "open")
                            n = rv.note(nid)                            # a finding that came with its wording is settled on the spot
                            if n.get("replace") and rv.lane(n, rv.regions(rv.page(n["page"])).get(n.get("region") or "")) == "free":
                                rv.apply(nid)
                        elif act in ("dismiss", "wontfix", "drop"):
                            rv.drop(nid, b.get("say", ""))
                        elif act == "revert":
                            rv.revert(nid)
                        elif act in ("apply", "reopen"):            # try again: a free fix is made at once, the rest wait for an agent
                            if act == "reopen" or rv.note(nid)["status"] != "open":
                                rv.reopen(nid, b.get("say", ""))
                            n = rv.note(nid)
                            if rv.lane(n, rv.regions(rv.page(n["page"])).get(n.get("region") or "")) == "free":
                                rv.apply(nid)
                        else:
                            raise Refused(f"unknown action {act}")
                        return self.send(200, {"id": nid, "status": rv.note(nid)["status"]})
                    if self.path == "/api/accept-free":
                        return self.send(200, {"accepted": rv.accept_free(b["page"])})
                    if self.path == "/api/verdict":
                        rv.approve(b["page"], undo=b.get("verdict") == "unapproved")
                        return self.send(200, {"ok": True})
                    if self.path == "/api/rule":
                        rid, free, drawn = rv.rule(b["en"], b.get("was") or [], b.get("ja", ""), b.get("section", "terms"), b.get("origin"))
                        for n in list(rv.notes().values()):        # the page being looked at is re-set at once; the rest wait for `apply`
                            if n.get("by") == "sweep:" + rid and n["page"] == b.get("page") and n["status"] == "open" and n.get("replace"):
                                rv.apply(n["id"])
                        return self.send(200, {"rule": rid, "free": free, "drawn": drawn})
                self.send(404, {"error": "not found"})
            except (Refused, KeyError, ValueError) as e:
                self.send(400, {"error": str(e)})

        def log_message(self, fmt, *args):
            pass

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog="See the top of this file for every command.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, *args):
        s = sub.add_parser(name)
        s.add_argument("run")
        for a in args:
            s.add_argument(*a[0], **a[1])
        return s
    cmd("index", (["dirs"], {"nargs": "*"}))
    cmd("serve", (["--port"], {"type": int, "default": 8770}), (["--no-open"], {"action": "store_true"}))
    cmd("note", (["page"], {}), (["region"], {"nargs": "?"}), (["--kind"], {"required": True, "choices": list(KINDS)}), (["--replace"], {}),
        (["--say"], {"default": ""}), (["--box"], {}), (["--size"], {"choices": ["bigger", "smaller"]}), (["--style"], {}))
    cmd("list", (["--status"], {}), (["--page"], {}))
    cmd("plan")
    cmd("apply", (["notes"], {"nargs": "*"}))
    cmd("accept", (["notes"], {"nargs": "*"}), (["--free"], {"action": "store_true"}))
    cmd("reject", (["note"], {}), (["--say"], {"required": True}))
    cmd("reopen", (["note"], {}), (["--say"], {"default": ""}))
    cmd("drop", (["notes"], {"nargs": "+"}), (["--say"], {"default": ""}))
    cmd("revert", (["note"], {}))
    cmd("sheet", (["chapter"], {"nargs": "?"}), (["--out"], {}), (["--read"], {}))
    cmd("confirm", (["notes"], {"nargs": "+"}))
    cmd("dismiss", (["notes"], {"nargs": "+"}))
    cmd("approve", (["pages"], {"nargs": "+"}), (["--undo"], {"action": "store_true"}))
    cmd("sample", (["--rate"], {"type": int, "metavar": "N", "help": "one page in N of every chapter (at least one a chapter)"}),
        (["--seed"], {"metavar": "S", "help": "any word or number: the same seed and rate always choose the same pages"}),
        (["--json"], {"action": "store_true"})).epilog = "example: review.py sample RUN --rate 10 --seed 7"
    cmd("rule", (["--en"], {"required": True}), (["--was"], {"action": "append", "default": []}), (["--ja"], {"default": ""}),
        (["--section"], {"default": "terms", "choices": list(SECTIONS)}))
    cmd("stage", (["--pages"], {"type": int, "default": 4}))
    cmd("ingest", (["job"], {}))
    cmd("fix")
    cmd("prune")
    a = ap.parse_args(argv)
    rv = Review(a.run)
    try:
        if a.cmd == "index":
            n, new = rv.index(a.dirs)
            print(f"{n} page(s) listed in {rv.manifest}; {new} new finding(s) from the pages' own checks, waiting to be confirmed or dismissed")
        elif a.cmd == "serve":
            rv.index([])
            srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(rv))
            url = f"http://127.0.0.1:{a.port}/"
            print(f"review viewer: {url}  (this machine only; Ctrl-C to stop)")
            if not a.no_open and (sys.platform in ("darwin", "win32") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
                webbrowser.open(url)
            srv.serve_forever()
        elif a.cmd == "note":
            n = rv.new_note(a.page, a.kind, a.region, [float(v) for v in a.box.split(",")] if a.box else None, a.say, a.replace, a.size, a.style)
            ln = rv.lane(rv.note(n["id"]), rv.regions(rv.page(a.page)).get(a.region or ""))
            print(f"{n['id']}: {ln} fix" + (" -> `review.py apply`" if ln == "free" else " -> `review.py stage` or `fix`"))
        elif a.cmd == "list":
            for n in rv.notes().values():
                if (a.status and n["status"] != a.status) or (a.page and n["page"] != a.page) or (not a.status and n["status"] not in OPEN):
                    continue
                last = (n["history"][-1].get("say") or "") if n["history"] else ""
                print(f"{n['id']:<6} {n['status']:<10} {n['page']} {n.get('region') or n['box']}  {n['kind']}: {n.get('replace') or n.get('say') or ''}" + (f"  [{last}]" if last else ""))
        elif a.cmd == "plan":
            head, lines = rv.plan()
            print(head)
            print("\n".join(lines))
        elif a.cmd == "apply":
            ids = a.notes or [n["id"] for n in rv.notes().values() if n["status"] == "open" and rv.lane(n, rv.regions(rv.page(n["page"])).get(n.get("region") or "")) == "free"]
            for i in ids:
                st = rv.apply(i)
                n = rv.note(i)
                print(f"{i}: {st}" + (f"  ({n['history'][-1].get('say')})" if st != "applied" and n["history"] and n["history"][-1].get("say") else
                                      f"  before/after in {rv.cand_dir(i)}" if st == "applied" else ""))
        elif a.cmd == "accept":
            if not a.notes and not a.free:
                raise Refused("name the notes to accept, or --free for every free fix that fits without a warning")
            for i in a.notes:
                print(f"{i}: {rv.accept(i)}")
            if a.free:
                done = rv.accept_free()
                print(f"accepted {len(done)} free fix(es)" + (": " + " ".join(done) if done else ""))
        elif a.cmd == "reject":
            print(f"{a.note}: {rv.reject(a.note, a.say)} again, for an agent")
        elif a.cmd == "reopen":
            print(f"{a.note}: {rv.reopen(a.note, a.say)}")
        elif a.cmd == "drop":
            for i in a.notes:
                print(f"{i}: {rv.drop(i, a.say)}")
        elif a.cmd == "revert":
            rv.revert(a.note)
            print(f"{a.note}: reverted; the page is as it was before that fix")
        elif a.cmd == "sheet":
            if a.read:
                with open(a.read, encoding="utf-8") as f:
                    made, skipped = rv.read_sheet(f.read())
                print(f"{len(made)} changed line(s) filed as notes" + (": " + " ".join(made) if made else "") + ("; now `review.py apply`" if made else ""))
                for s in skipped:
                    print("  skipped, " + s)
            else:
                text = rv.sheet(a.chapter)
                if a.out:
                    with open(a.out, "w", encoding="utf-8") as f:
                        f.write(text + "\n")
                    print(f"wrote {a.out}: it holds the pages' text, keep it as private as the pages")
                else:
                    print(text)
        elif a.cmd in ("confirm", "dismiss"):
            for i in a.notes:
                if rv.note(i)["status"] not in OPEN:
                    raise Refused(f"{i} is already settled")
                rv.status(i, "open" if a.cmd == "confirm" else "dismissed")
                print(f"{i}: {'open' if a.cmd == 'confirm' else 'dismissed'}")
        elif a.cmd == "approve":
            for pid in a.pages:
                rv.approve(pid, undo=a.undo)
                print(f"{pid}: {'approval withdrawn' if a.undo else 'approved'}")
        elif a.cmd == "sample":
            print("\n".join(sampling.command(rv.root, rv.add, a.rate, a.seed, a.json)))
        elif a.cmd == "rule":
            rid, free, drawn = rv.rule(a.en, a.was, a.ja, a.section)
            print(f"{rid}: locked in the glossary; {free} typeset line(s) to re-set for free (`review.py apply`), {drawn} drawn effect(s) proposed (each costs image calls: confirm the ones you want)")
        elif a.cmd == "stage":
            jid, jd = rv.stage(a.pages)
            print(f"{jid}: run your agent in {jd} with brief.txt as its task, then `review.py ingest {a.run} {jid}`")
        elif a.cmd == "ingest":
            for i, st in rv.ingest(a.job).items():
                print(f"{i}: {st}")
        elif a.cmd == "fix":
            jid, res = rv.fix()
            print(f"{jid}: " + ", ".join(f"{i} {st}" for i, st in res.items()))
        elif a.cmd == "prune":
            print(f"freed {rv.prune() / 1e6:.0f} MB from approved pages")
    except Refused as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
