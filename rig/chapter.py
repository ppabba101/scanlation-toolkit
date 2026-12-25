"""The English of a whole chapter in one piece, before any of its pages is lettered.

  run.py script RUN_DIR                 write the script of every chapter that has none yet, in order
  run.py script RUN_DIR CHAPTER...      these chapters
  run.py script RUN_DIR --after CHAPTER a chapter whose groups are done: lines that come back and were lettered in different words

With `[owner] on = true` and `chapter_script = true` the runner starts this by itself and lets a group wait until its chapter's
script is there; a chapter whose script fails twice is lettered without one, and the log says so.

Groups of a chapter are lettered side by side and cannot see each other's sentences. A line that is quoted later comes back in other
words, and a letterer with a few pages in hand puts in the "she" that gives the ending away. So one reader takes the chapter first:
  1. every page is read once by `mt secondread` (the call a group would make in its first minute; its answer is handed on, so it is paid once)
  2. an agent sees all the pages small, with those lines, and writes the English of the whole chapter   -> script.txt
  3. an agent edits that script as a story, while a change is still free                                -> edits.json
  4. an agent writes down what only a reader of the whole chapter knows: what is hidden until when, who is meant, what has two
     meanings; and puts right the lines that give it away                                               -> story.json
RUN/script/<chapter>/script.json holds the result, and every group gets its lines as chapter-script.json."""
from __future__ import annotations

import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import ledger
import owner

DIRECTION = {"rtl": "read right to left", "ltr": "read left to right"}


def flat(t):
    return re.sub(r"[\W_]+", "", str(t))


def low(t):
    return re.sub(r"[^a-z0-9]+", " ", str(t).lower()).strip()


def folder(run, chapter):
    return os.path.join(run.root, "script", chapter)


def usage(run, chapter):
    """What the agents that wrote it used."""
    d = folder(run, chapter)
    return ledger.with_checks(ledger.merged([ledger.read_group(os.path.join(d, step)) for step in ("write", "edit", "story")]), d)


def ready(run, chapter):
    """May this chapter's groups start? Yes once its script is there, or once it is plain that there will be none."""
    d = folder(run, chapter)
    return os.path.exists(os.path.join(d, "script.json")) or os.path.exists(os.path.join(d, "failed.txt"))


def returning(P, least=5):
    """Stretches of the original that stand on two pages or more, found without a model: [(text, [line numbers])], the longest first. Only a hint: most quotations change a word."""
    L = [(x["n"], x["p"], flat(x["ja"])) for _, _, l in P for x in l]; at = {}
    for n, p, t in L:
        for i in range(len(t) - least + 1): at.setdefault(t[i:i + least], []).append((n, p, i))
    seen, out = set(), []
    T = {n: t for n, _, t in L}
    for k, v in at.items():
        if len({p for _, p, _ in v}) < 2 or len(v) > 12: continue
        (n0, _, i0) = v[0]
        for n1, p1, i1 in v[1:]:
            a, b, i, j = T[n0], T[n1], i0, i1
            while i and j and a[i - 1] == b[j - 1]: i -= 1; j -= 1
            e = 0
            while i + e < len(a) and j + e < len(b) and a[i + e] == b[j + e]: e += 1
            s = a[i:i + e]
            if n0 != n1 and s not in seen and (re.search(r"[一-鿿]", s) or len(re.findall(r"[가-힣]", s)) >= 6): seen.add(s)   # five syllables of Korean are often only an ending
    keep = [s for s in seen if not any(s != t and s in t and {n for n, _, x in L if s in x} == {n for n, _, x in L if t in x} for t in seen)]
    for s in sorted(keep, key=len, reverse=True): out.append((s, [n for n, _, t in L if s in t]))
    return out


