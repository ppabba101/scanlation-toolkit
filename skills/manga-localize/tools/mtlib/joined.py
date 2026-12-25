"""The lobes of a joined balloon, lettered as the one piece of speech they are.

`balloons` cuts a joined balloon at its neck and writes `"joined_with": [ids]` on each lobe's region. Fitted
alone, each lobe takes the largest size its own words allow, and the two halves of one balloon come out at
two sizes. Letterers set them at one. This module does three things for such regions:

  one size    every lobe is fitted alone and unsqueezed; the smallest of those sizes is the balloon's size, and
              the other lobes are fitted again with that as their largest (their breaks are worked out anew
              for it). Type is narrowed in none of them, or, when a lobe does not fit at full width, in all of
              them by the same amount.
  the cut     the edge a lobe shares with its neighbour is a cut, not an outline the artist drew: there is no
              line there to keep the two blocks apart, so the block keeps a wider margin on that side.
  the words   the report says the block is centred on its lobe and which lobes it was sized with.

Only lobes that are the same kind of lettering are sized together: the same style and face, and source
characters within about 15% of each other. A whisper joined to a shout keeps its own size.

The size is worked out from the job, whatever part of it one run sets, so a lobe re-lettered alone comes out
as it did with its neighbour. Tried on drawn pages only.
"""
from __future__ import annotations

import re

import cv2
import numpy as np

GLYPH_WITHIN = 1.15      # source character sizes this close are the same lettering
CUT_SHARE = 0.4          # the extra margin at a cut, as a share of the source character size (or of max_size)


def mates(raw: dict) -> list[str]:
    """The regions whose texts stand in the same balloon as this one's, parted at a seam or not."""
    return [str(x) for k in ("joined_with", "shares_balloon_with") for x in raw.get(k) or [] if str(x) != str(raw.get("id"))]


def partners(raw: dict, job: dict) -> list[dict]:
    """The other lobes this region names that are in the job and have a shape."""
    want = mates(raw)
    return [x for x in job.get("regions", []) if isinstance(x, dict) and str(x.get("id")) in want
            and x.get("id") != raw.get("id") and x.get("shape") is not None]


def clear_of_cut(mask: np.ndarray, r: dict, raw: dict, job: dict, base_dir: str, hw: tuple) -> tuple[np.ndarray, int]:
    """The lobe with a strip taken off along each cut it shares with a neighbour, and how wide the strip is.

    The outline of a balloon keeps the lettering off the next balloon's by itself: the line is there and the
    margin is measured from it. A cut has no line. Keeping the ordinary margin from it leaves two blocks one
    margin each from an edge nobody can see, which reads as one block."""
    from .letter import shape_mask
    ref = (r.get("_like") or {}).get("glyph") or r.get("max_size") or 15
    extra = int(round(float(r["cut_margin"]) if r.get("cut_margin") is not None else max(float(r.get("margin", 4)), CUT_SHARE * float(ref))))
    if extra <= 0 or not mask.any():
        return mask, 0
    out, cut_any = mask, False
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * extra + 1, 2 * extra + 1))
    touch = np.ones((3, 3), np.uint8)
    for p in partners(raw, job):
        try:
            pm = shape_mask(p["shape"], hw, base_dir)
        except SystemExit:
            raise
        except Exception:  # noqa: BLE001
            continue
        if not (cv2.dilate(pm.astype(np.uint8), touch).astype(bool) & mask).any():
            continue                                         # named, but the two shapes do not meet: no cut between them
        out = out & ~cv2.dilate((pm & ~mask).astype(np.uint8), k).astype(bool)
        cut_any = True
    if not cut_any:
        return mask, 0
    if out.sum() < 0.5 * mask.sum():                         # a lobe so small the strip would take half of it keeps its shape
        return mask, 0
    return out, extra


def eligible(raw: dict) -> bool:
    """A lobe the typesetter fits into a shape, with words to set."""
    return bool(mates(raw) and raw.get("shape") is not None and raw.get("quad") is None
                and raw.get("mode") in (None, "fit") and not raw.get("skip") and not raw.get("rotate")
                and str(raw.get("text") or "").strip())


def _alike(a: dict, b: dict) -> bool:
    ga, gb = (a["r"].get("_like") or {}).get("glyph"), (b["r"].get("_like") or {}).get("glyph")
    if (ga is None) != (gb is None):
        return False
    if ga and gb and max(ga, gb) > GLYPH_WITHIN * min(ga, gb):
        return False
    return a["raw"].get("style") == b["raw"].get("style") and a["fpath"] == b["fpath"]


