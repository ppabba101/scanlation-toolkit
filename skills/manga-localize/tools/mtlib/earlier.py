"""`mt earlier`: pages and lines of the book before one's own, from this chapter and the ones before it.

Whoever letters pages 13 to 18 is handed a few pages before them. That is enough nearly always. Now and then it is not: a sign, a coat, a scar or a
remembered scene comes back from forty pages or three chapters ago, and nobody can say which one beforehand. So it can be asked for: the page as it was
drawn beside the page in English, or every line that holds a word. Pages after one's own are not shown: other agents may be lettering them now.

The runner says where the book is (MT_EARLIER, a small list it writes for each group). What is read is read at that moment, so a page finished
a minute ago is there."""
import json
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from . import budget
from .common import die, parse_box
from .view import _font, save_view

MOST = 40


def book() -> dict:
    p = os.environ.get("MT_EARLIER")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, TypeError, ValueError):
        die("there is no list of earlier pages here: a page lettered by itself, or a group that was started before the runner wrote one. `context/` in the group folder may have the pages just before.")


def chapter(b: dict, name: str | None) -> dict:
    C = b["chapters"]
    if name is None:
        return next((c for c in C if c["name"] == b["chapter"]), None) or die(f"your group begins chapter {b['chapter']}, so nothing of it stands before you. Name the chapter: `mt earlier {C[-1]['name'] if C else 'CHAPTER'}:PAGE`")
    exact = [c for c in C if c["name"].lower() == name.lower()]
    number = [c for c in C if name.isdigit() and (m := re.findall(r"\d+", c["name"])) and int(m[-1]) == int(name)]
    part = [c for c in C if name.lower() in c["name"].lower()]
    for found in (exact, number, part):
        if len(found) == 1:
            return found[0]
    die(f"{name!r} {'could be any of' if number or part else 'is none of'} the chapters before your pages: {', '.join(c['name'] for c in (number or part or C)[:30]) or 'there are none'}")


def place(b: dict, text: str) -> tuple[dict, int]:
    """'12', 'p012', 'ch3:12' or 'ch3:last' as (chapter, position from 1)."""
    name, _, page = text.rpartition(":")
    c = chapter(b, name or None)
    n = len(c["pages"])
    if page.lower() == "last":
        return c, n
    m = re.fullmatch(r"p?0*(\d+)", page.lower())
    if not m or not 1 <= int(m[1]) <= n:
        die(f"{text!r}: give the page's place in the chapter, 1 to {n}" + (" (the pages before yours)" if c["name"] == b["chapter"] else "") + ", or `last`")
    return c, int(m[1])


def finished(c: dict, n: int) -> str:
    return os.path.join(c["out"], os.path.splitext(c["pages"][n - 1])[0] + ".png")


def opened(path: str) -> Image.Image | None:
    try:
        with Image.open(path) as im:
            return ImageOps.exif_transpose(im).convert("RGB")
    except OSError:
        return None


