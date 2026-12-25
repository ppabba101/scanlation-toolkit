"""A second reader from a different model family.

The letterer's own eye is the weak point: giant effects are filed as art, a split
effect's second part is taken for something else, and a second pass by the same model
repeats the same lapse. `secondread` shows the page to another model through the same
OpenAI-compatible gateway and asks only one thing: where is there lettering? Its list is
compared with the inventory, and anything it found that the inventory does not cover is
printed for a look. It is a prompt to look again, not an authority: boxes are rough and
it can be wrong.
"""
from __future__ import annotations

import hashlib
import subprocess
import time
import io
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re

import cv2
import numpy as np
from PIL import Image

from . import chat, way
from .common import die, load_rgb, write_json
from .view import ruler_view

PROMPT = """This is one page of a Japanese manga, shown with pixel rulers along the top and left edges (the numbers are page pixels). Find EVERY piece of Japanese lettering on it.

Three kinds:
- "dialogue": text in speech balloons, captions, loose lines of speech, small handwritten asides.
- "effect": sound effects and mimetic words drawn on the art. These are often huge and look like part of the drawing: bundles of blades, thick bars, hollow outlined shapes, loops, zigzags, rows of marks beside a moving limb or an impact. If a group of drawn shapes sits in open space and is not plainly part of a figure or object, it is probably an effect: list it. An effect drawn in several separate parts is listed once PER PART.
- "sign": lettering on objects in the scene: signs, screens, labels, title cards.

Reply with only a JSON list, one object per piece:
{"kind": "dialogue" | "effect" | "sign", "box": [x0, y0, x1, y1], "ja": "<your reading, or ? if you cannot read it>", "note": "<a few words: what it looks like, e.g. hollow, cut by the panel edge, second part of the effect above>"}
Boxes are in page pixels read off the rulers. Be complete rather than tidy: a piece listed that turns out to be art costs a look; a piece missed stays on the page in Japanese."""


def _overlap(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _mask_box(path: str):
    try:
        m = np.array(Image.open(path).convert("L")) > 127
    except Exception:  # noqa: BLE001
        return None
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    return [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)]


def _boxes(o, out, base="."):
    """Every place the inventory knows about: boxes, and regions recorded as mask files."""
    if isinstance(o, dict):
        b = o.get("box")
        if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b):
            out.append([float(v) for v in b])
        c = o.get("center")
        if isinstance(c, list) and len(c) == 2 and all(isinstance(v, (int, float)) for v in c):
            out.append([float(c[0]) - 6, float(c[1]) - 6, float(c[0]) + 6, float(c[1]) + 6])   # lettering placed by its centre
        r = o.get("rect")
        if isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) for v in r):
            out.append([float(v) for v in r])
        pl = o.get("poly")
        if isinstance(pl, list) and len(pl) >= 3 and all(isinstance(pt, list) and len(pt) == 2 for pt in pl):
            out.append([float(min(pt[0] for pt in pl)), float(min(pt[1] for pt in pl)), float(max(pt[0] for pt in pl)), float(max(pt[1] for pt in pl))])
        for key in ("like", "mask"):
            v = o.get(key)
            if isinstance(v, str) and v.lower().endswith(".png"):
                mb = _mask_box(v if os.path.isabs(v) else os.path.join(base, v))
                if mb:
                    out.append(mb)
        for v in o.values():
            _boxes(v, out, base)
    elif isinstance(o, list):
        for v in o:
            _boxes(v, out, base)


def kept_beside(image: str) -> str | None:
    """Where the answers about a page's finished picture are kept (its work folder), or None when it has none. An agent runs
    all checks again after each mend, five to seven times a group, and most of the page is the same picture as before."""
    d = os.path.join(os.path.dirname(os.path.abspath(image)), "work")
    on = os.environ.get("MT_KEEP_ANSWERS") == "1" or os.path.exists(os.path.join(os.path.dirname(os.path.dirname(d)), "keep-answers"))      # a file in the group's folder turns it on; on trial since 2026-12-23
    return os.path.join(d, "asked") if on and os.path.isdir(d) and os.environ.get("MT_ASK_AGAIN") != "1" else None


def _ahead_file(jpeg: bytes, model: str, page_dir: str) -> str:
    return os.path.join(page_dir, "work", "ahead-" + hashlib.md5(jpeg + f"{way.asks_for_text(PROMPT)}|{model}".encode()).hexdigest()[:16] + ".json")


def _readings(text: str) -> list:
    """What an answer says stands on the page, from its text alone."""
    return re.findall(r'"(?:ja|' + way.FIELD + r')"\s*:\s*"((?:[^"\\]|\\.)*)"', text)


def _ask_page(a, jpeg: bytes) -> dict:
    """One look at a page. An answer in Japanese about a page in another language is asked for once more."""
    prompt = way.asks_for_text(PROMPT)
    reply = chat.ask(a.model, prompt, jpeg, a.timeout, "secondread")[0]
    if way.translated(_readings(chat.text_of(reply))):
        again = f"\nAn earlier answer gave this page's text in Japanese translation. The page is in {way.language()}: copy what stands on it."
        reply = chat.ask(a.model, prompt + again, jpeg, a.timeout, "secondread")[0]
    return reply


