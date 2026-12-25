"""The finished book as words: every line that has been lettered, beside the line it was made from.

  run.py book RUN_DIR find TEXT             finished lines whose original or English holds TEXT
  run.py book RUN_DIR apart [CHAPTER]       where the book says one thing in two ways: names, forms of address, lines that come back, sounds
                                            (counting only, no model; most of what it lists is good writing, so read it)
  run.py book RUN_DIR read CHAPTER [--mend] a finished chapter is read as a story, by somebody who does not know it and by somebody who
                                            does. Without --mend the findings are only printed. With it each goes to an agent that
                                            looks at the page, and sets the line anew if the drawing bears the finding out

A chapter's writer (chapter.py) is handed the earlier lines its own seem to come back to. That needs no command.

The read is three agent jobs in RUN/endread/<chapter>/:
  first-english   gets only the finished English, a few pages at a time, and writes down at every stop what it believes
  first-original  the same with only the original
  editor          has the whole chapter in both languages, both notebooks and what the script knew; leaves findings.json
A model that is handed the whole chapter knows the ending and cannot say what page 5 made it believe. So the first two get a small
program that shows the next pages only when the notes on the last ones are written."""
from __future__ import annotations

import base64
import collections
import json
import math
import os
import re
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor

import chapter as ch
import ledger
import owner

SIGNS = r"[一-鿿々ヶ가-힣]"
KANA = r"[ァ-ヺー]"
STOP = set("a an the of to in on at for and or but so if is are was were be been being am i you he she it we they me him her us them my your his its our their this that these those there here "
           "what who whom which when where why how not no yes do does did don doesn didn have has had will would can could should shall may might must just now then too very all some any one".split())
TITLES = r"Mr|Mrs|Ms|Miss|Dr|Prof|Professor|Sensei|Lord|Lady|President|Chairman|Master|Uncle|Aunt|Auntie|Grandma|Grandpa|Madam|Old"
FORMS = r"さん|さま|様|先生|君|くん|ちゃん|教授|社長|会長|先輩|殿|님|씨|선생님|선배"
NEXT = '''"""python3 next.py   shows the next pages, once the notes on the last ones are written (notes-1.txt, notes-2.txt ...)."""
import base64, json, os, zlib
P = json.loads(zlib.decompress(base64.b64decode(open("pages.dat").read())))
n = next((i for i in range(len(P)) if not (os.path.exists(f"notes-{i + 1}.txt") and open(f"notes-{i + 1}.txt").read().strip())), len(P))
if n < len(P):
    print(P[n]["text"]); print(f"\\nYou have read as far as page {P[n]['to']}. Write notes-{n + 1}.txt, then run this again.")
else:
    json.dump([{"to": p["to"], "said": open(f"notes-{i + 1}.txt").read().strip()} for i, p in enumerate(P)], open("notebook.json", "w"), ensure_ascii=False, indent=1)
    print("That was the end of the chapter. Your notebook is complete, and so is your job.")
'''


def flat(s):
    return re.sub(r"[\s\u3000…・.。、,!！?？〜～―「」『』（）()〝〟“”\"'’‘♣★☆:：;；/／]+", "", s or "")


