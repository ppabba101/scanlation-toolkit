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

import cv2
import numpy as np

GLYPH_WITHIN = 1.15      # source character sizes this close are the same lettering
CUT_SHARE = 0.4          # the extra margin at a cut, as a share of the source character size (or of max_size)


def partners(raw: dict, job: dict) -> list[dict]:
    """The other lobes this region names that are in the job and have a shape."""
    want = [str(x) for x in raw.get("joined_with") or []]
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
    return bool(raw.get("joined_with") and raw.get("shape") is not None and raw.get("quad") is None
                and raw.get("mode") in (None, "fit") and not raw.get("skip") and not raw.get("rotate")
                and str(raw.get("text") or "").strip())


def _alike(a: dict, b: dict) -> bool:
    ga, gb = (a["r"].get("_like") or {}).get("glyph"), (b["r"].get("_like") or {}).get("glyph")
    if (ga is None) != (gb is None):
        return False
    if ga and gb and max(ga, gb) > GLYPH_WITHIN * min(ga, gb):
        return False
    return a["raw"].get("style") == b["raw"].get("style") and a["fpath"] == b["fpath"]


def groups(members: dict) -> list[list]:
    """The lobes to size together: {id: member} -> lists of ids, in job order. Two lobes are together when one
    names the other and they are the same kind of lettering."""
    ids = list(members)
    parent = {i: i for i in ids}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in ids:
        for j in (str(x) for x in members[i]["raw"].get("joined_with") or []):
            j = next((k for k in ids if str(k) == j), None)
            if j is not None and j != i and _alike(members[i], members[j]):
                parent[root(i)] = root(j)
    out: dict = {}
    for i in ids:
        out.setdefault(root(i), []).append(i)
    return [g for g in out.values() if len(g) > 1]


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
    names = ", ".join(str(x) for x in raw.get("joined_with") or [])
    base = "its lobe" if (not centred_on or str(centred_on).startswith("the balloon")) else f"{centred_on}, in its lobe"
    return f"{base} (joined with {names})" + (f", sized with {', '.join(str(x) for x in sized_with)}" if sized_with else "")