def notes_for(g, text):
    """The people, conventions and fixed wordings of the series glossary that occur in this chapter."""
    from mtlib.script import notes_from           # (make() has put the skill's tools on the path)
    n = notes_from({**g, "terms": []}, text)
    T = [t for t in g.get("terms") or [] if isinstance(t, dict) and t.get("ja") and flat(t["ja"]) and flat(t["ja"]) in flat(text)]
    return n + ("\nFixed renderings that occur in this chapter: " + "; ".join(f"{t['ja']} = {t.get('en')}" + (f" ({str(t['note'])[:240]})" if t.get("note") else "") for t in T) if T else "")


def listed(s):
    L, cur = [], None
    for x in s["lines"]:
        if x["p"] != cur: cur = x["p"]; L.append(f"\n== page {cur}")
        if x.get("en") not in (None, "", "-"): L.append(f"{x['n']} {x.get('who') or ''} | {x['ja']} | {x['en']}")
    return "\n".join(L)


def habits(s, near=1, much=0.4):
    """A stretch whose sentences end without a stop while the chapter's others have one, said for the editor; "" when there is none.
    Why: a long script is written in stretches, and one of them can fall into the original's habit of ending a sentence with nothing. Seen on 2 of 30 chapters:
    up to nine pages in a row, which no reader of a single page could notice."""
    end, by = re.compile(r"[.!?\u2026,\u2014\-:;~\u2665\u266a][\"'\u201d\u2019)\]]*$"), {}
    for x in s["lines"]:
        t = (x.get("en") or "").strip()
        if len(t.split()) >= 3 and x.get("kind") in (None, "dialogue", "thought", "narration", "caption") and str(x.get("who") or "").lower() not in ("sign", "title", "label"):
            by.setdefault(x["p"], []).append((x["n"], not end.search(t)))
    ps, every = list(by), [o for v in by.values() for _, o in v]
    def share(i):
        w = [o for p in ps[max(0, i - near):i + near + 1] for _, o in by[p]]
        return sum(w) / len(w)
    odd = [p for i, p in enumerate(ps) if share(i) > much]
    rest = [o for p in ps if p not in odd for _, o in by[p]]
    if not odd or len(rest) < 20 or sum(rest) / len(rest) > 0.2:      # a chapter that does without stops throughout has chosen so
        return ""
    at = [n for p in odd for n, o in by[p] if o]
    return (f"\nOne thing was counted for you: nearly every sentence of this chapter ends with a full stop, but on page(s) {', '.join(odd)} most have none, "
            "so those pages read as if somebody else had made them. Give these lines the stop they lack, except where the sentence runs on into the next balloon "
            f"or is only a word or a label: {', '.join(at)}\n")


def told(K):
    """The list as a letterer or a reader of finished pages gets it."""
    return "\n".join(f"- {k['what']}" + (f" The reader learns it at {k['until']}." if k.get("until") else "") + (f" {k['how']}" if k.get("how") else "") + (f" (lines {', '.join(k['at'])})" if k.get("at") else "") for k in K or [])


def at_line(K):
    """{line: what the whole chapter knows about it}: the same list, turned round, so that a note stands where somebody is about to change a word."""
    out = {}
    for k in K or []:
        for n in k.get("at") or []: out.setdefault(str(n), []).append(told([{**k, "at": []}])[2:])
    return out


def place(regions: list, lines: list) -> tuple:
    """Which line of a script belongs to which region, by likeness of the Japanese; each line is used once, and where the same words stand twice on a page the
    order decides. Returns ({region id: line}, regions without a line, lines without a region)."""
    R, pairs, got, used = [r for r in regions if r.get("ja") and r.get("mode") != "gloss"], [], {}, set()
    for i, r in enumerate(R):
        for j, x in enumerate(lines):
            a, b = flat(r["ja"]), flat(x.get("ja"))
            s = 1.0 if a == b else difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0
            if s >= 0.75:
                pairs.append((-round(s, 2), abs(i / max(1, len(R)) - j / max(1, len(lines))), i, j))
    for _, _, i, j in sorted(pairs):
        if i not in got and j not in used:
            got[i] = j
            used.add(j)
    return ({str(R[i].get("id")): lines[j] for i, j in got.items()}, [r for i, r in enumerate(R) if i not in got],
            [x for j, x in enumerate(lines) if j not in used and str(x.get("en") or "-") != "-"])


