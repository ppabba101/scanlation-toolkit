"""Somebody who did not make these pages reads them beside the original and says what a reader would stumble on.

  python rig/eyes.py RUN_DIR GROUP_ID [PAGE...]     one reading of a group's finished pages, printed; nothing is changed

The agent that made a page judges its own work: it knows how hard each spot was and calls it a compromise. The same model finds those
spots at once when the pages are simply put in front of it. So a second one, with no history, decides whether a page is done.

Each reading is a folder outside the group's own (RUN/eyes/...): the pages as pictures, a small zoom tool and the brief. The reader
leaves answer.json: {"p012": [{"box": [x0,y0,x1,y1], "what", "better", "size": "stops" | "noticeable" | "letterer"}]}."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "manga-localize", "tools"))
import findpython  # noqa: E402
findpython.need()
import cv2
import numpy as np

import owner

BANDS = 3
ZOOM = '''import sys,cv2,numpy as np
n,*b=sys.argv[1:]; x0,y0,x1,y1=map(int,b); I=[cv2.imread(f"{n}/{f}.png") for f in ("source","final")]; h,w=I[0].shape[:2]; x0,y0,x1,y1=max(0,x0-30),max(0,y0-30),min(w,x1+30),min(h,y1+30)
c=[i[y0:y1,x0:x1] for i in I]; k=min(4,900/max(1,x1-x0),1300/max(1,y1-y0)); c=[cv2.resize(i,None,fx=k,fy=k,interpolation=cv2.INTER_CUBIC if k>1 else cv2.INTER_AREA) for i in c]
cv2.imwrite("zoom.png",np.hstack([c[0],np.full((c[0].shape[0],10,3),(0,0,255),np.uint8),c[1]]))
'''


def notes(skill):
    return dict(re.findall(r"(?ms)^\[(\w+)\]\n(.*?)(?=\n\n\[|\Z)", owner.prompt(skill, "reader-notes.md")))


def sheets(gd, P, to):
    for p in P:
        os.makedirs(f"{to}/{p}"); a, b = (cv2.imread(f"{gd}/{p}/{f}.png") for f in ("source", "final"))
        if a.shape != b.shape: a = cv2.resize(a, (b.shape[1], b.shape[0]))
        cv2.imwrite(f"{to}/{p}/source.png", a); cv2.imwrite(f"{to}/{p}/final.png", b); h, w = b.shape[:2]; k = 900 / w; step = h / BANDS; over = h * 0.03
        for n in range(BANDS):
            y0, y1 = int(max(0, n * step - over)), int(min(h, (n + 1) * step + over)); c = [cv2.resize(i[y0:y1], (900, max(1, int((y1 - y0) * k))), interpolation=cv2.INTER_AREA) for i in (a, b)]
            H = c[0].shape[0]; rule = np.full((H, 62, 3), 255, np.uint8)
            for y in range((y0 // 200 + 1) * 200, y1, 200): cv2.putText(rule, str(y), (2, int((y - y0) * k) + 5), 0, .5, (0, 0, 200), 1, cv2.LINE_AA); cv2.line(rule, (48, int((y - y0) * k)), (61, int((y - y0) * k)), (0, 0, 200), 1)
            row = np.hstack([rule, c[0], np.full((H, 8, 3), (0, 0, 255), np.uint8), c[1]]); top = np.full((24, row.shape[1], 3), 255, np.uint8)
            for x in range(0, w, 200):
                for off in (62, 970): cv2.putText(top, str(x), (off + int(x * k), 17), 0, .45, (0, 0, 200), 1, cv2.LINE_AA)
            cv2.imwrite(f"{to}/{p}-{n + 1}.png", np.vstack([top, row]))
        z = 1300 / h; cv2.imwrite(f"{to}/{p}-page.png", cv2.resize(b, None, fx=z, fy=z, interpolation=cv2.INTER_AREA))


def places(gd, p, named):
    """Where this page changed since the reader last saw it (every pixel is compared), and the places named before: [x0,y0,x1,y1] of the full page; None when so much changed that it wants a whole reading."""
    a, b = (cv2.imread(f"{gd}/{p}/{f}") for f in ("work/as-read.png", "final.png"))
    if a is None or b is None or a.shape != b.shape: return None
    h, w = b.shape[:2]; m = (cv2.absdiff(a, b).max(2) > 40).astype(np.uint8); B = []
    n, _, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((61, 61), np.uint8)), connectivity=8)
    for i in range(1, n):
        x, y, ww, hh = st[i][:4]
        if m[y:y + hh, x:x + ww].sum() >= 12: B.append([int(x), int(y), int(x + ww), int(y + hh)])
    B += [[int(v) for v in e["box"]] for e in named]; i = 0
    while i < len(B):               # places that lie over one another are one place
        j = next((j for j in range(i + 1, len(B)) if B[i][0] < B[j][2] and B[j][0] < B[i][2] and B[i][1] < B[j][3] and B[j][1] < B[i][3]), None)
        if j is None: i += 1; continue
        q = B.pop(j); B[i] = [min(B[i][0], q[0]), min(B[i][1], q[1]), max(B[i][2], q[2]), max(B[i][3], q[3])]; i = 0
    B = [[max(0, x0 - 50), max(0, y0 - 50), min(w, x1 + 50), min(h, y1 + 50)] for x0, y0, x1, y1 in B]
    return None if sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in B) > 0.5 * h * w else sorted(B, key=lambda q: (q[1], -q[0]))


def nearsheets(gd, L, to):
    """L: [(page, box)]. Each place as Japanese | now, packed several to a sheet; where it was worked on, as Japanese | before | now. With only the
    first and the last a reader said "good" to an effect that had been redrawn in thin even lines for a remark's sake, from a far better one."""
    T, GAP, W = [], 14, 1560
    for i, (p, (x0, y0, x1, y1)) in enumerate(L, 1):
        I = [cv2.imread(f"{gd}/{p}/{f}.png") for f in ("source", "final")]; h, w = I[1].shape[:2]
        if I[0].shape != I[1].shape: I[0] = cv2.resize(I[0], (w, h))
        was = cv2.imread(f"{gd}/{p}/work/as-read.png")
        if was is not None and was.shape == I[1].shape and (cv2.absdiff(was, I[1])[y0:y1, x0:x1].max(2) > 40).sum() >= 12: I.insert(1, was)
        k = min(1.5 if w < 1300 else 1.0, (740 if len(I) == 2 else 500) / (x1 - x0), 1100 / (y1 - y0)); C = [cv2.resize(q[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA) for q in I]
        H, V = C[0].shape[:2]; bar = np.full((H, 5, 3), (0, 0, 255), np.uint8); body = np.hstack([q for c in C for q in (bar, c)][1:]); body = cv2.copyMakeBorder(body, 0, 0, 0, max(0, 250 - body.shape[1]), cv2.BORDER_CONSTANT, value=(225, 225, 225))
        top = np.full((22, body.shape[1], 3), 255, np.uint8); cv2.putText(top, f"{i}: {p} [{x0},{y0},{x1},{y1}]" + (" original|before|now" if len(I) == 3 else ""), (3, 15), 0, .45, (0, 0, 200), 1, cv2.LINE_AA); T.append(np.vstack([top, body]))
    out, sheet, row, y = [], [], [], 0
    def close():
        nonlocal row, y
        if row: sheet.append((y, row)); y += max(t.shape[0] for t in row) + GAP; row = []
    def flush():
        nonlocal sheet, y
        if not sheet: return
        im = np.full((y, W, 3), (225, 225, 225), np.uint8)
        for y0, r in sheet:
            x = 0
            for t in r: im[y0:y0 + t.shape[0], x:x + t.shape[1]] = t[:, :W - x]; x += t.shape[1] + GAP
        out.append(im); sheet, y = [], 0
    for t in T:
        if row and sum(q.shape[1] + GAP for q in row) + t.shape[1] > W: close()
        if y and y + t.shape[0] > 1560: close(); flush()
        row.append(t)
    close(); flush()
    for n, im in enumerate(out, 1): cv2.imwrite(f"{to}/near-{n}.png", im)
    return len(out)


def told(S, gd):
    """What the reader hears about the series and about what the chapter keeps from it."""
    n = notes(S["skill"])
    try:
        with open(os.path.join(gd, "chapter-script.json"), encoding="utf-8") as f:
            known = json.load(f).get("whole_story")
    except (OSError, ValueError, AttributeError):
        known = None
    own, lines = S.get("own"), settled(gd)
    return n[S["mode"]] + ("\n" + owner.fill(n["series"], own=own) if own else "") + ("\n" + owner.fill(n["story"], known="\n".join(known)) if known else "") + ("\n" + owner.fill(n["settled"], lines="\n".join(lines)) if lines else "")


def settled(gd):
    """The lines the chapter's last read had changed (gate.later writes them), one sentence each."""
    try:
        with open(os.path.join(gd, "settled-lines.json"), encoding="utf-8") as f:
            return [f"- {p} {k.split('@', 1)[-1]}: {say}" for p, L in json.load(f).items() for k, say in L.items()]
    except (OSError, ValueError, AttributeError):
        return []


def read(S, gd, pages, extra=""):
    """A first reading: `reader_pages` pages to a reader, all readers at once (with four in front of it, one reading named what the next had passed over)."""
    def ask(P, to):
        sheets(gd, P, to)
        return owner.fill(owner.prompt(S["skill"], "agent-brief-fresh-reader.md"), n=len(P), b=BANDS, keeps=told(S, gd), shape=shape(P),
                          names="; ".join(f"{p}-1.png to {p}-{BANDS}.png and {p}-page.png" for p in P))
    parts = [pages[i:i + S["reader_pages"]] for i in range(0, len(pages), S["reader_pages"])]
    with ThreadPoolExecutor(4) as ex:
        return together(ex.map(lambda P: job(S, gd, P, ask, extra), parts))


def reread(S, gd, L, extra=""):
    """A later reading: only the places in L, [(page, box)]."""
    P = sorted({p for p, _ in L})

    def ask(P, to):
        n = nearsheets(gd, L, to)
        for p in P:
            os.makedirs(f"{to}/{p}")
            b, a = cv2.imread(f"{gd}/{p}/final.png"), cv2.imread(f"{gd}/{p}/source.png")
            cv2.imwrite(f"{to}/{p}/source.png", a if a.shape == b.shape else cv2.resize(a, b.shape[1::-1]))
            cv2.imwrite(f"{to}/{p}/final.png", b)
            z = 1300 / b.shape[0]
            cv2.imwrite(f"{to}/{p}-page.png", cv2.resize(b, None, fx=z, fy=z, interpolation=cv2.INTER_AREA))
        whole = owner.prompt(S["skill"], "agent-brief-fresh-reader.md")
        text = owner.prompt(S["skill"], "agent-brief-fresh-reader-again.md").rstrip() + "\n" + whole[whole.index("- text that does not sit well"):]
        return owner.fill(text, n=len(P), more=f" to `near-{n}.png`" if n > 1 else "", names=", ".join(f"{p}-page.png" for p in P), shape=shape(P), b=BANDS, keeps=told(S, gd))
    return job(S, gd, P, ask, extra) if P else {}


def shape(P):
    return "{" + ", ".join(f'"{p}": [...]' for p in P) + "}"


def together(answers):
    out = {}
    for a in answers:
        out.update({k: v for k, v in a.items() if k != "_error"})
        if a.get("_error"):
            out["_error"] = a["_error"]
    return out


def job(S, gd, P, ask, extra):
    base = os.path.join(S["root"], "eyes")
    os.makedirs(base, exist_ok=True)
    to = tempfile.mkdtemp(prefix=os.path.basename(gd) + "-", dir=base)
    try:
        brief = ask(P, to)
        with open(to + "/zoom.py", "w") as f:
            f.write(ZOOM)
        with open(to + "/brief.txt", "w", encoding="utf-8") as f:
            f.write(brief + ("\n" + extra if extra else ""))
        ok, _ = owner.agent(S["reader"], to, "agent.log", minutes=25)
        if ok and not os.path.isfile(to + "/answer.json"):           # it ended well and says it wrote its answer, and there is none: once more
            ok, _ = owner.agent(S["reader"], to, "agent-2.log", minutes=25)
        try:
            with open(to + "/answer.json", encoding="utf-8") as f:
                t = f.read()
            got = json.loads(t[t.index("{"):t.rindex("}") + 1])
        except (OSError, ValueError) as e:
            return {"_error": f"a reader left no usable answer.json ({'its agent failed' if not ok else type(e).__name__}): read {to}/agent.log"}
        for name in os.listdir(to):                                  # the answer and the log stay, the pictures go
            if name.endswith(".png") or os.path.isdir(os.path.join(to, name)):
                shutil.rmtree(os.path.join(to, name), ignore_errors=True) if os.path.isdir(os.path.join(to, name)) else os.remove(os.path.join(to, name))
        good = lambda e: isinstance(e, dict) and isinstance(e.get("box"), list) and len(e["box"]) == 4 and all(isinstance(v, (int, float)) for v in e["box"])   # noqa: E731
        return {p: [{**e, "box": [int(v) for v in e["box"]]} for e in got.get(p) or [] if good(e)] for p in P}
    except (OSError, ValueError, cv2.error) as e:
        return {"_error": repr(e)[:300]}


if __name__ == "__main__":
    import run as rig
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    import gate
    r = rig.Run(sys.argv[1])
    folder = os.path.join(r.root, "groups", sys.argv[2])
    pages_ = sys.argv[3:] or [p for p in sorted(os.listdir(folder)) if os.path.exists(os.path.join(folder, p, "final.png")) and os.path.exists(os.path.join(folder, p, "source.png"))]
    print(json.dumps(read(gate.settings(r), folder, pages_), ensure_ascii=False, indent=1))