def _read_page(a, jpeg: bytes) -> dict:
    """The reader's answer for this page: the one asked for ahead of time if there is one (waited for while it is on
    its way), else asked now. An answer made ahead is used once: asking again about the same page is a new look."""
    f = _ahead_file(jpeg, a.model, os.path.dirname(os.path.abspath(a.image)))
    end = time.time() + a.timeout
    while os.path.exists(f + ".going") and time.time() - os.path.getmtime(f + ".going") < a.timeout + 30 and time.time() < end:
        time.sleep(0.5)
    if os.path.exists(f):
        try:
            reply = json.load(open(f))
            os.replace(f, f + ".used")
            return reply
        except (OSError, ValueError):
            pass
    keep = kept_beside(a.image) if os.path.basename(a.image) != "source.png" else None       # the finished page: the same picture is not read twice
    k = os.path.join(keep, "page-" + os.path.basename(f)) if keep else None
    if k and os.path.exists(k):
        try:
            return json.load(open(k))
        except (OSError, ValueError):
            pass
    reply = _ask_page(a, jpeg)
    if k and re.search(r"\[.*\]", chat.text_of(reply), re.S):
        try:
            os.makedirs(keep, exist_ok=True)
            with open(k + ".new", "w") as out:
                json.dump(reply, out)
            os.replace(k + ".new", k)
        except OSError:
            pass
    return reply