def groups(members: dict, alike: bool = True) -> list[list]:
    """The lobes to size together: {id: member} -> lists of ids, in job order. Two lobes are together when one
    names the other and (with `alike`) they are the same kind of lettering."""
    ids = list(members)
    parent = {i: i for i in ids}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in ids:
        for j in mates(members[i]["raw"]):
            j = next((k for k in ids if str(k) == j), None)
            if j is not None and j != i and (not alike or _alike(members[i], members[j])):
                parent[root(i)] = root(j)
    out: dict = {}
    for i in ids:
        out.setdefault(root(i), []).append(i)
    return [g for g in out.values() if len(g) > 1]


UNSEEN = 1.15           # two sizes this far apart in one balloon still read as one


def names_in(texts: list) -> set:
    """The words of a page that are names: written with a capital where no sentence begins. (No list of names is kept anywhere.)"""
    out = set()
    for t in texts:
        w = str(t or "").split()
        for a, b in zip(w, w[1:]):
            if re.match(r"[\"'(]*[A-Z][a-z]{2}", b) and not re.search(r"[.!?\u2026:][\"'\u201d\u2019)]*$", a) and re.search(r"[a-z]", a + b):
                out.add(re.sub(r"[^A-Za-z]|'[Ss]\b", "", b).upper())
    return out


def _is_name(word: str, names: set) -> bool:
    return re.sub(r"[^A-Za-z]|'[Ss]\b", "", word).upper() in names


