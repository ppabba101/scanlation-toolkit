"""`mt centring PAGE…`: lines that do not sit well in their balloon, each with a better place worked out.

A place is good when there is clear room on every side (about half a letter's height or more), and then when it is near where the
original stood; a text that fills its balloon is also tried a little smaller. A line is named when it stands close to a line of the
drawing with better room to be had, or when it is off centre the same way twice: against the white around it and against the original.
Neither of the two alone says much (an odd balloon, a line set high on purpose). Nothing is changed here, and the measurements are only
a reason to look: --sheet shows original | now | proposed, for whoever letters the page to choose from."""
from __future__ import annotations

import json
import os

import cv2
import numpy as np

ROOM, SIZES = .5, (1, .95, .9)


def walls(grey):
    """Every drawn line, thin ones too; specks are not lines."""
    n, lab, st, _ = cv2.connectedComponentsWithStats((grey < 150).astype(np.uint8), 8); big = np.maximum(st[:, 2], st[:, 3]) >= 14; big[0] = False
    return big[lab]


def japanese(d, rid, j):
    """Where the original stood: its middle, or for lines lined up on one side ("align") that side."""
    for f in ([j["like"]] if isinstance(j.get("like"), str) else []) + [f"masks/{rid}.text.png", f"work/masks/{rid}.text.png"]:
        m = cv2.imread(f"{d}/{f}", 0) if os.path.exists(f"{d}/{f}") else None
        if m is not None and (m > 127).any(): y, x = np.where(m > 127); return {"left": x.min(), "right": x.max()}.get(j.get("align"), (x.min() + x.max()) / 2), (y.min() + y.max()) / 2


def load(d, final="final.png", layer="work/letters.png"):
    if not os.path.exists(f"{d}/{final}.letter.json") or not os.path.exists(f"{d}/{layer}"): return None
    rep = json.load(open(f"{d}/{final}.letter.json")); page, lay = cv2.imread(f"{d}/{final}"), cv2.imread(f"{d}/{layer}", -1); im = str(rep.get("image") or ""); clean = next((cv2.imread(q) for q in ([im] if os.path.isabs(im) else [f"{d}/{im}", f"{d}/../{im}"] if im else []) + [f"{d}/work/clean.png"] if os.path.isfile(q)), None)      # the picture this page was really lettered on
    if lay is None or lay.ndim != 3 or lay.shape[2] != 4 or clean is None or lay.shape[:2] != page.shape[:2] or clean.shape != page.shape: return None
    return dict(d=d, rep=rep, job={str(r.get("id")): r for r in json.load(open(f"{d}/job.json"))["regions"]}, page=page, lay=lay, clean=clean, wall=walls(cv2.cvtColor(clean, cv2.COLOR_BGR2GRAY)))


