"""One size for a page's ordinary speech.

Each balloon used to be given the largest size it could hold, so on a page whose Japanese is all one size the English ran from 22 to 38 px: a short
line in a roomy balloon shouted, and the tight balloon beside it whispered. A letterer picks the page's size first. Here every ordinary line is fitted
as before, the page's size is the median of what they came to, and a line that came out larger is set again no larger than just above it. Nothing is
made smaller to match a tight balloon, and nothing falls well under the size of the lettering it replaces.

Left alone: shouts, narration, handwriting and signs (any face but the dialogue and thought faces), text in perspective or turned, and a region that
states its own "size" or "max_size" (or "even": false). A line the artist drew larger or smaller than the page's usual keeps that proportion.
"""
from __future__ import annotations

import numpy as np

ROLES = ("dialogue", "thought")
OVER = 1.04          # a line may stand this much above the page's size
FLOOR = 0.85         # and is never brought under this share of the source's characters
NEAR = 1.2           # source characters within this ratio of the usual size count as the usual size


def eligible(raw: dict, r: dict) -> bool:
    return (r.get("mode") in (None, "fit") and raw.get("shape") is not None and r.get("quad") is None and not r.get("rotate") and bool(r.get("_like"))
            and str(r.get("font")) in ROLES and not any(k in raw for k in ("size", "max_size")) and raw.get("even") is not False
            and r.get("even") is not False and bool(str(raw.get("text") or "").strip()) and not raw.get("skip"))


def limits(found: dict) -> tuple[float, dict]:
    """The page's size and, for each line that is to come down, the most it may be. `found`: id -> (the size it came to, its source characters)."""
    if len(found) < 3:
        return 0.0, {}
    usual = float(np.median([g for _, g in found.values()]))
    share = {i: (1.0 if 1 / NEAR <= g / usual <= NEAR else g / usual) for i, (_, g) in found.items()}
    page = float(np.median([s / share[i] for i, (s, _) in found.items()]))
    most = {i: max(OVER * page, FLOOR * usual) * share[i] for i in found}
    return page, {i: round(most[i], 1) for i, (s, _) in found.items() if s > 1.02 * most[i]}


def one_hand(report: list, reach: float = 6.0, least: float = 0.86) -> list:
    """Lines of one written text (a letter, a diary, a list on a sheet) that came out smaller than the lines round them: [(id, its size, the others')].
    A long line is made to fit by shrinking it, which nobody who writes a letter does; the reader sees a whisper that is not in the original."""
    L = [r for r in report if r.get("status") == "set" and r.get("role") == "hand" and r.get("ink_bbox") and r.get("size") and not r.get("rotated") and r.get("mode") in (None, "fit")]
    out, seen = [], set()
    for first in L:
        if id(first) in seen:
            continue
        sheet, todo = [], [first]
        while todo:
            a = todo.pop()
            if id(a) in seen:
                continue
            seen.add(id(a)); sheet.append(a); (ax0, ay0, ax1, ay1) = a["ink_bbox"]
            for b in L:
                bx0, by0, bx1, by1 = b["ink_bbox"]
                if id(b) not in seen and b.get("style") == a.get("style") and min(ax1, bx1) > max(ax0, bx0) and max(ay0, by0) - min(ay1, by1) < reach * max(a["size"], b["size"]):
                    todo.append(b)
        if len(sheet) < 3:
            continue
        usual = float(np.median([r["size"] for r in sheet]))
        out += [(r["id"], r["size"], usual) for r in sheet if r["size"] < least * usual]
    return out


def listed(job: dict, report: list) -> list:
    """The same for type set on a sheet, a screen or a sign (`"mode": "place"`), where each line's size was typed in by hand. A list or a forum post has one size,
    so a smaller difference counts than in handwriting. A line far smaller than the rest (a subtitle under a title) was meant."""
    by, L = {r.get("id"): r for r in job.get("regions") or []}, []
    for r in report:
        j = by.get(r.get("id")) or {}
        if r.get("mode") == "place" and j.get("style") and not any(j.get(k) for k in ("angle", "rotate", "quad")):
            L.append({**r, "role": "hand", "mode": "fit", "style": f"{j['style']} {j.get('fill')}"})
    return [(i, size, usual) for i, size, usual in one_hand(L, least=0.94) if size > 0.6 * usual]
