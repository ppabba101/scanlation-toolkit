#!/usr/bin/env python3
"""pack — turn page folders and comic archives into archives of a chosen format and size.

  pack.py make SOURCE... [--format cbz] [--out FILE | --out-dir DIR] [--preset NAME | --target-mb N] [options]
  pack.py info SOURCE...            what is inside: container, pages, image kinds, dimensions, megabytes, labels
  pack.py verify ARCHIVE --pages DIR [--preset NAME | --tolerance T]   the archive holds exactly those finished pages
  pack.py selftest                  builds synthetic pages and exercises every path below

SOURCE is a folder of pages or an archive (zip/cbz, rar/cbr, 7z/cb7, tar/cbt; told apart by content, not by
name, because plenty of ".cbr" files are zips). Several sources need --out-dir; each becomes one archive.

FORMATS      cbz zip   written here (stored by default: the images are already compressed)
             cbt tar   written here
             cb7 7z    needs 7zz/7z, or bsdtar (libarchive), which macOS has
             cbr rar   needs RARLAB's `rar` on the PATH. Nothing open-source can write RAR; without `rar` this
                       stops with that message rather than writing a zip under a .cbr name.

SIZE         A page archive is as big as its images, so size is set by re-encoding them, not by the container.
  --preset original   bytes untouched, only repacked            --preset medium   WebP q85, at most 2000 px high
  --preset lossless   lossless WebP: every pixel as it was       --preset small    WebP q75, at most 1600 px high
  --preset high       WebP q92, full size                        --preset tiny     WebP q60, at most 1200 px high
  --target-mb N       the best-looking setting whose archive is at most N MB: tries original, then lossless, then
                      a ladder of quality and height, estimating on a sample and then checking the real archive.
                      If nothing fits it stops and says the smallest it reached (never a silently larger file).
  --image webp|jpeg|avif|png   the codec (default webp: smaller than JPEG at the same
                      look, and lossless WebP beats PNG). jpeg is for readers that refuse WebP in an archive (a stock
                      Kobo, older Kindle tools); png with --preset lossless writes exact PNG instead of exact WebP.
  --quality Q  --max-height H  --max-width W  --colors N (PNG grey levels)   override a preset's own numbers
  --level 0-9         container compression (0 = store). Only worth raising for PNG/BMP sources kept as they are.

SAFE BY CONSTRUCTION  pages are ordered naturally (p2 before p10) and renumbered 001, 002, ... unless --keep-names;
junk (.DS_Store, __MACOSX, Thumbs.db) is dropped; every page is decoded before it is packed, so a damaged page stops
the archive with its name; the archive is written beside its destination, reopened and checked (page count, every
entry read back), and only then moved into place. An existing output is left alone without --force. A ComicInfo.xml
in the source is carried over; otherwise one is written from --series/--volume/--number/--title, or from a name of
the form "Series v01 c001 - Title".

WHAT A READER APP SEES  ComicInfo.xml also takes --translator (readers show it beside each chapter: the place to say
a machine translated the pages and whether a person reviewed them), --language, --tags, --summary, --count, --web,
--date and --notes. A tag is written only when its value is given. --manga writes Manga=YesAndRightToLeft.
  --provenance FILE   a JSON record of how the pages were made, stored as provenance.json beside ComicInfo.xml (a
                      provenance.json or ComicInfo.xml already in the source is carried over)
  --source-type NAME  an IPTC digital source type written into each re-encoded page's XMP, e.g.
                      compositeWithTrainedAlgorithmicMedia ("edited using generative AI"). A page whose bytes are
                      kept as they are (--preset original) cannot take it; a mark already in a page is kept.

VERIFY  decodes the archive and the finished pages and compares them in order: the same number of pages, each the
expected size, and the same pixels. With no option, or --preset original|lossless, every pixel must be equal. For a
lossy archive give its --preset (and --max-height/--max-width if they were given to `make`) or --tolerance T: the
finished page is resized as `make` resized it, both are averaged over blocks of about a hundredth of the page's
height, and no block may differ by more than T grey levels of 255 (24 with --preset). That catches a wrong, missing
or reordered page and a page whose wording changed after packing; a change of a few pixels, smaller than the
codec's own noise, passes. Exits 1 naming the first page that differs.
  e.g.  pack.py verify library/ch-012.cbz --pages out/ch-012 --preset lossless

Needs Pillow. Uploads nothing.
"""
import argparse
import ctypes
import datetime
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor
from xml.sax.saxutils import escape, unescape

from PIL import Image, ImageChops, ImageOps, ImageStat

Image.MAX_IMAGE_PIXELS = 400_000_000
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif", ".bmp", ".tif", ".tiff"}
CONTAINER = {"cbz": "zip", "zip": "zip", "cbt": "tar", "tar": "tar", "cb7": "7z", "7z": "7z", "cbr": "rar", "rar": "rar"}
PRESETS = {
    "original": {"codec": "keep"},
    "lossless": {"codec": "webpll"},
    "high": {"codec": "lossy", "quality": 92},
    "medium": {"codec": "lossy", "quality": 85, "max_h": 2000},
    "small": {"codec": "lossy", "quality": 75, "max_h": 1600},
    "tiny": {"codec": "lossy", "quality": 60, "max_h": 1200},
}
LADDER = [(0, 95), (0, 90), (0, 85), (0, 80), (2400, 85), (2400, 78), (2000, 82), (2000, 75), (1800, 75), (1600, 75),
          (1600, 65), (1400, 65), (1200, 60), (1000, 55), (1000, 45), (800, 45), (800, 35)]      # (max height, quality)
# Grey levels of 255 a block's average may differ by in `verify` for a lossy archive. Measured on six pages (four drawn,
# two of the example scans), each at 900, 1800 and 2800 px high, in WebP, JPEG and AVIF with every lossy preset: an
# unchanged page differed by at most 10 (a saturated colour edge on a small page; 2 to 7 on grey pages), a page with
# one short word of small type changed by 46 or more, and one with a single 6 px dot added by as little as 11, which
# passes. A starting value, not a limit proven on a library; --tolerance overrides it.
TOLERANCE = 24
SOURCE_TYPES = "http://cv.iptc.org/newscodes/digitalsourcetype/"
INFO_TAGS = ("translator", "language", "tags", "summary", "count", "web", "date", "notes")
NAME_FORM = re.compile(r"^(?P<series>.+?) v(?P<volume>\d+) c(?P<number>\d+(?:\.\d+)?)(?: - (?P<title>.+))?$")


class PackError(Exception):
    pass


def materialize() -> None:
    """Let this process read cloud-only (dataless) files, e.g. a library kept in a cloud drive: without it macOS
    answers open() with EDEADLK instead of fetching the file."""
    if sys.platform == "darwin":
        try:
            ctypes.CDLL(None).setiopolicy_np(3, 0, 2)
        except Exception:  # noqa: BLE001
            pass


def natural(s: str):
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.split(r"(\d+)", s) if t != ""]


def junk(rel: str) -> bool:
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    if not parts:
        return True
    return any(p.startswith(".") or p == "__MACOSX" for p in parts) or parts[-1].lower() in ("thumbs.db", "desktop.ini")


def sniff(path: str):
    with open(path, "rb") as f:
        head = f.read(8)
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if head[:6] == b"Rar!\x1a\x07":
        return "rar"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    try:
        if tarfile.is_tarfile(path):
            return "tar"
    except Exception:  # noqa: BLE001
        pass
    return None


