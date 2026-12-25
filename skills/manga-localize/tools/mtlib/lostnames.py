"""Names that stood in the chapter's script and did not reach the page.

A line that is shortened to fit its balloon often loses the name first, and it is sometimes the only place in a scene that says who is meant. `lost(group, pages)` finds
such lines once per group: the script (chapter-script.json) names somebody of its cast in a line, the line on the page does not. It decides nothing. The agent is asked to look."""
import json
import os
import re

TITLES = {"The", "Old", "Young", "Little", "Man", "Woman", "Boy", "Girl", "Lady", "Mother", "Father", "Mom", "Dad", "Grandma", "Grandpa", "Uncle", "Aunt", "Brother", "Sister",
          "Miss", "Mrs", "Master", "Professor", "Doctor", "Teacher", "Coach", "Chief", "President", "Narrator", "Reporter", "Announcer", "Friend", "Students", "Crowd"}
bare = lambda t: re.sub(r"\s+", "", str(t or ""))


def _load(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def cast_names(cast):
    """The proper names of a script's cast, whose entries read `Name | who that is | how they talk`."""
    return {m for x in cast or [] for m in re.findall(r"\b[A-Z][\w'-]{2,}", str(x).split("|")[0])} - TITLES


def lost(group, pages):
    """[(page, region id, name, original, script line, page line)]"""
    S = _load(os.path.join(group, "chapter-script.json")) or {}
    names, out = cast_names(S.get("cast")), []
    for d in pages if names else []:
        p = os.path.basename(d)
        R = [r for r in (_load(d + "/job.json") or {}).get("regions") or [] if bare(r.get("ja")) and bare(r.get("text"))]
        for x in S.get("lines") or []:
            ja, N = bare(x.get("ja")), [n for n in names if re.search(rf"\b{re.escape(n)}\b", str(x.get("en")))]
            if not N or len(ja) < 2 or not _same_page(x.get("p"), p):
                continue
            at = [r for r in R if bare(r["ja"]) == ja]
            if len(at) != 1:        # split over two balloons, or the same words twice: not certain which line it is
                continue
            now = bare(at[0]["text"]).lower()
            out += [(p, at[0]["id"], n, x["ja"], x["en"], " ".join(at[0]["text"].split())) for n in N if n.lower() not in now]
    return out


def _same_page(a, b):
    """The script calls a page by its file's name, the group's folder may call it by p and the last number."""
    a, b = str(a), str(b)
    return a == b or (re.findall(r"\d+", a)[-1:] or [a])[0].lstrip("0") == (re.findall(r"\d+", b)[-1:] or [b])[0].lstrip("0")


def asked_once(group, pages):
    """{page: [(key, words)]}, the first time only."""
    mark = os.path.join(group, "names-asked.json")
    if os.path.exists(mark):
        return {}
    out, L = {}, lost(group, pages)
    for p, i, n, ja, en, now in L:
        out.setdefault(p, []).append((f"name@{i}", f"{i} \"{now}\": the chapter's script names {n} here (\"{en}\", for {ja}) and the page does not. Would a reader still know who is meant, from this page and the "
                                      f"one before? If the scene names {n} nowhere else, bring the name back, in fewer words around it if room is short. If it is plain who is meant, leave the line"))
    with open(mark, "w", encoding="utf-8") as f:
        json.dump(L, f, ensure_ascii=False)
    return out