def like(a, b):
    """How much of the shorter line's wording the other one has, in order: 1.0 = all of it."""
    a, b = low(a).split(), low(b).split(); return sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()) / max(1, min(len(a), len(b)))


def bare(en, old, ja):
    """An editor who quotes its answer must not have the quotation marks lettered: they go when neither the line before nor the Japanese has any."""
    m = re.match(r'^["\u201c](.*)["\u201d]$', en.strip(), re.S)
    return m[1] if m and not re.search(r'["\u201c\u201d]', m[1] + old) and not re.search(r'["\u201c\u201d\u300c\u300e\u301d\uff02]', ja) else en


def take_edits(s, edits):
    """The editor's lines go in, except one that takes a returning line away from the places it answers to: a better single line is no gain when the echo is lost (it happened once in 53 edits)."""
    by = {x["n"]: x for x in s["lines"]}; was = {n: x.get("en") or "" for n, x in by.items()}
    edits = [{**c, "en": bare(str(c["en"]), was[str(c.get("n"))], by[str(c.get("n"))]["ja"])} if c.get("en") and str(c.get("n")) in by else c for c in edits]
    new = {str(c.get("n")): c for c in edits if c.get("en") and by.get(str(c.get("n"))) and c["en"] != was[str(c.get("n"))]}
    now = lambda n: new[n]["en"] if n in new else was[n]
    for n in list(new):
        a = flat(by[n]["ja"]); mates = []
        for h in s["shared"]:
            for m in (h.get("at") or []) if n in (h.get("at") or []) else []:
                if m != n and m in by:
                    b = flat(by[m]["ja"]); k = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b)).size
                    if k >= max(4, 0.6 * min(len(a), len(b))): mates.append(m)      # the Japanese of the two lines is mostly the same, not only one word of it
        if any(like(was[n], was[m]) >= 0.75 > like(now(n), now(m)) for m in mates): s.setdefault("kept", []).append({**new.pop(n), "old": was[n], "answers_to": mates})
    for n, c in new.items(): s["edited"].append({**c, "ja": by[n]["ja"], "old": was[n]}); by[n]["en"] = c["en"]


def read_page(run, src, d):
    """d/: small.jpg, ahead/ahead-*.json (the reader's answer under the name `mt secondread` looks for in a group) and secondread.json. Nothing is asked twice."""
    if os.path.exists(os.path.join(d, "secondread.json")):
        return
    os.makedirs(os.path.join(d, "work"), exist_ok=True)
    s = os.path.join(d, "source.png")
    run.page_file(src, s)                                            # the same bytes a group gets, so that the answer is found again there
    owner.small(s, os.path.join(d, "small.jpg"), 1000)
    env = {**os.environ, "MT_READ_AHEAD": "0", "MT_DIRECTION": run.cfg["owner"]["direction"], "MT_LANGUAGE": run.cfg["owner"]["language"], "MT_USAGE_LOG": os.path.join(os.path.dirname(os.path.dirname(d)), "image-calls.jsonl")}
    mt = [run.python, os.path.join(run.skill, "tools", "mt.py"), "secondread", "source.png", "--out", "secondread.json"]
    subprocess.run([*mt, "--ahead"], cwd=d, env=env, capture_output=True, timeout=900)
    os.makedirs(os.path.join(d, "ahead"), exist_ok=True)
    for x in glob.glob(os.path.join(d, "work", "ahead-*.json")):       # an answer is used up by the first look at the page, so the group gets a copy
        shutil.copy2(x, os.path.join(d, "ahead"))
    r = subprocess.run(mt, cwd=d, env=env, capture_output=True, text=True, timeout=900)
    os.remove(s)
    if not os.path.exists(os.path.join(d, "secondread.json")):
        raise RuntimeError(f"page {os.path.basename(src)} could not be read: {(r.stdout + r.stderr)[-300:]}")


