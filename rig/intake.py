#!/usr/bin/env python3
"""intake.py   from a folder of raw images to one folder a chapter, in reading order. The originals are never changed.

  intake.py look RAW --out WORK        what is in RAW (folders, .zip and .cbz): prints a report, writes WORK/plan.json and
                                       WORK/sheets/*.jpg, numbered thumbnails to find title pages, order and language on
  intake.py sort WORK OUT              copies the pages as plan.json says into OUT/<chapter>/0001.png ...
  intake.py sort WORK OUT --dry-run    says what it would do and writes no page; for a strip it draws every cut it would make

Between the two, look at the sheets and edit plan.json. Each entry is one image, in reading order:
  "chapter"  the folder it goes to. Set it on the first page of a chapter; the entries after it follow until the next one.
  "skip"     true leaves the image out (a duplicate, an advert, a scanner's credit page)
  "split"    "rtl" or "ltr": one image holds two facing pages; the half that is read first comes first
  "strip"    true: a piece of a long vertical strip. The pieces of a chapter are joined and cut again in the empty
             bands between panels, so that no panel or balloon is cut. Where a long picture leaves no such band the cut
             goes where the fewest hard edges are, and WORK/<chapter>-cuts.jpg shows it: --move PAGE:ROWS shifts one.
             All the cuts are in WORK/<chapter>-all-cuts-1.jpg and on; a scene that should stay in one piece shows there
Only sort pages you have the right to work on."""
import argparse, collections, concurrent.futures, hashlib, io, json, os, re, shutil, sys, zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "manga-localize", "tools"))
import findpython  # noqa: E402
findpython.need()
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif")
ARCHIVES = (".zip", ".cbz")
Image.MAX_IMAGE_PIXELS = 400_000_000


def nat(s):
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r"(\d+)", s)]


def unpack(path, to):
    """The images of an archive, under their own names inside `to`. Names that would leave the folder are made harmless."""
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            parts = [p for p in re.split(r"[\\/]", info.filename) if p not in ("", ".", "..")]
            if info.is_dir() or not parts or parts[-1].startswith(".") or parts[0] == "__MACOSX" or not parts[-1].lower().endswith(IMAGES):
                continue
            dst = os.path.join(to, *[p.replace(":", "_") for p in parts])
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(info) as a, open(dst, "wb") as b:
                shutil.copyfileobj(a, b)


def find(raw, work):
    """[(name shown, path)] of every image below RAW, in natural order; archives are unpacked into WORK/unpacked first."""
    found, others = [], []
    gone = set()
    for d, subs, files in os.walk(raw, followlinks=True):           # a folder that is only a link to the pictures is as good as the pictures
        if os.path.realpath(d) in gone:
            subs[:] = []
            continue
        gone.add(os.path.realpath(d))
        subs[:] = [s for s in subs if not s.startswith(".") and s != "__MACOSX" and os.path.realpath(os.path.join(d, s)) != os.path.realpath(work)]
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, raw)
            if f.startswith("."):
                continue
            if f.lower().endswith(IMAGES):
                found.append((rel, p))
            elif f.lower().endswith(ARCHIVES):
                to = os.path.join(work, "unpacked", os.path.splitext(rel)[0])
                try:
                    if not os.path.isdir(to):
                        unpack(p, to + ".part")
                        if os.path.isdir(to + ".part"):
                            os.replace(to + ".part", to)
                except (zipfile.BadZipFile, RuntimeError, OSError) as e:
                    others.append(f"{rel} (cannot be opened: {e})")
                    continue
                for dd, _, ff in os.walk(to):
                    found += [(os.path.join(os.path.splitext(rel)[0], os.path.relpath(os.path.join(dd, x), to)), os.path.join(dd, x)) for x in ff if x.lower().endswith(IMAGES)]
            else:
                others.append(rel)
    return sorted(found, key=lambda x: nat(x[0])), sorted(others, key=nat)


