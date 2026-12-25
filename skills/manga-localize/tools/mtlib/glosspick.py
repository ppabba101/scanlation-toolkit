"""`mt glosspick`: somebody who can see the drawing chooses among the good places for each small word.

The planner (glossplan.py) measures: which effect a word is nearest to, how level it stands, whether it crosses a border. It cannot tell hair from a dark
wall or a face from white paper, and rules added for that go on for ever (2026-12-22: MUTTER on a head, MURMUR over a face, a cloth's edge taken for a
border). A model sees that at once but is poor at naming a spot in pixels. So each does its own part: the planner offers up to four places, each drawn on
the page, and the model picks one or refuses them all. A pick is written into the job as "at" with "at_fixed"; "none" leaves the planner's place and is printed
for the agent to look at."""
from __future__ import annotations

import json
import re

import cv2
import numpy as np
from PIL import Image

from . import gloss, letter
from .read import _ask

PROMPT = """A manga page keeps its hand-drawn Japanese sound effects, and a small English word goes beside each one. Each numbered row shows ONE effect: it is the lettering inside the thin blue corners. The tiles A, B, C, D of a row are the same spot with its English word ({words}) tried in different places; everything else is the same.
For each row choose the tile a careful letterer would print. What matters, in this order:
1. The word does not cover a face, head, hair, hand or body in the foreground, a balloon, or a detail the panel is about. Background, clothes far from the face, tone, the gutter and the margin are fine.
2. A reader knows at once that the word belongs to the effect in the blue corners and not to another effect near it.
3. It stands in the same panel as its effect, or on the blank margin.
4. It is easy to read and sits level with the effect, close to it.
If two are equally good choose the earlier letter. If every tile breaks point 1 or 2 answer "none".
Answer with JSON only: [{{"row": 1, "pick": "A", "why": "at most eight words"}}]"""


