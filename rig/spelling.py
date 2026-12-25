"""A name in the glossary that stands nowhere in a chapter, while a name one character away does.

Whoever sets a series up reads the names off a few pages, and one misread stroke (중 as 종, 祐 as 裕) gives a person the wrong name in every
chapter: later readers see the right letters and trust the glossary. So before a chapter is written the two are compared, and where they
differ by one character a small job looks at the lettering, enlarged, and says which it is. Each pair is asked about once in a series.
"""
from __future__ import annotations

import json
import os
import re


def flat(t):
    return re.sub(r"[\W_]+", "", str(t or ""))


TITLES = re.compile(r"(さん|ちゃん|くん|さま|さあん|様|君|殿|氏|先生|씨|님|선생님)$")
NOT_A_NAME = set("家様君氏殿達等方邸宅店組院寺村町市県山川")                    # after a family name these make another word, not another person


def script_of(c):
    o = ord(c)
    return ("hangul" if 0xAC00 <= o <= 0xD7A3 else "kanji" if 0x4E00 <= o <= 0x9FFF or c == "々" else "kata" if 0x30A0 <= o <= 0x30FF
            else "hira" if 0x3040 <= o <= 0x309F else "other")


def near(gl: dict, lines: list) -> list:
    """[(glossary entry, the form on the page, the line it stands in)] for people whose name as the glossary writes it is not in these lines.
    Only what can be a name counts: three or more letters of hangul or kanji (four of katakana), standing by itself, one letter of the same kind changed."""
    people = [c for c in gl.get("characters") or [] if isinstance(c, dict) and c.get("ja")]
    names = {id(c): TITLES.sub("", flat(c["ja"])) for c in people}
    known, text, out = set(names.values()), "\n".join(flat(x["ja"]) for x in lines), []
    for c in people:
        name = names[id(c)]
        kinds = {script_of(k) for k in name}
        if len(kinds) != 1 or not (k0 := kinds.pop()) in ("hangul", "kanji", "kata") or len(name) < (4 if k0 == "kata" else 3):
            continue
        if name in text or (len(name) == 3 and k0 != "kata" and name[1:] in text):                                   # (a given name alone confirms its spelling)
            continue
        seen = set()
        for x in lines:
            for t in re.findall(r"[^\W_]+", str(x["ja"])) if k0 == "hangul" else [flat(x["ja"])]:
                for i in range(1 if k0 == "hangul" else len(t) - len(name) + 1):                                      # (a Korean name begins its word)
                    w = t[i:i + len(name)]
                    if len(w) < len(name) or w in seen or w in known or sum(a != b for a, b in zip(w, name)) != 1 or {script_of(k) for k in w} != {k0}:
                        continue
                    if k0 != "hangul" and any(script_of(k) == k0 for k in (t[i - 1:i] + t[i + len(name):i + len(name) + 1])) or any(a != b and a in NOT_A_NAME for a, b in zip(w, name)):
                        continue
                    seen.add(w)
                    out.append((c, w, x))
    return out


BRIEF = """The glossary of this series and the lettering of a page disagree about names. For each pair below, open the picture and read the letters one by one:
it is the line enlarged, straight from the page.

{pairs}

Decide for each whether the page names the same person as the glossary. If it does, the glossary was misread, and the page is right: give the name as the page
writes it, and the English spelled from those letters in the way the glossary spells its other names ({others}). If the page says something else that only
looks alike (another person, a family's name with a different ending, an ordinary word), leave the glossary as it is.

Write names.json, a list with one entry for each pair and nothing else in the file:
[{{"glossary": "...", "page": "...", "same": true or false, "ja": "the name as the page writes it", "en": "...", "variants": ["the shorter English forms in use"], "why": "a few words"}}]
Use an empty "en" and "variants" where "same" is false."""


def correct(gl: dict, answers: list, asked: list) -> list:
    """Put the answers into the glossary; returns [(old, new)] English names. An answer about a name that was not asked about is not taken."""
    pairs, done = {(flat(c["ja"]), w) for c, w, _ in asked}, []
    for a in answers:
        old, page = flat(a.get("glossary")), flat(a.get("page"))
        if a.get("same") is not True or (old, page) not in pairs or flat(a.get("ja")) != page or not str(a.get("en") or "").strip():
            continue
        c = next((c for c in gl.get("characters") or [] if isinstance(c, dict) and flat(c.get("ja")) == old), None)
        if c is None:
            continue
        gone = [c.get("en")] + [v for v in c.get("variants") or [] if v not in (a.get("variants") or []) and set(low(v)) and any(p in low(c.get("en")) for p in low(v))]
        done.append((c.get("en"), a["en"]))
        keep = [v for v in c.get("variants") or [] if v not in gone]                                                          # (a nickname stays)
        c.update(ja=a["ja"], en=a["en"], variants=list(dict.fromkeys([*(a.get("variants") or []), *keep])), was=list(dict.fromkeys([*(c.get("was") or []), *[g for g in gone if g and g != a["en"]]])))
        short = [(g, v) for g in gone[1:] for v in (a.get("variants") or [])[:1]]
        for rows in gl.values():                                                                                             # other entries that mention the name
            for r in rows if isinstance(rows, list) else []:
                if isinstance(r, dict) and r.get("note"):
                    for g, v in [(gone[0], a["en"]), *short]:
                        r["note"] = re.sub(rf"\b{re.escape(g)}\b", v, r["note"])
    return done


def low(t):
    return re.sub(r"[^a-z0-9]+", " ", str(t or "").lower()).split()


def settle(run, d, lines, picture, ask, listed_json, locked, say) -> None:
    """`picture(line, path)` writes the enlarged line; `ask` is chapter.ask."""
    path = run.path(run.cfg["series"]["glossary"])
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        gl = json.load(f)
    book = os.path.join(run.root, "script", "names-looked-at.json")
    told = json.load(open(book, encoding="utf-8")) if os.path.exists(book) else {}
    P = [(c, w, x) for c, w, x in near(gl, lines) if f"{flat(c['ja'])} {w}" not in told]
    if not P:
        return
    w_ = os.path.join(d, "names")
    os.makedirs(w_, exist_ok=True)
    rows = []
    for i, (c, w, x) in enumerate(P, 1):
        picture(x, os.path.join(w_, f"{i}.png"))
        rows.append(f"{i}. picture {i}.png; the glossary has {c['ja']} = {c.get('en')} ({c.get('note') or 'no remark'}); a reader read the page as {w}, in the line: {x['ja']}")
    others = "; ".join(f"{c['ja']} = {c.get('en')}" for c in gl.get("characters") or [] if isinstance(c, dict))
    A = listed_json(ask(run, d, "names", BRIEF.format(pairs="\n".join(rows), others=others), {}, "names.json"))
    with locked(path + ".lock"):
        with open(path, encoding="utf-8") as f:
            gl = json.load(f)
        done = correct(gl, A, P)
        if done:
            with open(path + ".new", "w", encoding="utf-8") as f:
                json.dump(gl, f, ensure_ascii=False, indent=1)
            os.replace(path + ".new", path)
    for a in A:
        told[f"{flat(a.get('glossary'))} {flat(a.get('page'))}"] = {"same": a.get("same"), "why": a.get("why")}
    with open(book, "w", encoding="utf-8") as f:
        json.dump(told, f, ensure_ascii=False, indent=1)
    for old, new in done:
        say(f"glossary: {old} was misread, the page says {new}")
