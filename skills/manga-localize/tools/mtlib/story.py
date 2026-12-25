"""mt story GLOSSARY PAGE_FOLDER… [--read work/secondread.json] [--more WORD]

What a chapter's glossary says that matters to THESE pages, on one screen. A glossary of a long series has thousands of entries
(600,000 characters), and an agent given the whole file opens it three or four times and writes its own filter. This prints the
story so far, the house conventions, the people named on the pages (and the leads), and only those names, terms, signs and
sounds whose Japanese stands on the pages, as the reader's list of their lettering has it.
Entries that are a spoken line and not a name or a term are listed apart: they are what somebody chose in another scene.
--more WORD prints every entry with WORD in it, whole."""
import argparse, json, os, re, sys

KATA = {i: i + 96 for i in range(0x3041, 0x3097)}                       # hiragana -> katakana


def bare(t):
    """Letters only, for finding: no spaces, marks, long bars or small tsu, hiragana as katakana."""
    return re.sub(r"[\s\W_ー〜~・ッ]", "", str(t).translate(KATA))


def parts(ja):
    return [p for p in (x.strip() for x in re.split(r"\s*[/／、]\s*", str(ja))) if p]


def spoken(e):
    """A line somebody says, not a name or a term: it ends as speech does, or English and Japanese are both sentences."""
    ja, en = str(e.get("ja", "")), str(e.get("en") or e.get("name") or "")
    return bool(re.search(r"[!?！？。…]\s*$", ja) or re.search(r"[ぁ-ん]{2,}$", ja) and len(en.split()) >= 2)


def seen(ja, page):
    """On the pages: two characters are enough with a kanji among them, kana alone want three (アノ is in every other line)."""
    return any(len(b) >= (2 if re.search(r"[一-鿿々가-힣]", b) else 3) and b in page for b in map(bare, parts(ja)))


def cut(t, n):
    t = " ".join(str(t).split()); return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " [...]"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("glossary"); p.add_argument("pages", nargs="*"); p.add_argument("--read", default="work/secondread.json"); p.add_argument("--more"); p.add_argument("--leads", type=int, default=5)
    a = p.parse_args(argv); g = json.load(open(a.glossary))
    if a.more:
        for k, v in g.items():
            for e in (v if isinstance(v, list) else [{n: x} for n, x in v.items()] if isinstance(v, dict) else [v]):
                if a.more.lower() in json.dumps(e, ensure_ascii=False).lower(): print(k, json.dumps(e, ensure_ascii=False))
        return
    lines, missing = [], []
    for d in a.pages:
        for f, keys in ((a.read, ("pieces", "items")), ("inventory.json", ("items", "regions", "pieces")), ("job.json", ("regions",))):
            try: r = json.load(open(os.path.join(d, f)))        # the reader's list first; what the agent wrote down itself counts too
            except (OSError, ValueError):
                if f == a.read: missing.append(d)
                continue
            got = r if isinstance(r, list) else next((r[k] for k in keys if isinstance(r.get(k), list)), [])
            lines += [str(x.get("ja") or "") for x in got if isinstance(x, dict)]
    page = "\n".join(bare(x) for x in lines); whole = {bare(x) for x in lines}
    if missing: print(f"(no reading of {', '.join(os.path.basename(m.rstrip('/')) for m in missing)} yet: ./mt secondread source.png --out {a.read}, then this again)\n")
    t = g.get("this_chapter")
    if t: print("## This chapter\n- " + t)
    s = g.get("story_so_far")
    if s:
        print("## Story so far")
        for k, v in (s.items() if isinstance(s, dict) else [("", s)]):
            for x in (v if isinstance(v, list) else [v]):
                print("-", x if not isinstance(x, dict) else f"Ch. {x['chapter']} {x.get('title_en') or x.get('title_ja') or ''}: {x.get('sets_up') or x.get('summary') or ''}" if x.get("chapter") else "; ".join(f"{n}: {y}" for n, y in x.items()))
    C = g.get("characters") or []; here = [c for c in C if seen(c.get("ja", ""), page) or any(seen(x.get("ja", ""), page) for x in c.get("addressed_as") or [])]; lead = [c for c in C[:a.leads] if c not in here]
    if C:
        print(f"\n## People named on these pages ({len(here)} of {len(C)}), then the leads in short")
        for c in here:
            how = "; ".join(f"{x.get('by')}: {x.get('ja')} = {x.get('en')}" for x in c.get("addressed_as") or [])
            print(f"- {c.get('name') or c.get('en')} ({c.get('ja')}). {c.get('role', '')} VOICE: {c.get('voice', '')}" + (f" CALLED: {how}" if how else "") + (f" {c['note']}" if c.get("note") else ""))
        for c in lead: print(f"- {c.get('name') or c.get('en')} ({c.get('ja')}). {cut(c.get('voice', ''), 260)}")
        rest = [f"{c.get('name') or c.get('en')} {c.get('ja')}" for c in C if c not in here and c not in lead][:40]
        if rest: print("  others in the book, --more NAME for one:", ", ".join(rest))
    V = g.get("conventions") or {}
    if V:
        print("\n## How this book does it (cut short; --more KEY for the whole of one)")
        for k, v in V.items(): print(f"- {k}: {cut(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), 230)}")
    fixed, said = [], []
    for k in ("terms", "signs"):
        for e in g.get(k) or []:
            if isinstance(e, dict) and seen(e.get("ja", ""), page): (said if spoken(e) else fixed).append(e)
    show = lambda e: f"- {e.get('ja')} = {e.get('en') or e.get('name')}" + (f"  ({cut(e['treatment'], 90)})" if e.get("treatment") else "") + (f"  [{cut(e['note'], 110)}]" if e.get("note") else "")
    if fixed: print("\n## Names, terms and signs on these pages: keep them, so that the book agrees with itself"); print("\n".join(show(e) for e in fixed))
    if said: print("\n## Lines like these were set once in another scene. Yours may want other words"); print("\n".join(show(e) for e in said))
    # a sound as it is printed (ゴーッ is not ゴ): first those that agree letter for letter, then those that differ only in length
    close = lambda t: re.sub(r"[\s\W_]", "", str(t).translate(KATA)); exact = {close(x) for x in lines}; E, near = [], []
    for e in g.get("effects") or []:
        if not isinstance(e, dict): continue
        P = parts(e.get("ja", ""))
        if any(close(p) and close(p) in exact for p in P): E.append(e)
        elif any(len(bare(p)) >= 2 and bare(p) in whole for p in P): near.append(e)
    if E or near:
        print("\n## Sounds on these pages, as set before; the picture decides which fits"); print("\n".join(show(e) for e in E[:30]))
        if near: print("  nearly the same kana:", "; ".join(f"{e.get('ja')} = {e.get('en')}" for e in near[:20]))


if __name__ == "__main__":
    main()