def _tile(page: np.ndarray, words: list, box: list, view: tuple, size: tuple, tag: str) -> np.ndarray:
    im = page.copy()
    for img, (x, y) in words:
        x, y = max(0, int(x)), max(0, int(y))
        a = np.asarray(img)[: im.shape[0] - y, : im.shape[1] - x].astype(np.float32)
        p = im[y:y + a.shape[0], x:x + a.shape[1]]
        p[:] = np.round(p * (1 - a[..., 3:] / 255) + a[..., :3] * a[..., 3:] / 255)
    x0, y0, x1, y1 = box
    k = max(8, min(x1 - x0, y1 - y0) // 4)
    for x, y, sx, sy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        cv2.line(im, (x - 4 * sx, y - 4 * sy), (x + k * sx, y - 4 * sy), (0, 90, 255), 3)
        cv2.line(im, (x - 4 * sx, y - 4 * sy), (x - 4 * sx, y + k * sy), (0, 90, 255), 3)
    c = im[view[1]:view[3], view[0]:view[2]]
    z = min(size[0] / c.shape[1], size[1] / c.shape[0])
    c = cv2.resize(c, None, fx=z, fy=z, interpolation=cv2.INTER_AREA if z < 1 else cv2.INTER_CUBIC)
    out = np.full((size[1] + 34, size[0] + 8, 3), 225, np.uint8)
    out[34:34 + c.shape[0], :c.shape[1]] = c
    cv2.putText(out, tag, (6, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (200, 0, 0), 2, cv2.LINE_AA)
    return out


def pick(page: np.ndarray, job: dict, base_dir: str, styles_given, model: str, timeout: int = 150, show: str | None = None) -> dict:
    """{id: {"pick": n or None, "at", "size", "lines", "why", "of": how many}} for the words with more than one place. `page` carries no small words."""
    H, W = page.shape[:2]
    defaults, styles, _ = letter.load_sheet(job, base_dir, styles_given)
    ground, cfg, src = gloss.Ground(page), gloss.settings(job, defaults), {}

    def face(x):
        y = {k: v for k, v in x.items() if k not in ("mode", "shape", "quad", "like", "caps")}
        if cfg["font"] and "font" not in x and "style" not in x:
            y["font"] = cfg["font"]
        r, _, f, _ = letter.resolve_region(y, job, defaults, styles, base_dir, (H, W), src)
        return r, f
    plan = gloss.plan_page(job, ground, cfg, base_dir, face)
    by = {x["id"]: x for x in job["regions"]}

    def drawn(i, c):
        r, f = face(by[i])
        x0, y0, x1, y1 = c["box"]
        thick = plan[i]["_planned"].get("heavy", 0.0) * c["size"]
        dark = bool(ground.unclear(max(0, x0), max(0, y0), min(W, x1), min(H, y1))[1] > 0.5)
        fill, edge = (ground.paper, ground.ink) if dark else ((17, 17, 17), ground.paper)
        return gloss.render([letter._caps(r, ln, f) for ln in c["lines"]], f, c["size"], tuple(fill), max(1.0, round(0.1 * c["size"])), edge, float(r.get("line_spacing", 1.12)), thick), (x0, y0)
    ask = [i for i, p in plan.items() if len(p["_planned"]["choices"]) > 1 and not by[i].get("at_fixed")]
    out: dict = {}
    for k in range(0, len(ask), 4):
        part, rows = ask[k:k + 4], []
        for n, i in enumerate(part, 1):
            ch, box = plan[i]["_planned"]["choices"], gloss.where(by[i], base_dir, (H, W))[0]
            v = np.array([box] + [c["box"] for c in ch])
            m = 90
            view = (max(0, v[:, 0].min() - m), max(0, v[:, 1].min() - m), min(W, v[:, 2].max() + m), min(H, v[:, 3].max() + m))
            rest = [drawn(j, plan[j]["_planned"]["choices"][0]) for j in plan if j != i]
            tiles = [_tile(page, rest + [drawn(i, c)], box, view, (470, 420), f"{n} {'ABCD'[q]}") for q, c in enumerate(ch)]
            tiles += [np.full_like(tiles[0], 225)] * (4 - len(tiles))
            rows.append(np.hstack(tiles))
        sheet = np.vstack(rows)
        if show:
            cv2.imwrite(f"{show}-{k // 4}.png", sheet[..., ::-1])
        words = "; ".join(f"row {n}: {' '.join(plan[i]['lines']).upper()}" for n, i in enumerate(part, 1))
        m = re.search(r"\[.*\]", _ask(model, PROMPT.format(words=words), Image.fromarray(sheet), timeout, "glosspick"), re.S)
        if not m:
            raise ValueError("the reader gave no list")
        for e in json.loads(m.group(0)):
            n = int(e.get("row", 0))
            if not 1 <= n <= len(part):
                continue
            i, a = part[n - 1], str(e.get("pick", "")).strip().upper()[:1]
            ch = plan[i]["_planned"]["choices"]
            q = "ABCD".find(a) if a else -1
            ok = 0 <= q < len(ch) and str(e.get("pick")).lower() != "none"
            c = ch[q] if ok else ch[0]
            out[i] = {"pick": q if ok else None, "at": c["at"], "size": c["size"], "lines": c["lines"], "why": str(e.get("why", ""))[:80], "of": len(ch)}
    return out


def cmd_glosspick(a) -> None:
    from .common import load_rgb
    base = letter.os.path.dirname(letter.os.path.abspath(a.job))
    job = json.load(open(a.job, encoding="utf-8"))
    try:
        got = pick(load_rgb(a.image), job, base, a.styles, a.model, a.timeout, a.show)
    except Exception as e:  # noqa: BLE001
        print(f"glosspick: NOT DONE, the reader did not answer ({str(e)[:120]}). The planner's places stand; look at them yourself.")
        return
    moved = 0
    for x in job["regions"]:
        v = got.get(x.get("id"))
        if v is None:
            continue
        if v["pick"] is None:
            print(f"  {x['id']} \"{x['text']}\": no place offered is good ({v['why']}). LOOK: give \"at\" with \"at_fixed\": true, or a shorter word.")
            continue
        x.update(at=[round(c, 1) for c in v["at"]], at_fixed=True, lines=v["lines"], size=v["size"])
        moved += v["pick"] > 0
    tmp = a.job + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(job, f, ensure_ascii=False, indent=1)
    letter.os.replace(tmp, a.job)
    print(f"glosspick: {len(got)} words judged on the drawing, {moved} moved from the planner's first place; written to {a.job}. Run `letter` now.")
