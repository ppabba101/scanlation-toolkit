"""ruler: what a ruler sees better than an eye, on a finished page. No model, 0.1 to 0.4 seconds a page.

How near does set lettering come to a drawn line, and would a small move mend it; is a sound word or an aside set smaller than the page's speech; is one word
broken over lines; is the later half of a joined balloon met before the earlier one. Measured on the finished page itself and not on the balloon masks: a
mask drawn a little too wide hides exactly the lines that touch.

`mt checks` prints it. It says where to look; whoever has the page open decides."""
from __future__ import annotations
import glob, json, os, re, statistics
import cv2, numpy as np

from . import way
from .lintlayout import lettering_mask

NEAR = 0.35          # of a capital's height (of the usual speech, for larger type): nearer than this to a line, speech reads as touching it
CLOSE = 0.42         # ... and nearer than this is named when a small move alone gives it clearly more room, but only to be mended in passing (weight 1): half of these are nothing
EARLY, EARLY_MOVE, WIN = 0.60, 0.85, 0.40   # while the page is being made: narrower than EARLY, or than EARLY_MOVE where a small move wins WIN, is mentioned. On 16 pages a first reader sent half of these back (qa/roomtest.py)
TOUCH = 0.20         # small words beside effects live on the art: named only when they lie on a line and a small move clears it
SMALL = 0.80         # of the page's usual speech size


# ------------------------------------------------------------------ measured
def lettering(d, page, rep):
    for lay in [d + "/work/letters.png"] + sorted(glob.glob(d + "/work/*letters*.png") + glob.glob(d + "/work/*layer*.png"), key=os.path.getmtime, reverse=True):
        m, _ = lettering_mask(page, lay, None) if os.path.exists(lay) else (None, "")
        if m is not None:
            return m
    im = str(rep.get("image") or "")
    for c in (im, f"{d}/{im}", d + "/work/clean.png"):
        if os.path.isfile(c):
            m, _ = lettering_mask(page, None, c)
            if m is not None and 0.0005 < m.mean() < 0.2:
                return m
    return None