def _others_ahead(a) -> None:
    """An agent with several pages asks for them one after the other and waits each time (10-50 s a page, minutes on a
    slow line). So the first page asked for starts the reads of its sister folders too, each in a process of its own.
    Off with MT_READ_AHEAD=0."""
    here = os.path.dirname(os.path.abspath(a.image))
    if os.environ.get("MT_READ_AHEAD") == "0" or os.path.basename(a.image) != "source.png":
        return
    up = os.path.dirname(here)
    for name in sorted(os.listdir(up)):
        d = os.path.join(up, name)
        if d == here or not (os.path.exists(d + "/mt") and os.path.exists(d + "/source.png") and os.path.isdir(d + "/work")):
            continue
        if os.path.exists(d + "/work/secondread.json") or any(x.startswith("ahead-") for x in os.listdir(d + "/work")):
            continue
        subprocess.Popen(["./mt", "secondread", "source.png", "--out", "work/unused.json", "--ahead", "--model", a.model, "--scale", str(a.scale), "--timeout", str(a.timeout)],
                         cwd=d, env=dict(os.environ, MT_READ_AHEAD="0"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _ahead(a, jpeg: bytes) -> None:
    f = _ahead_file(jpeg, a.model, os.path.dirname(os.path.abspath(a.image)))
    try:
        os.close(os.open(f + ".going", os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        return
    try:
        reply = _ask_page(a, jpeg)
        with open(f + ".new", "w") as out:
            json.dump(reply, out)
        os.replace(f + ".new", f)
    except chat.ChatError:
        pass                                                # the page's own command asks again
    finally:
        os.remove(f + ".going")


def cmd_secondread(a) -> None:
    img = load_rgb(a.image)
    h, w = img.shape[:2]
    view = ruler_view(img, 0, 0, a.scale, 100, False)
    buf = io.BytesIO()
    view.convert("RGB").save(buf, "JPEG", quality=90)
    if getattr(a, "ahead", False):
        return _ahead(a, buf.getvalue())
    _others_ahead(a)
    try:
        reply = _read_page(a, buf.getvalue())
    except chat.ChatError as e:
        die(f"second reader call failed ({a.model}): {e}")
    text = chat.text_of(reply)
    m = re.search(r"\[.*\]", text, re.S)
    raw = None
    if m:
        try:
            raw = json.loads(m.group(0))
        except json.JSONDecodeError:
            raw = None
    if raw is None:
        # one malformed entry must not lose the rest: take the objects one at a time
        raw = []
        for om in re.finditer(r"\{[^{}]*\}", text, re.S):
            try:
                raw.append(json.loads(om.group(0)))
            except json.JSONDecodeError:
                continue
        if not raw:
            die("the second reader did not return a usable JSON list:\n" + text[:400])
    pieces = []
    for p in map(way.as_kept, raw):
        b = p.get("box") if isinstance(p, dict) else None
        if not (isinstance(b, list) and len(b) == 4):
            continue
        try:
            x0, y0, x1, y1 = (float(v) for v in b)
        except (TypeError, ValueError):
            continue
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        p["box"] = [int(max(0, min(w, round(x0)))), int(max(0, min(h, round(y0)))), int(max(0, min(w, round(x1)))), int(max(0, min(h, round(y1))))]
        if p["box"][2] - p["box"][0] >= 3 and p["box"][3] - p["box"][1] >= 3:
            pieces.append(p)
    write_json({"model": a.model, "pieces": pieces}, a.out)
    kinds = {}
    for p in pieces:
        kinds[p.get("kind", "?")] = kinds.get(p.get("kind", "?"), 0) + 1
    print(f"second reader ({a.model}): {len(pieces)} piece(s) of lettering: {kinds} -> {a.out}")
    if not a.inventory:
        for p in pieces:
            print(f"  {p.get('kind', '?'):<8} {p['box']}  {p.get('ja', '?')}  {p.get('note', '')}")
        return
    known: list = []
    for path in a.inventory:
        _boxes(json.load(open(path)), known, os.path.dirname(os.path.abspath(path)))
    missing = [p for p in pieces if not any(_overlap(p["box"], k) >= a.min_overlap for k in known)]
    print(f"compared with {len(known)} box(es) in the inventory: {len(pieces) - len(missing)} covered, {len(missing)} NOT in the inventory")
    for p in missing:
        print(f"  LOOK AT {p['box']}: the second reader sees {p.get('kind', 'lettering')} here ({p.get('ja', '?')}; {p.get('note', '')}). "
              f"Crop it at 3x; if it is lettering, add it.")
    if not missing:
        print("  nothing the second reader found is missing from the inventory (it can still be wrong: this is one more look, not proof)")


# ---------------------------------------------------------------------------------------------
# What a person is asked about afterwards. The agent is told to settle every box the second reader reports, and
# nothing checked that it did: the two files stayed in the page folder and reached no one.

FINAL_READS = ("secondread-final.json", "final.read.json")       # the names the briefs give the read of a finished page
_CJK = re.compile("[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff9f]")


def _saved_pieces(path: str) -> tuple:
    """(model, pieces with a usable box) from a file `secondread` wrote; nothing from a file that is not one."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return "", []
    if not isinstance(data, dict) or not isinstance(data.get("pieces"), list):
        return "", []
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)    # noqa: E731
    ok = [p for p in data["pieces"] if isinstance(p, dict) and isinstance(p.get("box"), list) and len(p["box"]) == 4
          and all(num(v) for v in p["box"]) and p["box"][2] > p["box"][0] and p["box"][3] > p["box"][1]]
    return " ".join(str(data.get("model") or "").split())[:40], ok


def review_flags(page_dir: str, regions: dict, min_overlap: float = 0.15) -> list:
    """What `review.py index` files as proposed notes from the second reader's two files in a page folder.

    work/secondread.json is its list for the SOURCE page: a piece that neither the inventory nor any region covers
    (the test `secondread --inventory` prints as LOOK AT, repeated on the inventory as it is now) may be lettering
    that was never translated. work/secondread-final.json is its list for the FINISHED page: every piece that is
    not plainly English is lettering it still sees in Japanese. Each is a question with the reader's rough box,
    never a change: the reader takes art for lettering, and a sign may have been kept on purpose."""
    flat = lambda v, n: " ".join(str(v or "").split())[:n]                     # noqa: E731
    flags, left = [], []

    def flag(p, model, say):
        seen = ", ".join(x for x in (flat(p.get("ja"), 40), flat(p.get("note"), 80)) if x and x != "?")
        box = [int(round(v)) for v in p["box"]]
        flags.append({"kind": "japanese-left", "by": "secondread", "box": box, "each_box": True,
                      "say": f"a second reader{' (' + model + ')' if model else ''} {say}" + (f": {seen}" if seen else "")})

    for name in FINAL_READS:
        model, pieces = _saved_pieces(os.path.join(page_dir, "work", name))
        for p in pieces:
            ja = str(p.get("ja") or "")
            if re.search("[A-Za-z]", ja) and not _CJK.search(ja):             # it read English: that is the new lettering
                continue
            left.append(p["box"])
            flag(p, model, "still sees lettering that is not English here on the finished page (a sign kept on purpose may stay)")
    model, pieces = _saved_pieces(os.path.join(page_dir, "work", "secondread.json"))
    if pieces:
        known = [r["box"] for r in regions.values() if r.get("box")]
        known += [b for r in regions.values() for b in r.get("parts") or []]
        try:
            with open(os.path.join(page_dir, "inventory.json")) as f:
                _boxes(json.load(f), known, page_dir)
        except (OSError, ValueError):
            pass
        for p in pieces:
            if any(_overlap(p["box"], k) >= min_overlap for k in known + left):   # listed, or already asked about above
                continue
            flag(p, model, f"saw {flat(p.get('kind'), 12) or 'lettering'} here on the source page that the inventory does not list "
                           "(lettering never translated, or art it took for lettering)")
    return flags


# ---------------------------------------------------------------------------------------------
# readback: does a finished English effect read in English order?
#
# The failure this catches: a two-part effect that runs from upper right down to lower left in the source is
# lettered along that same path, and its STOMP reads OTS over OMP. Every check passed: the size
# and fill matched (`sfxstyle`), no Japanese was left (`secondread`), and the agent had asked for
# exactly that order. Asking a model "what does this say?" does not catch it either: shown the
# crop, the second reader followed the slant and answered STOMP. So the model is asked only for
# what it can see, each drawn letter and the box around it, and the ORDER is judged here, by
# position, the way an English reader's eye takes it.

READBACK_PROMPT = """This crop of a translated comic page, shown with pixel rulers along the top and left edges, contains ONE hand-drawn English sound effect or shout (large drawn letters on the artwork). Ignore typeset dialogue in speech balloons and any Japanese.
List every drawn letter or mark of it separately, with the box that encloses that one letter, read off the rulers.
Reply with only a JSON list: [{"ch": "<one character, or ? if unreadable>", "box": [x0, y0, x1, y1]}, ...]"""


def _letters_only(s: str) -> str:
    return re.sub(r"[^A-Z?]", "", str(s).upper())


def _squeeze(s: str) -> str:
    """Runs of one letter count once: a drawn-out WAAAH is not miscounted into a flag."""
    return re.sub(r"(.)\1+", r"\1", s)


def reading_orders(letters: list) -> dict:
    """The two ways an English reader takes drawn letters, from their boxes alone.

    "rows": letters that share a level (their heights overlap by half the shorter one) are one
    row, read left to right; rows are read top to bottom. That is a line, several lines, a
    column, and a staircase with one letter on each step.
    "across": plain left to right, whatever the height. That is a single line on a steep slant,
    rising or falling, which the row rule would cut into steps.
    """
    items = []
    for l in letters:
        b = l.get("box") if isinstance(l, dict) else None
        ch = str(l.get("ch", "?"))[:1] if isinstance(l, dict) else "?"
        try:
            x0, y0, x1, y1 = (float(v) for v in b)
        except (TypeError, ValueError):
            continue
        x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
        if x1 - x0 >= 1 and y1 - y0 >= 1 and ch.strip():
            items.append((ch.upper(), (x0, y0, x1, y1)))
    cx = lambda b: (b[0] + b[2]) / 2
    rows: list = []
    for ch, b in sorted(items, key=lambda t: (t[1][1] + t[1][3]) / 2):
        for r in rows:
            if any(min(o[3], b[3]) - max(o[1], b[1]) >= 0.5 * min(o[3] - o[1], b[3] - b[1]) for _, o in r):
                r.append((ch, b)); break
        else:
            rows.append([(ch, b)])
    row_text = ["".join(c for c, _ in sorted(r, key=lambda t: cx(t[1]))) for r in rows]
    return {"rows": row_text, "across": "".join(c for c, _ in sorted(items, key=lambda t: cx(t[1])))}


def in_lines(word: str, letters: list) -> bool:
    """Several words on slanted lines, one under the other (the name of an attack across a picture). The lines overlap in height from end to end, so
    `reading_orders` runs them together. True when the letters, as they were listed, spell the words and an eye going over the page would meet them so:
    every word runs left to right along a straight line no steeper than 45 degrees, and each lies under the one before it, or after it on the same line."""
    words = [w for w in (_letters_only(x) for x in str(word).split()) if w]
    got = []
    for l in letters:
        c = _letters_only(l.get("ch", "")) if isinstance(l, dict) else ""
        try:
            x0, y0, x1, y1 = (float(v) for v in l["box"])
        except (TypeError, ValueError, KeyError):
            continue
        if c:
            got.append((c[0], (x0 + x1) / 2, (y0 + y1) / 2, abs(y1 - y0)))
    if len(words) < 2 or max(map(len, words)) < 3 or "".join(c for c, *_ in got) != "".join(words):
        return False
    lines, k = [], 0
    for w in words:
        part, k = got[k:k + len(w)], k + len(w)
        x, y, h = (np.array([p[i] for p in part]) for i in (1, 2, 3))
        if len(part) > 1 and (np.diff(x) <= 0).any():
            return False
        lines.append((x, y, float(np.median(h))))
    long = max(lines, key=lambda l: len(l[0]))
    slope = float(np.polyfit(long[0], long[1], 1)[0])                  # all lines of one lettering slant alike; a short word alone says little
    if abs(slope) > 1:
        return False
    level = [y - slope * x for x, y, _ in lines]
    if any(np.ptp(v) > 0.7 * h for v, (_, _, h) in zip(level, lines)):
        return False
    for (va, (xa, _, ha)), (vb, (xb, _, hb)) in zip(zip(level, lines), zip(level[1:], lines[1:])):
        down = float(np.mean(vb) - np.mean(va))
        if not (down >= 0.5 * min(ha, hb) or (abs(down) < 0.5 * min(ha, hb) and xb[0] > xa[-1])):
            return False
    return True


def judge_reading(word: str, letters: list) -> dict:
    """OK / OUT OF ORDER / LETTERS DIFFER / NOT READ for one effect. Marks and spaces are not compared."""
    want = _letters_only(word)
    o = reading_orders(letters)
    by_rows = _letters_only("".join(o["rows"]))
    across = _letters_only(o["across"])
    out = {"word": word, "rows": o["rows"], "across": o["across"]}
    if not by_rows:
        return {**out, "verdict": "NOT READ"}
    def same(got: str) -> bool:
        # The word is there in reading order. Letters before or after it are a neighbour's: an effect drawn
        # several times side by side puts the next one's first or last letter into this one's crop, and on the
        # effects it was first tried on that alone made a third of the flags (PSTOMP, STOMP?, MURMURM, RMURMUR).
        return bool(want) and _squeeze(want) in _squeeze(got)
    if same(by_rows) or same(across) or in_lines(word, letters):
        return {**out, "verdict": "OK"}
    if sorted(by_rows) == sorted(want):                   # exactly its letters, met in another order
        return {**out, "verdict": "OUT OF ORDER"}
    return {**out, "verdict": "LETTERS DIFFER"}


def _effects(o, out: list) -> None:
    """(id, English, box) of every effect an inventory lists: under a key naming effects ("effects", "sfx"), or in
    any list (e.g. "items", "regions") as an entry whose kind names one."""
    def take(e) -> None:
        w = next((e[n] for n in ("text", "en", "english") if isinstance(e.get(n), str) and e[n].strip()), None)
        b = e.get("box")
        if w and isinstance(b, list) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b):
            out.append((str(e.get("id", f"effect{len(out) + 1}")), w, [float(x) for x in b]))

    def is_effect(e) -> bool:
        kind = " ".join(str(e.get(k, "")) for k in ("kind", "type", "category")).lower()
        return any(s in kind for s in ("effect", "sfx", "sound"))

    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, list) and ("effect" in k.lower() or "sfx" in k.lower()):
                for e in v:
                    if isinstance(e, dict):
                        take(e)
            elif isinstance(v, (dict, list)):
                _effects(v, out)
    elif isinstance(o, list):
        for v in o:
            if isinstance(v, dict) and is_effect(v):
                take(v)
            else:
                _effects(v, out)


def _ask(model: str, prompt: str, view: Image.Image, timeout: int, kind: str, keep: str | None = None) -> str:
    """`keep`: a folder of answers. The same question about exactly the same picture is not asked twice: after a small mend
    an agent runs a whole check again, and eight of its ten spots have not changed."""
    buf = io.BytesIO()
    view.convert("RGB").save(buf, "JPEG", quality=90)
    f = os.path.join(keep, hashlib.md5(buf.getvalue() + f"{prompt}|{model}".encode()).hexdigest()[:20] + ".txt") if keep else None
    if f and os.path.exists(f):
        with open(f, encoding="utf-8") as fh:
            return fh.read()
    reply, _ = chat.ask(model, prompt, buf.getvalue(), timeout, kind, max_tokens=3000)
    text = chat.text_of(reply)
    if f and re.search(r"[\[{].*[\]}]", text, re.S):      # only an answer that can be read is worth keeping
        try:
            os.makedirs(keep, exist_ok=True)
            with open(f + ".new", "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(f + ".new", f)
        except OSError:
            pass
    return text


READERS = max(1, int(os.environ.get("MT_READERS", "6")))         # questions of one command in the air at the same time


def last_letter_tail(letters) -> float:
    """How many times longer the LAST letter is than the longest of the others, when it is over 1.6; else 0. A last
    letter that long is one with the source's long stroke hanging from it (an R of 393 px after letters of 100-130)."""
    b = [x.get("box") for x in letters or [] if isinstance(x, dict) and str(x.get("ch", "")).isalpha()
         and isinstance(x.get("box"), list) and len(x["box"]) == 4]
    if len(b) < 3:
        return 0.0
    m = [max(abs(v[2] - v[0]), abs(v[3] - v[1])) for v in b]
    r = m[-1] / max(1.0, max(m[:-1]))
    return round(float(r), 1) if r > 1.6 else 0.0


LEFTOVER_PROMPT = """Each numbered row shows the same spot of a manga page twice: LEFT the Japanese original, RIGHT the finished English page. The Japanese lettering (sound effects, signs) on the left should be completely gone on the right, with the artwork restored and English lettering in its place.
For each row, compare stroke by stroke. Is any piece of the Japanese lettering still there on the right: a stroke tip, half an outline, a hook, a dot, a long tail? Look at the same position in both halves, at the ends of long strokes and beside the English letters. Lines that belong to the drawing (faces, clothes, buildings, panel borders, balloons, screentone) are not leftovers, and neither is the English lettering or its outline. A last English letter that ends in a tapering point is the chosen style, not a leftover; it counts only when a bare spike with no letter in it hangs on for longer than the letter itself. Pieces cut off by the edge of the picture belong to other lettering: ignore them.
Also report DAMAGED ART the same way (leftover true, and start "what" with "damage:"): where the Japanese used to be, the drawing on the right is smeared, blurred, dirty grey, wiped to blank white although the left shows tone, lines or an object there, or has shapes the artist did not draw. English lettering covering art is not damage, and nor is plain white where the left is plain white around the strokes.
Give each leftover a size. "clear": a reader holding the page at normal size would notice it (a hook, part of a character, a dangling line, a dirty smudge). "speck": only visible because this view is enlarged (a dot, a faint pixel trace).
Answer with JSON only: [{"row":1,"leftover":true or false,"size":"clear" or "speck","what":"few words","where":"position in the right half"}]"""


CONFIRM_PROMPT = """LEFT: a spot on a Japanese manga page. RIGHT: the same spot on the finished English page, where the Japanese lettering was erased, the drawing repaired and English lettering added. A first reader claimed a fault: "{what}" ({where}). First readers are wrong about half the time.
Judge what is really there. Answer JSON only: {{"kind": one of
"leftover" (a piece of the erased Japanese stroke is still there, and it matches a stroke at the same position on the left),
"damage" (a dirty patch, a blur, or art wiped to blank where the left shows tone, lines or an object),
"spike" (the last English letter trails a bare spike at least one and a half times as long as the whole letter is high, or a whole Japanese bar still stands beside or below the English; letters that fill the stroke and end in a point are fine),
"kept" (Japanese lettering that was not touched at all),
"art" (part of the drawing, or of the English letters, including a last letter that merely ends in a point),
"none" (nothing there),
"noticeable": true or false (would a reader see it at normal page size, without looking for it),
"why": "few words"}}"""


def lettering_words(o) -> list:
    """(id, English, box) of every sound effect and sign of an inventory: what may reach into a neighbour's picture."""
    out: list = []
    def walk(v) -> None:
        for e in v if isinstance(v, list) else v.values() if isinstance(v, dict) else []:
            if isinstance(e, dict):
                t = e.get("en") or e.get("english") or e.get("text")
                if isinstance(t, str) and t.strip():
                    words[str(e.get("id"))] = " ".join(t.split())
            if isinstance(e, (dict, list)):
                walk(e)
    words: dict = {}
    walk(o); boxes: list = []; lettering_boxes(o, boxes)
    for i, b in boxes:
        if i in words:
            out.append((i, words[i], b))
    return out


def _own(i, b, words) -> str:
    """The English that belongs at one spot. Until 2026-12-24 the reader was not told: a hold dash that is part of DUM– was taken for a Korean bar left
    standing, seven times in one chapter, and the agents redrew sound dashes."""
    return next((t for n, t, w in words or [] if n == i and list(w) == list(b)), "")


MARKS = ("A dash, a wave, dots or an exclamation mark in that English is part of it, drawn anew where the original had one: such a mark is not a leftover, "
         "once. A second one beside it is, and so is any other stroke of the original.")


def _neighbours(x: dict, words, m: int) -> str:
    """The confirming reader sees one spot. On one page the strokes of a page-wide YOU CAN DO IT beside four small CHEERs
    were called blotchy damage four times: it had no way to know that they were lettering too."""
    x0, y0, x1, y1 = x["box"]
    near = [t for i, t, b in words or [] if i != x.get("id") and b[0] < x1 + m and b[2] > x0 - m and b[1] < y1 + m and b[3] > y0 - m]
    if not near:
        return ""
    return ("\nOther lettering of this page reaches into the picture and was translated as well: " + ", ".join(json.dumps(t, ensure_ascii=False) for t in near[:6])
            + ". On the right, strokes that belong to those English words (often only a part of a letter, in whatever texture the artist's lettering had) are correct, and on the left so are the Japanese strokes they replaced. "
              "Everything else is judged as before: a Japanese stroke still standing, or art smeared or wiped round it, is a fault.")


def confirm_leftover(model: str, src: np.ndarray, fin: np.ndarray, x: dict, timeout: int, words=None) -> dict:
    """A second, closer look at one claim. A claim it does not uphold becomes a "speck" and is not put to the agent."""
    x0, y0, x1, y1 = x["box"]
    m = int(max(40, 0.15 * max(x1 - x0, y1 - y0)))
    two = [v[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m] for v in (src, fin)]
    k = min(3.0, 900 / two[0].shape[1], 1100 / two[0].shape[0])
    two = [cv2.resize(v, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC) for v in two]
    view = np.hstack([two[0], np.full((two[0].shape[0], 16, 3), (255, 0, 0), np.uint8), two[1]])
    try:
        own = _own(x.get("id"), x["box"], words)
        own = f"\nThe English that belongs at this spot: {json.dumps(own, ensure_ascii=False)}. {MARKS}" if own else ""
        text = _ask(model, CONFIRM_PROMPT.format(what=x["what"], where=x["where"]) + own + _neighbours(x, words, m), Image.fromarray(view), timeout, "leftover-confirm")
        a = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
        real = a.get("kind") in ("leftover", "damage", "spike") and a.get("noticeable") is True
        return {**x, "size": "clear" if real else "speck", "kind": str(a.get("kind", ""))[:12], "why": str(a.get("why", ""))[:160]}
    except Exception as e:  # noqa: BLE001                  # not confirmed is not cleared: the claim stands
        return {**x, "confirm_error": str(e)[:120]}


def lettering_boxes(o, out: list) -> None:
    """(id, box) of every sound effect and sign an inventory lists with a box on the source page."""
    if isinstance(o, list):                                  # an inventory written as a plain list is as good as one with sections; until
        o = {"items": o}                                     # 2026-12-22 it gave no box at all and the leftover check looked at nothing, silently
    if isinstance(o, dict):
        for k, v in o.items():
            named = any(n in k.lower() for n in ("effect", "sfx", "sign"))
            for e in v if isinstance(v, list) else []:
                if not isinstance(e, dict):
                    continue
                kind = " ".join(str(e.get(n, "")) for n in ("kind", "type", "category")).lower()
                b = e.get("box")
                if (named or any(n in kind for n in ("effect", "sfx", "sound", "sign"))) and isinstance(b, list) and len(b) == 4 \
                        and all(isinstance(x, (int, float)) for x in b) and b[2] > b[0] and b[3] > b[1]:
                    out.append((str(e.get("id", f"item{len(out) + 1}")), [int(x) for x in b]))
            if isinstance(v, dict):
                lettering_boxes(v, out)


def leftover_sheet(src: np.ndarray, fin: np.ndarray, boxes: list) -> np.ndarray:
    """One numbered row per box: the source and the finished page at the same spot, side by side."""
    rows = []
    for i, (x0, y0, x1, y1) in enumerate(boxes, 1):
        m = int(max(30, 0.15 * max(x1 - x0, y1 - y0)))
        two = [v[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m] for v in (src, fin)]
        k = min(3.0, 700 / two[0].shape[1], 620 / two[0].shape[0])
        two = [cv2.resize(v, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC) for v in two]
        row = np.full((two[0].shape[0] + 34, 1430, 3), 255, np.uint8)
        cv2.putText(row, f"ROW {i}", (6, 26), 0, 0.9, (255, 0, 0), 2)
        row[34:, :two[0].shape[1]] = two[0]
        row[34:, 715:715 + two[1].shape[1]] = two[1]
        rows.append(row)
    return np.vstack(rows)


def find_leftovers(model: str, src: np.ndarray, fin: np.ndarray, items: list, timeout: int, words=None, keep: str | None = None) -> list:
    """Pieces of the Japanese still standing, by the reader's eye: [{"id", "box", "what", "where"}]; an "error" entry
    where it could not be asked. The pixel check cannot tell a stroke the mask missed from the art beside it."""
    out = []
    # Lettering that was never touched (a shop sign, print on a page someone holds) was left on purpose or not begun; either
    # way it is no leftover stroke. 77 flags of this kind drowned the real ones on 2026-12-22.
    todo = []
    for i, (x0, y0, x1, y1) in items:
        a, b = (v[max(0, y0):y1, max(0, x0):x1].astype(np.int16) for v in (src, fin))
        if a.size and float((np.abs(a - b).max(2) > 40).mean()) < 0.01:
            out.append({"id": i, "box": [x0, y0, x1, y1], "size": "untouched", "what": "exactly as in the source", "where": ""})
        else:
            todo.append((i, [x0, y0, x1, y1]))
    # What was already judged and looks exactly the same now is not asked again (see _ask): only what changed since, or is new.
    def name(i, b) -> str:
        m = int(max(40, 0.15 * max(b[2] - b[0], b[3] - b[1])))
        h = hashlib.md5(f"{LEFTOVER_PROMPT}|{CONFIRM_PROMPT}|{MARKS}|{_own(i, b, words)}|{model}|{b}".encode())
        for v in (src, fin):
            h.update(np.ascontiguousarray(v[max(0, b[1] - m):b[3] + m, max(0, b[0] - m):b[2] + m]).tobytes())
        return os.path.join(keep, "left-" + h.hexdigest()[:20] + ".json")
    items = []
    for i, b in todo:
        try:
            with open(name(i, b)) as fh:                         # keep=None: no folder, so nothing is found
                out += [{"id": i, "box": b, **x} for x in json.load(fh)]
        except (OSError, ValueError, TypeError):
            items.append((i, b))

    def ask(part: list) -> list:
        got = []
        try:
            own = [f"row {n}: {json.dumps(t, ensure_ascii=False)}" for n, (i, b) in enumerate(part, 1) if (t := _own(i, b, words))]
            own = f"\nThe English that belongs in each row: {'; '.join(own)}. {MARKS}" if own else ""
            text = _ask(model, LEFTOVER_PROMPT + own, Image.fromarray(leftover_sheet(src, fin, [b for _, b in part])), timeout, "leftover")
            m = re.search(r"\[.*\]", text, re.S)
            for r in json.loads(m.group(0)) if m else []:
                n = r.get("row") if isinstance(r, dict) else None
                if isinstance(n, int) and 1 <= n <= len(part) and r.get("leftover") is True:
                    got.append({"id": part[n - 1][0], "box": part[n - 1][1], "what": str(r.get("what", ""))[:120], "where": str(r.get("where", ""))[:160],
                                "size": "speck" if str(r.get("size", "")).lower() == "speck" else "clear"})
        except Exception as e:  # noqa: BLE001
            return [{"id": ",".join(i for i, _ in part), "error": str(e)[:160]}]
        with ThreadPoolExecutor(max(1, len(got))) as ex:      # each claim is looked at again as soon as its sheet is back
            got = list(ex.map(lambda x: confirm_leftover(model, src, fin, x, timeout, words) if x["size"] == "clear" else x, got))
        for i, b in part if keep else []:
            mine = [x for x in got if x["id"] == i and x["box"] == b]
            if not any("confirm_error" in x for x in mine):
                try:
                    os.makedirs(keep, exist_ok=True)
                    with open(name(i, b) + ".new", "w") as fh:
                        json.dump([{k: v for k, v in x.items() if k not in ("id", "box")} for x in mine], fh, ensure_ascii=False)
                    os.replace(name(i, b) + ".new", name(i, b))
                except OSError:
                    pass
        return got
    with ThreadPoolExecutor(READERS) as ex:
        return out + [x for part in ex.map(ask, [items[at:at + 4] for at in range(0, len(items), 4)]) for x in part]


def _source_beside(image: str) -> str:
    d = os.path.dirname(os.path.abspath(image))
    return next((p for p in (os.path.join(d, "source.png"), os.path.join(os.path.dirname(d), "source.png")) if os.path.exists(p)), "")


def cmd_readback(a) -> None:
    img = load_rgb(a.image)
    h, w = img.shape[:2]
    todo: list = []
    for path in a.inventory or []:
        _effects(json.load(open(path)), todo)
    for spec in a.effect or []:
        try:
            word, box = spec.rsplit("@", 1)
            todo.append((word, word, [float(v) for v in box.split(",")]))
            assert len(todo[-1][2]) == 4
        except Exception:  # noqa: BLE001
            die(f'--effect takes "WORD@x0,y0,x1,y1", not {spec!r}')
    todo = [t for t in todo if _letters_only(t[1])]
    if not todo:
        listed = sum(str(json.load(open(p))).count("'box'") for p in a.inventory or [])
        if listed:
            print(f"readback: UNCHECKED. The inventory lists {listed} box(es), but no effect among them has its English word under \"en\": add it and run this again")
        write_json({"model": a.model, "effects": [], "flags": 0}, a.out)
        print("readback: no English effect with letters to read back")
        return
    results, flags, unsure, tails = [], 0, 0, 0
    keep = None if getattr(a, "again", False) or os.environ.get("MT_READ_KEEP") == "0" else os.path.join(os.path.dirname(os.path.abspath(a.out)), "readback.answers")
    down: list = []

    def crop_of(box) -> tuple:
        x0, y0, x1, y1 = box
        px, py = max(40.0, a.pad * (x1 - x0)), max(40.0, a.pad * (y1 - y0))     # the English may overhang the source's box a little
        return int(max(0, x0 - px)), int(max(0, y0 - py)), int(min(w, x1 + px)), int(min(h, y1 + py))

    def letters_of(box) -> tuple:
        cx0, cy0, cx1, cy1 = crop_of(box)
        if down:                                            # each further call would wait out its retries (30 s) for the same answer
            return None, down[0]
        scale = float(min(4.0, max(0.5, 1000.0 / max(cx1 - cx0, cy1 - cy0))))     # 4x, not 2x, for the small ones: at 2x a 35 px stacked CHEER was read as VROOM
        try:
            text = _ask(a.model, READBACK_PROMPT, ruler_view(img[cy0:cy1, cx0:cx1], 0, 0, scale, 100, False), a.timeout, "readback", keep)
            m = re.search(r"\[.*\]", text, re.S)
            return (json.loads(m.group(0)) if m else None), ""
        except Exception as e:  # noqa: BLE001
            why = str(e)[:200]
            if why.startswith("HTTP 503"):
                down.append("reader unavailable: " + why[:120])
            return None, why

    source = a.source or _source_beside(a.image)
    where: list = []
    for path in a.inventory or []:
        lettering_boxes(json.load(open(path)), where)
    src = load_rgb(source) if source and where else None
    todo = [t for t in todo if min(crop_of(t[2])[2] - crop_of(t[2])[0], crop_of(t[2])[3] - crop_of(t[2])[1]) >= 8]
    # Until 2026-12-22 these were asked one after the other: 20 effects took two to three minutes a round, the longest wait of a group.
    pool = ThreadPoolExecutor(READERS)
    asked = [pool.submit(letters_of, t[2]) for t in todo]
    strokes = (ThreadPoolExecutor(1).submit(find_leftovers, a.model, src, img, where, a.timeout,
                                            [t for p in a.inventory or [] for t in lettering_words(json.load(open(p)))], keep)
               if src is not None and src.shape == img.shape else None)
    for (eid, word, (x0, y0, x1, y1)), ans in zip(todo, asked):
        cx0, cy0, cx1, cy1 = crop_of((x0, y0, x1, y1))
        letters, why = ans.result()
        res = judge_reading(word, letters if isinstance(letters, list) else [])
        res.update(id=eid, box=[int(x0), int(y0), int(x1), int(y1)], crop=[cx0, cy0, cx1, cy1], letters=letters)
        if why:
            res["error"] = why
        res["tail"] = last_letter_tail(letters if isinstance(letters, list) else [])
        results.append(res)
        if res["tail"]:
            tails += 1
            print(f"  {eid} {word}: TAIL. Its last letter is {res['tail']:g} times as long as any other: the source's long stroke (ー) is most likely "
                  f"still hanging from it. Crop {res['crop']} at 2x beside the source. A stroke that follows the Japanese is a leftover, whoever "
                  f"drew it: re-prompt so the letters run the stroke's whole length, each a step smaller, the last ending in a short point; or leave the spike's polygon out and re-composite with --reuse.")
        v = res["verdict"]
        if v == "OK":
            print(f"  {eid} {word}: OK")
        elif v == "OUT OF ORDER":
            flags += 1
            print(f"  {eid} {word}: OUT OF ORDER. Its letters are all there, but by position an English reader meets them as "
                  f"{' / '.join(res['rows'])}. Crop {res['crop']} at 2x and read it as a stranger would; then re-prompt saying where the "
                  f"first letter sits (the left end, or the top) and that each later letter is to the right of or below the one before.")
        elif v == "LETTERS DIFFER":
            # Not a flag. It fires on small stacked effects (letters about 35 px) that read correctly by eye, and
            # a second run of the same page gives different letters again.
            unsure += 1
            print(f"  {eid} {word}: not confirmed. The reader sees {' / '.join(res['rows'])}; it misreads small letters and picks up "
                  f"lettering next to an effect. Spell this one back yourself from a 2x crop of {res['crop']}.")
        else:
            unsure += 1
            print(f"  {eid} {word}: not read ({why or 'the reader listed no letters'}). Spell it back yourself from a 2x crop.")
    left: list = []
    if results and not where:
        print("readback: LEFTOVERS UNCHECKED. No effect or sign in the inventory has a kind (\"sfx\", \"sign\") and a \"box\" [x0,y0,x1,y1] on the source page: add them and run this again")
    if strokes is not None and not down:
        left = strokes.result()
        for x in left:
            if x.get("size") == "speck":
                continue
            if x.get("size") == "untouched":
                print(f"  {x['id']}: still in Japanese, untouched. Right only if the brief says to leave it.")
                continue
            if x.get("error"):
                print(f"  {x['id']}: leftovers not checked ({x['error']})")
            else:
                print(f"  {x['id']}: LEFTOVER JAPANESE? {x['what']}: {x['where']}. Crop {x['box']} at 3x beside the source. If a piece of the "
                      f"original stroke is there, or the art is smeared or blank where the source has some, redo that patch: erase the original stroke (mt restore, with a mask that covers the whole stroke to its tip) and keep the English; if it is art, go on.")
    n_left = sum(1 for x in left if x.get("size") == "clear")
    write_json({"model": a.model, "effects": results, "flags": flags, "not_confirmed": unsure, "tails": tails, "leftovers": left, "looked_at": len(where)}, a.out)
    if down:
        print("  THE READER IS UNAVAILABLE (overloaded). Do not run readback again for this: spell each effect back yourself from a 2x crop and go on.")
    print(f"readback ({a.model}): {len(results)} effect(s), {flags} OUT OF ORDER, {tails} with a TAIL, {n_left} with LEFTOVER strokes, {unsure} not confirmed -> {a.out}  (evidence, not a verdict)")
