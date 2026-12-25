"""mt mend CHANGES [PAGE…] [--look mend.png] [--scale 2]

Change some lines on some pages and leave the rest of those pages exactly as they are. Run from the group folder, after `mt letter`.
CHANGES is a JSON file, or - for the text that follows the command:

  p1/mt mend - --look mend.png <<'E'
  {"p1": {"b4": {"lines": ["Kondo's", "in", "trouble."]},          new breaks: fitted again in its balloon
          "b7": {"move": [-3, 4]},                                 the same setting, 3 px to the left and 4 down
          "b9": {"to": [578, 266], "type": 15},                    the middle of its ink on this point, at this size of type
          "s2": {"text": "Rustle", "at": [622, 1173], "at_fixed": true}},
   "p3": {"b2": {"text": "I don't get it...", "max_size": null},   a new wording; null takes a key off
          "b8": null,                                              the region goes
          "g3": {"text": "North Exit", "box": …, "style": "sign"}}}     an id the page does not have yet is a new region
  E

Any key a region in job.json can have (`mt letter --help`) may be given. "move", "to" and "type" set the words as they stand, without fitting: nothing is
measured, so look at the picture. Lines you do not name keep their size, breaks and place to the pixel, also when you changed something in job.json by hand:
only what differs from the last lettering is set anew (PAGE… names pages that have such changes and none here). The other half of a joined balloon is set
again with its partner, unless you give "alone": true. It prints for each line how much room is left on the four sides, what else moved, and what did not fit."""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np
from . import keep

DIRECT = ("move", "to", "type", "alone")
MT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mt.py")


def _words(t) -> str:
    return re.sub(r"[^\w]", "", str(t)).lower()


def _mid(b) -> list:
    return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]


def _mates(regions: list, ids: set) -> set:
    out, near = set(ids), {}
    for x in regions:
        for k in ("joined_with", "shares_balloon_with"):
            for y in x.get(k) or []:
                near.setdefault(str(x["id"]), set()).add(str(y)); near.setdefault(str(y), set()).add(str(x["id"]))
    todo = list(ids)
    while todo:
        for y in near.get(todo.pop(), ()):
            if y not in out:
                out.add(y); todo.append(y)
    return out


def _rows(page: str, out: str) -> tuple[dict, dict]:
    try:
        d = json.load(open(os.path.join(page, out + ".letter.json")))
    except (OSError, ValueError):
        raise SystemExit(f"mend: {page} was not lettered yet ({out}.letter.json is missing): run `mt letter` on it first")
    return d, {str(r["id"]): r for r in d.get("regions", [])}


def _setting(row: dict) -> dict | None:
    """What the last run set, in the form a job keeps it."""
    if not row or row.get("status") != "set" or not row.get("ink_bbox"):
        return None
    if row.get("mode") == "gloss":
        return {"lines": row["lines"], "size": row["size"], "ink": row["ink_bbox"], "at": row.get("at")}
    if row.get("mode") != "fit":
        return None
    e = row.get("exact") or {"lines": row["lines"], "size": row["size"], "sx": row.get("scale_x", 1.0), "line_h": row.get("line_pitch")}
    return {**e, "ink": row["ink_bbox"]}