def set_together(group: list, members: dict, page: np.ndarray | None, base_dir: str) -> dict | None:
    """The texts of one balloon set in one go (together.py): {id: {"result", "size", "scale_x", "with", "placed": True}} as `size_together`,
    or None where that is not to be done: a text whose place or size the job states itself, or no setting found."""
    from . import lobes, together
    from .letter import _caps, choose_wording, font_safe, hyphen_points, needless_lines, shape_mask
    ms = [members[i] for i in group]
    if any(m["raw"].get(k) is not None for m in ms for k in ("center", "center_on", "size", "cut_margin")):
        return None
    try:
        hw = ms[0]["mask"].shape
        shapes = [shape_mask(m["raw"]["shape"], hw, base_dir) for m in ms]
        likes = [shape_mask({"mask": m["raw"]["like"]}, hw, base_dir) if m["raw"].get("like") else s for m, s in zip(ms, shapes)]
        parts, seam = lobes.halves(shapes, likes)
    except (Exception, SystemExit):  # noqa: BLE001  (a mask that is missing is reported where it is used)
        return None
    said = ""
    glyph = [(m["r"].get("_like") or {}).get("glyph") for m in ms]
    most = [float(m["r"]["max_size"]) for m in ms]
    page_speech = [float(m.get("page_size") or 0) for m in ms]                  # what the page's other balloons came out at, once that is known
    goal = [min(a, max(float(g), e)) if g else a for a, g, e in zip(most, glyph, page_speech)]      # as large as the source's characters, or as the balloons around it
    alike = len({m["raw"].get("style") for m in ms}) == 1 and ms[0]["raw"].get("style") is not None      # the job calls them one kind of lettering
    # (three or four characters are too few to measure a size on: ですか came out at 31 px beside a name at 51, in lettering of one size; the
    # page's usual size stands in for them where the two are within 1.7 of each other)
    few = [len(re.sub(r"[\s…‥・.。、,!?！？ー〜~\-―─「」『』()（）]", "", str(m["raw"].get("ja") or ""))) for m in ms]
    page_ = float(ms[0].get("usual") or 0)
    if alike and page_ and any(glyph):
        glyph = [page_ if not g or (0 < n <= 4 and 1 / 1.7 < g / page_ < 1.7) else g for g, n in zip(glyph, few)]
        goal = [g if 0 < n <= 4 else min(b, g) for b, g, n in zip(goal, glyph, few)]
    if all(glyph) and (max(glyph) <= GLYPH_WITHIN * min(glyph) or (alike and max(glyph) <= 1.7 * min(glyph))) or not any(glyph):
        # the same kind of lettering: one size. Where the two measure apart in one style (reading aids run into a column make it look wider), the
        # page's usual size has the casting vote.
        one = float(np.median(goal + [page_])) if page_ and all(glyph) and max(glyph) > GLYPH_WITHIN * min(glyph) else float(np.mean(goal))
        goal = [one] * len(ms)
    most = [max(a, b) for a, b in zip(most, goal)]
    usual = [g for g in glyph if g]
    readable = min([float(m["r"].get("_readable") or 0) for m in ms])

    def words(m, short=False, cut=None):
        r, raw = m["r"], m["raw"]
        lines = None if short else r.get("lines")
        if lines and needless_lines(r, raw):
            lines = None
        text = font_safe(str(raw["text_short"]), m["fpath"]) if short else r["text"]
        if not lines and "\n" in text:
            lines = text.split("\n")
        if lines:
            lines = _caps(r, "\n".join(lines), m["fpath"]).split("\n")
            text = " ".join(lines)
        else:
            text = _caps(r, " ".join(text.split()), m["fpath"])
        if cut:
            w = text.split()
            w[cut[0]] = w[cut[0]][:cut[1]] + "-" + w[cut[0]][cut[1]:]
            text = " ".join(w)
        return text, lines

    def texts_as(short=False, cut=None, goals=None):                          # cut: (which text, which word, where) for a word broken with a hyphen
        T = []
        for n, m in enumerate(ms):
            here = cut[1:] if cut and cut[0] == n else None
            text, lines = words(m, short and bool(m["raw"].get("text_short")), here)
            hy = ()
            if here:
                before = " ".join(text.split()[:here[0]])
                hy = (len(together.Words(before, before, m["fpath"]).part) + 1 if before else 1,)
            T.append({"text": text, "written": str(m["raw"].get("text_short") if short and m["raw"].get("text_short") else m["raw"].get("text") or ""),
                      "fpath": m["fpath"], "most": most[n], "goal": (goals or goal)[n], "least": min(float(m["r"]["min_size"]), most[n]), "spacing": float(m["r"]["line_spacing"]),
                      "stroke": float((m["r"].get("stroke") or {}).get("width", 0)), "lines": lines, "margin": float(m["r"].get("margin", 4)) if m["r"].get("_own_margin") else 0.0,
                      "hyphens": hy, "sx": float(m["raw"]["scale_x"]) if m["raw"].get("scale_x") else None, "at": middle[n]})
        return T

    def lay(**how):
        T = texts_as(**how)
        return together.layout(T, parts, page, seam), T

    middle = [(float(xx.min() + xx.max()) / 2, float(yy.min() + yy.max()) / 2) if len(yy) else None for yy, xx in (np.nonzero(k) for k in likes)]
    if len(set(goal)) > 1:                                   # two kinds of lettering keep their proportion, but as the balloon lets each of them be:
        # a cry that is far larger than its half allows would pull the small word beside it down
        own = [together.layout([t], [p_], page, seam) for t, p_ in zip(texts_as(), parts)]
        goal = [min(g, o["size"]) if o else g for g, o in zip(goal, own)]
    got, T = lay()
    if got is not None and len(set(goal)) == 1 and got["size"] < 0.85 * goal[0]:
        # One long word in a narrow half (YESTERDAY.) can hold the whole balloon down. The others may then stand a little larger, by no more than
        # the eye takes for one size.
        for n in range(len(ms)):
            goal2 = [g / UNSEEN if j == n else g for j, g in enumerate(goal)]
            alt, T2 = lay(goals=goal2)
            if alt is not None and alt["fits"][n]["size"] >= 0.97 * got["size"] and alt["size"] >= 1.1 * got["size"]:
                got, T = alt, T2
                break
    note = [""] * len(ms)
    small = lambda g: g is None or (g["size"] < readable) or (usual and g["size"] < 0.55 * min(usual))
    if small(got) and any(m["raw"].get("text_short") for m in ms):
        alt, T2 = lay(short=True)
        if alt is not None and (got is None or alt["size"] >= 1.12 * got["size"]):
            got, T = alt, T2
            note = ["   [text_short used: the full lines leave no readable size in the balloon they share]" if m["raw"].get("text_short") else "" for m in ms]
    hyph = [""] * len(ms)
    names = ms[0].get("names") or set()
    if small(got) and not any(note):
        long = max(((len(w.strip(".,!?~-\u2026")), n, j) for n, t in enumerate(T) if not t["lines"] and not ms[n]["r"].get("_no_break")
                    for j, w in enumerate(t["text"].split()) if not _is_name(w, names)), default=(0, 0, 0))
        if long[0] >= 7:
            w = T[long[1]]["text"].split()[long[2]]
            for at in hyphen_points(w)[:2]:
                alt, T2 = lay(cut=(long[1], long[2], at))
                if alt is not None and (got is None or alt["size"] >= 1.15 * got["size"]):
                    got, T = alt, T2
                    hyph[long[1]] = f"   <-- hyphenated {w[:at]}-{w[at:]} to gain size: check it reads, or set \"lines\" yourself"
                    break
    if got is None:
        return None
    if len(set(goal)) > 1 and not any(note):
        # a small aside beside a line, in a strip of the balloon or half on the drawing: in one go it can come out far smaller than by itself. Then each is set by itself.
        for m, f in zip(ms, got["fits"]):
            alone = choose_wording(m["r"], m["raw"], m["mask"], m["fpath"], m["centred_on"])[0]
            if alone is not None and f["size"] < 0.9 * alone["size"]:
                return None
    return {i: {"goal": goal[n], "result": (f, "its lobe", hyph[n], ({**m["r"], "text": T[n]["text"]} if note[n] else m["r"]), note[n] + said),
                "size": f["size"], "scale_x": got["sx"], "with": [j for j, g in zip(group, got["fits"]) if j != i and abs(g["size"] - f["size"]) < 0.05] or None, "placed": True}
            for n, (i, m, f) in enumerate(zip(group, ms, got["fits"]))}