def tool(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


def run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise PackError(f"{what} failed: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


# ------------------------------------------------------------------------------------------------ reading a source

def _walk(folder):
    out = []
    for root, dirs, files in os.walk(folder, followlinks=True):
        dirs.sort()
        for f in files:
            full = os.path.join(root, f)
            out.append((os.path.relpath(full, folder), full))
    return out


def load(src: str, tmp: str):
    """-> (pages [(name, path)], comicinfo bytes or None, ignored [names], kind, provenance bytes or None)"""
    if not os.path.exists(src):
        raise PackError(f"no such source: {src}")
    info = prov = None
    ignored = []
    if os.path.isdir(src):
        kind, entries = "folder", _walk(src)
    else:
        kind = sniff(src)
        if kind is None:
            raise PackError(f"{os.path.basename(src)} is not a folder or a zip, rar, 7z or tar archive")
        x = os.path.join(tmp, "src")
        os.makedirs(x)
        if kind == "zip":
            entries = []
            with zipfile.ZipFile(src) as z:
                for i, m in enumerate(z.infolist()):
                    if m.is_dir():
                        continue
                    # written under a number, never under the member's own path: a name like ../../x cannot escape
                    dst = os.path.join(x, f"{i:06d}{os.path.splitext(m.filename)[1].lower()[:6]}")
                    if os.path.basename(m.filename).lower() == "comicinfo.xml":
                        info = z.read(m)
                        continue
                    if m.filename.lower() == "provenance.json":
                        prov = z.read(m)
                        continue
                    if junk(m.filename) or os.path.splitext(m.filename)[1].lower() not in IMG_EXT:
                        ignored.append(m.filename)
                        continue
                    with z.open(m) as a, open(dst, "wb") as b:
                        shutil.copyfileobj(a, b)
                    entries.append((m.filename, dst))
        else:
            done = False
            if kind == "tar":
                try:
                    with tarfile.open(src) as t:
                        t.extractall(x, filter="data")
                    done = True
                except Exception:  # noqa: BLE001
                    done = False
            if not done:
                b = tool("bsdtar")
                alt = {"rar": tool("unrar", "rar"), "7z": tool("7zz", "7z", "7za")}.get(kind)
                err = None
                for cmd in ([[b, "-xf", src, "-C", x]] if b else []) + \
                           ([[alt, "x", "-y", "-o+" if kind == "rar" else "-aoa", src, x + os.sep if kind == "rar" else "-o" + x]] if alt else []):
                    r = subprocess.run(cmd, capture_output=True, text=True)
                    if r.returncode == 0:
                        done = True
                        break
                    err = (r.stderr or r.stdout).strip()[-300:]
                if not done:
                    raise PackError(f"cannot read this {kind} archive" + (f": {err}" if err else " (no bsdtar, unrar or 7z found)"))
            entries = _walk(x)
    pages = []
    for rel, full in entries:
        if os.path.basename(rel).lower() == "comicinfo.xml" and info is None:
            with open(full, "rb") as f:
                info = f.read()
        elif rel.lower() == "provenance.json" and prov is None:
            with open(full, "rb") as f:
                prov = f.read()
        elif junk(rel) or os.path.splitext(rel)[1].lower() not in IMG_EXT:
            if not (kind == "zip" and rel in ignored):
                ignored.append(rel)
        else:
            pages.append((rel, full))
    pages.sort(key=lambda p: natural(p[0]))
    if not pages:
        raise PackError(f"no page images in {src}")
    return pages, info, [n for n in ignored if not junk(n)], kind, prov


# ------------------------------------------------------------------------------------------------ one page

def plain(im):
    """A loaded page as 8-bit grey or RGB, upright, on white: the pixels every codec here is given."""
    im = ImageOps.exif_transpose(im)
    if im.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
        im = im.convert("I").point(lambda v: v * (1 / 256)).convert("L")
    elif im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        flat = Image.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        im = flat
    elif im.mode == "1":
        im = im.convert("L")
    elif im.mode not in ("L", "RGB"):
        im = im.convert("RGB")
    return im


def spread(im):
    """How far apart an RGB page's channels are at their worst: 0 for a page with no colour in it."""
    r, g, b = im.split()
    return max(ImageChops.difference(r, g).getextrema()[1], ImageChops.difference(g, b).getextrema()[1])


def xmp_packet(name):
    """The smallest XMP packet that states an IPTC digital source type (the vocabulary 'made with AI' labels use)."""
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
            ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
            '  <rdf:Description rdf:about="" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"\n'
            f'   Iptc4xmpExt:DigitalSourceType="{SOURCE_TYPES}{name}"/>\n'
            ' </rdf:RDF>\n</x:xmpmeta>\n<?xpacket end="w"?>').encode("utf-8")


def source_type(im):
    """The digital source type an opened image's own XMP states, or None. Read from the file, not from a record."""
    x = im.info.get("xmp") or im.info.get("XML:com.adobe.xmp") or b""
    m = re.search(re.escape(SOURCE_TYPES) + r"([A-Za-z]+)", x.decode("utf-8", "replace") if isinstance(x, bytes) else str(x))
    return m.group(1) if m else None


def encode(job):
    """-> (index, output path, None, source type the page carries) or (index, None, error, None). In a worker process."""
    i, name, src, stem, s = job
    try:
        materialize()
        if s["codec"] == "keep":
            with Image.open(src) as im:
                had = source_type(im)
                im.verify()
            dst = stem + (os.path.splitext(src)[1].lower() or ".png")
            shutil.copyfile(src, dst)
            return i, dst, None, had
        with Image.open(src) as im:
            im.load()
            had = source_type(im)
            mark = s.get("mark") or had                  # a mark the page already carries survives a re-encode
            meta = {"xmp": xmp_packet(mark)} if mark else {}
            im = plain(im)
            exact = s["codec"] == "webpll" or (s["codec"] == "png" and not s.get("colors"))      # lossless: change no pixel
            if im.mode == "RGB" and s.get("gray", "auto") == "auto" and s["codec"] != "webpll":
                # a page with no colour in it is stored grey: smaller, and a third of the work for a lossy codec. A
                # faint tint (scanner, an earlier JPEG) counts as none, except when the output has to be exact.
                if spread(im) <= (0 if exact else 24):
                    im = im.convert("L")
            k = min(1.0, (s["max_h"] / im.height) if s.get("max_h") else 1.0, (s["max_w"] / im.width) if s.get("max_w") else 1.0)
            if k < 1.0:
                im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.Resampling.LANCZOS)
            c, q = s["codec"], int(s.get("quality") or 85)
            resized = k < 1.0
            if c == "png":
                if s.get("colors"):
                    im = im.quantize(colors=int(s["colors"]), dither=Image.Dither.NONE)
                dst = stem + ".png"
                if mark:                                 # Pillow's PNG writer takes XMP as a text chunk, not as xmp=
                    from PIL.PngImagePlugin import PngInfo
                    meta = {"pnginfo": PngInfo()}
                    meta["pnginfo"].add_itxt("XML:com.adobe.xmp", xmp_packet(mark).decode("utf-8"))
                im.save(dst, "PNG", optimize=True, **meta)
            elif c == "jpeg":
                dst = stem + ".jpg"
                extra = {"subsampling": 0 if q >= 90 else 2} if im.mode == "RGB" else {}
                im.save(dst, "JPEG", quality=q, optimize=True, progressive=True, **extra, **meta)
            elif c in ("webp", "webpll"):
                if max(im.size) > 16383:
                    raise PackError("too large for WebP (16383 px a side): use --image jpeg or png, or --max-height")
                dst = stem + ".webp"
                if c == "webpll":
                    im.save(dst, "WEBP", lossless=True, quality=70, method=4, **meta)   # here quality is effort, not loss
                else:
                    im.save(dst, "WEBP", quality=q, method=4, **meta)
            elif c == "avif":
                dst = stem + ".avif"
                im.save(dst, "AVIF", quality=q, speed=6, **meta)
            else:
                raise PackError(f"unknown image codec {c}")
        # Flat line art can be smaller as the PNG it already is than as a JPEG. A page that was not resized and came
        # out no smaller keeps its own bytes: re-encoding never makes an archive bigger. (Not when a source-type mark
        # was asked for and the page's own bytes lack it: the mark is in the re-encoded file only.)
        ext = os.path.splitext(src)[1].lower()
        if not resized and ext in (".png", ".jpg", ".jpeg", ".webp", ".avif", ".gif") and os.path.getsize(dst) >= os.path.getsize(src) \
                and mark == had:
            os.remove(dst)
            dst = stem + ext
            shutil.copyfile(src, dst)
        return i, dst, None, mark
    except Exception as e:  # noqa: BLE001
        return i, None, f"page {name}: {type(e).__name__}: {e}", None