# ---------------------------------------------------------------- the lines
def finished(run, chapters=None, notes=False):
    """With `notes` only the words beside drawn sound effects, else everything but them.
    [{"c": chapter, "p": "p012", "id", "ja", "en", "g": group}] in reading order. A page that is not lettered yet stands with its script's lines ("g" is then empty)."""
    out, groups = [], {}
    for g in run.queue():
        groups.setdefault(g["chapter"], []).append(g)
    for c, _ in run.chapters():
        if chapters is not None and c not in chapters:
            continue
        done = {}
        for g in groups.get(c, []):
            for p in g["folders"] if g["status"] == "done" else ():
                try:
                    with open(os.path.join(run.gdir(g), p, "job.json"), encoding="utf-8") as f:
                        R = json.load(f)["regions"]
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                done[p] = [{"c": c, "p": p, "id": str(r.get("id")), "ja": " ".join(str(r["ja"]).split()), "en": " ".join(str(r["text"]).split()), "g": g["id"]}
                           for r in R if isinstance(r, dict) and (r.get("mode") == "gloss") == notes and r.get("ja") and r.get("text")]
        lettered = set(done)                                         # also a page where nothing had to be set: a number on a badge has a line in the script and stays as drawn
        try:
            with open(os.path.join(ch.folder(run, c), "script.json"), encoding="utf-8") as f:
                for x in json.load(f)["lines"] if not notes else ():
                    if x["p"] not in lettered:
                        if x.get("en") not in (None, "", "-"):
                            done.setdefault(x["p"], []).append({"c": c, "p": x["p"], "id": x["n"], "ja": x["ja"], "en": x["en"], "g": ""})
        except (OSError, ValueError, KeyError):
            pass
        out += [x for p in sorted(done) for x in done[p]]
    return out


def runs(s):
    return {s[i:i + 3] for i in range(len(s) - 2)}


def names(t):
    """Compounds and foreign words of a line, whole and in their parts."""
    G = set()
    for m in re.finditer(SIGNS + "{2,}|" + KANA + "{3,}", flat(t)):
        G.add(m[0])
        if re.match(SIGNS, m[0]):
            G.update(m[0][i:i + n] for n in range(2, len(m[0])) for i in range(len(m[0]) - n + 1))
    return G


# ---------------------------------------------------------------- before a chapter: what the book has said already
def recall(lines, book, most=40):
    """The lines of `book` (earlier chapters) that `lines` repeat, quote, answer or share a rare name with. Everyday phrases drop out by how often their characters turn up."""
    if not book:
        return []
    N, T = len(book), [runs(flat(x["ja"])) for x in book]
    df = collections.Counter(t for s in T for t in s)
    w = lambda S: sum(math.log((N + 1) / (df[t] or .5)) for t in S)          # noqa: E731
    inv, where = collections.defaultdict(list), collections.defaultdict(list)
    for i, s in enumerate(T):
        for t in s:
            if df[t] <= 60:
                inv[t].append(i)
        for n in names(book[i]["ja"]):
            where[n].append(i)
    score = {}
    for x in lines:
        s, quote = runs(flat(x["ja"])), 1.4 if re.search("[「“]", x["ja"]) else 1
        for j in {j for t in s if df[t] <= 60 for j in inv[t]}:
            both = s & T[j]
            if not re.search(SIGNS + "|" + KANA, "".join(both)):
                continue
            have = w(both)
            part = have / max(1e-9, min(w(s), w(T[j])))
            if part >= .5 and have >= min(20, 3 * math.log(N + 1)):          # (a short book has few rare runs)
                score[j] = max(score.get(j, 0), have * part * quote)
        here = names(x["ja"])
        for n in here:                                                        # a name or thing met before in few chapters: how it was put then
            I = where.get(n, ())
            if len(n) >= 3 and I and len({book[i]["c"] for i in I}) <= 2 and not any(n != m and n in m and m in where for m in here):
                score[I[0]] = max(score.get(I[0], 0), 2 * math.log((N + 1) / len(I)) + 2 * len(n))
    return [book[j] for j in sorted(sorted(score, key=score.get, reverse=True)[:most])]


def earlier(run, chapter, lines):
    """What a chapter's writer is told about the book so far; empty for the first chapter."""
    order = [c for c, _ in run.chapters()]
    book = finished(run, set(order[:order.index(chapter)])) if chapter in order else []
    hits = recall(lines, book)
    if not hits:
        return ""
    return ("\nWhat the book has said before, where this chapter seems to come back to it (chapter, page | original | English in print). Where a line here repeats, quotes or remembers "
            "one of them on purpose, let the reader hear the same words; a person or thing keeps its name. Where the original only happens to be alike, say it as this moment asks:\n"
            + "\n".join(f"{x['c']} {x['p']} | {x['ja']} | {x['en']}" for x in hits) + "\n")


