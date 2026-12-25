"""`mt again`: is a part of this page a picture that the series has shown before, and that is finished in English already?

A title card comes back in every chapter, a memory in the tenth, a recap at the start of the next. Lettered anew it comes out a little different each time,
other letters in the logo, another word in the promise, and it costs the work twice. The finished one is taken over as it is: only the pixels that lettering
changed there, so that the rest of this page stays its own."""
import json
import os

import cv2
import numpy as np

from .common import die, load_rgb, save_mask, save_rgb
from .looks import series_sheet

WIDE = 96                 # width of the small pictures that are searched
ROUGH = 250               # mean squared difference in the small pictures: the same drawing half a small pixel off stays below it, and `grow` decides
NEWEST = 1500             # finished pages that are searched, the newest and the first hundred


def small(img: np.ndarray) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    return cv2.resize(g, (WIDE, max(1, round(img.shape[0] * WIDE / img.shape[1]))), interpolation=cv2.INTER_AREA)


def stretches(a: np.ndarray, b: np.ndarray, sa: np.ndarray, sb: np.ndarray, least: float = 0.25) -> list:
    """[(row in a, row in b, rows)]: where a shows the very picture b shows. At least `least` of the width high, and with something drawn in it."""
    if a.shape[1] != b.shape[1]:
        return []
    win, k, found = 20, a.shape[1] / WIDE, []
    f = sb.astype(np.float32)
    y = 0
    while y + win <= len(sa):
        t = sa[y:y + win]
        if len(sb) < win or t.std() < 12:
            y += win // 2
            continue
        r = cv2.matchTemplate(f, t.astype(np.float32), cv2.TM_SQDIFF)[:, 0] / t.size
        at = int(r.argmin())
        got = grow(a, b, round(y * k), round(at * k), round(win * k)) if r[at] < ROUGH else None
        if got and got[2] >= least * a.shape[1] and drawn(a[got[0]:got[0] + got[2]]) >= 0.12 * a.shape[1]:
            found.append(got)
            y = max(y + 1, int(np.ceil((got[0] + got[2]) / k)))
        else:
            y += win // 2
    return found


def drawn(a: np.ndarray) -> int:
    """Rows with something on them: the black or white between two panels is the same everywhere and means nothing."""
    return int((cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).std(axis=1) > 8).sum())