def ask(run, d, step, brief, files, answer, who="script_command"):
    """One job in a folder of its own: brief.txt and `files` in, the text of `answer` out."""
    w = os.path.join(d, step)
    if os.path.exists(os.path.join(w, answer)):                      # paid for before an interruption
        with open(os.path.join(w, answer), encoding="utf-8") as f:
            return f.read()
    os.makedirs(w, exist_ok=True)
    for name, text in {**files, "brief.txt": brief}.items():
        with open(os.path.join(w, name), "w", encoding="utf-8") as f:
            f.write(text)
    cmd = owner.command(run.cfg, who)
    for _ in range(2):
        owner.agent(cmd, w, "agent.log", minutes=float(run.cfg["run"]["max_minutes"]))
        if os.path.exists(os.path.join(w, answer)):
            with open(os.path.join(w, answer), encoding="utf-8") as f:
                return f.read()
    raise RuntimeError(f"the agent left no {answer}: read {os.path.join(w, 'agent.log')}")


def listed_json(text):
    m = re.search(r"\[.*\]", text, re.S)
    return [x for x in json.loads(m[0]) if isinstance(x, dict)] if m else []


def make(run, chapter):
    pages = next((p for name, p in run.chapters() if name == chapter), None)
    if pages is None:
        sys.exit(f"no chapter {chapter} in this run")
    if os.path.join(run.skill, "tools") not in sys.path:
        sys.path.append(os.path.join(run.skill, "tools"))
    d, t0 = folder(run, chapter), time.time()
    names = [f"p{i + 1:03d}" for i in range(len(pages))]
    os.makedirs(os.path.join(d, "write", "pages"), exist_ok=True)
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda x: read_page(run, x[0], os.path.join(d, "read", x[1])), zip(pages, names)))
    P = []
    for p in names:
        with open(os.path.join(d, "read", p, "secondread.json"), encoding="utf-8") as f:
            got = [x for x in json.load(f)["pieces"] if (x.get("kind") != "effect" and flat(x.get("ja"))) or x.get("kind") == "dialogue"]
        shutil.copy2(os.path.join(d, "read", p, "small.jpg"), os.path.join(d, "write", "pages", p + ".jpg"))
        P.append((p, None, [{"p": p, "n": f"{p[1:]}.{i}", "ja": re.sub(r"\s+", " ", str(x.get("ja") or "?")).strip(), "kind": x.get("kind"), "box": x.get("box"), "note": x.get("note")}
                            for i, x in enumerate(got, 1)]))
    lines = [x for _, _, got in P for x in got]
    if lines:
        read_closer(run, d, lines, dict(zip(names, pages)))
    if not lines:
        s = {"cast": [], "lines": [], "shared": [], "missing": [], "edited": [], "knows": []}
    else:
        import book
        s = write(run, d, P, lines, len({g["id"] for g in run.queue() if g["chapter"] == chapter}), book.earlier(run, chapter, lines))
    s["seconds"] = round(time.time() - t0)
    with open(os.path.join(d, "script.new"), "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(os.path.join(d, "script.new"), os.path.join(d, "script.json"))
    return s


def read_closer(run, d, lines, page_of):
    """Before the English is written: handwritten lines are read again, enlarged (handwriting.py), and a person's name the glossary has wrong by one character is
    put right (spelling.py). A failure here stops nothing."""
    import fcntl

    import handwriting
    import spelling

    def picture(x, out):
        from PIL import Image
        im = Image.open(page_of[x["p"]]).convert("RGB")
        x0, y0, x1, y1 = x.get("box") or (0, 0, im.width, im.height)
        im = im.crop((max(0, int(x0) - 30), max(0, int(y0) - 30), min(im.width, int(x1) + 30), min(im.height, int(y1) + 30)))
        k = min(6.0, 1600 / max(im.size))
        im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS).save(out)

    def locked(path):
        f = open(path, "w")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f
    say = getattr(run, "say", print)
    try:
        handwriting.settle(run, d, lines, picture, ask, listed_json, say)
    except Exception as e:  # noqa: BLE001
        print(f"the handwritten lines were not read again: {e!r}")
    for x in lines:
        x.pop("note", None)
    try:
        spelling.settle(run, d, lines, picture, ask, listed_json, locked, say)
    except Exception as e:  # noqa: BLE001
        print(f"the names were not compared with the glossary: {e!r}")