# ---------------------------------------------------------------- the same thing in two ways
def stems(en):
    out = []
    for w in re.findall(r"[a-z]+", re.sub(r"['’](s|d|ll|re|ve|m|t)\b", "", en.lower())):
        if w in STOP or len(w) < 2:
            continue
        for e in ("ations", "ation", "ings", "ing", "ies", "ied", "ed", "es", "s", "ly", "y", "e"):
            if w.endswith(e) and len(w) - len(e) >= 3:
                w = w[:-len(e)]
                break
        out.append(w)
    return set(out)


def proper(L):
    """Words with a capital inside sentences and never without one: names."""
    up, low = collections.Counter(), collections.Counter()
    for x in L:
        if x["en"].upper() == x["en"]:
            continue
        for m in re.finditer(r"[A-Za-z]+", x["en"]):
            if not m[0][0].isupper():
                low[m[0]] += 1
            elif re.search(r"[a-z,] $", x["en"][:m.start()]):
                up[m[0].lower()] += 1
    return {w for w in up if not low[w] and len(w) > 2}


def address(L, chapter):
    """One form of a name with more than one English form: Hill-sensei and Mr. Hill."""
    P, by = proper(L), collections.defaultdict(lambda: collections.defaultdict(list))
    for i, x in enumerate(L):
        for m in re.finditer(r"((?:" + SIGNS + r"){1,4}?)(" + FORMS + ")", x["f"]):
            for t in re.finditer(r"(?:\b(" + TITLES + r")\.? )?\b([A-Za-z]+)\b(?:[- ](san|sensei|senpai|sama|kun|chan)\b)?", x["en"], re.I):
                if t[2].lower() in P:
                    by[(m[1][-2:], m[2], t[2].lower())][((t[1] or "") + "|" + (t[3] or "")).lower()].append(i)
    for (n, h, w), F in by.items():
        I = {i for f in F.values() for i in f}
        if len(F) < 2 or len(I) < 2 or len({L[i]["g"] for i in I}) < 2 or (chapter and not any(L[i]["c"] == chapter for i in I)):
            continue
        big = max(F, key=lambda f: len(F[f]))
        lack = [i for f in F if f != big for i in F[f]]
        if len(F[big]) >= len(lack):
            yield len(lack), n + h, F[big], lack, big.replace("|", f" {w} ").strip()


def comes_back(L, chapter):
    """Two lines of two groups share so many rare runs of characters that one repeats or quotes the other, and their English shares little."""
    N, T = len(L), [runs(x["f"]) for x in L]
    df, inv = collections.Counter(t for s in T for t in s), collections.defaultdict(list)
    w = lambda S: sum(math.log(N / df[t]) for t in S)                         # noqa: E731
    for i, s in enumerate(T):
        for t in s:
            if df[t] <= 60:
                inv[t].append(i)
    for i, s in enumerate(T):
        if chapter and L[i]["c"] != chapter:
            continue
        for j in {j for t in s if df[t] <= 60 for j in inv[t] if L[j]["g"] != L[i]["g"] and (j < i or (chapter and L[j]["c"] != chapter))}:
            both = s & T[j]
            if not re.search(SIGNS + "|" + KANA, "".join(both)):
                continue                                                      # greetings and the like
            have = w(both)
            part = have / max(1e-9, min(w(s), w(T[j])))
            a, b = L[i]["s"], L[j]["s"]
            same = len(a & b) / max(1, min(len(a), len(b)))
            if part >= .55 and have >= min(20, 3 * math.log(N + 1)) and same <= .74:
                yield have * part * (1.3 - same) * (1.4 if re.search("[「“]", L[i]["ja"] + L[j]["ja"]) else 1), "", [j], [i], ""