def encode_all(pages, s, stage, pool, only=None, keep_names=False):
    os.makedirs(stage, exist_ok=True)
    width = max(3, len(str(len(pages))))
    used = set()
    jobs = []
    for i, (name, src) in enumerate(pages):
        if only is not None and i not in only:
            continue
        stem = f"{i + 1:0{width}d}"
        if keep_names:
            base = os.path.splitext(os.path.basename(name.replace("\\", "/")))[0]
            stem = base if base.lower() not in used else f"{stem}-{base}"
            used.add(stem.lower())
        jobs.append((i, name, src, os.path.join(stage, stem), s))
    res = list(pool.map(encode, jobs, chunksize=1)) if pool else [encode(j) for j in jobs]
    bad = [e for _, _, e, _ in res if e]
    if bad:
        raise PackError("; ".join(bad[:3]) + (f" (and {len(bad) - 3} more)" if len(bad) > 3 else ""))
    res.sort(key=lambda r: r[0])
    return [d for _, d, _, _ in res], [m for _, _, _, m in res]


# ------------------------------------------------------------------------------------------------ containers

def write(kind, out, files, level):
    """files: staged paths, already in order and named as they should be inside the archive."""
    stage = os.path.dirname(files[0])
    names = [os.path.basename(f) for f in files]
    if kind == "zip":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED if level else zipfile.ZIP_STORED, compresslevel=level or None) as z:
            for f, n in zip(files, names):
                z.write(f, n)
    elif kind == "tar":
        with tarfile.open(out, "w") as t:
            for f, n in zip(files, names):
                t.add(f, n)
    elif kind == "7z":
        z7, b = tool("7zz", "7z", "7za"), tool("bsdtar")
        if z7:
            run([z7, "a", "-t7z", f"-mx={level}", "-bso0", "-bsp0", out] + files, "7z")
        elif b:
            last = None
            for opt in (["--options", "7zip:compression=store"], ["--options", "7zip:compression=copy"]) if not level else \
                    (["--options", f"7zip:compression=lzma2,7zip:compression-level={level}"],):
                try:
                    run([b, "-c", "--format", "7zip"] + opt + ["-f", out, "-C", stage] + names, "bsdtar")
                    last = None
                    break
                except PackError as e:
                    last = e
            if last:
                raise last
        else:
            raise PackError("writing 7z needs 7zz/7z or bsdtar on the PATH")
    elif kind == "rar":
        r = tool("rar")
        if not r:
            raise PackError("writing RAR needs RARLAB's `rar` program on the PATH (https://www.rarlab.com/; Homebrew no "
                            "longer installs it). No open-source tool can create RAR; cbz or cb7 hold the same pages.")
        run([r, "a", "-ep", "-r-", "-ma5", f"-m{0 if not level else min(5, math.ceil(level / 2))}", "-idq", "-y", out] + files, "rar")
    else:
        raise PackError(f"unknown container {kind}")