def sheet(run):
    """The run's own styles and when each is used: {name: when}. {} without a style sheet."""
    name = run.cfg["series"].get("styles")
    try:
        with open(run.path(name), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError, TypeError):
        return {}
    s = s["styles"] if isinstance(s.get("styles"), dict) else s
    return {k: " ".join(str(v.get("when") or "").split()) for k, v in s.items() if isinstance(v, dict)}


def voice_of(s, n, known):
    """What line n is told when it belongs to a voice with a look of its own: who, where else it speaks, and the style all of it is set in."""
    for h in s["shared"]:
        if h.get("voice") and n in (h.get("at") or []) and len(h["at"]) > 1:
            style = str(h.get("style") or "")
            return {"voice": h["voice"], "also": [m for m in h["at"] if m != n], **({"style": style} if style in known else {}), "why": h.get("why")}
    return None


def write(run, d, P, lines, groups, before=""):
    gl = {}
    if os.path.exists(run.path(run.cfg["series"]["glossary"])):
        with open(run.path(run.cfg["series"]["glossary"]), encoding="utf-8") as f:
            gl = json.load(f)
    notes = ("Notes on the series (names, terms and how people talk are to be kept; for an everyday word the rendering here is only a suggestion):\n"
             + notes_for(gl, "\n".join(x["ja"] for x in lines)))
    import context
    if own := context.decisions(run):
        notes += ("\n\nWhat was decided for this series. It is written for the letterers; whatever in it is about wording, names, tone, or what is translated "
                  "and what stays as drawn, holds for you:\n" + own)
    back = returning(P)[:80]
    again = ("\nTo help you look, these stretches of the original stand in more than one place (found by comparing letters, so some mean nothing, and "
             "quotations that change a word are missing):\n" + "\n".join(f"- {t}: {', '.join(n)}" for t, n in back) + "\n") if back else ""
    listing = "\n".join(f"== page {p}: pages/{p}.jpg\n" + ("\n".join(f"{x['n']} | {x['ja']} | room {int(2.6 * len(flat(x['ja'])) + 8)}" for x in got) or "(nothing to translate)")
                        for p, _, got in P)
    text = ask(run, d, "write", owner.fill(owner.prompt(run.skill, "agent-brief-chapter-script.md"), n=groups, notes=notes, again=again + before,
                                           styles="\n".join(f"- {k}: {v[:300]}" for k, v in sheet(run).items()) or "(no style sheet: leave \"style\" out)",
                                           direction=DIRECTION[run.cfg["owner"]["direction"]]), {"lines.txt": listing}, "script.txt")
    s = parse(text, lines, back)
    said = "\nThe people, as the translator heard them:\n" + "\n".join(s["cast"]) + "\n\n" + notes + "\n"
    edits = ask(run, d, "edit", owner.fill(owner.prompt(run.skill, "agent-brief-chapter-edit.md"), notes=said + habits(s)), {"script-lines.txt": listed(s)}, "edits.json")
    take_edits(s, listed_json(edits))
    known = ask(run, d, "story", owner.fill(owner.prompt(run.skill, "agent-brief-chapter-story.md"), notes=said), {"script-lines.txt": listed(s)}, "story.json")
    K = [k for k in listed_json(known) if k.get("what")]
    take_edits(s, [f for k in K for f in k.get("fix") or [] if isinstance(f, dict)])
    s["knows"] = [{q: k.get(q) or ([] if q == "at" else "") for q in ("what", "until", "at", "how")} for k in K]
    return s


