"""One size for one print, across the pages of a group.

evensize.py evens the speech of one page. A piece of a webtoon's scroll holds two or three balloons, so nothing there was ever compared, and whoever letters
it judges each balloon by itself: the Korean stood in one size through a whole chapter and the English beside it ran from 29 to 43 px, each line well set,
and wrong together. `mt sizes p001 p002 …` puts the sizes side by side while the pages are still being made; the group's check asks once about a line that
stands apart. It decides nothing: a small balloon that is really full stays the exception.

The face wanders the same way. A reader says "this balloon looks heavy", the agent gives that one balloon a lighter font file, and a chapter the Korean prints in
one gothic speaks in three. Such a line also stopped counting as speech, because it named a file and no role, so its size was not compared either."""
from __future__ import annotations

import json
import os
import statistics

ROLES = ("dialogue", "thought", "narration")
APART = 0.12        # a reader who scrolls past sees a step of about an eighth
SAME = 1.2          # source characters within this ratio are one size (evensize.NEAR)
GROUP = 0.09        # a whole group apart from the others: smaller steps show when every line has them
LIKE = 1.1          # the original's middle sizes of two groups within this ratio are one print
SHORT = 4           # a mark, "..." or two syllables measure too small to tell the size of their print


def _load(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def lines(d: str, report: str = "final.png.letter.json") -> list:
    """The ordinary lines of a page folder: [{"page", "id", "style", "size", "src", "short", "text", "own"}]. "src" is 0 where the job names no lettering to be
    like. "own" is (its face, the face of its style) where the job gives this one line a font file of its own."""
    job = {str(r.get("id")): r for r in (_load(os.path.join(d, "job.json")) or {}).get("regions") or []}
    ja = {i: str(r.get("ja") or "") for i, r in job.items()}
    sheet = _load(os.path.join(d, "styles.json")) or _load(os.path.join(os.path.dirname(os.path.abspath(d)), "styles.json")) or {}
    out = []
    for r in (_load(os.path.join(d, report)) or {}).get("regions") or []:
        role = r.get("role")
        own = None
        if role not in ROLES and (job.get(str(r.get("id"))) or {}).get("font"):
            usual = ((sheet.get("styles") or {}).get(str(r.get("style"))) or {}).get("font")
            face = (sheet.get("fonts") or {}).get(usual)
            if usual in ROLES and isinstance(face, str):
                role = usual
                if os.path.basename(face).lower() != os.path.basename(str(r.get("font"))).lower():
                    own = (str(r.get("font")), os.path.basename(face))
        if (r.get("status") == "set" and r.get("mode") in (None, "fit") and role in ROLES and not r.get("rotated")
                and r.get("lines") and isinstance(r.get("size"), (int, float))):
            told = ja.get(str(r["id"])) or ""
            out.append({"page": os.path.basename(os.path.normpath(d)), "id": str(r["id"]), "style": str(r.get("style") or role), "size": float(r["size"]),
                        "src": float(r.get("src_glyph") or 0), "short": bool(told) and sum(c.isalnum() for c in told) <= SHORT, "text": " ".join(r.get("lines") or []), "own": own,
                        "strokes": (r.get("stroke_px"), r.get("src_stroke_px"))})
    return out


def compare(L: list) -> dict:
    """{style: {"usual", "src", "lines", "apart"}}. "apart": lines whose size leaves the style's usual one although the original prints them alike."""
    out = {}
    for style in dict.fromkeys(e["style"] for e in L):
        of = [e for e in L if e["style"] == style]
        told = [e for e in of if e["src"]]
        src = statistics.median([e["src"] for e in told if not e["short"]] or [e["src"] for e in told] or [0])
        alike = [e for e in of if not e["src"] or 1 / SAME <= e["src"] / src <= SAME or (e["short"] and e["src"] < src)]   # not measured: its style says it is the same print
        usual = statistics.median([e["size"] for e in alike])
        out[style] = {"usual": usual, "src": src, "lines": of, "apart": [e for e in alike if abs(e["size"] / usual - 1) > APART] if len(alike) >= 4 else []}
    return out


def asked_once(group: str, pages: list) -> dict:
    """{page: [(key, words)]} for the lines that stand apart. Sizes are asked about the first time the group is looked at only: an answer ends the matter. A face is asked about
    once for every line that gets one, whenever that is: a line was given a lighter cut while something else was mended, after the only look, and stayed so."""
    mark, out, seen = os.path.join(group, "sizes-asked.json"), {}, {}
    first = not os.path.exists(mark)
    if not first:
        try:
            with open(mark, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            return {}
    every = [e for d in pages for e in lines(d)]
    for e in every:
        if e["own"] and seen.get(f"{e['page']} {e['id']} face") != e["own"][0]:
            ours, theirs = e["strokes"]
            seen[f"{e['page']} {e['id']} face"] = e["own"][0]
            out.setdefault(e["page"], []).append((f"face@{e['id']}", f"{e['id']} \"{e['text'][:60]}\" stands in {e['own'][0]}, chosen for this one line; its style, `{e['style']}`, is set in "
                f"{e['own'][1]} everywhere else in the chapter" + (f" (its strokes are {ours:g} px, the original's {theirs:g})" if ours and theirs else "") + ". A voice that changes its face from "
                "balloon to balloon looks like a mistake once somebody scrolls. If the original prints this line like the others, take the font off the region. If it really prints it "
                "apart, give that look a style of its own in proposals.json. If the style's face is wrong for the whole chapter, say so in the report and keep to it here"))
    for style, c in compare(every).items() if first else ():
        low, high = min(e["size"] for e in c["lines"]), max(e["size"] for e in c["lines"])
        for e in c["apart"]:
            seen[f"{e['page']} {e['id']}"] = e["size"]
            out.setdefault(e["page"], []).append((f"size@{e['id']}", f"{e['id']} \"{e['text'][:60]}\" stands at {e['size']:g} px. " + (f"The original prints this group's `{style}` lines in one size, and the " if e["src"] else
                f"Its style, `{style}`, is one print for the whole group (this line's original was not measured: look whether it is printed like the others), and the ")
                + f"English runs from {low:g} to {high:g}, mostly about {c['usual']:g}. Nobody sees it on one page, everybody sees it scrolling. Bring it to about {c['usual']:g}, with other breaks or fewer "
                "words if the balloon is tight; if the balloon is really full at that size, or the original does print this line apart, leave it and say so"))
    with open(mark, "w", encoding="utf-8") as f:
        json.dump(seen, f)
    return out


def width(d: str) -> int:
    try:
        with open(os.path.join(d, "source.png"), "rb") as f:
            return int.from_bytes(f.read(24)[16:20], "big")
    except OSError:
        return 0


def against(group: str, pages: list, others: list) -> dict:
    """{page: [(key, words)]}: a kind of line that this whole group sets in another size than the groups before it, where the original prints both alike. Asked once a kind.

    Inside such a group nothing stands apart, so nobody inside it can see it. `others` are page folders of groups that had come to this check earlier: with
    everybody compared to everybody, two groups checked at one moment would each take over the other's size."""
    mark = os.path.join(group, "gate-sizes-asked.json")
    seen = _load(mark) or []

    def gather(ds):
        by = {}
        for d in ds:
            w = width(d)
            for e in lines(d) if w else ():
                by.setdefault(e["style"], []).append((e["size"] / w, e["src"] / w if not e["short"] else 0, e))
        return by
    ours, theirs, out, w = gather(pages), gather(others), {}, max(map(width, pages), default=0)
    for style, L in ours.items():
        T = theirs.get(style) or []
        if style in seen or len(L) < 3 or len(T) < 4:
            continue
        a, b = statistics.median(x[0] for x in L), statistics.median(x[0] for x in T)
        ja, jb = ([x[1] for x in X if x[1]] for X in (L, T))
        printed = statistics.median(ja) / statistics.median(jb) if len(ja) >= 2 and len(jb) >= 2 else 1.0
        if abs(a / b - 1) <= GROUP or not 1 / LIKE <= printed <= LIKE:
            continue
        seen.append(style)
        out.setdefault(L[0][2]["page"], []).append((f"sizes@{style}", f"all of this group's `{style}` lines ({', '.join(x[2]['page'] + ' ' + x[2]['id'] for x in L[:12])}{' …' if len(L) > 12 else ''}) stand at about "
            f"{a * w:.0f} px. On the other pages of this series the same kind stands at about {b * w:.0f}, and the original prints it in one size. Your pages agree with each other, so it cannot be seen from "
            f"inside them; the reader scrolls or turns from one to the other and sees the voice {'shrink' if a < b else 'grow'}. Bring them to about {b * w:.0f} (`mt mend` takes them all at once), with other breaks or a "
            "shorter word where a balloon is tight; one that is really full at that size stays smaller"))
    if out:
        with open(mark, "w", encoding="utf-8") as f:
            json.dump(seen, f)
    return out


def cmd_sizes(a) -> None:
    L = []
    for d in a.pages:
        got = lines(d)
        if not got and not os.path.exists(os.path.join(d, "final.png.letter.json")):
            print(f"{d}: no final.png.letter.json yet")
        L += got
    for style, c in compare(L).items():
        print(f"{style}: {len(c['lines'])} line(s), usual size {c['usual']:g} px" + (f" beside source characters of about {c['src']:.0f} px" if c["src"] else ""))
        for e in c["lines"]:
            print(f"   {e['page']} {e['id']:<5} {e['size']:>5g}  ({'source ' + format(e['src'], '.0f') if e['src'] else 'source not measured'}{', too short to measure well' if e['short'] and e['src'] else ''})  {'<- apart  ' if e in c['apart'] else ''}{'<- in ' + e['own'][0] + ', its style in ' + e['own'][1] + '  ' if e['own'] else ''}{e['text'][:60]}")
    print("What the original prints in one size should read as one size here. Settle the size most balloons can carry, then give the tight ones other breaks or fewer words before "
          "a smaller size; a line the original prints larger or smaller stays so.")


def arguments(sub) -> None:
    s = sub.add_parser("sizes", help="the size of every ordinary line on several pages side by side: which stand apart although the original prints them alike, and which were given a face of their own")
    s.add_argument("pages", nargs="+", help="page folders with a finished final.png")
    s.set_defaults(fn=cmd_sizes)