def place(P, r, k):
    """The block of text k times its size in its best place: (room, how far from the Japanese, x, y, block, how far it moved), lengths in letters; and the same for where it is now."""
    x0, y0, x1, y1 = (int(v) for v in r["ink_bbox"]); x0, y0, x1, y1 = max(0, x0 - 3), max(0, y0 - 3), x1 + 4, y1 + 4; s = float(r["size"]); H, W = P["wall"].shape; pad = int(5 * s)
    a, b, e, f = max(0, y0 - pad), min(H, y1 + pad), max(0, x0 - pad), min(W, x1 + pad); other = P["lay"][a:b, e:f, 3] > 60; other[y0 - a:y1 - a, x0 - e:x1 - e] = False
    edge = np.zeros_like(other); free = cv2.distanceTransform((~(P["wall"][a:b, e:f] | other)).astype(np.uint8), 2, 5); t = P["lay"][y0:y1, x0:x1]; t = t if k == 1 else cv2.resize(t, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    h, w = t.shape[:2]; ys, xs = np.where(t[..., 3] > 60)
    if len(ys) < 20: return None
    ys, xs = ys[::max(1, len(ys) // 700)], xs[::max(1, len(xs) // 700)]; cy, cx = (y0 + y1) // 2 - h // 2 - a, (x0 + x1) // 2 - w // 2 - e; jm = japanese(P["d"], str(r["id"]), P["job"].get(str(r["id"]), {})); al = P["job"].get(str(r["id"]), {}).get("align"); G = []; R = int(1.5 * s); step = max(2, int(s / 12))
    for dy in range(0, R + 1, step):
        for sy in ((1, -1) if dy else (1,)):
            for dx in range(-(R // step) * step, R + 1, step):
                y, x = ys + cy + sy * dy, xs + cx + dx
                if y.min() < 0 or x.min() < 0 or y.max() >= free.shape[0] or x.max() >= free.shape[1]: continue
                q = float(free[y, x].min()) / s; mid = (cx + dx + {"left": 3, "right": w - 4}.get(al, w / 2) + e, cy + sy * dy + h / 2 + a); far = None if jm is None else float(np.hypot(mid[0] - jm[0], mid[1] - jm[1])) / s; go = float(np.hypot(dx, dy)) / s
                G.append((min(q, .35) + .5 * (min(max(q, .35), .8) - .35) - .25 * (go if far is None else far) - .05 * go, q, far, cx + dx + e, cy + sy * dy + a, t, go))
    if not G: return None            # room counts in full up to a third of a letter, half beyond it: a line is not driven out of the middle of its balloon for more white than it needs
    now = min(G, key=lambda g: g[6])
    if now[2] is not None and now[2] < .5: G = [g for g in G if g[6] <= .8]      # it already stands where the Japanese stood: a nudge, no more
    return max(G, key=lambda g: g[0])[1:], now[1:]


def gaps(P, r):
    x0, y0, x1, y1 = (int(v) for v in r["ink_bbox"]); s = float(r["size"]); H, W = P["wall"].shape; ink = P["lay"][..., 3] > 60; lim = int(6 * s)
    own = np.zeros((H, W), bool); own[y0:y1 + 1, x0:x1 + 1] = ink[y0:y1 + 1, x0:x1 + 1]; stop = P["wall"] | (ink & ~own); out = {k: [] for k in "LRTB"}
    def run(v): i = np.argmax(v); return i if v.any() else lim
    for y in range(y0, y1 + 1, max(1, int(s / 5))):
        xs = np.where(own[y])[0]
        if len(xs): out["L"].append(run(stop[y, max(0, xs[0] - lim):xs[0]][::-1])); out["R"].append(run(stop[y, xs[-1] + 1:xs[-1] + 1 + lim]))
    for x in range(x0, x1 + 1, max(1, int(s / 5))):
        ys = np.where(own[:, x])[0]
        if len(ys): out["T"].append(run(stop[max(0, ys[0] - lim):ys[0], x][::-1])); out["B"].append(run(stop[ys[-1] + 1:ys[-1] + 1 + lim, x]))
    return {k: float(np.percentile(v, 15)) / s if v else 9 for k, v in out.items()}


def uneven(P, r):
    """Off the same way against the white around it and against the Japanese: neither alone says much (an odd balloon, a Japanese line set high on purpose), both together nearly always do."""
    jm = japanese(P["d"], str(r["id"]), P["job"].get(str(r["id"]), {})); g = gaps(P, r); s = float(r["size"]); x0, y0, x1, y1 = r["ink_bbox"]; h, v = (g["L"] - g["R"]) / 2, (g["T"] - g["B"]) / 2
    if jm is None: return False
    return any(abs(w) >= .5 and abs(j) >= .5 and w * j > 0 for w, j in ((h, ({"left": x0, "right": x1}.get(P["job"].get(str(r["id"]), {}).get("align"), (x0 + x1) / 2) - jm[0]) / s), (v, ((y0 + y1) / 2 - jm[1]) / s)))


def look(P):
    out = []
    for r in P["rep"]["regions"]:
        j = P["job"].get(str(r["id"]), {})
        if not r.get("ink_bbox") or not r.get("lines") or r.get("rotated") or j.get("rotate") or j.get("kind") in ("sfx", "aside", "note", "annotation") or str(r["id"])[0] in "ags": continue
        got = place(P, r, 1)
        if not got: continue
        now = got[1]; best, k = got[0], 1
        for k_ in SIZES[1:]:
            if best[0] >= ROOM: break
            g = place(P, r, k_)
            if g and g[0][0] > best[0] + .06: best, k = g[0], k_
        gain = best[0] - now[0]; nearer = 0 if best[1] is None or now[1] is None else now[1] - best[1]; tight = now[0] < .25 and gain >= .2; off = uneven(P, r)
        if tight or off: out.append(dict(id=str(r["id"]), box=[int(v) for v in r["ink_bbox"]], text=" / ".join(r["lines"]), size=float(r["size"]), room=round(now[0], 2), room_after=round(best[0], 2), nearer=round(nearer, 2), moved=round(best[5], 2), scale=k, why=("close to a line" if tight else "") + (" and " if tight and off else "") + ("off centre" if off else ""), center=[round(best[2] + best[4].shape[1] / 2), round(best[3] + best[4].shape[0] / 2)], _put=best))
    return out


def draw(P, e):
    q = P["page"].copy(); x0, y0, x1, y1 = e["box"]; x0, y0, x1, y1 = max(0, x0 - 3), max(0, y0 - 3), x1 + 4, y1 + 4; m = P["lay"][y0:y1, x0:x1, 3] > 0; q[y0:y1, x0:x1][m] = P["clean"][y0:y1, x0:x1][m]
    X, Y, t = e["_put"][2:5]; h, w = t.shape[:2]; al = t[..., 3:] / 255.; q[Y:Y + h, X:X + w] = (t[..., :3] * al + q[Y:Y + h, X:X + w] * (1 - al)).round().astype(np.uint8); return q


def sheet(L, path, cols=2, cell=(420, 960)):
    C = []
    for n, (P, e) in enumerate(L, 1):
        s, p, q = cv2.imread(P["d"] + "/source.png"), P["page"], draw(P, e); x0, y0, x1, y1 = e["box"]; m = int(3.6 * e["size"]); a, b, c, d = max(0, y0 - m), min(p.shape[0], y1 + m), max(0, x0 - m), min(p.shape[1], x1 + m)
        g = np.full((b - a, 6, 3), 150, np.uint8); x = np.hstack([s[a:b, c:d], g, p[a:b, c:d], g, q[a:b, c:d]]); f = min((cell[0] - 46) / x.shape[0], (cell[1] - 16) / x.shape[1]); x = cv2.resize(x, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
        w = np.full((*cell, 3), 255, np.uint8); w[38:38 + x.shape[0], 8:8 + x.shape[1]] = x; cv2.putText(w, f"{n}  {'/'.join(P['d'].rstrip('/').split('/')[-2:])[-22:]} {e['id']}  {e['why']}", (8, 28), 0, .7, (0, 0, 200), 2, 16); C.append(w)
    if C: C += [np.full((*cell, 3), 255, np.uint8)] * (-len(C) % cols); cv2.imwrite(path, np.vstack([np.hstack(C[i:i + cols]) for i in range(0, len(C), cols)]))


def cmd_centring(a) -> None:
    L = []
    for d in a.pages:
        P = load(d)
        if not P:
            print(d, "cannot be measured: no separate lettering (`letter --layer-out work/letters.png`) or no cleaned page")
            continue
        L += [(P, e) for e in look(P)]
    for n, (P, e) in enumerate(L, 1):
        print(n, os.path.basename(P["d"].rstrip("/")), e["id"], e["why"], f"| room {e['room']} -> {e['room_after']} letters, size x{e['scale']}, \"center\": {e['center']} |", e["text"][:60])
    print(len(a.pages), "page(s),", len(L), "line(s) to look at" + (f": {a.sheet}" if L and a.sheet else ""))
    if a.sheet:
        sheet(L, a.sheet)
    if a.out:
        with open(a.out, "w") as fh:
            json.dump([{"page": P["d"], **{k: v for k, v in e.items() if k[0] != "_"}} for P, e in L], fh, ensure_ascii=False, indent=1)
