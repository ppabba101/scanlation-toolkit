"""Translator's notes: one plain page after a chapter, for what no wording can carry over, and now and then one small line in a page's margin.

  run.py notes RUN_DIR CHAPTER [--out FILE.png]     draw the page of a chapter from RUN_DIR/notes/<chapter>.json, and beside it
                                                    every page that gets a line in its margin, to look at

The editor who reads a finished chapter as a story (book.py) writes that file when run.toml has `[owner] notes_page = true`:
[{"n": ["10.b8"], "page": 10, "line": "the English as printed", "note": "what the reader needs"}]. Change, add or delete
entries by hand as you like: the page is drawn from the file each time the chapter is packed, and an empty list means no page.

An entry with a "margin" (a few words, one line) is also printed on its page, for a scene that cannot be followed without it.
It goes on blank paper only: outside the panels, or in an empty band between two pictures of a strip; plain type of one size,
no box. Where a page has no such place the line is left out, and the page after the chapter still says it. The finished pages
in out/ stay as they are: the line is set on the copy that goes into the archive, so a page may be lettered again at any time. docs/consistency.md, section 6, says when a note is worth having.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "manga-localize", "tools"))
import findpython  # noqa: E402
findpython.need()
import numpy as np
from PIL import Image, ImageDraw, ImageFont

NAME = "zzz-translators-notes"                                       # sorts after every page of the chapter
INK, SOFT, RULE, PAPER = (28, 28, 28), (105, 105, 105), (190, 190, 190), (255, 255, 255)


def path(run, chapter):
    return os.path.join(run.root, "notes", chapter + ".json")


def load(run, chapter):
    try:
        with open(path(run, chapter), encoding="utf-8") as f:
            return [x for x in json.load(f) if isinstance(x, dict) and str(x.get("note") or "").strip()]
    except (OSError, ValueError):
        return []


def boxes(folder):
    """{id: box} of what is lettered on a page: as the letterer reported it (final.png.letter.json), else as the job asked for it."""
    out = {}
    for name in ("final.png.letter.json", "job.json"):
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                R = json.load(f)["regions"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for r in R if isinstance(R, list) else ():
            box = isinstance(r, dict) and (r.get("ink_bbox") or (r.get("as_set") or {}).get("ink") or (r.get("text") and (r.get("shape") or {}).get("box")))
            if isinstance(box, list) and len(box) == 4:
                out.setdefault(str(r.get("id")), [round(float(v)) for v in box])
    return out


def where(folder, line):
    """The centre of a line on its page, or None."""
    b = boxes(folder).get(line)
    return b and [round((b[0] + b[2]) / 2), round((b[1] + b[3]) / 2)]


def quoted(at, en):
    """The line a note quotes: the first of its lines, with the ones after it on the same page as long as the sentence goes on. A sentence that runs through two joined
    balloons is two lines, and "... Shall I" is no quotation. `en` gives the English of a line number."""
    said = " ".join(en(at[0]).split())
    for n in at[1:]:
        if n.split(".")[0] != at[0].split(".")[0] or not en(n).lstrip(" .\u2026")[:1].islower() or re.search(r"[.!?\u2026\u2014][\"'\u2019\u201d)]*$", said):
            break
        said += " " + " ".join(en(n).split())
    return re.sub(r"^(?:\.{3}|\u2026)\s*", "", said) or said


def keep(run, chapter, found, by):
    """The editor's notes, with the lines as they are printed now, in the order of the pages. A file that a person may have changed is left alone."""
    if os.path.exists(path(run, chapter)):
        return load(run, chapter)
    out = []
    for e in found:
        at = [str(n) for n in e.get("n") or [] if str(n) in by]
        if e.get("kind") == "note" and str(e.get("note") or "").strip() and at and e.get("sure") != "maybe" and (e.get("sure"), e.get("weight")) != ("likely", "small"):
            out.append({"n": at, "page": int(at[0].split(".")[0]), "line": quoted(at, lambda n: by[n]["en"]), "note": " ".join(str(e["note"]).split())})
            if str(e.get("margin") or "").strip() and e.get("sure") == "sure":
                out[-1].update(margin=" ".join(str(e["margin"]).split()), at=where(os.path.join(run.gdir({"id": by[at[0]]["g"]}), by[at[0]]["p"]), by[at[0]]["id"]))
    out.sort(key=lambda x: x["page"])
    os.makedirs(os.path.dirname(path(run, chapter)), exist_ok=True)
    with open(path(run, chapter), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return out


OTHERS = ("/System/Library/Fonts/AppleSDGothicNeo.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
          "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", "C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/msgothic.ttc")


def runs(text, font, fonts):
    """The text cut where the face has to change: the comic face has no kanji and no Hangul, and would print empty boxes."""
    out = []
    for c in text:
        f = font
        if ord(c) >= 0x1100 and not 0x2000 <= ord(c) < 0x2100:
            blank = lambda t: bytes(t.getmask("\U0010ffff")) == bytes(t.getmask(c)) or not any(bytes(t.getmask(c)))  # noqa: E731, B023
            for p in (*glob.glob(os.path.join(fonts, "shipporimincho", "*.ttf")), *OTHERS):
                if os.path.exists(p) and not blank(t := ImageFont.truetype(p, round(font.size * 0.92))):
                    f = t
                    break
        if out and out[-1][1] is f or out and f is not font and out[-1][1].path == f.path:
            out[-1][0] += c
        else:
            out.append([c, f])
    return out


def wrap(text, font, width):
    out, cur = [], ""
    for w in text.split():
        if cur and font.getlength(cur + " " + w) > width:
            out.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return out + [cur] if cur else out


FACE = os.path.join("sourceserif4", "SourceSerif4-")        # a book's text face, not one of the comic's: a note is the translator speaking, not the story


def paragraph(text, font, width):
    """Wrapped, without a last row of one short word or two: the rows above give a little so that it is no longer left alone."""
    rows = wrap(text, font, width)
    for part in (0.97, 0.94, 0.91, 0.88, 0.85):
        if len(rows) < 2 or font.getlength(rows[-1]) >= 0.3 * width:
            break
        tried = wrap(text, font, part * width)
        if len(tried) > len(rows):
            break
        if font.getlength(tried[-1]) >= 0.3 * width:
            return tried
    return rows


def margin_face(fonts, px):
    """The face of the small line on a page: the same serif, in italics, so that it is taken neither for speech nor for a sound; a little stronger than
    the book's italics, which go thin at this size on a phone."""
    f = ImageFont.truetype(os.path.join(fonts, "sourceserif4", "SourceSerif4Variable-Italic.ttf"), px)
    want = {b"Weight": 510, b"Optical Size": 14}                     # between regular and semibold, drawn for small text
    f.set_variation_by_axes([want.get(x["name"], x["default"]) for x in f.get_variation_axes()])
    return f


def face(fonts, cut, px):
    return ImageFont.truetype(os.path.join(fonts, FACE + cut + ".ttf"), px)


def curly(t):
    """Typed quotes as a book prints them: opening after a space, a bracket or a dash, closing elsewhere."""
    t = re.sub(r"((?:^|[\s\u201c\u2018])(?:\.\.\.|\u2026))([\"'])(?=\w)", lambda m: m[1] + ("\u201c" if m[2] == '"' else "\u2018"), t)      # ..."A title," huh
    t = re.sub(r"(^|[\s(\[\u2014\u2013\u201c\u2018])\"", "\\1\u201c", t).replace('"', "\u201d")
    t = re.sub(r"(^|[\s(\[\u2014\u2013\u201c])'(?!\d0s|n'|tis|twas|em\b|cause\b)", "\\1\u2018", t)
    return t.replace("'", "\u2019")


def draw(notes, size, fonts, title="Translator's notes", strip=None):
    """The notes as one or more pages of `size`; a page of a long strip is only as tall as its text."""
    w, h = size
    strip = h > 2.2 * w if strip is None else strip
    k = w / 1000
    head, bold, ital, body = (face(fonts, c, max(11, round(px * k))) for c, px in (("Semibold", 44), ("Semibold", 25), ("It", 31), ("Regular", 31)))
    left, width = round(110 * k), w - round(220 * k)
    top, foot = round(120 * k), round(110 * k)
    blocks = []
    for x in notes:
        line = str(x.get("line") or "").strip()
        if line[:1] in "\u201c\"" and line[-1:] in "\u201d\"" and not any(q in line[1:-1] for q in "\u201c\u201d\""):
            line = line[1:-1]                                        # a line that is one quotation is quoted here once
        line = re.sub(r",$", "", line)                               # half of a sentence, that goes on in the next balloon
        line = curly(line.replace('"', "'").replace("\u201c", "\u2018").replace("\u201d", "\u2019"))
        rows = [(f"Page {x['page']}", bold, SOFT, 40)] + ([(t, ital, SOFT, 43) for t in paragraph(f"\u201c{line}\u201d", ital, width)] if line else [])
        rows[-1] = rows[-1][:3] + (rows[-1][3] + 8,)
        blocks.append(rows + [(t, body, INK, 43) for t in paragraph(curly(str(x["note"])), body, width)])
    pages, cur, y = [], [(curly(title), head, INK, 0, top)], top + round(118 * k)
    for b in blocks:
        tall = sum(round(s * k) for *_, s in b)
        if not strip and len(cur) > 1 and y + tall > h - foot:
            pages.append((cur, y))
            cur, y = [], top
        for t, f, c, s in b:
            cur.append((t, f, c, s, y))
            y += round(s * k)
        y += round(48 * k)
    pages.append((cur, y))
    out = []
    for rows, end in pages:
        im = Image.new("RGB", (w, end + foot if strip else h), PAPER)
        d = ImageDraw.Draw(im)
        if rows[0][1] is head:
            d.line((left, top + round(74 * k), w - left, top + round(74 * k)), fill=RULE, width=max(1, round(1.6 * k)))
        for t, f, c, _, at in rows:
            x = left
            for piece, g in runs(t, f, fonts):
                d.text((x, at + f.getmetrics()[0]), piece, font=g, fill=c, anchor="ls")
                x += g.getlength(piece)
        out.append(im)
    return out


# ---------------------------------------------------------------- the line in the margin
def paper(a, strip):
    """The grounds a line may stand on. A page: white, or black where nearly the whole edge of the page is black (a black picture that runs off the
    page is not paper). A strip has no margin of its own: plain white and plain black between the pictures."""
    ring = np.concatenate([a[:6].reshape(-1, 3), a[-6:].reshape(-1, 3), a[:, :6].reshape(-1, 3), a[:, -6:].reshape(-1, 3)]).astype(int)
    light = ring[ring.min(1) > 200]
    out = [np.median(light, 0).astype(int)] if len(light) > 0.05 * len(ring) else []
    if strip or (ring.max(1) < 40).mean() > 0.85:
        out.append(np.median(ring[ring.max(1) < 40], 0).astype(int) if (ring.max(1) < 40).any() else np.zeros(3, int))
    if strip and not len(light):
        out.append(np.full(3, 255))
    return [c for c in out if c.max() - c.min() <= 40]


class Blank:
    """Where a page is blank, for one ground: how much ink any rectangle holds, at once."""

    def __init__(self, a, ground, taken=()):
        self.ground = tuple(int(v) for v in ground)
        self.H, self.W = a.shape[:2]
        ink = np.abs(a.astype(int) - ground).max(2) > 26
        for x0, y0, x1, y1 in taken:
            ink[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = True
        self.sum = np.pad(ink.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        self.rows = ink.any(1)
        cols = ink.any(0)
        self.first, self.last = (int(np.argmax(self.rows)), self.H - int(np.argmax(self.rows[::-1]))) if self.rows.any() else (0, 0)
        self.left, self.right = (int(np.argmax(cols)), self.W - int(np.argmax(cols[::-1]))) if cols.any() else (0, self.W)

    def ink(self, x0, y0, x1, y1):
        s = self.sum
        return s[y1, x1] - s[y0, x1] - s[y1, x0] + s[y0, x0]

    def places(self, tw, th, pad, edge, side):
        """[(x, y)] for a block of tw x th with `pad` clear round it and `edge` to the edge of the page: on paper that is blank from there to the head,
        the foot or (side) the near side of the page, or in a band that is blank from side to side between two pictures."""
        H, W = self.H, self.W
        lo, hi = (edge, W - edge) if side else (max(edge, self.left), min(W - edge, self.right))      # under the panels, not out in the corner
        xs = np.arange(lo, hi - tw + 1, 4)
        if not len(xs):
            return
        l, r = np.maximum(xs - pad, 0), np.minimum(xs + tw + pad, W)
        for y in range(edge, H - edge - th + 1, 3):
            t, u = max(0, y - pad), min(H, y + th + pad)
            if side:
                free = xs[(self.ink(0, t, r, u) == 0) & (xs < W / 3) | (self.ink(l, t, W, u) == 0) & (xs + tw > 2 * W / 3)]
            elif not self.rows[t:u].any() and self.first < t and u < self.last:
                free = xs
            else:
                free = xs[(self.ink(l, t, r, H) == 0) | (self.ink(l, 0, r, u) == 0)]
            if len(free):
                yield y, free


def on_page(im, text, fonts, at=None, strip=False, lines=()):
    """The page with the line in its margin, and its box; (None, None) where there is no blank place for it near its scene. A line at the head of the
    page gives away a joke at its foot, so that one is left to the page after the chapter.

    `lines` are the boxes of what is lettered on the page: a line right above or below loose speech is read as part of it.
    Of all places the nearest to the line it belongs to, below it rather than above; one row rather than three, unless three stand much nearer. On a
    page the head and the foot are better than white paper inside a picture without a frame; a strip has no head and foot.
    Clear room round it comes first: only a page without a roomy place gets a tighter one, then slightly smaller type, then a narrow column at the side."""
    a = np.asarray(im.convert("RGB"))
    H, W = a.shape[:2]
    over, under = (1.0 * W, 1.3 * W) if strip else (0.35 * H, 0.5 * H)    # how far above and below its line it still belongs to it
    if at is None:
        at, over, under = (W / 2, H / 2), H, H
    text = "TN: " + curly(text.strip())
    far = round((0.045 if strip else 0.03) * W)
    grounds = [Blank(a, c, [(round(l) - far, round(t) - far, round(r) + far, round(b) + far) for l, t, r, b in lines]) for c in paper(a, strip)]
    for side, scales, room, edge in ((False, (1.0, 0.94), 1.0, 0.022), (False, (1.0, 0.94), 0.65, 0.022), (False, (0.88,), 0.5, 0.012),
                                     (True, (1.0, 0.94), 0.65, 0.022), (True, (0.88,), 0.5, 0.012)):
        edge, best = round(edge * W), None
        for scale in scales:                                         # one size for the whole book, but a hair smaller beside its scene beats full size at the other end
            font = margin_face(fonts, max(12, round((0.029 if strip else 0.0205) * W * scale)))
            up, down = -font.getbbox("TN\u201cbdl", anchor="ls")[1], font.getbbox("gpqy,", anchor="ls")[3]      # the letters themselves, not the face's own leading
            step, whole, seen = round(font.size * 1.18), font.getlength(text), set()
            for n in range(4, 11) if side else (1, 2, 3):
                rows = wrap(text, font, 0.86 * W if n == 1 else whole / n * 1.12)
                tw = round(max(font.getlength(r) for r in rows)) + 1
                if tuple(rows) in seen or len(rows) > n + side or tw > 0.86 * W:
                    continue
                seen.add(tuple(rows))
                th = step * (len(rows) - 1) + up + down
                for g in grounds:
                    for y, free in g.places(tw, th, round(room * font.size), edge, side):
                        if at[1] - y - th > over or y - at[1] > under:
                            continue
                        x = int(free[np.argmin(np.abs(free + tw / 2 - at[0]))])
                        away = y - at[1] if y >= at[1] else 1.6 * max(0, at[1] - y - th)
                        score = away + 0.3 * abs(x + tw / 2 - at[0]) + 0.05 * W * len(rows) + (0.12 * W if scale < 1 else 0)
                        if not strip and not side:
                            score += 3 * max(0, min(y, H - y - th) - 0.08 * H)
                        if best is None or score < best[0]:
                            best = (score, x, y, tw, th, rows, g.ground, font, up, step)
        if best:
            _, x, y, tw, th, rows, ground, font, up, step = best
            out = im.convert("RGB")
            d = ImageDraw.Draw(out)
            for i, r in enumerate(rows):
                cx = x
                for piece, f in runs(r, font, fonts):
                    d.text((cx, y + up + i * step), piece, font=f, fill=INK if sum(ground) > 380 else (235, 235, 235), anchor="ls")
                    cx += f.getlength(piece)
            return out, (x, y, x + tw, y + th)
    return None, None


def is_strip(sizes):
    """Pieces of a strip: hardly two are equally tall."""
    if not sizes:
        return False
    w, h = max(sizes, key=sizes.count)
    return h > 2.2 * w or len(sizes) > 3 and 2 * sum(abs(t - h) < 0.03 * h for _, t in sizes) < len(sizes)


def own_pages(run, chapter):
    return [p for p in sorted(glob.glob(os.path.join(run.out, glob.escape(chapter), "*"))) if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]


def margins(run, chapter):
    """{file name: page with its line}, and what could not be placed. Two lines on one page go one after the other."""
    files, out, left = own_pages(run, chapter), {}, []
    want = [x for x in load(run, chapter) if str(x.get("margin") or "").strip()]
    if not want:
        return out, left
    sizes = []
    for p in files:
        with Image.open(p) as im:
            sizes.append(im.size)
    names = {os.path.splitext(os.path.basename(p))[0]: p for p in files}
    folders = {f: (os.path.splitext(os.path.basename(s))[0], os.path.join(run.gdir(g), f))
               for g in run.queue() if g["chapter"] == chapter for s, f in zip(g["pages"], g["folders"])}
    for x in want:
        stem, folder = folders.get(f"p{int(x['page']):03d}", ("", ""))
        p = names.get(stem)
        if not p:
            left.append((x, "its page is not in out/"))
            continue
        at = x.get("at") or where(folder, str((x.get("n") or [""])[0]).split(".", 1)[-1])
        if not at:                                                       # not just anywhere on the page
            left.append((x, "where its line stands is not known; the page after the chapter says it"))
            continue
        im = out.get(os.path.basename(p)) or Image.open(p)
        done, _ = on_page(im, str(x["margin"]), os.path.join(run.skill, "fonts"), at, is_strip(sizes), list(boxes(folder).values()))
        if done is None:
            left.append((x, "no blank paper near its scene; the page after the chapter says it"))
        else:
            out[os.path.basename(p)] = done
    return out, left


def pages(run, chapter):
    """The drawn pages of a chapter, [] when it has no notes. As wide and high as most of its own pages."""
    notes = load(run, chapter)
    if not notes:
        return []
    sizes = []
    for p in own_pages(run, chapter):
        with Image.open(p) as im:
            sizes.append(im.size)
    return draw(notes, max(sizes, key=sizes.count) if sizes else (1000, 1450), os.path.join(run.skill, "fonts"), strip=is_strip(sizes) or None)


def staged(run, chapter, folder):
    """`folder` holds links to the chapter's pages and, after them, its notes. -> folder, or the chapter's own folder when there are none."""
    own, extra = os.path.join(run.out, chapter), pages(run, chapter)
    if not extra:
        return own
    os.makedirs(folder, exist_ok=True)
    lined, _ = margins(run, chapter)
    for f in os.listdir(own):
        if f in lined:
            lined[f].save(os.path.join(folder, os.path.splitext(f)[0] + ".png"))
            continue
        os.symlink(os.path.abspath(os.path.join(own, f)), os.path.join(folder, f))
    for i, im in enumerate(extra, 1):
        im.save(os.path.join(folder, f"{NAME}-{i}.png"))
    return folder


def main(run, argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 1
    got = pages(run, argv[0])
    if not got:
        print(f"{argv[0]} has no notes ({path(run, argv[0])})")
        return 0
    out = argv[argv.index("--out") + 1] if "--out" in argv[:-1] else os.path.join(run.root, "notes", argv[0] + ".png")
    for i, im in enumerate(got):
        name = out if not i else f"{os.path.splitext(out)[0]}-{i + 1}{os.path.splitext(out)[1]}"
        im.save(name)
        print(name)
    lined, left = margins(run, argv[0])
    for f, im in lined.items():
        name = f"{os.path.splitext(out)[0]}-page-{os.path.splitext(f)[0]}.png"
        im.save(name)
        print(name)
    for x, why in left:
        print(f"page {x['page']}: the line \"{x['margin']}\" is not on the page: {why}")
    return 0


if __name__ == "__main__":
    sys.exit("use: run.py notes RUN_DIR CHAPTER")