def things(L, chapter):
    """A name or thing has a usual English word, learnt from the finished pages, and some lines that have it in the original lack it."""
    N, C, B = len(L), len({x["c"] for x in L}), []
    where, df, P = collections.defaultdict(list), collections.Counter(w for x in L for w in x["s"]), {s for w in proper(L) for s in stems(w)}
    for i, x in enumerate(L):
        for g in names(x["ja"]):
            where[g].append(i)
    for g, I in where.items():
        n, inch = len(I), len({L[i]["c"] for i in I})
        if n < 2 or len({L[i]["g"] for i in I}) < 2 or (chapter and not any(L[i]["c"] == chapter for i in I)):
            continue
        c = collections.Counter(w for i in I for w in L[i]["s"])
        best = max(((k / n * math.log(N / df[w]), w) for w, k in c.items() if k >= 2 and k / n > 5 * df[w] / N), default=None)
        have = [i for i in I if best and best[1] in L[i]["s"]]
        lack = [i for i in I if i not in have]
        cover = len(have) / n
        if not lack or (cover < .45 and (n > 3 or inch > 1)):                 # an everyday word, said in many ways
            continue
        if chapter and not any(L[i]["c"] == chapter for i in lack + (have if inch == 1 else [])):
            continue
        B.append((math.log(N / n) * (.5 + cover) * (1.5 if inch <= max(2, C // 8) else 1) * (1.2 if len(g) > 2 else 1) * (2 if best and best[1] in P else 1), g, have, lack, best[1] if best else ""))
    return B


def heard_as(en):
    """An effect's word without its length: Eee and EEEEK stay two, Eee and Eeee! are one, and so are Knock and Knock knock, Ha ha and Hahaha."""
    s = re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z]+", "", en.lower()))
    return re.sub(r"(.{2,}?)\1+", r"\1", s)


def sounds(E, chapter=None):
    """[{"ja", "words": {English: [lines]}}]: one drawn sound with more than one English word beside it. ギッ and ギッ… are one sound, and so are キャーッ and キャー."""
    by = collections.defaultdict(lambda: collections.defaultdict(list))
    for x in E:
        k = re.sub(r"[ッっー]+", "", flat(x["ja"]))
        k = "".join(chr(ord(c) + 96) if "ぁ" <= c <= "ゖ" else c for c in k)
        if k:
            by[k][heard_as(x["en"])].append(x)
    out = []
    for W in by.values():
        W = {w: X for w, X in W.items() if w}
        if len(W) > 1 and (not chapter or any(x["c"] == chapter for X in W.values() for x in X)):
            order = sorted(W.values(), key=len, reverse=True)
            out.append({"ja": order[0][0]["ja"], "words": {X[0]["en"]: X for X in order}})
    return sorted(out, key=lambda e: -sum(map(len, e["words"].values())))


def apart(lines, chapter=None):
    """[{"ja", "usual", "with": [lines], "without": [lines]}], the likeliest first."""
    L = [{**x, "s": stems(x["en"]), "f": flat(x["ja"])} for x in lines if x["en"] and x["ja"]]
    out = []
    for find, most in ((address, 12), (comes_back, 30), (things, 40)):
        seen, k = [], 0
        for _, g, have, lack, w in sorted(find(L, chapter), key=lambda b: (-b[0], -len(b[1]))):
            s = set(have) | set(lack)
            if any(len(s & t) >= .7 * len(s) for t in seen) or (find is comes_back and any(s & t for t in seen)):
                continue
            seen.append(s)
            pick = lambda I, k: [L[i] for i in sorted(I, key=lambda i: (L[i]["c"] != chapter, i))[:k]]      # noqa: E731
            out.append({"ja": g, "usual": w, "with": pick(have, 3), "without": pick(lack, 4)})
            k += 1
            if k >= most:
                break
    return out


# ---------------------------------------------------------------- after a chapter: read as a story
def stops(lines, size=75):
    """Cut after whole pages, every `size` lines or so."""
    out, cur, page = [], [], None
    for x in lines:
        if x["p"] != page and len(cur) >= size:
            out.append(cur)
            cur = []
        cur.append(x)
        page = x["p"]
    if cur:
        out.append(cur) if len(cur) > size / 3 or not out else out[-1].extend(cur)
    return out


def pages_dat(lines, lang):
    P = []
    for part in stops(lines):
        text, page = [], None
        for x in part:
            if x["p"] != page:
                page = x["p"]
                text.append(f"\n== page {int(page[1:])}")
            text.append(f"{x['n']} | {x[lang]}")
        P.append({"to": int(page[1:]), "text": "\n".join(text)})
    return base64.b64encode(zlib.compress(json.dumps(P, ensure_ascii=False).encode())).decode()


def folder(run, chapter):
    return os.path.join(run.root, "endread", chapter)


def usage(run, chapter):
    """What the readers used, and the menders after them."""
    d = folder(run, chapter)
    try:
        with open(os.path.join(d, "mending.json"), encoding="utf-8") as f:
            mended = json.load(f).get("usage")
    except (OSError, ValueError):
        mended = None
    return ledger.merged([*(ledger.read_group(os.path.join(d, s)) for s in ("first-english", "first-original", "editor")), mended])


def read(run, chapter):
    """[{"n": [lines], "kind", "truth", "reader", "sure", "weight", "look", "fix": [{"n", "en"}]}] and the lines by number. An answer that is there already is not paid for again."""
    lines = [{**x, "n": f"{int(x['p'][1:])}.{x['id']}"} for x in finished(run, {chapter})]
    if not lines:
        sys.exit(f"{chapter} has no finished lines yet")
    if any(not x["g"] for x in lines):
        sys.exit(f"{chapter} is not finished: its pages from {next(x['p'] for x in lines if not x['g'])} on are not lettered yet")
    d = folder(run, chapter)
    try:
        with open(os.path.join(ch.folder(run, chapter), "script.json"), encoding="utf-8") as f:
            script = json.load(f)
    except (OSError, ValueError):
        script = {"lines": [], "knows": []}
    try:                                                                       # what a reader of the earlier chapters knows
        with open(os.path.join(run.root, "context", chapter + ".md"), encoding="utf-8") as f:
            series = "\nYou have read the chapters before this one, so this is no news to you:\n" + f.read().strip() + "\nWhat the present chapter tells you must still come from its words."
    except OSError:
        series = ""

    def first(step, lang, name):
        brief = owner.fill(owner.prompt(run.skill, "agent-brief-first-reader.md"), lang=name, series=series)
        return json.loads(ch.ask(run, d, step, brief, {"pages.dat": pages_dat(lines, lang), "next.py": NEXT}, "notebook.json", "novice_command"))
    with ThreadPoolExecutor(2) as ex:
        en, ja = ex.map(lambda a: first(*a), (("first-english", "en", "English"), ("first-original", "ja", run.cfg["owner"]["language"])))
    for p in {x["p"] for x in lines}:                                         # where a letterer reworded a line, the script's wording stands behind it
        mine = [x for x in lines if x["p"] == p]
        got, _, _ = ch.place(mine, [x for x in script["lines"] if x["p"] == p])
        for x in mine:
            if x["id"] in got and got[x["id"]].get("en") not in (None, "", "-") and ch.low(got[x["id"]]["en"]) != ch.low(x["en"]):
                x["script"] = got[x["id"]]["en"]
    book = lambda B: "\n\n".join(f"-- after page {r['to']}\n{r['said']}" for r in B)      # noqa: E731
    text, page = [], None
    for x in lines:
        if x["p"] != page:
            page = x["p"]
            text.append(f"\n== page {int(page[1:])}")
        text.append(f"{x['n']} | {x['ja']} | {x['en']}" + (f" [script: {x['script']}]" if x.get("script") else ""))
    known = ch.told(script.get("knows"))
    effects = [{**x, "n": f"{int(x['p'][1:])}.{x['id']}"} for x in finished(run, {chapter}, notes=True)]
    heard = "\n".join(f"{e['ja']}: " + "; ".join(f"{w} ({', '.join(x['n'] for x in X)})" for w, X in e["words"].items()) for e in sounds(effects))
    also = "\n" + owner.prompt(run.skill, "agent-brief-chapter-notes.md").strip() if run.cfg["owner"]["notes_page"] else ""
    answer = ch.ask(run, d, "editor", owner.fill(owner.prompt(run.skill, "agent-brief-chapter-end.md"), translators_notes=also),
                    {"chapter.txt": "\n".join(text), "reader-english.txt": book(en), "reader-original.txt": book(ja), "known.txt": known or "(nothing was noted)",
                     "sounds.txt": heard or "(every sound has one word)"},
                    "findings.json", "editor_command")
    return ch.listed_json(answer), {x["n"]: x for x in effects + lines}


def changes(found, by):
    """{group: {page: [(key, words)]}} for the mender, and the lines it is about."""
    out, n = {}, 0
    for e in found:
        for f in e.get("fix") or []:
            x = by.get(str(f.get("n"))) if isinstance(f, dict) else None
            if not x or not f.get("en") or " ".join(str(f["en"]).split()) == x["en"]:
                continue
            say = (f"{x['id']} \"{x['en']}\" ({x['ja']}): an editor who read the whole chapter, but only its words, wants \"{f['en']}\". What is so: {e.get('truth')} "
                   f"What the English makes a reader believe: {e.get('reader')}" + (f" Check in the drawing first: {e['look']}" if e.get("look") else ""))
            out.setdefault(x["g"], {}).setdefault(x["p"], []).append((f"story@{x['id']}", say))
            n += 1
    return out, n


def mend(run, chapter, C):
    """Each group's pages go to an agent with its lines; the pages are looked at again and filed. The queue is not touched, so another chapter may be running."""
    import gate
    S = gate.settings(run)
    sys.path.append(os.path.join(run.skill, "tools"))
    groups, used, say = {g["id"]: g for g in run.queue()}, [], {}

    def one(gid):
        g, gd = groups[gid], run.gdir(groups[gid])
        if not run.lay_open(g, sorted(C[gid])):
            return gid, None
        G = gate.Gate(S, gd).later(C[gid])
        run.file_pages(g, sorted(C[gid]))
        return gid, G
    with ThreadPoolExecutor(max(1, int(run.cfg["run"]["workers"]))) as ex:
        for gid, G in ex.map(one, sorted(C)):
            if G is None:
                say[gid] = "NOT MENDED: its working files are gone ([run] keep_for_review was false)"
                continue
            used.append(G["usage"])
            say[gid] = G["undone"] if G.get("undone") else f"{sum(map(len, C[gid].values()))} line(s) sent, " + (f"still named: {sum(map(len, G['left'].values()))}" if G["left"] else "nothing left to mend")
            for p, a in G["answers"].items():
                for k, v in a.items():
                    say[f"{gid} {p} {k.split('@', 1)[1]}"] = v
    settled(run, chapter, say, used)
    return say


def settled(run, chapter, say, used):
    """The chapter's last read is over. This file says so, to the runner too."""
    os.makedirs(folder(run, chapter), exist_ok=True)
    with open(os.path.join(folder(run, chapter), "mending.json"), "w", encoding="utf-8") as f:
        json.dump({"usage": ledger.merged(used), "said": say}, f, ensure_ascii=False, indent=1)
    return 0


def main(run, argv):
    """run.py book RUN_DIR find TEXT | apart [CHAPTER] | read CHAPTER [--mend]"""
    what, *rest = argv or [""]
    if what == "find" and rest:
        t = " ".join(rest)
        hits = [x for x in finished(run) if t.lower() in x["en"].lower() or flat(t) and flat(t) in flat(x["ja"])]
        for x in hits:
            print(f"{x['c']} {x['p']} {x['id']} | {x['ja']} | {x['en']}" + ("" if x["g"] else "   (script, not lettered yet)"))
        print(len(hits), "line(s)")
        return 0
    if what == "apart" and len(rest) < 2:
        c = rest[0] if rest else None
        order = [n for n, _ in run.chapters()]
        if c and c not in order:
            sys.exit(f"no chapter {c} in this run")
        B = apart([x for x in finished(run, set(order[:order.index(c) + 1]) if c else None) if x["g"]], c)
        for i, b in enumerate(B, 1):
            print(f"[{i}] " + (f"{b['ja']}: mostly \"{b['usual']}\"" if b["ja"] else "comes back?"))
            for x in sorted(b["with"] + b["without"], key=lambda x: (order.index(x["c"]), x["p"])):
                print(f"   {x['c']} {x['p']} {x['id']} | {x['ja'][:70]} | {x['en'][:170]}")
        E = sounds(finished(run, {c} if c else None, notes=True), c)
        for e in E:
            print(f"[sound] {e['ja']}: " + "; ".join(f"\"{w}\" {', '.join(x['c'] + ' ' + x['p'] + ' ' + x['id'] for x in X[:6])}" + (f" and {len(X) - 6} more" if len(X) > 6 else "") for w, X in e["words"].items()))
        print(len(B) + len(E), "to look at")
        return 0
    if what == "read" and rest and not rest[0].startswith("-"):
        if not run.cfg["pages"]["rights_confirmed"]:
            sys.exit("run.toml: set [pages] rights_confirmed = true to confirm you have the right to work on these pages")
        c = rest[0]
        if os.path.exists(os.path.join(folder(run, c), "mending.json")):
            print(f"{c} was read and mended already; to do it again remove {folder(run, c)}")
            return 0
        if "--mend" in rest and c in {g["chapter"] for g in run.queue()} and not finished(run, {c}):
            return settled(run, c, {}, [])                                     # a chapter of pictures only
        found, by = read(run, c)
        for e in found:
            print(f"- {e.get('kind')}, {e.get('sure')}, {e.get('weight')}: {', '.join(map(str, e.get('n') or []))}\n    so it is:  {e.get('truth')}\n    a reader believes:  {e.get('reader')}"
                  + (f"\n    look at:  {e['look']}" if e.get("look") else ""))
            for f in e.get("fix") or []:
                print(f"    {f.get('n')}  {(by.get(str(f.get('n'))) or {}).get('en')}\n      ->  {f.get('en')}")
        noted, found = [e for e in found if e.get("kind") == "note"], [e for e in found if e.get("kind") != "note"]
        C, n = changes(found, by)
        line = f"{c}: read as a story, {len(found)} finding(s), {n} line(s) to change on {sum(map(len, C.values()))} page(s)"
        print(line)
        run.say("endread", line)
        for e in noted:
            print(f"- note, {e.get('sure')}: {', '.join(map(str, e.get('n') or []))}\n    {e.get('note')}")
        if "--mend" not in rest:
            return 0
        said = mend(run, c, C) if C else {}
        if noted:                                                              # after the mending: a note quotes the line as it is printed
            import notes
            kept = notes.keep(run, c, noted, {f"{int(x['p'][1:])}.{x['id']}": x for x in finished(run, {c})})
            run.say("endread", f"{c}: {len(kept)} translator's note(s), in {os.path.relpath(notes.path(run, c), run.root)}")
        if not C:
            return settled(run, c, {}, [])
        for k, v in said.items():
            print(f"  {k}: {v}")
        return 0
    print(__doc__)
    return 0 if what in ("", "-h", "--help") else 1