def _ink_box(f: dict) -> tuple | None:
    try:
        return (f["cx"] - f["block_w"] / 2, f["top"], f["cx"] + f["block_w"] / 2, f["top"] + f["block_h"])
    except KeyError:
        return None


def larger_apart(group: list, members: dict, got: dict) -> dict | None:
    """Each text fitted to its own half by itself, at one size, where that is plainly larger than the joint setting and the two stand clear of
    each other. Pairs that were even already came out 7-14% smaller from the joint setting (11 of 171 pairs)."""
    if any(q["result"][2] or q["result"][4] for q in got.values()):
        return None                                                  # a word was broken or the short wording taken: that has its reason
    try:
        alt = size_together(group, members)
    except (Exception, SystemExit):  # noqa: BLE001
        return None
    if not alt or any(q["scale_x"] != 1.0 or q["result"][0] is None or q["result"][2] or q["result"][4] for q in alt.values()):
        return None
    if alt[group[0]]["size"] < 1.04 * max(q["size"] for q in got.values()):
        return None
    names = members[group[0]].get("names") or set()
    drawn = []
    for i in group:
        f = alt[i]["result"][0]
        if abs(f["size"] - alt[i]["size"]) > 0.3 or any(ln.rstrip().endswith("-") for ln in f["lines"]):
            return None
        drawn.append(_ink_box(f))
    if any(b is None for b in drawn):
        return None
    room = 0.45 * alt[group[0]]["size"]
    for n, p in enumerate(drawn):
        for q in drawn[n + 1:]:
            if max(q[0] - p[2], p[0] - q[2], q[1] - p[3], p[1] - q[3]) < room:
                return None
    return alt                                                       # placed as a text by itself is: the loop in letter.py settles each in its half


def size_together(group: list, members: dict) -> dict | None:
    """One size for the lobes of a group: {id: {"result": (fit, centred_on, hyphen note, region, wording note),
    "size": the shared size, "scale_x": the shared width, "with": the other ids}}, or None when no width down
    to the floor lets every lobe fit, in which case each is left to be fitted on its own."""
    from .letter import SQUEEZE_STEPS, choose_wording

    def fit_at(m: dict, sx: float, cap: float | None = None):
        raw = m["raw"]
        own = raw.get("scale_x")                             # a width the job states for a lobe is that lobe's own
        r = dict(m["r"])
        if not own:
            r["_sx"] = sx
        if cap is not None:
            r["max_size"] = cap
            r["min_size"] = min(float(r["min_size"]), cap)
        return choose_wording(r, raw if own else {**raw, "scale_x": sx}, m["mask"], m["fpath"], m["centred_on"])

    for sx in (1.0,) + tuple(SQUEEZE_STEPS):
        got = {i: fit_at(members[i], sx) for i in group}
        if all(v[0] is not None for v in got.values()):
            break
    else:
        return None
    size = min(v[0]["size"] for v in got.values())
    out = {}
    for i in group:
        res = got[i]
        if res[0]["size"] > size + 1e-6:
            capped = fit_at(members[i], sx, size)
            if capped[0] is not None:
                res = capped
        out[i] = {"result": res, "size": size, "scale_x": sx, "with": [j for j in group if j != i]}
    return out


def centred_label(centred_on, raw: dict, sized_with: list) -> str:
    """What the report says a lobe's block is centred on, in place of "the balloon"."""
    names = ", ".join(mates(raw))
    base = "its lobe" if (not centred_on or str(centred_on).startswith("the balloon") or centred_on == "its lobe") else str(centred_on) if "half" in str(centred_on) else f"{centred_on}, in its lobe"
    return f"{base} (joined with {names})" + (f", sized with {', '.join(str(x) for x in sized_with)}" if sized_with else "")