def measure(item):
    """What one image is like. Everything is measured on a copy about 700 pixels wide."""
    name, path = item
    r = {"file": name, "path": os.path.abspath(path)}
    try:
        with open(path, "rb") as f:
            data = f.read()
        r["sha256"] = hashlib.sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as im:
            r["w"], r["h"] = im.size
            im.draft("RGB", (700, 700))
            im = im.convert("RGB")
            k = 700 / im.width
            small = im.resize((700, max(1, round(im.height * k))), Image.BILINEAR) if k < 1 else im
            grey = small.convert("L")
            r["_hash"] = np.asarray(grey.resize((17, 16), Image.BOX), dtype=np.int16)
            r["_edges"] = [np.asarray(small, dtype=np.float32)[y] for y in (0, -1)]
            r["_thumb"] = small.copy()
            r["_thumb"].thumbnail((220, 320))
    except Exception as e:  # noqa: BLE001 - whatever is wrong with the file, the report names it
        r["unreadable"] = str(e)[:120] or type(e).__name__
        return r
    a = np.asarray(small, dtype=np.float32)
    lum = a.mean(2)
    top = np.percentile(lum, 90)
    paper = np.median(a[lum >= top - 6], axis=0)                    # the colour of the brightest large ground
    even = a / np.maximum(paper, 1) * 255 if paper.mean() > 150 else a   # the page with its paper made white; a page that is dark all over has none
    r["paper"] = [int(x) for x in paper]
    r["cast"] = round(float((paper[0] + paper[1]) / 2 - paper[2]), 1)
    r["black"] = int(np.percentile(lum, 1))
    r["colour"] = round(float(((even.max(2) - even.min(2)) > 45).mean()), 3)
    r["blank"] = bool((np.abs(lum - np.median(lum)) > 25).mean() < 0.004)
    return r


def runs_on(a, b):
    """Does the drawing go on from the foot of one image at the head of the next? Then a site has cut a strip into slices. An even
    edge says nothing: every page has white there."""
    x, y = a["_edges"][1], b["_edges"][0]
    if a["w"] != b["w"] or x.shape != y.shape or min(x.std(0).max(), y.std(0).max()) < 12:
        return False
    return float(np.abs(x - y).mean()) < 14 and float(np.corrcoef(x.ravel(), y.ravel())[0, 1]) > 0.93


def uneven(good):
    """One width and all sorts of heights: a strip that the site cut in the white between panels, where no drawing goes on from one image to the next and few
    pieces are tall. A scanned book has pages of one height, give or take a trim."""
    if len(good) < 4:
        return False
    w, h = np.array([p["w"] for p in good]), np.array([p["h"] for p in good], float)
    return (w == np.median(w)).mean() > 0.95 and (np.abs(h / np.median(h) - 1) > 0.1).mean() >= 0.35


def same(a, b):
    """Two pictures of one page: the brightness steps between neighbouring fields agree nearly everywhere."""
    d = [np.diff(x["_hash"], axis=1) for x in (a, b)]
    strong = (np.abs(d[0]) > 6) | (np.abs(d[1]) > 6)
    return strong.sum() >= 40 and ((d[0] > 0) != (d[1] > 0))[strong].mean() < 0.04 and abs(a["w"] / a["h"] - b["w"] / b["h"]) < 0.05


def holes(names):
    """Numbers missing from, or used twice in, the names of one folder: the last number in each name counts."""
    n = [int(m[-1]) for m in (re.findall(r"\d+", os.path.splitext(os.path.basename(x))[0]) for x in names) if m]
    if len(n) < 0.8 * len(names) or len(n) < 3:
        return [], []
    c = collections.Counter(n)
    lo, hi = min(n), max(n)
    gaps = [i for i in range(lo, hi + 1) if i not in c] if hi - lo < 3 * len(n) else []
    return gaps, sorted(k for k, v in c.items() if v > 1)


def jumps(names):
    """Neighbouring numbers far apart in a folder whose pages are too scattered for a list of what is missing: a few pages out of a volume, two chapters in one folder."""
    n = sorted({int(m[-1]) for m in (re.findall(r"\d+", os.path.splitext(os.path.basename(x))[0]) for x in names) if m})
    if len(n) < 2 or len(n) < 0.8 * len(names) or n[-1] - n[0] < 3 * len(n):
        return []
    return [(a, b) for a, b in zip(n, n[1:]) if b - a > 3]


