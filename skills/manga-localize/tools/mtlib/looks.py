"""`mt look`: the looks a series has, each with a picture, shared between everybody lettering it at this moment and in later chapters.

A look is how a kind of lettering that comes back is made in English: the text of a status window, a chat message, a letter being read, or a drawn
effect such as the chime that belongs to the window. Whoever meets it first works it out and saves it. From then on nobody works it out again, and
the reader sees the same hand on every page.

What is set in type is an entry in styles.json. What is drawn by the image model is a picture: it goes along with `mt edit --look NAME`."""
import argparse
import contextlib
import json
import os
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .common import die, load_rgb, parse_box, parse_color, save_rgb, write_json

EFFECTS = ("gradient", "glow", "streak", "shadow", "motion", "soften", "opacity")
KEYS = ("font", "fill", "stroke", "weight", "gradient_to", *EFFECTS, "caps", "align", "line_spacing", "tracking", "loud")


def series_sheet() -> str | None:
    """The sheet everybody shares; None when a page is lettered outside a run."""
    p = os.environ.get("MT_SERIES_STYLES")
    return p if p and os.path.isfile(p) else None


def own_sheet(start: str) -> str:
    """styles.json beside the job or one folder up, where `letter` looks; one folder up when there is none yet and this is a page of a chapter."""
    start = os.path.abspath(start)
    for d in (start, os.path.dirname(start)):
        if os.path.isfile(os.path.join(d, "styles.json")):
            return os.path.join(d, "styles.json")
    return os.path.join(os.path.dirname(start) if os.path.isfile(os.path.join(start, "source.png")) else start, "styles.json")


def read(path: str | None) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, TypeError):
        return {"styles": {}}
    except ValueError as e:
        die(f"{path} is not valid JSON ({e}). Correct it first: a look saved over it would lose what it holds.")
    if not isinstance(d, dict):
        die(f"{path} must be an object")
    return d if isinstance(d.get("styles"), dict) else {"styles": d}


@contextlib.contextmanager
def locked(path: str):
    """The same lock the runner takes on the sheet."""
    with open(path + ".lock", "w") as f:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        except ImportError:
            pass
        yield


def picture(sheet: str, name: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(sheet)), "looks", name + ".png")


def entries(d: dict) -> dict:
    return {**{k: v for k, v in d["styles"].items() if isinstance(v, dict)}, **{k: {**v, "drawn": True} for k, v in (d.get("drawn") or {}).items() if isinstance(v, dict)}}


