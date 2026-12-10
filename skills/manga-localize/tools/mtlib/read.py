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

import base64
import io
import json
import time
import os
import re
import urllib.error
import urllib.request

import numpy as np
from PIL import Image

from .common import die, load_rgb, write_json
from .model import endpoint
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


def cmd_secondread(a) -> None:
    img = load_rgb(a.image)
    h, w = img.shape[:2]
    view = ruler_view(img, 0, 0, a.scale, 100, False)
    buf = io.BytesIO()
    view.convert("RGB").save(buf, "JPEG", quality=90)
    base, key = endpoint()
    body = {"model": a.model, "max_tokens": 6000,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}]}]}
    # The gateway serves this model from more than one backend, and one of them refuses
    # "max_tokens" ("use max_completion_tokens instead") while the other takes it: the same
    # request failed in a second or passed, by turns. Send it one way, then the other, and
    # say what the server said if both fail.
    reply, why = None, ""
    for attempt in range(4):
        b = dict(body)
        if attempt % 2:
            b["max_completion_tokens"] = b.pop("max_tokens")
        req = urllib.request.Request(base + "/chat/completions", data=json.dumps(b).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=a.timeout) as r:
                reply = json.loads(r.read())
            try:                                        # one line per paid call, so a run's cost can be added up
                lp = os.environ.get("MT_USAGE_LOG") or os.path.join("work", "image-calls.jsonl")
                os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
                with open(lp, "a") as fh:
                    fh.write(json.dumps({"t": int(time.time()), "kind": "secondread", "model": a.model, "usage": reply.get("usage")}) + "\n")
            except Exception:  # noqa: BLE001
                pass
            break
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
            if e.code not in (400, 429, 500, 502, 503):
                break
            if e.code != 400 and attempt < 3:           # rate limit or a busy server: wait, do not hammer it
                time.sleep(5 * (attempt + 1))
        except Exception as e:  # noqa: BLE001
            why = str(e)
    if reply is None:
        die(f"second reader call failed ({a.model}): {why}")
    text = reply["choices"][0]["message"]["content"]
    if isinstance(text, list):
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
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
    for p in raw:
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
_CJK = re.compile("[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff01-\uff9f]")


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
    if same(by_rows) or same(across):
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


def _ask(model: str, prompt: str, view: Image.Image, timeout: int, kind: str) -> str:
    buf = io.BytesIO()
    view.convert("RGB").save(buf, "JPEG", quality=90)
    base, key = endpoint()
    body = {"model": model, "max_tokens": 3000,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}]}]}
    why = ""
    for attempt in range(4):                              # max_tokens / max_completion_tokens by turns: see cmd_secondread
        b = dict(body)
        if attempt % 2:
            b["max_completion_tokens"] = b.pop("max_tokens")
        req = urllib.request.Request(base + "/chat/completions", data=json.dumps(b).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                reply = json.loads(r.read())
            try:                                          # one line per paid call, so a run's cost can be added up
                lp = os.environ.get("MT_USAGE_LOG") or os.path.join("work", "image-calls.jsonl")
                os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
                with open(lp, "a") as fh:
                    fh.write(json.dumps({"t": int(time.time()), "kind": kind, "model": model, "usage": reply.get("usage")}) + "\n")
            except Exception:  # noqa: BLE001
                pass
            text = reply["choices"][0]["message"]["content"]
            if isinstance(text, list):
                text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
            return text or ""
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
            if e.code not in (400, 429, 500, 502, 503):
                break
            if e.code != 400 and attempt < 3:           # rate limit or a busy server: wait, do not hammer it
                time.sleep(5 * (attempt + 1))
        except Exception as e:  # noqa: BLE001
            why = str(e)
    raise RuntimeError(why or "no reply")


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
        write_json({"model": a.model, "effects": [], "flags": 0}, a.out)
        print("readback: no English effect with letters to read back")
        return
    results, flags, unsure = [], 0, 0
    for eid, word, (x0, y0, x1, y1) in todo:
        px, py = max(40.0, a.pad * (x1 - x0)), max(40.0, a.pad * (y1 - y0))     # the English may overhang the source's box a little
        cx0, cy0 = int(max(0, x0 - px)), int(max(0, y0 - py))
        cx1, cy1 = int(min(w, x1 + px)), int(min(h, y1 + py))
        if cx1 - cx0 < 8 or cy1 - cy0 < 8:
            continue
        scale = float(min(4.0, max(0.5, 1000.0 / max(cx1 - cx0, cy1 - cy0))))     # 4x, not 2x, for the small ones: at 2x a 35 px stacked CHEER was read as VROOM
        view = ruler_view(img[cy0:cy1, cx0:cx1], 0, 0, scale, 100, False)
        letters, why = None, ""
        try:
            text = _ask(a.model, READBACK_PROMPT, view, a.timeout, "readback")
            m = re.search(r"\[.*\]", text, re.S)
            letters = json.loads(m.group(0)) if m else None
        except Exception as e:  # noqa: BLE001
            why = str(e)[:200]
        res = judge_reading(word, letters if isinstance(letters, list) else [])
        res.update(id=eid, box=[int(x0), int(y0), int(x1), int(y1)], crop=[cx0, cy0, cx1, cy1], letters=letters)
        if why:
            res["error"] = why
        results.append(res)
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
    write_json({"model": a.model, "effects": results, "flags": flags, "not_confirmed": unsure}, a.out)
    print(f"readback ({a.model}): {len(results)} effect(s), {flags} OUT OF ORDER, {unsure} not confirmed -> {a.out}  (evidence, not a verdict)")