def lines(c: dict) -> list:
    """(position, original, English, what it is) of a chapter: a finished page as it is lettered, any other as the chapter's script has it."""
    out, done = [], set()
    for folder, first, last in c["groups"]:
        for n in range(first, min(last, len(c["pages"])) + 1):
            if not os.path.isfile(finished(c, n)):
                continue
            try:
                with open(os.path.join(folder, f"p{n:03d}", "job.json"), encoding="utf-8") as f:
                    R = json.load(f)["regions"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            done.add(n)
            out += [(n, " ".join(str(r.get("ja") or "").split()), " ".join(str(r["text"]).split()), "beside a drawn sound" if r.get("mode") == "gloss" else "")
                    for r in R if isinstance(r, dict) and r.get("text")]
    try:
        with open(c["script"], encoding="utf-8") as f:
            for x in json.load(f)["lines"]:
                n = int(re.sub(r"\D", "", str(x["p"])) or 0)
                if 1 <= n <= len(c["pages"]) and n not in done and x.get("en") not in (None, "", "-"):
                    out.append((n, " ".join(str(x.get("ja") or "").split()), " ".join(str(x["en"]).split()), "script, not lettered yet"))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return sorted(out, key=lambda x: x[0])


def find(b: dict, words: str) -> None:
    flat = lambda s: re.sub(r"\s+", "", s).lower().replace("’", "'")  # noqa: E731
    want = flat(words)
    if not want:
        die("--find needs a word")
    hits = [(c["name"], *x) for c in b["chapters"] for x in lines(c) if want in flat(x[1]) or want in flat(x[2])]
    for name, n, ja, en, what in hits[-MOST:]:
        print(f"{name}:{n} | {ja} | {en}" + (f"  ({what})" if what else ""))
    print(f"{len(hits)} line(s) with {words!r} before your pages" + (f", the last {MOST} shown" if len(hits) > MOST else "")
          + (". See one in place: `mt earlier CHAPTER:PAGE --out earlier.png`" if hits else ". Try a shorter piece, or the word as the original has it"))


def show(a, b: dict) -> None:
    panels = []
    for text in a.pages:
        c, n = place(b, text)
        src, fin = opened(os.path.join(c["from"], c["pages"][n - 1])), opened(finished(c, n))
        if src is None and fin is None:
            die(f"neither the original nor the English of {c['name']}:{n} is there any more")
        if src is not None and fin is not None and fin.size != src.size:
            fin = fin.resize(src.size, Image.LANCZOS)
        for im, what in ((src, "original"), (fin, "English")):
            if im is not None:
                if a.box:
                    x0, y0, x1, y1 = parse_box(a.box, (im.height, im.width))
                    im = im.crop((x0, y0, x1, y1))
                panels.append((im, f"{c['name']}:{n} {what}"))
        print(f"{c['name']}:{n} (file {c['pages'][n - 1]})" + ("" if fin is not None else ": not lettered yet, the original only") + ("" if src is not None else ": the original is gone, the English only"))
    w, h, gap, head = max(im.width for im, _ in panels), max(im.height for im, _ in panels), 8, 20
    f = budget.fit(a, w, h, a.scale, frame=(0, head), across=len(panels), gap=gap)
    small = [(im.resize((max(1, round(im.width * f.scale)), max(1, round(im.height * f.scale))), Image.LANCZOS), t) for im, t in panels]
    board = Image.new("RGB", (sum(im.width for im, _ in small) + gap * (len(small) - 1), max(im.height for im, _ in small) + head), (255, 255, 255))
    d, font, x = ImageDraw.Draw(board), _font(13), 0
    for im, t in small:
        board.paste(im, (x, head))
        d.text((x + 3, 2), t, fill=(160, 0, 0), font=font)
        x += im.width + gap
    save_view(np.array(board), a.out, f, more="Fewer pages in one picture, or --box x0,y0,x1,y1 for a part of the page.")


def cmd_earlier(a) -> None:
    b = book()
    if a.find:
        find(b, a.find)
        if not a.pages:
            return
    if not a.pages:
        for c in b["chapters"]:
            done = sum(os.path.isfile(finished(c, n + 1)) for n in range(len(c["pages"])))
            print(f"{c['name']}: pages 1-{len(c['pages'])}, {done} of them in English" + (" (this chapter, before your pages)" if c["name"] == b["chapter"] else ""))
        print("See one: `mt earlier CHAPTER:PAGE --out earlier.png`; look for a line: `mt earlier --find WORDS`" if b["chapters"] else "your pages are the first of the book")
        return
    if not a.out:
        die("--out PICTURE: where the pages are to be drawn")
    if len(a.pages) > 4:
        die("four pages at most in one picture, or nothing on them can be read")
    show(a, b)


def arguments(sub) -> None:
    import argparse
    s = sub.add_parser("earlier", help="a page of the book before yours, of any chapter, original beside English; or the lines that hold a word",
                       formatter_class=argparse.RawDescriptionHelpFormatter, epilog="""examples
  mt earlier                                    which chapters and pages stand before yours, and how many are in English
  mt earlier 12 --out earlier.png               page 12 of this chapter
  mt earlier ch3:12 ch3:last --out earlier.png  pages of another chapter (its name, a part of it, or its number)
  mt earlier 3:12 --box 0,900,800,1600 --scale 2 --out sign.png
  mt earlier --find lighthouse                  every earlier line with it, in either language""")
    s.add_argument("pages", nargs="*", metavar="PAGE", help="its place in the chapter, or CHAPTER:PAGE")
    s.add_argument("--find", metavar="WORDS", help="list the lines that hold this, original and English")
    s.add_argument("--box", help="only this part of the page, x0,y0,x1,y1"); s.add_argument("--scale", type=float, default=1.0)
    s.add_argument("--out", help="the picture to write")
    s.set_defaults(fn=cmd_earlier)