def check(kind, out, want):
    """Reopen the archive and read every entry back. -> number of page images found."""
    n = 0
    if kind == "zip":
        with zipfile.ZipFile(out) as z:
            bad = z.testzip()
            if bad:
                raise PackError(f"archive check: {bad} is damaged")
            for m in z.namelist():
                if os.path.splitext(m)[1].lower() in IMG_EXT:
                    with Image.open(io.BytesIO(z.read(m))) as im:
                        im.verify()
                    n += 1
    elif kind == "tar":
        with tarfile.open(out) as t:
            for m in t.getmembers():
                if m.isfile() and os.path.splitext(m.name)[1].lower() in IMG_EXT:
                    with Image.open(io.BytesIO(t.extractfile(m).read())) as im:
                        im.verify()
                    n += 1
    else:
        b = tool("bsdtar")
        if b:
            n = sum(1 for m in run([b, "-tf", out], "listing the archive").splitlines() if os.path.splitext(m)[1].lower() in IMG_EXT)
            r = subprocess.run([b, "-xOf", out], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            if r.returncode != 0:
                raise PackError(f"archive check: reading it back failed: {r.stderr.decode(errors='replace')[-300:]}")
        elif kind == "rar":
            run([tool("rar"), "t", "-idq", out], "rar test")
            n = want
        else:
            run([tool("7zz", "7z", "7za"), "t", "-bso0", "-bsp0", out], "7z test")
            n = want
    if n != want:
        raise PackError(f"archive check: {n} page(s) inside, {want} expected")
    return n


def comicinfo(meta, pages):
    """ComicInfo.xml from what was given: a tag with no value is left out, never guessed. The tags are in the order
    the schema lists them (it is a sequence); Translator and Tags are from its 2.1 draft."""
    y, mo, d = [int(x) for x in meta["date"].split("-")] if meta.get("date") else (None, None, None)
    tags = [("Title", meta.get("title")), ("Series", meta.get("series")), ("Number", meta.get("number")), ("Count", meta.get("count")),
            ("Volume", meta.get("volume")), ("Summary", meta.get("summary")), ("Notes", meta.get("notes")),
            ("Year", y), ("Month", mo), ("Day", d), ("Translator", meta.get("translator")),
            ("Tags", meta.get("tags")), ("Web", meta.get("web")), ("PageCount", pages), ("LanguageISO", meta.get("language")),
            ("Manga", "YesAndRightToLeft" if meta.get("manga") else None)]
    body = "".join(f"  <{k}>{escape(str(v))}</{k}>\n" for k, v in tags if v not in (None, ""))
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n' + body + "</ComicInfo>\n").encode()


# ------------------------------------------------------------------------------------------------ one archive

def describe(s):
    if s["codec"] == "keep":
        return "pages untouched"
    t = {"png": "PNG" + (f" {s['colors']} levels" if s.get("colors") else " lossless"), "webpll": "WebP lossless",
         "webp": f"WebP q{s.get('quality')}"}.get(s["codec"], f"{s['codec'].upper()} q{s.get('quality')}")
    return t + (f", at most {s['max_h']} px high" if s.get("max_h") else "") + (f", at most {s['max_w']} px wide" if s.get("max_w") else "")


def settings_for(a, lossy):
    s = dict(PRESETS[a.preset or "original"])
    if a.image and not a.preset:
        s = {"codec": a.image}
    if a.preset == "lossless" and a.image:
        if a.image not in ("png", "webp"):
            raise PackError(f"{a.image} has no lossless form here: --preset lossless writes WebP, or PNG with --image png")
        s = {"codec": "png" if a.image == "png" else "webpll"}
    if s["codec"] == "lossy":
        s["codec"] = lossy
    for k, v in (("quality", a.quality), ("max_h", a.max_height), ("max_w", a.max_width), ("colors", a.colors)):
        if v:
            s[k] = v
    if s["codec"] == "keep" and (a.quality or a.max_height or a.max_width or a.colors):
        s["codec"] = "png" if a.colors else lossy          # a size option was given: the pages have to be re-encoded
    if s["codec"] == "webpll" and (a.quality or a.colors):
        raise PackError("--preset lossless keeps every pixel: --quality and --colors do not apply to it")
    if s["codec"] in ("jpeg", "webp", "avif"):
        s.setdefault("quality", 85)
    s["gray"] = a.gray
    return s


def steps_for(a, lossy, h0):
    base = {"gray": a.gray, **({"max_w": a.max_width} if a.max_width else {})}
    cap = a.max_height or 0
    out = []
    if not (a.image or a.quality or cap or a.max_width):
        out.append({"codec": "keep", **base})
    if lossy == "png":
        for colors, h in ((0, 0), (64, 0), (32, 0), (16, 0), (16, 2000), (16, 1600), (8, 1600), (8, 1200), (4, 1200), (4, 1000)):
            hh = min(x for x in (h or h0, cap or h0, h0))
            out.append({"codec": "png", **({"colors": colors} if colors else {}), **({"max_h": hh} if hh < h0 else {}), **base})
    else:
        if a.image in (None, "webp") and not a.quality:
            out.append({"codec": "webpll", **({"max_h": cap} if cap and cap < h0 else {}), **base})
        for h, q in LADDER:
            hh = min(x for x in (h or h0, cap or h0, h0))
            if a.quality and q > a.quality:
                continue
            out.append({"codec": lossy, "quality": q, **({"max_h": hh} if hh < h0 else {}), **base})
    seen, uniq = set(), []
    for s in out:
        k = json.dumps(s, sort_keys=True)
        if k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq


def make_one(src, out, a, pool):
    kind = CONTAINER[a.format]
    lossy = a.image or "webp"
    with tempfile.TemporaryDirectory(prefix="pack-") as tmp:
        pages, info, ignored, src_kind, prov = load(src, tmp)
        n = len(pages)
        meta = {k: getattr(a, k) for k in ("series", "volume", "number", "title") + INFO_TAGS}
        try:
            if meta["date"]:
                meta["date"] = datetime.date.fromisoformat(meta["date"]).isoformat()
        except ValueError:
            raise PackError(f"--date {meta['date']} is not a date: write it as YYYY-MM-DD") from None
        if any(meta.values()) or a.manga:
            info = None
        if a.provenance:
            try:
                with open(a.provenance, "rb") as f:
                    prov = f.read()
                if not isinstance(json.loads(prov), dict):
                    raise ValueError("not a JSON object")
            except (OSError, ValueError) as e:
                raise PackError(f"--provenance {a.provenance}: {e}; it must be a file holding one JSON object") from None
        m = NAME_FORM.match(os.path.splitext(os.path.basename(src.rstrip("/")))[0])
        for k in ("series", "volume", "number", "title"):
            if not meta[k] and m and m.group(k):
                meta[k] = m.group(k).lstrip("0") or "0" if k in ("volume", "number") else m.group(k)
        meta["manga"] = a.manga
        extra = None
        if not a.no_comicinfo and (info is not None or any(v for k, v in meta.items())):
            extra = info if info is not None else comicinfo(meta, n)

        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        part = os.path.join(os.path.dirname(os.path.abspath(out)), f".{os.path.basename(out)}.part.{os.getpid()}.{a.format}")
        tries, marks = [0], []

        def build(s, tag):
            tries[0] += 1
            stage = os.path.join(tmp, f"stage-{tag}-{tries[0]}")
            files, marks[:] = encode_all(pages, {**s, "mark": a.source_type}, stage, pool, keep_names=a.keep_names)
            for name, data in (("ComicInfo.xml", extra), ("provenance.json", prov)):
                if data is not None:
                    with open(os.path.join(stage, name), "wb") as f:
                        f.write(data)
                    files = files + [os.path.join(stage, name)]
            if os.path.exists(part):
                os.remove(part)
            write(kind, part, files, a.level)
            size = os.path.getsize(part)
            shutil.rmtree(stage, ignore_errors=True)
            return size

        try:
            if a.target_mb:
                budget = a.target_mb * 1e6
                with Image.open(pages[n // 2][1]) as im:
                    h0 = im.height
                steps = steps_for(a, lossy, h0)
                sample = sorted({round(i * (n - 1) / 5) for i in range(6)}) if n > 6 else list(range(n))
                cache = {}

                def estimate(st_):
                    key = json.dumps(st_, sort_keys=True)
                    if key not in cache:
                        st = os.path.join(tmp, f"est-{len(cache)}")
                        fs, _ = encode_all(pages, {**st_, "mark": a.source_type}, st, pool, only=set(sample))
                        cache[key] = sum(os.path.getsize(f) for f in fs) / len(sample) * n * 1.02 + len(extra or b"") + len(prov or b"") + 200 * n
                        shutil.rmtree(st, ignore_errors=True)
                    return cache[key]

                lo, hi = 0, len(steps) - 1
                while lo < hi:                                 # the first (best-looking) step whose estimate fits
                    mid = (lo + hi) // 2
                    if estimate(steps[mid]) <= budget:
                        hi = mid
                    else:
                        lo = mid + 1
                i = lo
                s = dict(steps[i])
                if "quality" in s and not a.quality and estimate(s) <= budget:
                    # The ladder is coarse. At this step's height, raise the quality as far as the budget allows
                    # (on the sample), so the archive lands near the target instead of well under it.
                    prev = steps[i - 1] if i else None
                    qlo, qhi = s["quality"], (prev["quality"] - 1 if prev and prev.get("quality") and prev.get("max_h") == s.get("max_h") else 96)
                    while qlo < qhi:
                        mid = (qlo + qhi + 1) // 2
                        if estimate({**s, "quality": mid}) <= budget * 0.97:
                            qlo = mid
                        else:
                            qhi = mid - 1
                    s["quality"] = qlo
                size = build(s, "t")
                if size > budget and s != steps[i]:            # the sample was optimistic: back to the step itself
                    s = dict(steps[i])
                    size = build(s, "t")
                while size > budget and i + 1 < len(steps):
                    i += 1
                    s = dict(steps[i])
                    size = build(s, "t")
                if size > budget:
                    raise PackError(f"cannot reach {a.target_mb:g} MB: the smallest setting ({describe(s)}) makes "
                                    f"{size / 1e6:.1f} MB for {n} pages" + ("; the default WebP goes lower" if lossy == "jpeg" else ""))
            else:
                s = settings_for(a, lossy)
                size = build(s, "p")
            check(kind, part, n)
            os.replace(part, out)
        finally:
            for p in (part, part + ".keep"):
                if os.path.exists(p):
                    os.remove(p)
    src_mb = (sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(src) for f in fs) if os.path.isdir(src) else os.path.getsize(src)) / 1e6
    return {"source": src, "out": out, "pages": n, "source_mb": round(src_mb, 2), "mb": round(size / 1e6, 2), "format": a.format,
            "images": describe(s), "settings": s, "ignored": ignored, "source_kind": src_kind, "provenance": prov is not None,
            "marked": sum(1 for m in marks if m), "source_type": sorted({m for m in marks if m})}


def cmd_make(a):
    materialize()
    if a.format not in CONTAINER:
        sys.exit(f"unknown format {a.format}: one of {', '.join(CONTAINER)}")
    if a.out and len(a.source) > 1:
        sys.exit("--out names one archive; several sources need --out-dir")
    if a.preset and a.target_mb:
        sys.exit("--preset and --target-mb are two ways of choosing the size: give one")
    if a.source_type and not re.fullmatch(r"[A-Za-z]+", a.source_type):
        sys.exit(f"--source-type takes an IPTC digital source type code such as compositeWithTrainedAlgorithmicMedia, not {a.source_type!r}")
    pool = ProcessPoolExecutor(max_workers=a.jobs) if a.jobs > 1 else None
    done, failed = [], []
    try:
        for src in a.source:
            src = src.rstrip("/") or "/"
            stem = os.path.basename(src) if os.path.isdir(src) else os.path.splitext(os.path.basename(src))[0]
            out = a.out or os.path.join(a.out_dir or os.path.dirname(os.path.abspath(src)), stem + (a.suffix or "") + "." + a.format)
            try:
                if os.path.exists(out) and os.path.exists(src) and os.path.samefile(src, out):
                    raise PackError("the output would overwrite its own source: give --out, --out-dir or --suffix")
                if os.path.exists(out) and not a.force:
                    print(f"{os.path.basename(out)}: already there, left alone (--force rebuilds it)")
                    continue
                r = make_one(src, out, a, pool)
                done.append(r)
                print(f"{os.path.basename(out)}: {r['pages']} pages, {r['source_mb']:.1f} MB -> {r['mb']:.1f} MB ({r['images']}; {a.format})"
                      + (f"; {len(r['ignored'])} non-page file(s) left out" if r["ignored"] else "")
                      + (f"; source type {'/'.join(r['source_type'])} in {r['marked']} of {r['pages']} pages" if a.source_type or r["marked"] else ""))
                if a.source_type and r["marked"] < r["pages"]:
                    print(f"  {r['pages'] - r['marked']} page(s) kept their own bytes and carry no source-type mark: it is written only "
                          "into pages that are re-encoded (any --preset but original)")
            except PackError as e:
                failed.append({"source": src, "error": str(e)})
                print(f"{os.path.basename(src)}: FAILED: {e}", file=sys.stderr)
    finally:
        if pool:
            pool.shutdown()
    if a.json:
        print(json.dumps({"done": done, "failed": failed}, ensure_ascii=False))
    sys.exit(1 if failed else 0)


def cmd_info(a):
    materialize()
    bad = 0
    for src in a.source:
        try:
            with tempfile.TemporaryDirectory(prefix="pack-") as tmp:
                pages, info, ignored, kind, prov = load(src, tmp)
                kinds, sizes, marks = {}, [], {}
                for _, p in pages:
                    with Image.open(p) as im:
                        kinds[f"{im.format} {im.mode}"] = kinds.get(f"{im.format} {im.mode}", 0) + 1
                        sizes.append(im.size)
                        m = source_type(im)
                        if m:
                            marks[m] = marks.get(m, 0) + 1
                mb = (sum(os.path.getsize(p) for _, p in pages) if kind == "folder" else os.path.getsize(src)) / 1e6
                ws, hs = [w for w, _ in sizes], [h for _, h in sizes]
                print(f"{os.path.basename(src.rstrip('/'))}: {kind}, {len(pages)} pages, {mb:.1f} MB ({mb / len(pages):.2f} MB a page); "
                      + ", ".join(f"{v} {k}" for k, v in sorted(kinds.items())) + f"; {min(ws)}-{max(ws)} x {min(hs)}-{max(hs)} px"
                      + ("; ComicInfo.xml" if info else "") + (f"; {len(ignored)} other file(s)" if ignored else ""))
                for tag in ("Translator", "LanguageISO", "Tags") if info else ():
                    m = re.search(rf"<{tag}>(.*?)</{tag}>", info.decode("utf-8", "replace"), re.S)
                    if m:
                        print(f"  {tag}: {unescape(m.group(1))}")
                for m, c in sorted(marks.items()):
                    print(f"  source type {m}: in {c} of {len(pages)} pages")
                if prov:
                    try:
                        rv = (json.loads(prov).get("review") or {})
                        print("  provenance.json" + (f": {rv['approved_by_a_person']} of {rv['pages']} pages approved by a person when packed"
                                                     if "approved_by_a_person" in rv and "pages" in rv else ""))
                    except (ValueError, AttributeError):
                        print("  provenance.json: not readable as a JSON object")
        except PackError as e:
            bad += 1
            print(f"{os.path.basename(src)}: {e}", file=sys.stderr)
    sys.exit(1 if bad else 0)


# ------------------------------------------------------------------------------------------------ verify

def compare(job):
    """One archive page against one finished page. -> (index, None, numbers) when they match, (index, why, numbers)
    when they do not. tol None = every pixel must be equal. Runs in a worker process."""
    i, got_path, want_path, tol, max_h, max_w = job
    try:
        materialize()
        with Image.open(got_path) as a, Image.open(want_path) as b:
            a.load()
            b.load()
            got, want = plain(a), plain(b)
        k = min(1.0, (max_h / want.height) if max_h else 1.0, (max_w / want.width) if max_w else 1.0)
        size = (max(1, round(want.width * k)), max(1, round(want.height * k))) if k < 1.0 else want.size
        if got.size != size:
            return i, f"is {got.size[0]} x {got.size[1]} px in the archive; the finished page" + (" resized as asked" if k < 1.0 else "") + f" is {size[0]} x {size[1]} px", {}
        if k < 1.0:
            want = want.resize(size, Image.Resampling.LANCZOS)
        if tol is None:
            d = ImageChops.difference(got.convert("RGB"), want.convert("RGB"))
            box = d.getbbox()
            if box is None:
                return i, None, {"block": 0.0, "mean": 0.0}
            worst = ImageChops.lighter(ImageChops.lighter(*d.split()[:2]), d.split()[2])
            n = got.size[0] * got.size[1] - worst.histogram()[0]
            return i, f"differs in {n} pixel(s), inside the box {','.join(str(v) for v in box)} (by up to {worst.getextrema()[1]} of 255)", {}
        grey = got.mode == "L" or spread(got) <= 2       # by its pixels: a grey page in WebP decodes as RGB
        if grey and want.mode == "RGB" and spread(want) > 24:      # `make` stores a page grey only when it has no colour to lose
            return i, "is grey in the archive; the finished page has colour", {}
        mode = "L" if grey else "RGB"
        got, want = got.convert(mode), want.convert(mode)
        mean = max(ImageStat.Stat(ImageChops.difference(got, want)).mean)
        blk = max(4, round(got.size[1] / 100))           # a codec keeps a block's average; a changed word moves it
        d = ImageChops.difference(got.reduce(blk), want.reduce(blk))
        worst = max(e[1] for e in ([d.getextrema()] if mode == "L" else d.getextrema()))
        nums = {"block": float(worst), "mean": round(mean, 2)}
        if worst > tol:
            hot = d.convert("L") if mode == "L" else ImageChops.lighter(ImageChops.lighter(*d.split()[:2]), d.split()[2])
            x0, y0, x1, y1 = hot.point(lambda v: 255 if v >= worst else 0).getbbox()
            return i, (f"differs by {worst} grey levels of 255 averaged over a block around {round(x0 * blk / k)},{round(y0 * blk / k)} "
                       f"(tolerance {tol:g}; mean difference over the page {mean:.1f})"), nums
        return i, None, nums
    except Exception as e:  # noqa: BLE001
        return i, f"could not be compared: {type(e).__name__}: {e}", {}


def verify(archive, pages_dir, tol, max_h, max_w, pool):
    """-> a summary dict. Raises PackError naming the first page that differs."""
    with tempfile.TemporaryDirectory(prefix="pack-") as tmp:
        ta, tb = os.path.join(tmp, "a"), os.path.join(tmp, "b")
        os.makedirs(ta)
        os.makedirs(tb)
        got = load(archive, ta)[0]
        want = load(pages_dir, tb)[0]
        n = min(len(got), len(want))
        jobs = [(i, got[i][1], want[i][1], tol, max_h, max_w) for i in range(n)]
        res = sorted(pool.map(compare, jobs, chunksize=1) if pool else [compare(j) for j in jobs])
        bad = [(i, why) for i, why, _ in res if why]
        if bad:
            i, why = bad[0]
            for j in range(len(want)):                   # the right page in the wrong place reads differently from a wrong page
                if j != i and compare((j, got[i][1], want[j][1], tol, max_h, max_w))[1] is None:
                    why = f"is finished page {j + 1} ({os.path.basename(want[j][0])}): the pages are in a different order"
                    break
            raise PackError(f"page {i + 1} ({os.path.basename(got[i][0])} in the archive, {os.path.basename(want[i][0])} finished) {why}"
                            + (f"; {len(bad) - 1} more page(s) differ" if len(bad) > 1 else "")
                            + (f"; and the archive has {len(got)} pages, the folder {len(want)}" if len(got) != len(want) else ""))
        if len(got) != len(want):
            extra = (want if len(want) > n else got)[n:]
            raise PackError(f"the archive has {len(got)} page(s), the finished pages are {len(want)}: the first {n} match, "
                            f"then {os.path.basename(extra[0][0])}" + (f" and {len(extra) - 1} more" if len(extra) > 1 else "")
                            + (" are missing from the archive" if len(want) > n else " are in the archive only"))
        return {"archive": archive, "pages": n, "exact": tol is None, "tolerance": tol,
                "worst_block": max((x.get("block", 0.0) for _, _, x in res), default=0.0),
                "worst_mean": max((x.get("mean", 0.0) for _, _, x in res), default=0.0)}


def cmd_verify(a):
    materialize()
    p = PRESETS.get(a.preset or "", {})
    lossy = a.tolerance is not None or p.get("codec") == "lossy"
    tol = (a.tolerance if a.tolerance is not None else TOLERANCE) if lossy else None
    pool = ProcessPoolExecutor(max_workers=a.jobs) if a.jobs > 1 else None
    name = os.path.basename(a.archive.rstrip("/"))
    try:
        r = verify(a.archive, a.pages, tol, a.max_height or p.get("max_h"), a.max_width, pool)
    except PackError as e:
        if a.json:
            print(json.dumps({"archive": a.archive, "ok": False, "why": str(e)}, ensure_ascii=False))
        sys.exit(f"{name}: DOES NOT MATCH {a.pages}: {e}"
                 + ("" if lossy or a.preset else ". (If the archive was made with a lossy preset, say so: --preset NAME or --tolerance T.)"))
    finally:
        if pool:
            pool.shutdown()
    if a.json:
        print(json.dumps({**r, "ok": True}, ensure_ascii=False))
    print(f"{name}: {r['pages']} pages, in order, match {a.pages}: "
          + ("every pixel equal" if r["exact"] else f"within tolerance {tol:g} (largest block difference {r['worst_block']:g} of 255, "
                                                    f"largest mean difference over a page {r['worst_mean']:g})"))


# ------------------------------------------------------------------------------------------------ selftest

def cmd_selftest(_a):
    import random
    from PIL import ImageDraw
    here = os.path.abspath(__file__)
    py = sys.executable
    ok = [0]

    def expect(cond, what):
        if not cond:
            sys.exit(f"SELFTEST FAILED: {what}")
        ok[0] += 1

    def pack(*args, fail=False):
        r = subprocess.run([py, here, "make", "--jobs", "2", "--json"] + list(args), capture_output=True, text=True)
        expect((r.returncode != 0) == fail, f"exit {r.returncode} for {args}: {r.stderr[-300:]}")
        line = [x for x in r.stdout.splitlines() if x.startswith("{")]
        return (json.loads(line[-1]) if line else {}), r.stderr

    def sha(b):
        return hashlib.sha256(b).hexdigest()

    with tempfile.TemporaryDirectory(prefix="pack-selftest-") as t:
        src = os.path.join(t, "My Series v02 c013 - A Title")
        os.makedirs(os.path.join(src, "extra"))
        rnd = random.Random(7)
        for i in range(1, 14):
            im = Image.new("RGB", (900, 1350), "white")
            d = ImageDraw.Draw(im)
            for _ in range(160):
                x, y = rnd.randrange(900), rnd.randrange(1350)
                v = rnd.randrange(256)
                d.ellipse([x, y, x + rnd.randrange(8, 160), y + rnd.randrange(8, 160)], outline=(v, v, v), width=rnd.randrange(1, 5),
                          fill=(200, 40, 40) if i == 5 and rnd.random() < 0.2 else None)
            grain = Image.effect_noise(im.size, 22)           # scanner grain, the same in every channel: a grey page stays grey
            im = Image.merge("RGB", [ImageChops.add(ch, grain, 1, -128) for ch in im.split()])
            im.save(os.path.join(src, "extra" if i == 13 else "", f"p{i}.png"))
        for junkname in (".DS_Store", "Thumbs.db", "notes.txt"):
            open(os.path.join(src, junkname), "w").write("x")
        raw = {i: open(os.path.join(src, "extra" if i == 13 else "", f"p{i}.png"), "rb").read() for i in range(1, 14)}
        o = os.path.join(t, "out")

        r, _ = pack(src, "--out-dir", o)                      # folder -> cbz, bytes untouched, natural order, junk dropped
        cbz = os.path.join(o, os.path.basename(src) + ".cbz")
        with zipfile.ZipFile(cbz) as z:
            names = sorted(n for n in z.namelist() if n.endswith(".png"))
            expect(names == [f"{i:03d}.png" for i in range(1, 14)], f"renumbered names: {names}")
            order = [next(i for i in raw if sha(raw[i]) == sha(z.read(n))) for n in names]
            expect(order == [13] + list(range(1, 13)) or order == list(range(1, 14)), f"natural order: {order}")
            expect(order.index(2) < order.index(10), "p2 comes before p10")
            ci = z.read("ComicInfo.xml").decode()
            expect("<Series>My Series</Series>" in ci and "<Number>13</Number>" in ci and "<Volume>2</Volume>" in ci and "<Title>A Title</Title>" in ci, f"ComicInfo from the name: {ci}")
        expect(r["done"][0]["ignored"] == ["notes.txt"], f"ignored: {r['done'][0]['ignored']}")
        full = os.path.getsize(cbz)

        _, err = pack(src, "--out-dir", o)                    # an existing archive is left alone
        expect(os.path.getsize(cbz) == full, "existing output untouched")

        r, _ = pack(cbz, "--out", os.path.join(o, "medium.cbz"), "--preset", "medium")
        with zipfile.ZipFile(os.path.join(o, "medium.cbz")) as z:
            expect(sorted(n for n in z.namelist() if n != "ComicInfo.xml") == [f"{i:03d}.webp" for i in range(1, 14)], f"WebP by default: {z.namelist()}")
            expect("ComicInfo.xml" in z.namelist(), "ComicInfo carried over")
        expect(r["done"][0]["mb"] * 1e6 < full, "medium is smaller")
        pack(cbz, "--out", os.path.join(o, "medium-jpeg.cbz"), "--preset", "medium", "--image", "jpeg")
        with zipfile.ZipFile(os.path.join(o, "medium-jpeg.cbz")) as z:
            modes = [Image.open(io.BytesIO(z.read(n))).mode for n in sorted(z.namelist()) if n.endswith(".jpg")]
            expect(len(modes) == 13 and modes.count("RGB") == 1 and modes.count("L") == 12, f"JPEG: grey pages grey, the colour page colour: {modes}")

        with zipfile.ZipFile(cbz) as z:                       # lossless means every pixel, the colour page included
            want = {n: Image.open(io.BytesIO(z.read(n))).convert("RGB").tobytes() for n in z.namelist() if n.endswith(".png")}
        for extra, ext in ((), ".webp"), (("--image", "png"), ".png"):
            name = os.path.join(o, f"lossless{ext}.cbz")
            r, _ = pack(cbz, "--out", name, "--preset", "lossless", *extra)
            with zipfile.ZipFile(name) as z:
                got = {n: Image.open(io.BytesIO(z.read(n))).convert("RGB").tobytes() for n in z.namelist() if n != "ComicInfo.xml"}
            expect(len(got) == 13 and all(got[os.path.splitext(n)[0] + os.path.splitext(g)[1]] == want[n] for n in want for g in [next(k for k in got if k.startswith(os.path.splitext(n)[0]))]), f"lossless{ext} keeps every pixel")
            expect(os.path.getsize(name) < full, f"lossless{ext} is smaller than the source PNG")
        _, err = pack(cbz, "--out", os.path.join(o, "ll-jpeg.cbz"), "--preset", "lossless", "--image", "jpeg", fail=True)
        expect("no lossless form" in err, f"lossless JPEG refused: {err[-150:]}")

        for frac in (0.5, 0.15):                              # target size, two levels
            tgt = full * frac / 1e6
            r, _ = pack(cbz, "--out", os.path.join(o, f"t{frac}.cbz"), "--target-mb", f"{tgt:.3f}")
            got = os.path.getsize(os.path.join(o, f"t{frac}.cbz"))
            expect(got <= tgt * 1e6, f"target {tgt:.2f} MB: got {got / 1e6:.2f}")
            expect(got >= tgt * 1e6 * 0.45, f"target {tgt:.2f} MB used: got only {got / 1e6:.2f} ({r['done'][0]['images']})")
        r, _ = pack(cbz, "--out", os.path.join(o, "tj.cbz"), "--target-mb", f"{full * 0.2 / 1e6:.3f}", "--image", "jpeg")
        with zipfile.ZipFile(os.path.join(o, "tj.cbz")) as z:
            expect(os.path.getsize(os.path.join(o, "tj.cbz")) <= full * 0.2 and all(n.endswith((".jpg", ".xml")) for n in z.namelist()), f"jpeg target: {z.namelist()[:3]}")
        _, err = pack(cbz, "--out", os.path.join(o, "never.cbz"), "--target-mb", "0.001", fail=True)
        expect("cannot reach" in err and not os.path.exists(os.path.join(o, "never.cbz")), f"impossible target refused cleanly: {err[-200:]}")
        expect(not [f for f in os.listdir(o) if ".part." in f], "no partial files left")

        pack(cbz, "--out-dir", o, "--format", "cbt", "--suffix=-t")
        back, _ = pack(os.path.join(o, os.path.basename(src) + "-t.cbt"), "--out", os.path.join(o, "from-tar.cbz"))
        expect(back["done"][0]["pages"] == 13 and back["done"][0]["source_kind"] == "tar", "tar round trip")
        if tool("7zz", "7z", "7za", "bsdtar"):
            pack(cbz, "--out", os.path.join(o, "a.cb7"), "--format", "cb7")
            back, _ = pack(os.path.join(o, "a.cb7"), "--out", os.path.join(o, "from-7z.cbz"))
            expect(back["done"][0]["pages"] == 13 and back["done"][0]["source_kind"] == "7z", "7z round trip")
            with zipfile.ZipFile(os.path.join(o, "from-7z.cbz")) as z:
                expect(sha(z.read("002.png")) in {sha(v) for v in raw.values()}, "7z round trip keeps the bytes")
        else:
            print("  (no 7z writer here: 7z not exercised)")
        if tool("rar"):
            pack(cbz, "--out", os.path.join(o, "a.cbr"), "--format", "cbr")
            back, _ = pack(os.path.join(o, "a.cbr"), "--out", os.path.join(o, "from-rar.cbz"))
            expect(back["done"][0]["pages"] == 13 and back["done"][0]["source_kind"] == "rar", "rar round trip")
        else:
            _, err = pack(cbz, "--out", os.path.join(o, "a.cbr"), "--format", "cbr", fail=True)
            expect("rar" in err.lower() and not os.path.exists(os.path.join(o, "a.cbr")), "RAR without `rar` is refused, not faked")
            print("  (no `rar` program here: RAR writing refused as designed, not exercised)")

        fake = os.path.join(t, "really-a-zip.cbr")           # a zip under a .cbr name is read by its content
        shutil.copyfile(cbz, fake)
        back, _ = pack(fake, "--out", os.path.join(o, "from-fake.cbz"))
        expect(back["done"][0]["source_kind"] == "zip", "content sniffing")

        evil = os.path.join(t, "evil.zip")                    # member names that try to leave the folder
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../../escaped.png", raw[1])
            z.writestr("/abs/p2.png", raw[2])
            z.writestr("__MACOSX/._p1.png", b"junk")
        back, _ = pack(evil, "--out", os.path.join(o, "evil.cbz"))
        expect(back["done"][0]["pages"] == 2 and not os.path.exists(os.path.join(t, "escaped.png")) and not os.path.exists(os.path.join(os.path.dirname(t), "escaped.png")), "path traversal contained")

        broken = os.path.join(t, "broken")
        os.makedirs(broken)
        open(os.path.join(broken, "1.png"), "wb").write(raw[1])
        open(os.path.join(broken, "2.png"), "wb").write(raw[2][: len(raw[2]) // 2])
        for preset in ("original", "medium"):
            _, err = pack(broken, "--out", os.path.join(o, f"broken-{preset}.cbz"), "--preset", preset, fail=True)
            expect("2.png" in err and not os.path.exists(os.path.join(o, f"broken-{preset}.cbz")), f"a damaged page stops the archive ({preset}): {err[-200:]}")

        flat = os.path.join(t, "flat")                        # line art that is smaller as PNG than as JPEG
        os.makedirs(flat)
        for i in (1, 2):
            im = Image.new("L", (900, 1350), 255)
            ImageDraw.Draw(im).rectangle([100 * i, 200, 500, 900], outline=0, width=6)
            im.save(os.path.join(flat, f"{i}.png"), optimize=True)
        before = sum(os.path.getsize(os.path.join(flat, f)) for f in os.listdir(flat))
        pack(flat, "--out", os.path.join(o, "flat.cbz"), "--preset", "high", "--no-comicinfo")
        with zipfile.ZipFile(os.path.join(o, "flat.cbz")) as z:
            expect(sum(m.file_size for m in z.infolist()) <= before and len(z.namelist()) == 2, f"re-encoding never grows a page: {z.namelist()}")

        kn, _ = pack(src, "--out", os.path.join(o, "names.cbz"), "--keep-names", "--no-comicinfo")
        with zipfile.ZipFile(os.path.join(o, "names.cbz")) as z:
            expect(sorted(z.namelist(), key=natural) == [f"p{i}.png" for i in range(1, 14)], f"--keep-names: {z.namelist()}")
        r = subprocess.run([py, here, "info", cbz, src], capture_output=True, text=True)
        expect(r.returncode == 0 and "13 pages" in r.stdout and "folder" in r.stdout, f"info: {r.stdout} {r.stderr}")

        rec = os.path.join(t, "record.json")                  # what a reader app sees, the record, the mark, and verify
        json.dump({"review": {"pages": 13, "approved_by_a_person": 2}}, open(rec, "w"))
        lab = os.path.join(o, "labelled.cbz")
        r, _ = pack(src, "--out", lab, "--preset", "lossless", "--manga", "--translator", "machine translation (not reviewed by a person)",
                    "--language", "en", "--tags", "machine translated", "--count", "40", "--date", "2026-01-02", "--provenance", rec,
                    "--source-type", "compositeWithTrainedAlgorithmicMedia")
        with zipfile.ZipFile(lab) as z:
            ci = z.read("ComicInfo.xml").decode()
            order = [ci.index(f"<{k}>") for k in ("Title", "Series", "Number", "Count", "Volume", "Year", "Month", "Day", "Translator", "Tags", "PageCount", "LanguageISO", "Manga")]
            expect(order == sorted(order) and "<Manga>YesAndRightToLeft</Manga>" in ci and "<Summary>" not in ci and "<Web>" not in ci, f"ComicInfo tags, in schema order, unset ones left out: {ci}")
            expect(json.loads(z.read("provenance.json"))["review"]["pages"] == 13, "the provenance record is in the archive")
            expect(all(source_type(Image.open(io.BytesIO(z.read(n)))) == "compositeWithTrainedAlgorithmicMedia" for n in z.namelist() if n.endswith(".webp")), "every page carries the source type")
        expect(r["done"][0]["marked"] == 13, f"marked pages counted: {r['done'][0]['marked']}")

        def verify(*args):
            return subprocess.run([py, here, "verify"] + list(args), capture_output=True, text=True)
        v = verify(lab, "--pages", src, "--preset", "lossless")
        expect(v.returncode == 0 and "every pixel equal" in v.stdout, f"verify, lossless: {v.stdout} {v.stderr}")
        v = verify(os.path.join(o, "medium.cbz"), "--pages", src, "--preset", "medium")
        expect(v.returncode == 0 and "within tolerance" in v.stdout, f"verify, lossy within its tolerance: {v.stdout} {v.stderr}")
        v = verify(os.path.join(o, "medium.cbz"), "--pages", src)
        expect(v.returncode == 1 and "--preset" in v.stderr, f"verify is exact unless told the archive is lossy: {v.stderr}")
        stale = os.path.join(t, "stale")
        shutil.copytree(src, stale)
        im = Image.open(os.path.join(stale, "p7.png"))
        ImageDraw.Draw(im).rectangle([300, 300, 360, 330], fill=(0, 0, 0))
        im.save(os.path.join(stale, "p7.png"))
        for arch, extra in ((lab, ["--preset", "lossless"]), (os.path.join(o, "medium.cbz"), ["--preset", "medium"])):
            v = verify(arch, "--pages", stale, *extra)
            expect(v.returncode == 1 and "p7.png" in v.stderr, f"verify names the page that changed: {v.stderr}")
        os.remove(os.path.join(stale, "p9.png"))
        v = verify(lab, "--pages", stale, "--preset", "lossless")
        expect(v.returncode == 1 and "13 pages" in v.stderr and "12" in v.stderr, f"verify counts the pages: {v.stderr}")
    print(f"selftest passed: {ok[0]} checks")


def main():
    p = argparse.ArgumentParser(prog="pack", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="build archives")
    m.add_argument("source", nargs="+")
    m.add_argument("--format", default="cbz", help="cbz zip cbt tar cb7 7z cbr rar (default cbz)")
    m.add_argument("--out")
    m.add_argument("--out-dir")
    m.add_argument("--suffix", help='added to each output name, e.g. " (small)"')
    m.add_argument("--preset", choices=list(PRESETS))
    m.add_argument("--target-mb", type=float)
    m.add_argument("--image", choices=["jpeg", "webp", "avif", "png"])
    m.add_argument("--quality", type=int)
    m.add_argument("--max-height", type=int)
    m.add_argument("--max-width", type=int)
    m.add_argument("--colors", type=int, help="PNG only: this many grey levels or colours (lossy)")
    m.add_argument("--gray", choices=["auto", "keep"], default="auto", help="auto: a page with no colour in it is stored grey")
    m.add_argument("--level", type=int, default=0, choices=range(10), metavar="0-9")
    m.add_argument("--keep-names", action="store_true")
    m.add_argument("--series")
    m.add_argument("--volume")
    m.add_argument("--number")
    m.add_argument("--title")
    m.add_argument("--manga", action="store_true", help="mark the archive right-to-left in ComicInfo.xml")
    m.add_argument("--translator", help='ComicInfo Translator, shown by readers beside each chapter, e.g. "machine translation (not reviewed by a person)"')
    m.add_argument("--language", help="ComicInfo LanguageISO of the lettered pages, e.g. en")
    m.add_argument("--tags", help="ComicInfo Tags, separated by commas")
    m.add_argument("--summary")
    m.add_argument("--count", type=int, help="ComicInfo Count: how many chapters (or volumes) the finished series has")
    m.add_argument("--web", help="ComicInfo Web: an address for the work")
    m.add_argument("--date", help="ComicInfo Year/Month/Day, as YYYY-MM-DD")
    m.add_argument("--notes")
    m.add_argument("--provenance", metavar="FILE", help="a JSON record of how the pages were made, stored as provenance.json")
    m.add_argument("--source-type", metavar="NAME", help="IPTC digital source type for each re-encoded page's XMP, e.g. compositeWithTrainedAlgorithmicMedia")
    m.add_argument("--no-comicinfo", action="store_true")
    m.add_argument("--jobs", type=int, default=4)
    m.add_argument("--force", action="store_true")
    m.add_argument("--json", action="store_true")
    m.set_defaults(fn=cmd_make)
    i = sub.add_parser("info", help="what is inside")
    i.add_argument("source", nargs="+")
    i.set_defaults(fn=cmd_info)
    v = sub.add_parser("verify", help="the archive holds exactly the finished pages", formatter_class=argparse.RawDescriptionHelpFormatter,
                       description="Decode ARCHIVE and the finished pages and compare them in order: count, size, pixels.\n"
                                   "Exit 0 when they match, 1 naming the first page that differs.",
                       epilog="example:  pack.py verify library/ch-012.cbz --pages out/ch-012 --preset lossless")
    v.add_argument("archive")
    v.add_argument("--pages", required=True, metavar="DIR", help="the finished pages the archive was made from (a folder, or another archive)")
    v.add_argument("--preset", choices=list(PRESETS), help="the preset the archive was made with: original and lossless must match in every pixel")
    v.add_argument("--tolerance", type=float, metavar="T", help=f"lossy archives: grey levels of 255 a block's average may differ by ({TOLERANCE} with a lossy --preset)")
    v.add_argument("--max-height", type=int, help="as given to `make`, when it resized the pages")
    v.add_argument("--max-width", type=int)
    v.add_argument("--jobs", type=int, default=4)
    v.add_argument("--json", action="store_true")
    v.set_defaults(fn=cmd_verify)
    s = sub.add_parser("selftest")
    s.set_defaults(fn=cmd_selftest)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