def grow(a: np.ndarray, b: np.ndarray, ya: int, yb: int, n: int):
    """The rough place made exact to the row, then followed up and down as far as the two pictures are one. They may have been compressed separately."""
    ga, gb = (cv2.cvtColor(v, cv2.COLOR_RGB2GRAY).astype(np.float32) for v in (a, b))

    def apart(off, y0, y1):
        y0, y1 = max(y0, 0, -off), min(y1, len(a), len(b) - off)
        if y1 - y0 < 8:
            return None, y0
        d = np.abs(ga[y0:y1] - gb[y0 + off:y1 + off])         # brightness: compression shifts the colours beside a hard edge
        return cv2.blur(d, (5, 5)), y0
    best = None
    for off in range(yb - ya - 12, yb - ya + 13):
        d, _ = apart(off, ya, ya + n)
        if d is not None and (best is None or d.mean() < best[0]):
            best = (float(d.mean()), off)
    if best is None or best[0] > 6:
        return None
    off = best[1]
    d, y0 = apart(off, 0, len(a))
    same = (d.mean(axis=1) < 7) & (d.max(axis=1) < 60)
    mid = min(max(ya + n // 2 - y0, 0), len(same) - 1)
    if not same[mid]:
        return None
    up = mid - int(np.argmin(same[:mid + 1][::-1])) + 1 if not same[:mid + 1].all() else 0
    down = mid + int(np.argmin(same[mid:])) if not same[mid:].all() else len(same)
    return y0 + up, y0 + up + off, down - up


def finished(run: str, but: str) -> list:
    """[(name, source, finished page)] of the run, newest first, without the page itself (`but`, its folder in the run's groups/: it may be gone over a second time)."""
    own = os.path.realpath(but).split(os.sep)[-2:]
    try:
        with open(os.path.join(run, "queue.json"), encoding="utf-8") as f:
            q = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for g in q:
        names = g.get("folders") or [""] * len(g.get("pages", []))
        for p, folder in zip(g.get("pages", []), names):
            made = os.path.join(run, "out", str(g.get("chapter")), os.path.splitext(os.path.basename(p))[0] + ".png")
            if g.get("status") == "done" and os.path.isfile(made) and os.path.isfile(p) and own != [str(g.get("id")), folder]:
                out.append((f"{g.get('chapter')}/{os.path.basename(p)}", p, made))
    return list(dict.fromkeys(out[:100] + out[-NEWEST:]))[::-1]


def thumb(run: str, name: str, source: str) -> np.ndarray:
    p = os.path.join(run, "again", name.replace("/", "__") + ".npy")
    try:
        if os.path.getmtime(p) >= os.path.getmtime(source):
            return np.load(p)
    except (OSError, ValueError):
        pass
    s = small(load_rgb(source))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = f"{p}.{os.getpid()}.npy"
    np.save(tmp, s)
    os.replace(tmp, p)
    return s


def look_for(page: np.ndarray, run: str, but: str) -> list:
    """[{"from", "source", "made", "rows": [y0, y1] here, "at": row there}], each part of the page once; only parts that lettering changed there."""
    s, taken, out = small(page), np.zeros(len(page), bool), []
    for name, src, made in finished(run, but):
        t = thumb(run, name, src)
        if not maybe(s, t):
            continue
        b, e = load_rgb(src), load_rgb(made)
        if e.shape != b.shape:
            continue
        for ya, yb, n in stretches(page, b, s, t):
            new = np.abs(e[yb:yb + n].astype(np.int16) - b[yb:yb + n]).max(axis=2) > 24
            if taken[ya:ya + n].any() or new.sum() < 60:
                continue
            taken[ya:ya + n] = True
            out.append({"from": name, "source": src, "made": made, "rows": [int(ya), int(ya + n)], "at": int(yb)})
    return sorted(out, key=lambda x: x["rows"])


def maybe(s: np.ndarray, t: np.ndarray) -> bool:
    win, f = 20, t.astype(np.float32)
    if len(t) < win:
        return False
    for y in range(0, max(1, len(s) - win + 1), win // 2):
        w = s[y:y + win]
        if len(w) == win and w.std() >= 12 and cv2.matchTemplate(f, w.astype(np.float32), cv2.TM_SQDIFF).min() / w.size < ROUGH:
            return True
    return False


def lay(onto: np.ndarray, hit: dict) -> tuple[np.ndarray, np.ndarray]:
    """What lettering changed there, laid on this page; and where."""
    b, e = load_rgb(hit["source"]), load_rgb(hit["made"])
    (y0, y1), at = hit["rows"], hit["at"]
    d = np.abs(e[at:at + y1 - y0].astype(np.int16) - b[at:at + y1 - y0]).max(axis=2) > 6
    d = cv2.dilate(cv2.morphologyEx(d.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)), np.ones((5, 5), np.uint8)) > 0
    out, m = onto.copy(), np.zeros(onto.shape[:2], bool)
    out[y0:y1][d] = e[at:at + y1 - y0][d]
    m[y0:y1] = d
    return out, m


def note(d: str, run: str) -> list:
    """For `prep`: look, keep what was found in work/again.json with a picture of each, and say it in lines."""
    src = os.path.join(d, "source.png")
    page = load_rgb(src)
    hits, name, said = look_for(page, run, d), os.path.basename(os.path.abspath(d)), []
    os.makedirs(os.path.join(d, "work"), exist_ok=True)
    with open(os.path.join(d, "work", "again.json"), "w", encoding="utf-8") as f:
        json.dump(hits, f, indent=1)
    for i, h in enumerate(hits, 1):
        out, _ = lay(page, h)
        save_rgb(out[h["rows"][0]:h["rows"][1]], os.path.join(d, "work", f"again-{i}.png"))
        said.append(f"{name}: rows {h['rows'][0]}-{h['rows'][1]} are the same picture as {h['from']}, which is finished: {name}/work/again-{i}.png. If its words are right here too, "
                    f"`mt again {name} --take {i}` puts it on the page as it is, so that the reader meets the same picture again.")
    return said


def cmd_again(a) -> None:
    sheet = series_sheet()
    run = a.run or (os.path.dirname(os.path.abspath(sheet)) if sheet else None)
    if not run:
        die("which run? --run RUN_DIR (inside a run it is known by itself)")
    for d in a.pages:
        if a.take is None:
            print("\n".join(note(d, run)) or f"{os.path.basename(os.path.abspath(d))}: nothing on it was shown before on a finished page")
            continue
        try:
            with open(os.path.join(d, "work", "again.json"), encoding="utf-8") as f:
                hit = json.load(f)[a.take - 1]
        except (OSError, ValueError, IndexError):
            die(f"{d}: no number {a.take}; `mt again {d}` lists what there is")
        plate = os.path.join(d, a.onto) if a.onto else next((p for p in (os.path.join(d, "work", "clean0.png"), os.path.join(d, "source.png")) if os.path.isfile(p)))
        out, m = lay(load_rgb(plate), hit)
        to = os.path.join(d, a.out)
        save_rgb(out, to)
        save_mask(m, os.path.join(d, "masks", f"again{a.take}.png"))
        ys, xs = np.nonzero(m)
        print(f"laid the finished lettering of {hit['from']} on {plate} -> {to}; where: masks/again{a.take}.png, box {xs.min()},{ys.min()},{xs.max() + 1},{ys.max() + 1}. "
              f"Letter the rest of the page on {a.out}; regions of job.json inside rows {hit['rows'][0]}-{hit['rows'][1]} are done: give them \"skip\": true.")


def arguments(sub) -> None:
    s = sub.add_parser("again", help="parts of the page that are the same picture as one already finished in this series (title card, memory, recap): find them, take the finished lettering over")
    s.add_argument("pages", nargs="+", help="page folders")
    s.add_argument("--take", type=int, help="take over number N of what was found")
    s.add_argument("--onto", help="the plate it is laid on (default work/clean0.png, else source.png)")
    s.add_argument("--out", default="work/clean1.png")
    s.add_argument("--run", help="the run's folder")
    s.set_defaults(fn=cmd_again)