def parse(text, lines, back=()):
    """script.txt as data. A script that leaves out more than one line in twenty is not taken."""
    by = {x["n"]: x for x in lines}
    a, _, b = text.partition("\nSHARED")
    cast, _, a = a.partition("LINES")
    for row in a.splitlines():
        m = re.match(r"\s*(\d+\.\d+)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*$", row)
        if m and m[1] in by:
            by[m[1]].update(who=m[2], en=m[3])
    miss = [n for n, x in by.items() if not x.get("en")]
    if len(miss) > 0.05 * len(by):
        raise RuntimeError(f"{len(miss)} of {len(by)} lines have no English in script.txt")
    try:
        shared = listed_json(b)
    except ValueError:                                               # the list cannot be read: the letters still say which lines belong together
        shared = [{"ja": t, "en": "", "at": n, "why": "the same words in the original"} for t, n in back]
    return {"cast": [r.strip() for r in cast.splitlines() if r.count("|") >= 2], "lines": lines, "shared": shared, "missing": miss, "edited": []}


def hand_out(run, g):
    """The group's part of the script, and the readings of its pages. False when the chapter has no script."""
    d, gd = folder(run, g["chapter"]), run.gdir(g)
    if not os.path.exists(os.path.join(d, "script.json")):
        return False
    with open(os.path.join(d, "script.json"), encoding="utf-8") as f:
        s = json.load(f)
    known = sheet(run)
    mine, by, story = set(g["folders"]), {x["n"]: x for x in s["lines"]}, at_line(s.get("knows"))
    lines = [{k: x.get(k) for k in ("p", "n", "ja", "who", "en")} for x in s["lines"] if x["p"] in mine]
    for x in lines:
        if x["n"] in story:
            x["story"] = story[x["n"]]
        if v := voice_of(s, x["n"], known):
            x["voice"] = v
        away = [(by[n], h) for h in s["shared"] if x["n"] in (h.get("at") or []) and not h.get("voice") for n in h["at"] if n in by and by[n]["p"] not in mine]
        away.sort(key=lambda a: len(a[1]["at"]))                     # the rarest first: a pet name with 21 places must not push out a promise that comes back twice
        if away:
            x["returns"] = [{"n": y["n"], "ja": y["ja"], "en": y.get("en"), "why": h.get("why")} for y, h in away[:4]]
    with open(os.path.join(gd, "chapter-script.json"), "w", encoding="utf-8") as f:
        json.dump({"cast": s["cast"], "whole_story": told(s.get("knows")).splitlines(), "lines": lines}, f, ensure_ascii=False, indent=1)
    for p in mine:
        for x in glob.glob(os.path.join(d, "read", p, "ahead", "ahead-*.json")):
            shutil.copy2(x, os.path.join(gd, p, "work"))
    return True