def _write(path: str, d: dict) -> None:
    with open(path + ".new", "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(path + ".new", path)


def _letter(page: str, meta: dict, out: str) -> str:
    image = str(meta.get("image") or "work/clean.png")
    if not os.path.isfile(image):
        image = os.path.join(page, "work", os.path.basename(image))
    r = subprocess.run([sys.executable, MT, "letter", os.path.relpath(image, page), "--job", "job.json", "--out", out, "--layer-out", "work/letters.png",
                        "--report", "work/letter-report.json", "--scale", str(meta.get("scale") or 1.0)], cwd=page, capture_output=True, text=True)
    with open(os.path.join(page, "work", "letter.txt"), "w") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode:
        raise SystemExit(f"mend: {page} could not be lettered: {(r.stderr or r.stdout).strip()[-500:]}")
    return r.stdout


def room(page: str, box: list, S: float = 1.0) -> dict | None:
    """Clear paper between the ink of one line and the nearest drawn mark or the edge of the page on each side, in page px (None: more than 60)."""
    lay, plate = cv2.imread(os.path.join(page, "work", "letters.png"), cv2.IMREAD_UNCHANGED), None
    try:
        im = json.load(open(os.path.join(page, "final.png.letter.json")))["image"]
        plate = cv2.imread(im if os.path.isfile(im) else os.path.join(page, "work", os.path.basename(im)), 0)
    except (OSError, ValueError, KeyError):
        pass
    if lay is None or plate is None or lay.ndim < 3 or lay.shape[2] < 4:
        return None
    if lay.shape[:2] != plate.shape:
        lay = cv2.resize(lay, plate.shape[::-1], interpolation=cv2.INTER_AREA)
    H, W = plate.shape; x0, y0, x1, y1 = [int(v) for v in box]; x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    ink = lay[y0:y1, x0:x1, 3] > 100
    if not ink.any():
        return None
    ground = float(np.median(plate[y0:y1, x0:x1])); far = 60
    mark = np.abs(cv2.medianBlur(plate, 3).astype(np.int16) - ground) > 90
    def first(q, end):       # the first mark, or the page's own edge where that comes sooner: a balloon that runs off the page ends there
        d = int(q[0]) if len(q) else end
        return d if d < far else None
    def side(m, k):          # rows of m: the ink; how far to the first mark before it
        best = None
        for i in range(m.shape[0]):
            j = np.flatnonzero(m[i])
            if len(j):
                a = k(i, int(j[0]), int(j[-1]))
                if a is not None and (best is None or a < best): best = a
        return best
    def left(i, a, b):
        q = np.flatnonzero(mark[y0 + i, max(0, x0 + a - far):x0 + a][::-1]); return first(q, x0 + a)
    def right(i, a, b):
        q = np.flatnonzero(mark[y0 + i, x0 + b + 1:x0 + b + 1 + far]); return first(q, W - 1 - x0 - b)
    def up(i, a, b):
        q = np.flatnonzero(mark[max(0, y0 + a - far):y0 + a, x0 + i][::-1]); return first(q, y0 + a)
    def down(i, a, b):
        q = np.flatnonzero(mark[y0 + b + 1:y0 + b + 1 + far, x0 + i]); return first(q, H - 1 - y0 - b)
    return {"left": side(ink, left), "right": side(ink, right), "above": side(ink.T, up), "below": side(ink.T, down)}


def change(page: str, ch: dict, out: str = "final.png", dry: bool = False) -> dict:
    """One page: the job rewritten, lettered once or twice, and what came of it."""
    path = os.path.join(page, "job.json"); job = json.load(open(path)); meta, old = _rows(page, out); R = job["regions"]
    by = {str(x["id"]): x for x in R}; older = os.path.getmtime(path) > os.path.getmtime(os.path.join(page, out + ".letter.json")) + 1
    same = lambda x: (old.get(str(x["id"])) or {}).get("of") == keep.sig(x) if (old.get(str(x["id"])) or {}).get("of") else not older
    free = {i for i, x in by.items() if not same(x)}; by_hand = sorted(free); direct, gone, alone = {}, [], set()
    for i, c in ch.items():
        i = str(i)
        if c is None:
            if i not in by: raise SystemExit(f"mend: {page} has no region {i} to take out (it has {', '.join(by)})")
            free |= _mates(R, {i}) - {i}; R.remove(by.pop(i)); gone.append(i); continue
        c = {"text": c} if isinstance(c, str) else dict(c)
        if i not in by:
            if not c.get("text") or not (c.get("shape") or c.get("beside") or c.get("quad") or c.get("like") or c.get("center")):
                raise SystemExit(f"mend: {page} has no region {i} (it has {', '.join(by)}); a new one needs \"text\" and a place: \"shape\", \"beside\", \"quad\" or \"like\"")
            by[i] = {"id": i}; R.append(by[i]); free.add(i)
        d = {k: c.pop(k) for k in DIRECT if k in c}; x = by[i]
        if d.get("alone"): alone.add(i)
        d.pop("alone", None)
        if c:
            if "text" in c and "lines" not in c and c["text"] != x.get("text"): x.pop("lines", None)
            if c.get("lines") and "text" not in c and _words("".join(c["lines"])) != _words(x.get("text", "")):
                c["text"] = " ".join(c["lines"])
            for k, v in c.items():
                if v is None: x.pop(k, None)
                else: x[k] = v
            free.add(i)
        if d: direct[i] = d
    refit = {i for i in free if i in by}
    refit |= _mates(R, refit - alone) - (set(direct) - refit)
    refit &= set(by)
    for i, x in by.items():
        k = _setting(old.get(i)) if i not in refit else None
        x.pop("as_set", None)
        if k: x["as_set"] = {**k, "of": keep.sig(x)}
    if dry:
        return {"refit": sorted(refit), "direct": sorted(direct)}
    said = ""
    if refit or gone or not direct:
        _write(path, job); said = _letter(page, meta, out); _, now = _rows(page, out)
    else:
        now = old
    if direct:
        for i, d in direct.items():
            x = by[i]; k = _setting(now.get(i))
            if k is None:
                k = {"lines": x.get("lines") or [str(x.get("text", ""))], "size": d.get("type") or x.get("max_size") or 15, "sx": x.get("scale_x", 1.0)}
                p = d.get("to") or x.get("center")
                if not p: raise SystemExit(f"mend: {page} {i} is not set on the page now: give \"to\" [x, y] with \"type\"")
                k["ink"] = [p[0], p[1], p[0], p[1]]
            c = d.get("to") or _mid(k["ink"]); m = d.get("move") or [0, 0]; c = [c[0] + m[0], c[1] + m[1]]; f = float(d.get("type") or k["size"]) / float(k["size"])
            w, h = [(k["ink"][2] - k["ink"][0]) * f / 2, (k["ink"][3] - k["ink"][1]) * f / 2]
            k.update(size=float(k["size"]) * f, ink=[round(c[0] - w, 1), round(c[1] - h, 1), round(c[0] + w, 1), round(c[1] + h, 1)])
            if k.get("line_h"): k["line_h"] = k["line_h"] * f
            if k.get("at"): k["at"] = c
            x.pop("as_set", None); x["as_set"] = {**k, "of": keep.sig(x)}
        for i, x in by.items():                 # what the first run set anew stays as it came out
            if i in refit and i not in direct:
                k = _setting(now.get(i)); x.pop("as_set", None)
                if k: x["as_set"] = {**k, "of": keep.sig(x)}
        _write(path, job); said = _letter(page, meta, out); _, now = _rows(page, out)
    named = [str(i) for i in ch if str(i) in by]
    moved = [i for i in by if i not in named and i in now and [(old.get(i) or {}).get(k) for k in ("ink_bbox", "size", "status")] != [now[i].get(k) for k in ("ink_bbox", "size", "status")]]
    return {"job": job, "old": old, "now": now, "named": named, "moved": moved, "gone": gone, "by_hand": [i for i in by_hand if i not in named and i in by], "said": said}


def tell(page: str, r: dict) -> list:
    """The lines printed for one page, and the boxes worth looking at."""
    boxes = []; print(f"{page}:" + (f" taken out: {', '.join(r['gone'])}" if r["gone"] else ""))
    for i in r["named"] + [i for i in r["moved"]]:
        n, o = r["now"].get(i) or {}, r["old"].get(i) or {}; b = n.get("ink_bbox"); why = "" if i in r["named"] else " (changed in job.json)" if i in r["by_hand"] else " (moved with it)"
        if n.get("status") != "set" or not b:
            print(f"  {i}{why}: NOT SET. {n.get('note', n.get('status', 'not in the report'))}"[:700]); continue
        s = f"  {i}{why}: {n['size']}px"
        if n.get("lines"): s += "  " + " / ".join(n["lines"])
        if n.get("scale_x", 1.0) < 0.995: s += f"  [{n['scale_x']:.0%} width]"
        if o.get("ink_bbox"): p, q = _mid(o["ink_bbox"]), _mid(b); s += f"  was {o['size']}px, moved {q[0] - p[0]:+.0f},{q[1] - p[1]:+.0f}"
        m = room(page, b) if n.get("mode") != "gloss" else None
        if m:
            near = [k for k, v in m.items() if v is not None and v < 0.35 * n["size"]]
            s += "  stands over the drawing" if len(near) > 2 else "  room " + ", ".join(f"{k} {'60+' if v is None else v}" for k, v in m.items())
            if 0 < len(near) < 3: s += f"   <-- ON OR CLOSE TO a drawn line or the page's edge ({', '.join(near)})"
        print(s); boxes.append([min(b[0], (o.get("ink_bbox") or b)[0]), min(b[1], (o.get("ink_bbox") or b)[1]), max(b[2], (o.get("ink_bbox") or b)[2]), max(b[3], (o.get("ink_bbox") or b)[3])])
    left = [i for i, x in r["now"].items() if x.get("status") == "overflow" and i not in r["named"]]
    if left: print("  still not set: " + ", ".join(left))
    return boxes


def _together(boxes: list, pad: int = 45) -> list:
    """Neighbouring places as one, so that a balloon is seen with what is next to it."""
    B = [[b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad] for b in boxes]; again = True
    while again:
        again = False
        for a in range(len(B)):
            for c in range(a + 1, len(B)):
                p, q = B[a], B[c]
                if p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]:
                    u = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])]
                    if (u[2] - u[0]) * (u[3] - u[1]) <= 1.5 * ((p[2] - p[0]) * (p[3] - p[1]) + (q[2] - q[0]) * (q[3] - q[1])):
                        B[a] = u; del B[c]; again = True; break
            if again: break
    return [[int(max(0, v)) for v in b] for b in B]