def _shift(line, mine, reach, up):
    """The smallest move (dx, dy) within `reach` that gives this block the most room, and the room it then has. `up`: may it move up and down as well."""
    D = cv2.distanceTransform((~line).astype(np.uint8), cv2.DIST_L2, 5)
    ys, xs = np.nonzero(mine & ~(cv2.erode(mine.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0))
    if len(ys) > 1500:
        s = np.linspace(0, len(ys) - 1, 1500).astype(int); ys, xs = ys[s], xs[s]
    H, W = line.shape; best = (-1.0, 0, 0); st = max(1, int(reach / 12))
    for dy in range(-reach, reach + 1, st) if up else (0,):
        for dx in range(-reach, reach + 1, st):
            y, x = ys + dy, xs + dx
            if y.min() < 0 or x.min() < 0 or y.max() >= H or x.max() >= W:
                continue
            g = float(D[y, x].min()) - 0.04 * (abs(dx) + abs(dy))           # of two equal places the nearer one
            if g > best[0]:
                best = (g, dx, dy)
    g, dx, dy = best
    return dx, dy, g + 0.04 * (abs(dx) + abs(dy))


def _names(d) -> set:
    """The names in the glossary beside the page folder, word by word, in capitals."""
    try:
        with open(os.path.join(d, "..", "glossary.json")) as f:
            who = json.load(f).get("characters") or []
    except (OSError, ValueError, AttributeError):
        return set()
    said = " ".join(str(x.get("en") or x.get("name") or "") for x in who if isinstance(x, dict))
    return {w.upper() for w in re.findall(r"[A-Za-z]{4,}", said)}


def _side(dx, dy, S):
    return "moved " + " and ".join(x for x in (("right" if dx > 0 else "left") + f" {abs(dx) / S:.0f} px" if abs(dx) > 1 else "", ("down" if dy > 0 else "up") + f" {abs(dy) / S:.0f} px" if abs(dy) > 1 else "") if x)


def measured(d):
    if not os.path.exists(d + "/final.png.letter.json"):
        return []
    page = cv2.cvtColor(cv2.imread(d + "/final.png"), cv2.COLOR_BGR2RGB); H, W = page.shape[:2]
    rep = json.load(open(d + "/final.png.letter.json")); S = float(rep.get("scale") or 1); out = []
    R = [r for r in rep.get("regions") or [] if r.get("status") == "set" and r.get("ink_bbox") and r.get("lines")]
    speech = [r["size"] for r in R if r.get("mode") == "fit" and r.get("role") in ("dialogue", "narration", "thought") and r.get("size")]
    usual = statistics.median(speech) if len(speech) >= 3 else None

    def add(r, kind, what, at=None, weight=2):
        out.append(dict(source="measured", kind=kind, weight=weight, id=r["id"], box=[int(v) for v in r["ink_bbox"]], at=at, text=" / ".join(r["lines"]), what=what))
    inv = json.load(open(d + "/inventory.json")) if os.path.exists(d + "/inventory.json") else []
    signs = {str(e.get("id")) for L in ([inv] if isinstance(inv, list) else [v for v in inv.values() if isinstance(v, list)]) for e in L if isinstance(e, dict) and "sign" in str(e.get("kind") or e.get("type") or "").lower()}
    names = _names(d); ink = lettering(d, page, rep); grey = cv2.cvtColor(page, cv2.COLOR_RGB2GRAY)
    fat = cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0 if ink is not None else None
    for r in R:
        lines, size, role = [str(x).strip() for x in r["lines"]], float(r.get("size") or 20), str(r.get("role") or "")
        small_word = role.startswith("hand") or r.get("mode") == "gloss"
        if role == "sign" or str(r["id"]) in signs:                              # lettering on a thing in the picture keeps that thing's own size and place
            continue
        # ---- a word broken over lines
        whole = " ".join(lines)
        if len(lines) > 1 and " " not in whole.replace("- ", "") and any(x.endswith("-") for x in lines[:-1]) and not any(x.endswith("--") for x in lines):
            add(r, "broken word", f"one word broken over {len(lines)} lines with a hyphen; a name or a cry is read whole: set it on one line, a little smaller or turned with the space, or let it run on in steps")
        elif (W_ := [x for x in lines if re.search("[A-Z]", x)]) and len(W_) >= 3 and all(re.fullmatch(r"[A-Z.!?~…-]+", x) for x in lines) and max(sum(c.isalpha() for c in x) for x in W_) in (2, 3) and (sum(a[-1:] == b[:1] and a[-1:].isalpha() for a, b in zip(lines, lines[1:])) >= 2 or max(len(re.sub("[^A-Z]", "", x)) for x in W_) == 2 and len(W_[-1]) == 2):
            add(r, "broken word", "a long cry stacked as a block of letters; it reads as one sound when it runs on: one line that grows or slants, one letter under the other, or fewer letters")
        elif cut := next((a.split()[-1] + b.split()[0] for a, b in zip(lines, lines[1:]) if re.search(r"[A-Za-z]-$", a) and b and re.sub("[^A-Z]", "", (a.split()[-1] + b.split()[0]).upper()) in names), None):
            add(r, "broken name", f"the name {cut} is broken over two lines: whole on one line, with fewer or shorter words round it, or say it another way")
        elif sum(bool(re.fullmatch(r"[A-Za-z]", x)) for x in lines) >= 4 and re.sub("[^A-Z]", "", "".join(lines).upper()) in names and "!" not in whole:
            add(r, "stacked name", "a name somebody says quietly stands letter under letter like a shop sign: it reads better across, somewhat smaller if need be, or as another word for the person")
        # ---- smaller than the speech
        if usual and small_word and size < SMALL * usual:
            add(r, "small", f"set at {size:.0f} px where the page's speech is {usual:.0f}: a reader passes over it. Nearer {usual:.0f} if the spot has the room")
        if ink is None:
            continue
        # ---- too near to a line
        x0, y0, x1, y1 = [int(v * S) for v in r["ink_bbox"]]; cap = 0.72 * min(size, usual or size) * S; p = int(size * S * 1.6)
        if usual and size > 1.8 * usual and not small_word:                       # a title lies over the drawing, as the original did
            continue
        X0, Y0, X1, Y1 = max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p)
        mine = np.zeros((Y1 - Y0, X1 - X0), bool); mine[max(0, y0 - 2 - Y0):y1 + 3 - Y0, max(0, x0 - 2 - X0):x1 + 3 - X0] = True
        mine &= ink[Y0:Y1, X0:X1]; g, f = grey[Y0:Y1, X0:X1], fat[Y0:Y1, X0:X1]
        if mine.sum() < 20:
            continue
        ring = cv2.dilate(mine.astype(np.uint8), np.ones((int(cap) | 1, int(cap) | 1), np.uint8)) > 0
        if (g[ring & ~f] > 200).mean() < 0.85:                                # over tone or black there is no paper to keep clear of
            continue
        n, lab, st, _ = cv2.connectedComponentsWithStats(((g < 128) & ~f).astype(np.uint8), connectivity=8)
        big = np.zeros(n, bool); big[1:] = np.maximum(st[1:, 2], st[1:, 3]) > 1.2 * cap       # a tone dot or a speck is no line
        line = big[lab]
        rim = np.zeros_like(line)                                             # where the page ends the balloon ends too: its edge is a border like a drawn one
        if X0 == 0: rim[:, 0] = True
        if Y0 == 0: rim[0] = True
        if X1 == W: rim[:, -1] = True
        if Y1 == H: rim[-1] = True
        line = line | rim
        others = cv2.dilate((ink[Y0:Y1, X0:X1] & ~mine).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        if not line.any():
            continue
        D = cv2.distanceTransform((~line).astype(np.uint8), cv2.DIST_L2, 5); v = np.where(mine, D, 1e9); i = int(v.argmin()); yy, xx = divmod(i, v.shape[1])
        gap = float(v.flat[i]); rel = gap / cap; at = [int((X0 + xx) / S), int((Y0 + yy) / S)]
        to = min([xx + X0, W - 1 - xx - X0, yy + Y0, H - 1 - yy - Y0]) <= gap + 1; border = "the edge of the page" if to else "a drawn line"
        early = not small_word and os.path.exists(os.path.join(os.path.dirname(os.path.abspath(d)), "room-early"))
        limit = TOUCH if small_word else EARLY_MOVE if early else CLOSE
        if rel >= limit:
            continue
        dx, dy, room = _shift(line | others, mine, int(0.8 * cap), True)
        better = room - gap >= 0.25 * cap and room >= (0.3 if small_word else 0.5) * cap
        if early and rel >= NEAR:
            wins = room - gap >= WIN * cap
            if rel >= EARLY and not wins: continue
            add(r, "little room", f"{gap / S:.0f} px to {border} at {at}, its capitals are {cap / S:.0f} px high. A reader who sees the page for the first time sends about half of such lines back: " + (_side(dx, dy, S) + f" it would have {room / S:.0f} px all round"
                if wins else "it fills the balloon from side to side. Where there is height to spare, narrower lines usually look better, or 5 to 8% smaller") + ". If it looks even and clear to you, leave it", at, 1)
            continue
        if small_word and not better or not small_word and rel >= NEAR and not better:
            continue
        side = " and ".join(x for x in (("right" if dx > 0 else "left") + f" {abs(dx) / S:.0f} px" if abs(dx) > 1 else "", ("down" if dy > 0 else "up") + f" {abs(dy) / S:.0f} px" if abs(dy) > 1 else "") if x)
        add(r, "near a line", f"comes within {gap / S:.0f} px of {border} at {at} (its capitals are {cap / S:.0f} px high); "
            + (f"moved {side} it would have {room / S:.0f} px all round" if better else "no small move helps: break the lines otherwise, or a little smaller"), at, 2 if small_word or rel < NEAR else 1)
    return out + order(d, page, R, S, ink)


def order(d, page, R, S, ink):
    """Two blocks side by side in ONE balloon whose places were exchanged. The pages keep their Japanese direction, so the right half is read first in English too."""
    grey = cv2.cvtColor(page, cv2.COLOR_RGB2GRAY); H, W = grey.shape
    job = {str(r.get("id")): r for r in json.load(open(d + "/job.json")).get("regions") or []} if os.path.exists(d + "/job.json") else {}
    inv = json.load(open(d + "/inventory.json")) if os.path.exists(d + "/inventory.json") else []
    ja = {str(e.get("id")): e.get("box") for L in ([inv] if isinstance(inv, list) else [v for v in inv.values() if isinstance(v, list)]) for e in L if isinstance(e, dict)}
    T = [r for r in R if r.get("mode") != "gloss" and str(r.get("role") or "") in ("dialogue", "thought", "narration", "shout", "") and ja.get(str(r["id"]))]
    if len(T) < 2 or ink is None: return []
    paper = ((grey > 200) | (cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.erode(paper, np.ones((3, 3), np.uint8)), connectivity=4); out = []

    def home(r):
        x0, y0, x1, y1 = [int(v * S) for v in r["ink_bbox"]]; v = lab[max(0, y0):y1, max(0, x0):x1]; v = v[v > 0]
        return int(np.bincount(v).argmax()) if v.size else 0
    at = {str(r["id"]): home(r) for r in T}
    for i, a in enumerate(T):
        for b in T[i + 1:]:
            c = at[str(a["id"])]
            if not c or c != at[str(b["id"])] or st[c, cv2.CC_STAT_AREA] > 0.12 * H * W: continue          # not one balloon (or open paper)
            A, B = (a, b) if (sum(ja[str(a["id"])][0::2]) > sum(ja[str(b["id"])][0::2])) != way.ltr() else (b, a)            # A is said first
            p, q, cap = A["ink_bbox"], B["ink_bbox"], 0.72 * float(A.get("size") or 20)
            if min(ja[str(A["id"])][3], ja[str(B["id"])][3]) - max(ja[str(A["id"])][1], ja[str(B["id"])][1]) <= 0: continue   # one above the other in Japanese too: the height already gives the order
            if ((q[0] + q[2]) / 2 < p[0] if way.ltr() else (p[0] + p[2]) / 2 < q[0]) and q[1] < p[3] + cap and p[1] < q[3] + cap:                                        # side by side, and the first one stands left
                out.append(dict(source="measured", kind="order", id=f"{A['id']}+{B['id']}", box=[min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])], at=None, text=" / ".join(A["lines"]) + " || " + " / ".join(B["lines"]),
                                what=f"two halves of one balloon have changed places: the original says \"{' '.join(A['lines'])}\" first, in the {'left' if way.ltr() else 'right'} half, and here it stands {'right' if way.ltr() else 'left'}. The page is still read from {'left to right' if way.ltr() else 'right to left'}: put each text back into its own half"))
    return out


# ------------------------------------------------------------------ looked at
HEAD = """You see places from one manga page before and after it was put into English, enlarged and numbered. In each pair the LEFT half is the Japanese original, the RIGHT half the finished English page: the Japanese was erased, the drawing under it repaired, English lettered in. {series}
The page goes to print next. We want to know what a reader who loves this artist would trip over, so that the letterer can mend it; every spot named costs somebody ten minutes, a real fault left in is seen by everybody. """
TAIL = """Often there is nothing to name.
Answer with a JSON list only, [] if all is well: {{"n": number of the pair, "box": [left, top, right, bottom] of the spot in the RIGHT half as fractions 0-1 of that half, "kind": "drawing", "lettering" or "words", "what": "what is wrong, at most 18 words", "weight": 3 (every reader stumbles), 2 (seen by a reader who looks at the picture), 1 (only seen when searched for)}}"""