def compare(run, g):
    """compare.txt for a group whose finished pages are gone over again: every line as it is printed now, beside the line of the chapter's script, and what the
    chapter's last read settled after that script was written. Without the last, a line went back to the script and to the mistake that had been taken out of it."""
    gd, s = run.gdir(g), {"lines": []}
    if os.path.exists(os.path.join(folder(run, g["chapter"]), "script.json")):
        with open(os.path.join(folder(run, g["chapter"]), "script.json"), encoding="utf-8") as f:
            s = json.load(f)
    story, rows = at_line(s.get("knows")), []
    try:
        with open(os.path.join(gd, "settled-lines.json"), encoding="utf-8") as f:
            settled = json.load(f)
    except (OSError, ValueError):
        settled = {}
    for p in g["folders"]:
        with open(os.path.join(gd, p, "job.json"), encoding="utf-8") as f:
            regions = json.load(f).get("regions") or []
        got, _, left = place(regions, [x for x in s["lines"] if x["p"] == p])
        rows.append(f"\n== {p}")
        for r in regions:
            now, x = " ".join(str(r.get("text") or "").split()), got.get(str(r.get("id")))
            row = f"{r.get('id')} | {r.get('ja') or ''} | NOW: {now}"
            if x:
                row += " | SCRIPT: the same" if low(x.get("en")) == low(now) else f" | SCRIPT ({x.get('who') or '?'}): {x.get('en')}"
                row += f" | STORY: {' '.join(story[x['n']])}" if x["n"] in story else ""
            elif s["lines"]:
                row += " | (not in the script)"
            why = (settled.get(p) or {}).get(f"story@{r.get('id')}")
            rows.append(row + (f" | SETTLED AFTER THE SCRIPT: {' '.join(str(why).split())}" if why else ""))
        rows += [f"?? | {x['ja']} | not found on the page | SCRIPT ({x.get('who') or '?'}): {x.get('en')}" for x in left]
    with open(os.path.join(gd, "compare.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(rows).strip() + "\n")


def after(run, chapter):
    """Lines that share a wording and were lettered in different ones: [{page, id, ja, script, now, also, why}]. No model."""
    with open(os.path.join(folder(run, chapter), "script.json"), encoding="utf-8") as f:
        s = json.load(f)
    by, now, out = {x["n"]: x for x in s["lines"]}, {}, []
    for g in run.queue():
        for p in g["folders"] if g["chapter"] == chapter and g["status"] == "done" else ():
            try:
                with open(os.path.join(run.gdir(g), p, "job.json"), encoding="utf-8") as f:
                    regions = json.load(f)["regions"]
            except (OSError, ValueError, KeyError):
                continue
            got, _, _ = place(regions, [x for x in s["lines"] if x["p"] == p])
            now.update({x["n"]: next(r for r in regions if str(r.get("id")) == i) for i, x in got.items()})
    for h in s["shared"]:
        at = [n for n in h.get("at") or [] if n in now and not h.get("voice")]
        for n in at:
            if low(now[n].get("text")) != low(by[n].get("en")):
                out.append({"page": by[n]["p"], "id": now[n]["id"], "ja": by[n]["ja"], "script": by[n].get("en"), "now": now[n].get("text"),
                            "also": {m: now[m].get("text") for m in at if m != n}, "why": h.get("why")})
    return list({(x["page"], x["id"]): x for x in out}.values()), len(now), len(s["lines"])


def main(run, argv):
    """run.py script RUN_DIR [CHAPTER... | --after CHAPTER]"""
    if argv[:1] == ["--after"]:
        found, n, m = after(run, argv[1])
        print(f"{n} of {m} lines of the script found on the finished pages; {len(found)} returning line(s) lettered in other words")
        print(json.dumps(found, ensure_ascii=False, indent=1))
        return 0
    if not run.cfg["pages"]["rights_confirmed"]:
        sys.exit("run.toml: set [pages] rights_confirmed = true to confirm you have the right to work on these pages")
    if not owner.command(run.cfg, "script_command"):
        sys.exit("no agent command: set [agent] command (or [owner] script_command) in run.toml")
    bad = 0
    waiting = {g["chapter"] for g in run.queue() if g["status"] == "todo"}
    for chapter in argv or [c for c, _ in run.chapters() if c in waiting and not ready(run, c)]:
        d = folder(run, chapter)
        if os.path.exists(os.path.join(d, "script.json")):
            print(f"{chapter}: has its script already (remove {d} to have it written anew)")
            continue
        try:
            s = make(run, chapter)
            if os.path.exists(os.path.join(d, "failed.txt")):
                os.remove(os.path.join(d, "failed.txt"))
            say = f"{chapter}: {len(s['lines'])} lines, {len(s['shared'])} shared, {len(s['edited'])} edited, {len(s['knows'])} thing(s) only the whole chapter tells, {s['seconds'] / 60:.0f} min"
        except Exception as e:  # noqa: BLE001      one chapter that fails must not keep the others waiting
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "failed.txt"), "w") as f:
                f.write(str(e) + "\n")
            say, bad = f"{chapter}: NO SCRIPT, its pages are lettered without one: {str(e)[:300]}", bad + 1
        print(say, flush=True)
        run.say("script", say)
    return 1 if bad else 0