def main(argv=None):
    a = argparse.ArgumentParser(prog="mt mend", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument("changes"); a.add_argument("pages", nargs="*")
    a.add_argument("--look", help="a picture of the changed places, source beside result"); a.add_argument("--scale", type=float, default=2.0); a.add_argument("--out", default="final.png")
    a = a.parse_args(argv)
    try:
        C = json.load(sys.stdin if a.changes == "-" else open(a.changes))
    except ValueError as e:
        raise SystemExit(f"mend: the changes are not JSON: {e}")
    if not isinstance(C, dict) or not all(isinstance(v, dict) for v in C.values()):
        raise SystemExit('mend: the changes are {"PAGE": {"ID": {…}}}')
    C = {p.rstrip("/"): v for p, v in C.items()}; P = list(C) + [p.rstrip("/") for p in a.pages if p.rstrip("/") not in C]
    for p in P:
        if not os.path.isfile(os.path.join(p, "job.json")): raise SystemExit(f"mend: no {p}/job.json here ({os.getcwd()}): run it from the folder that holds the page folders")
    def one(p):
        try: return change(p, C.get(p, {}), a.out)
        except SystemExit as e: return str(e)
    with ThreadPoolExecutor(4) as T: got = list(T.map(one, P))
    spots, bad = [], 0
    for p, r in zip(P, got):
        if isinstance(r, str): print(r); bad += 1; continue
        spots += [f"{p}:{','.join(map(str, b))}" for b in _together(tell(p, r))]
    if a.look and spots:
        from . import spots as S
        S.main([a.look, *spots, "--scale", str(a.scale), "--of", f"source.png,{a.out}"])
    if bad: raise SystemExit(1)


if __name__ == "__main__":
    main()