def pull(own: str) -> list:
    """What the series has and this folder lacks is copied in, pictures too. Entries that are here already stay as they are. Returns the new names."""
    series = series_sheet()
    if not series or os.path.realpath(series) == os.path.realpath(own):
        return []
    theirs, mine, new = read(series), read(own), []
    for part in ("styles", "drawn"):
        for k, v in (theirs.get(part) or {}).items():
            if isinstance(v, dict) and k not in (mine.get(part) or {}):
                mine.setdefault(part, {})[k] = v
                new.append(k)
    if new:
        write_json(mine, own)
    for k in entries(mine):
        src, dst = picture(series, k), picture(own, k)
        if os.path.isfile(src) and not os.path.isfile(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            save_rgb(load_rgb(src), dst)
    return new


def same(a: dict, b: dict) -> bool:
    """Would a reader take these two for one look? The same face and the same kinds of effect in about the same colours."""
    if a.get("font", "dialogue") != b.get("font", "dialogue") or [k for k in EFFECTS if a.get(k)] != [k for k in EFFECTS if b.get(k)]:
        return False

    def colours(v) -> list:
        out = []
        for x in (v.get("fill"), v.get("stroke"), v.get("glow"), v.get("shadow"), v.get("gradient")):
            for y in x if isinstance(x, list) else [x]:
                c = y.get("color") if isinstance(y, dict) else y
                if isinstance(c, str) and c != "auto":
                    out.append(parse_color(c)[:3])
        return out
    p, q = colours(a), colours(b)
    return len(p) == len(q) and all(max(abs(int(i) - int(j)) for i, j in zip(x, y)) <= 40 for x, y in zip(p, q))


def show(own: str, out: str | None) -> None:
    all_ = entries(read(own))
    if not all_:
        print("no looks yet")
        return
    for k, v in all_.items():
        print(f"  {k:<20} {'DRAWN ' + repr(v.get('en', '')) + ', `mt edit --look ' + k + '`; ' if v.get('drawn') else ''}{v.get('when', '')}"
              + (f"  [{v['note']}]" if v.get("note") and v.get("saved") else ""))
    tiles = [(k, load_rgb(picture(own, k))) for k in all_ if os.path.isfile(picture(own, k))]
    if not tiles or not out:
        print(f"{len(all_)} look(s), {len(tiles)} with a picture" + (" (--out PIC puts them on one sheet)" if tiles else ""))
        return
    w, h = 360, 220
    cols = min(4, len(tiles))
    board = Image.new("RGB", (cols * (w + 10) + 10, -(-len(tiles) // cols) * (h + 34) + 10), (235, 235, 235))
    d = ImageDraw.Draw(board)
    for i, (k, a) in enumerate(tiles):
        s = min(w / a.shape[1], h / a.shape[0], 2.0)
        im = Image.fromarray(a).resize((max(1, round(a.shape[1] * s)), max(1, round(a.shape[0] * s))), Image.LANCZOS)
        x, y = 10 + (i % cols) * (w + 10), 10 + (i // cols) * (h + 34)
        d.text((x, y), k, fill=(0, 0, 0))
        board.paste(im, (x, y + 16))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    board.save(out)
    print(f"{len(all_)} look(s); {len(tiles)} pictures -> {out}")


def add(own: str, part: str, name: str, entry: dict, sample: np.ndarray) -> None:
    for sheet in dict.fromkeys(p for p in (series_sheet(), own) if p):
        os.makedirs(os.path.join(os.path.dirname(os.path.abspath(sheet)), "looks"), exist_ok=True)
        with locked(sheet):
            d = read(sheet)
            if name in entries(d):
                if sheet == own:                                  # it came in with the series' a moment ago
                    continue
                pull(own)
                die(f"the series has a look {name!r} already: {entries(d)[name].get('when', '')} (picture: looks/{name}.png beside {own}). "
                    f"Use that one, so that the pages match; if what you have is plainly something else, save it under a name that says how it differs.")
            d.setdefault(part, {})[name] = entry
            write_json(d, sheet)
            save_rgb(sample, picture(sheet, name))


def cut(page: np.ndarray, box, pad: int = 14) -> np.ndarray:
    h, w = page.shape[:2]
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    a = page[max(0, y0 - pad):min(h, y1 + pad), max(0, x0 - pad):min(w, x1 + pad)]
    if a.size == 0:
        die(f"nothing of the page lies in {box}")
    s = min(1.0, 900 / max(a.shape[:2]))
    return cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else a


def save(a) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", a.name):
        die(f"{a.name!r}: a look's name is small letters, digits and hyphens, and says what the lettering IS (system-window, chat-own, letter-read)")
    if not a.when:
        die("--when says what can be seen, so that somebody else recognises it: \"white text in square brackets in a glowing blue window\"")
    page = load_rgb(a.page)
    if a.box:                                                      # a drawn effect
        own = own_sheet(a.dir)
        pull(own)
        add(own, "drawn", a.name, {"when": a.when, "en": a.en or "", "saved": True}, cut(page, parse_box(a.box, page.shape[:2]), 0))
        print(f"look {a.name!r} saved with its picture. Draw it the next time with `mt edit … --look {a.name}`.")
        return
    if not (a.job and a.region):
        die("give --job job.json --region ID for lettering set in type, or --box x0,y0,x1,y1 for a drawn effect")
    with open(a.job, encoding="utf-8") as f:
        job = json.load(f)
    base = os.path.dirname(os.path.abspath(a.job))
    own = own_sheet(base)
    pull(own)
    r = next((x for x in job.get("regions", []) if str(x.get("id")) == a.region), None)
    if r is None:
        die(f"no region {a.region!r} in {a.job}: {[x.get('id') for x in job.get('regions', [])]}")
    have = read(own)
    st = {**(job.get("styles") or {}), **have["styles"]}.get(r.get("style") or "", {})
    merged = {**job.get("defaults", {}), **st, **r}
    look = {k: merged[k] for k in KEYS if k in merged}
    if os.sep in str(look.get("font", "")):
        die(f"{a.region} names its font by a path on this computer: use a role or a file of the skill's fonts folder, so that everybody has it")
    twin = next((k for k, v in have["styles"].items() if isinstance(v, dict) and k != a.name and same(look, v)), None)
    if twin and not a.anyway:
        die(f"this is the look {twin!r} ({have['styles'][twin].get('when', '')}) but for small differences. Give {a.region} \"style\": \"{twin}\" and take its own "
            f"settings out, so that the pages match. If the source really sets the two apart, add --anyway.")
    set_as = {}
    with contextlib.suppress(OSError, ValueError):
        with open(a.page + ".letter.json", encoding="utf-8") as f:
            set_as = next((x for x in json.load(f)["regions"] if str(x.get("id")) == a.region), {})
    box = next((set_as[k] for k in ("bbox", "box", "ink_box") if isinstance(set_as.get(k), list) and len(set_as[k]) == 4), None) or (r.get("shape") or {}).get("box")
    if not box and (r.get("shape") or {}).get("mask"):
        from .common import load_mask
        from .model import footprint
        m = r["shape"]["mask"]
        box = footprint(load_mask(m if os.path.isabs(m) else os.path.join(base, m), page.shape[:2]))
    if not box:
        die(f"where {a.region} stands on {a.page} is not known: letter the page first, and give the lettered page")
    where = f"{os.path.basename(base)} {a.region}" + (f", {set_as['size']:g} px on a page {page.shape[1]} px wide" if isinstance(set_as.get("size"), (int, float)) else "")
    add(own, "styles", a.name, {"when": a.when, **look, "note": f"first made for {where}", "saved": True}, cut(page, box))
    for k in KEYS:
        r.pop(k, None)
    r["style"] = a.name
    write_json(job, a.job)
    print(f"look {a.name!r} saved with its picture, and {a.region} now names it. Everybody lettering this series has it from now on.")


def reference(name: str, start: str) -> tuple[str, str]:
    """For `mt edit --look`: the picture, and the sentence that says what it is for."""
    own = own_sheet(start)
    pull(own)
    p = picture(own, name)
    if not os.path.isfile(p):
        have = [k for k in entries(read(own)) if os.path.isfile(picture(own, k))]
        die(f"--look {name!r}: no such look with a picture. There are: {', '.join(have) or 'none yet'} (`mt look`)")
    return p, ("\n\nThe LAST picture sent is a reference, not a part of the page: the same sound effect as it is already lettered elsewhere in this comic. Take the shape of the letters, "
               "the brush and the finish from it, so that both look like one hand; take the place, size, slant and colours from the first picture.")


def special(r: dict, styles: dict) -> list:
    """The settings that give a region a look of its own beyond its style: what a series should have a name for."""
    st = styles.get(r.get("style") or "", {})
    return [k for k in EFFECTS if r.get(k) and r.get(k) != st.get(k)]


def unnamed(regions: list, styles: dict) -> str | None:
    own = {str(r.get("id")): special(r, styles) for r in regions if not r.get("skip") and str(r.get("text") or "").strip() and r.get("mode") != "gloss"}
    own = {k: v for k, v in own.items() if v}
    if not own:
        return None
    ids = ", ".join(f"{k} ({', '.join(v)})" for k, v in list(own.items())[:6])
    return (f"  NOTE: a look of its own, without a name: {ids}. Does this kind of lettering come back in the series? See `mt look` whether it is there already; "
            f"if not, save it when it is right: `mt look save NAME --job job.json --region ID --page final.png --when \"what one sees\"`")


def cmd_look(a) -> None:
    if a.what == "save":
        if not a.name:
            die("mt look save NAME …")
        return save(a)
    own = own_sheet(a.dir)
    new = pull(own)
    if new:
        print(f"new from others since you last looked: {', '.join(new)}")
    show(own, a.out)


def arguments(sub) -> None:
    s = sub.add_parser("look", help="the series' looks for lettering that comes back (status windows, chat, a chime), each with a picture: list them, or save one for everybody",
                       formatter_class=argparse.RawDescriptionHelpFormatter, epilog="""examples
  mt look --out looks.png                       what there is, on one sheet; also brings in what others saved meanwhile
  mt look save system-window --job job.json --region b2 --page final.png --when "white text in square brackets in a glowing blue window"
  mt look save ding --page final.png --box 10,860,320,1120 --en DING --when "chime across the status windows, blue brush letters"
  mt edit … --look ding                         draw the same effect again, in the same hand""")
    s.add_argument("what", nargs="?", choices=["list", "save"], default="list")
    s.add_argument("name", nargs="?")
    s.add_argument("--job"); s.add_argument("--region", help="the region whose settings are the look")
    s.add_argument("--page", help="the finished page to cut the sample picture from"); s.add_argument("--box", help="a drawn effect: where it stands on --page")
    s.add_argument("--when", help="what one sees when this look applies, not who speaks"); s.add_argument("--en", help="a drawn effect: the English word")
    s.add_argument("--anyway", action="store_true", help="save it although a look much like it exists")
    s.add_argument("--dir", default=".", help="the page or chapter folder (default: here)")
    s.add_argument("--out", help="list: put the pictures on one sheet")
    s.set_defaults(fn=cmd_look)