def spans(n):
    out = []
    for i in n:
        if out and i == out[-1][1] + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def sheets(pages, to, cols=8, rows=4):
    os.makedirs(to, exist_ok=True)
    for old in os.listdir(to):
        if re.fullmatch(r"sheet-\d+\.jpg", old):
            os.remove(os.path.join(to, old))
    for s in range(0, len(pages), cols * rows):
        part = pages[s:s + cols * rows]
        im = Image.new("RGB", (cols * 230, ((len(part) - 1) // cols + 1) * 345), (90, 90, 90))
        d = ImageDraw.Draw(im)
        for i, p in enumerate(part):
            x, y = i % cols * 230 + 5, i // cols * 345 + 20
            if "_thumb" in p:
                im.paste(p["_thumb"], (x, y))
            d.text((x, y - 15), f"{s + i + 1}  {os.path.basename(p['file'])[-26:]}".encode("ascii", "replace").decode(), fill=(255, 255, 255))
        im.save(os.path.join(to, f"sheet-{s // (cols * rows) + 1:03d}.jpg"), quality=85)
    return (len(pages) - 1) // (cols * rows) + 1


def look(raw, work):
    raw, work = os.path.abspath(raw), os.path.abspath(work)
    if not os.path.isdir(raw):
        sys.exit(f"not a folder: {raw}")
    plan = os.path.join(work, "plan.json")
    if os.path.exists(plan):
        sys.exit(f"{plan} exists already and may hold your edits: move it away, or give another --out")
    os.makedirs(work, exist_ok=True)
    found, others = find(raw, work)
    if not found:
        sys.exit(f"no images under {raw}")
    with concurrent.futures.ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as ex:
        P = list(ex.map(measure, found))
    good = [p for p in P if "unreadable" not in p]
    num = {id(p): i + 1 for i, p in enumerate(P)}
    say = []

    def tell(title, items, what=lambda p: ""):
        if items:
            say.append(f"{title}: image{'s' if len(items) > 1 else ''} " + ", ".join(f"{num[id(p)]}{what(p)}" for p in items[:30]) + (f" and {len(items) - 30} more" if len(items) > 30 else ""))

    tell("CANNOT BE READ", [p for p in P if "unreadable" in p], lambda p: f" ({p['file']})")
    folders = collections.defaultdict(list)
    for p in P:
        folders[os.path.dirname(p["file"])].append(p["file"])
    for d, names in folders.items():
        gaps, twice = holes(names)
        if gaps:
            say.append(f"numbers missing in {d or 'the folder'}: {spans(gaps)}   (missing pages, or only a gap in the counting? look at the pages on either side)")
        far = jumps(names)
        if far:
            say.append(f"the numbers in {d or 'the folder'} jump: " + ", ".join(f"{a} to {b}" for a, b in far[:12]) + (f" and {len(far) - 12} more" if len(far) > 12 else "")
                       + "   (pages from different places? then they are no chapter that reads on, and what stands between them is not known here)")
        if twice:
            say.append(f"numbers used twice in {d or 'the folder'}: {spans(twice)}")
    first = {}
    for p in good:
        if p["sha256"] in first:
            p["skip"], p["why"] = True, f"the same file as {num[id(first[p['sha256']])]}"
        else:
            first[p["sha256"]] = p
    tell("the same file twice (set to skip)", [p for p in good if p.get("skip")], lambda p: f" = {num[id(first[p['sha256']])]}")
    rest, alike = [p for p in good if not p.get("skip") and not p["blank"]], []
    for i, p in enumerate(rest):
        q = next((q for q in rest[max(0, i - 400):i] if same(p, q)), None)
        if q:
            alike.append((p, q))
    if alike:
        say.append("look alike, perhaps two scans of one page (NOT skipped, compare them): " + ", ".join(f"{num[id(p)]} and {num[id(q)]}" for p, q in alike[:30]))
    if good:
        shape = float(np.median([p["w"] / p["h"] for p in good]))
        strips = [p for p in good if p["h"] / p["w"] > 2.6]
        joins = list(zip(good, good[1:]))
        on = sum(runs_on(a, b) for a, b in joins)
        sliced = on >= 0.25 * len(joins) and on >= min(2, len(joins)) > 0   # short slices look like ordinary pages by their shape
        patchy = not sliced and any(uneven([p for p in good if os.path.dirname(p["file"]) == d]) for d in folders)
        # one width, and half of them about twice as tall as wide or more: no book has such pages, but a site's slices do. Dark strips with cloth-like gutters
        # show neither a drawing that runs on nor uneven pieces, and were taken for wide grey scans
        slim = len(good) >= 4 and len({p["w"] for p in good}) == 1 and float(np.median([p["h"] / p["w"] for p in good])) >= 1.9
        webtoon = sliced or len(strips) >= 0.4 * len(good) or patchy or slim
        if webtoon:
            for p in good:
                p["strip"] = True
            say.append(f"long vertical strips: {len(strips)} of {len(good)} images are more than 2.6 times as tall as wide, and at {on} of {len(joins)} places the drawing "
                       "goes on in the next image" + (", and all have one width but very different heights" if patchy else ", and all have one width and are far taller than a book page" if slim and not sliced else "") + ". All are marked \"strip\"")
        else:
            tell("very tall", strips)
            wide = [p for p in good if p["w"] / p["h"] > 1.15]
            if len(wide) > 0.5 * len(good):
                say.append(f"{len(wide)} of {len(good)} images are wider than tall: two facing pages in one image? If so set \"split\", and leave real double-page drawings whole")
            else:
                tell("wider than tall (a double-page drawing, or two pages in one image)", [p for p in wide if p["w"] / p["h"] > 1.5 * shape])
            width = float(np.median([p["w"] for p in good]))
            tell("much smaller than the others", [p for p in good if p["w"] < 0.6 * width], lambda p: f" ({p['w']}x{p['h']})")
        tell("nearly blank", [p for p in good if p["blank"]])
        inked = [p for p in good if not p["blank"]] or good
        usual = np.median([p["paper"] for p in inked], axis=0)
        for p in inked:                                             # a ground in another colour than the book's paper is a printed one
            off = np.asarray(p["paper"]) - usual
            if np.mean(p["paper"]) > 150 and off.max() - off.min() > 35:
                p["colour"] = max(p["colour"], 0.5)
        colour = [p for p in inked if p["colour"] > 0.03]
        plain = [p for p in inked if p["colour"] <= 0.006]
        say.append(f"in colour: {len(colour)} of {len(inked)}" + (f" ({spans(sorted(num[id(p)] for p in colour))})" if colour and len(colour) < len(inked) else ""))
        tell("a little colour (a second ink, or only colour noise? look at them before cleaning)", [p for p in inked if 0.006 < p["colour"] <= 0.03])
        w, h = (int(np.median([p[k] for p in good])) for k in ("w", "h"))
        say.append(f"usual size: {w} x {h}" + ("   small: the letters may be hard to read, consider 2x" if w < 800 and not webtoon else ""))
        if webtoon:
            say.append("scans: a strip is drawn for the screen, so there is no paper to clean. If it was scanned from a book after all, look at one page at full size")
        elif colour and len(plain) < 0.3 * len(inked):         # a dark night scene among a webtoon's colour pages was taken for grey paper
            say.append("scans: drawn in colour, so the few pages without it (often dark scenes) say nothing about paper and ink. If it is a scan on paper, look at one page at full size")
        elif plain:
            cast, black = (float(np.median([p[k] for p in plain])) for k in ("cast", "black"))
            white = float(np.median([np.mean(p["paper"]) for p in plain]))
            need = [t for t, yes in ((f"yellowed paper (cast {cast:.0f})", cast > 8), (f"grey paper (white is {white:.0f} of 255)", white < 242), (f"washed-out blacks (black is {black:.0f})", black > 45)) if yes]
            say.append("scans: " + ("; ".join(need) + ". Try skills/scan-clean on three pages and compare" if need else "white paper and dark blacks: no cleaning needed for that. Grain and tilt are not measured here, look at one page at full size"))
    # one chapter a folder to begin with
    last = None
    out = []
    for p in P:
        d = os.path.dirname(p["file"]) or os.path.basename(raw)
        e = {"n": num[id(p)], "file": p["file"], "path": p["path"]}
        if d != last:
            e["chapter"], last = re.sub(r"[^\w.-]+", "-", d).strip("-.") or "chapter", d
        e.update({k: p[k] for k in ("w", "h", "strip", "skip", "why", "sha256") if k in p})
        if "unreadable" in p:
            e.update(skip=True, why="cannot be read: " + p["unreadable"])
        out.append(e)
    with open(plan, "w") as f:
        f.write("[\n" + ",\n".join(json.dumps(e, ensure_ascii=False) for e in out) + "\n]\n")
    n = sheets(P, os.path.join(work, "sheets"))
    print(f"{len(P)} images in {len(folders)} folder(s). The numbers below are those on the sheets and in plan.json.")
    print("\n".join("- " + s for s in say))
    if others:
        print(f"- not images, left alone: {', '.join(others[:12])}" + (f" and {len(others) - 12} more" if len(others) > 12 else ""))
    print(f"\nNow look at {os.path.join(work, 'sheets')} ({n} sheet(s)): is the order right, where does each chapter begin, what does not belong?\n"
          f"Put that into {plan}, then: intake.py sort {work} OUT")


def bands(im):
    """Rows that hold nothing: one even colour from edge to edge. A gutter can be drawn as paper or cloth too: its grain is faint, and gone once the rows are smoothed,
    which no picture or lettering is."""
    im = im.convert("RGB")

    def spread(i):
        a = np.asarray(i)
        return (a.max(1).astype(np.int16) - a.min(1)).max(1)
    plain = spread(im)
    return (plain <= 14) | ((plain <= 50) & (spread(im.filter(ImageFilter.BoxBlur(6))) <= 20))


def busy(im, reach=0):
    """For every row, how many hard edges a cut there would cross: the most in the rows close by, so that it also stays out of the empty foot of a balloon or a caption. Letters are made of hard edges, painted ones too;
    sky, smoke, cloth and speed lines out of focus have few."""
    reach = reach or max(14, im.width // 14)
    g = np.asarray(im.convert("L"), dtype=np.int16)
    n = (np.abs(g[:, 3:] - g[:, :-3]) > 70)
    n = (n[:, 1:] & ~n[:, :-1]).sum(1).astype(np.float32)               # each edge once, however soft
    pad = np.pad(n, reach, mode="edge")
    return np.lib.stride_tricks.sliding_window_view(pad, 2 * reach + 1).max(1)


def cut(im, target):
    """Where to cut a joined strip into pages of about `target` rows: in the middle of an empty band, sooner in a wide one a little off than in a narrow one, since a
    caption stands closer to its own picture than one scene to the next. A long page is better than one that ends in a picture. Returns (cuts, forced):
    forced are the cuts that had to go through a drawing because no band was near; they are laid where the fewest hard edges are, so not through lettering."""
    empty, h = bands(im), im.height
    edges = np.flatnonzero(np.diff(np.r_[False, empty, False].astype(np.int8)))
    gaps = [(a, b) for a, b in edges.reshape(-1, 2) if b - a >= 12]
    cuts, forced, at, rough = [], [], 0, None
    while h - at > 1.5 * target:
        near = [(abs((a + b) // 2 - at - target) / target - 0.45 * min(1.0, (b - a) / (0.17 * target)), (a + b) // 2) for a, b in gaps if at + 0.4 * target < (a + b) // 2 < min(at + 2.7 * target, h - 0.2 * target)]
        beyond = [(a + b) // 2 for a, b in gaps if at + 2.7 * target <= (a + b) // 2 < min(at + 3.4 * target, h - 0.2 * target)]
        if near:
            c = int(min(near)[1])
        elif beyond:                                         # one tall drawing, a fall or a blow: agents who saw it cut always asked for the longer page
            c = int(beyond[0])
        else:
            rough = busy(im) if rough is None else rough     # no empty band: where the fewest edges are crossed, sooner a little off than through a word
            r = np.arange(at + target // 2, min(at + 2 * target, h - target // 4))
            c = int(r[np.argmin(rough[r] + 4 * np.abs(r - at - target) / target)])
            forced.append(c)
        cuts.append(c)
        at = c
    return cuts, forced


def seams(whole, cuts, some, path, reach=330, wide=420, across=5, forced=()):
    """A sheet of some of the cuts, each marked at both edges, to see whether one goes through lettering or parts what belongs together."""
    tiles = []
    for c in some:
        t = Image.new("RGB", (whole.width, 2 * reach), (90, 90, 90))
        t.paste(whole.crop((0, max(0, c - reach), whole.width, min(whole.height, c + reach))), (0, max(0, reach - c)))
        d = ImageDraw.Draw(t)
        for x in (0, whole.width - 50):
            d.line((x, reach, x + 50, reach), fill=(255, 0, 0), width=6)
        t = t.resize((wide, round(2 * reach * wide / whole.width)), Image.LANCZOS)
        ImageDraw.Draw(t).text((6, 6), f"end of page {cuts.index(c) + 1}" + (" !" if c in forced else ""), fill=(255, 0, 0), stroke_fill=(255, 255, 255), stroke_width=3, font=ImageFont.load_default(22))
        tiles.append(t)
    w, h = tiles[0].size
    sheet = Image.new("RGB", (min(across, len(tiles)) * (w + 6), -(-len(tiles) // across) * (h + 6)), (255, 0, 0))
    for k, t in enumerate(tiles):
        sheet.paste(t, (k % across * (w + 6), k // across * (h + 6)))
    sheet.save(path, quality=88)


def sort(work, out, dry=False, target=0, move=(), at=()):
    with open(os.path.join(work, "plan.json")) as f:
        plan = json.load(f)
    chapters, name = [], "chapter"
    for e in plan:
        name = e.get("chapter") or name
        if re.search(r"[\\/]|^\.", name):
            sys.exit(f"entry {e.get('n')}: a chapter's name is one plain folder name, not {name!r}")
        if e.get("skip"):
            continue
        if e.get("split") not in (None, False, "rtl", "ltr"):
            sys.exit(f"entry {e.get('n')}: \"split\" is \"rtl\" or \"ltr\"")
        if not chapters or chapters[-1][0] != name:
            if any(c[0] == name for c in chapters):
                sys.exit(f"entry {e.get('n')}: chapter {name!r} appears in two places of the plan; bring its pages together or give it another name")
            chapters.append((name, []))
        chapters[-1][1].append(e)
    if not chapters:
        sys.exit("the plan leaves nothing to sort")
    if (move or at) and len(chapters) > 1:
        sys.exit("--move and --at work on a plan with one chapter: a page number or a row would mean another place in each")
    taken = [c for c, _ in chapters if os.path.isdir(os.path.join(out, c)) and os.listdir(os.path.join(out, c))]
    if taken and not dry:
        sys.exit(f"already there, not overwritten: {', '.join(taken)}. Move them away or give another OUT")
    record = []
    for name, entries in chapters:
        todo = sum(2 if e.get("split") else 1 for e in entries)
        kinds = {bool(e.get("strip")) for e in entries}
        if len(kinds) == 2:
            sys.exit(f"chapter {name}: some entries are \"strip\" and some are not. Make them alike")
        if dry and True not in kinds:
            print(f"{name}: {todo} pages (images {entries[0].get('n')} to {entries[-1].get('n')})")
            continue
        d = os.path.join(out, name)
        if not dry:
            os.makedirs(d, exist_ok=True)
        n = 0

        def put(im, frm):
            nonlocal n
            n += 1
            if dry:
                return
            im.save(os.path.join(d, f"{n:04d}.png"), compress_level=3)
            record.append({"page": f"{name}/{n:04d}.png", "from": frm})

        if True in kinds:
            ims = []
            for e in entries:
                with Image.open(e["path"]) as im:
                    ims.append(im.convert("RGB"))
            w = collections.Counter(i.width for i in ims).most_common(1)[0][0]
            odd = [e["n"] for e, i in zip(entries, ims) if i.width != w]
            ims = [i if i.width == w else i.resize((w, round(i.height * w / i.width)), Image.LANCZOS) for i in ims]
            whole = Image.new("RGB", (w, sum(i.height for i in ims)))
            y = 0
            for i in ims:
                whole.paste(i, (0, y))
                y += i.height
            cuts, forced = cut(whole, target or 2 * w)
            if at:
                cuts = sorted({int(r) for r in at})
                if not 0 < cuts[0] or not cuts[-1] < whole.height:
                    sys.exit(f"--at: the strip has rows 1 to {whole.height - 1}")
                empty = bands(whole)
                forced = [c for c in cuts if not empty[c]]
            for page, rows in (map(int, m.split(":")) for m in move):
                if not 1 <= page <= len(cuts):
                    sys.exit(f"--move {page}: there are {len(cuts)} cuts")
                c = cuts[page - 1] + rows
                if not (cuts[page - 2] if page > 1 else 0) < c < (cuts[page] if page < len(cuts) else whole.height):
                    sys.exit(f"--move {page}:{rows:+d} goes past the next cut")
                forced = [c if f == cuts[page - 1] else f for f in forced]
                cuts[page - 1] = c
            if forced:
                seams(whole, cuts, forced, os.path.join(work, name + "-cuts.jpg"))
            for old in os.listdir(work):
                if old.startswith(name + "-all-cuts-") and old.endswith(".jpg"):
                    os.remove(os.path.join(work, old))
            for k in range(0, len(cuts), 24):
                seams(whole, cuts, cuts[k:k + 24], os.path.join(work, f"{name}-all-cuts-{k // 24 + 1}.jpg"), 420, 280, 8, forced)
            for a, b in zip([0, *cuts], [*cuts, whole.height]):
                put(whole.crop((0, a, w, b)), {"strip": [entries[0]["n"], entries[-1]["n"]], "rows": [a, b]})
            print(f"{name}: {len(entries)} pieces, {whole.height} rows, {'would be' if dry else 'now'} {n} pages, cut at rows {','.join(map(str, cuts))}" + (f"; resized to the usual width: {spans(odd)}" if odd else "")
                  + (f"; CUT THROUGH A DRAWING at the end of page {', '.join(str(cuts.index(c) + 1) for c in forced)}. Look at {os.path.join(work, name + '-cuts.jpg')}: "
                     "where one goes through lettering, move the folder away and sort again with --move PAGE:ROWS (minus is up)" if forced else "")
                  + (f". Every cut is drawn in {os.path.join(work, name + '-all-cuts-1.jpg')}{' and on' if len(cuts) > 24 else ''}; --at ROW,ROW,... sets them all yourself" if cuts else ""))
            continue
        for e in entries:
            with Image.open(e["path"]) as im:
                im = im if im.mode in ("L", "RGB") else im.convert("RGB")
                if e.get("split"):
                    m = im.width // 2
                    halves = [im.crop((0, 0, m, im.height)), im.crop((m, 0, im.width, im.height))]
                    for side, half in (("right", halves[1]), ("left", halves[0])) if e["split"] == "rtl" else (("left", halves[0]), ("right", halves[1])):
                        put(half, {"image": e["n"], "half": side})
                else:
                    put(im, {"image": e["n"]})
        print(f"{name}: {n} pages")
    if not dry:
        with open(os.path.join(work, "sorted.json"), "w") as f:
            json.dump({"out": os.path.abspath(out), "pages": record}, f, indent=1)
        print(f"which page came from which image: {os.path.join(work, 'sorted.json')}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("look")
    a.add_argument("raw")
    a.add_argument("--out", required=True)
    b = sub.add_parser("sort")
    b.add_argument("work")
    b.add_argument("out")
    b.add_argument("--dry-run", action="store_true")
    b.add_argument("--move", action="append", default=[], metavar="PAGE:ROWS", help="for a strip: move the cut at the end of this page, e.g. 48:150 down or 34:-200 up")
    b.add_argument("--at", default="", metavar="ROW,ROW,...", help="for a strip: cut at exactly these rows of the joined strip; take the list that `sort` prints and change what "
                   "parts a caption from its picture or a sentence from its end")
    b.add_argument("--page-height", type=int, default=0, help="for strips: about how many rows a page should have (default: twice its width)")
    x = ap.parse_args(argv)
    if x.cmd == "look":
        look(x.raw, x.out)
    else:
        sort(x.work, x.out, x.dry_run, x.page_height, x.move, [r for r in x.at.split(",") if r.strip()])


if __name__ == "__main__":
    main()
