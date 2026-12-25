"""`mt capacity`: how much English each balloon holds, said before the English is written.

A line that turns out too long for its balloon is found only after it has been translated, and what is left
then is shrinking the type or cutting the line. This command gives the number first: for each region, how many
characters and lines of ordinary English set at the dialogue size, and what size a longer line would come down
to. It asks the typesetter itself (letter.fit_text, on the region exactly as `letter` would prepare it), with a
passage of plain English as the filler, so a line within the figure does set at that size.

Characters are a rough unit: letters differ in width and words break differently, so two lines of the same
length can fit differently. The figure is for choosing between two wordings. It is never a reason to drop
meaning from a line.
"""
from __future__ import annotations

import json
import math
import os

from . import letter, typeface
from .common import die, load_rgb, write_json

# Ordinary dialogue, written for this file: word lengths and letters as English speech has them.
PASSAGE = ("We should leave before the rain gets any worse and find somewhere warm to wait until morning. "
           "I told you this would happen if we took the long road home, but nobody ever listens to me. "
           "There is still time to turn back and ask the old man what he saw that night. "
           "Maybe he was wrong about the bridge, or maybe the river changed its mind again. "
           "Either way I am not going to stand here in the cold and argue with you about it. "
           "Bring the lamp, keep your voice down, and stay close behind me until we reach the gate. "
           "If anyone asks, we were only looking for the cat that ran off after supper yesterday.").split()
MOST = 120                  # words: past this a region is a page of prose, not a balloon
NARROW = 10                 # characters a line: at or under this, word length matters more than the count


def filler(n: int) -> str:
    """The first n words of the passage (it repeats if n is larger than it is)."""
    return " ".join(PASSAGE[i % len(PASSAGE)] for i in range(n))


def _set(r: dict, raw: dict, mask, fpath: str, centred_on, text: str, size: float):
    """The text fitted as `letter` would fit it with this as the largest size: (fit or None, hyphenated)."""
    rr = {k: v for k, v in r.items() if k not in ("lines", "text_short")}
    rr.update(text=letter.font_safe(text, fpath), max_size=size, min_size=min(float(r["min_size"]), size))
    raw2 = {k: v for k, v in raw.items() if k not in ("lines", "text_short", "text")}
    fit, _, hyph = letter.fit_text(rr, raw2, mask, fpath, centred_on)
    return fit, bool(hyph)


def _at_exactly(r: dict, mask, fpath: str, centred_on, text: str, size: float):
    """The text laid out at exactly this size and no other: (layout or None, settled).

    The full fit starts at the largest size and works down through every smaller one, hyphenating and
    narrowing as it goes, so asking it about a line that is far too long is slow. Two things can be told from
    the first size alone. If there is no layout at it, the full fit cannot come back at it (None, settled). If
    there is one that sits centred where the region puts it, unshifted and within the cover the source
    lettering had, the full fit stops there and returns that very layout (layout, settled). Anything else (a
    block that had to be moved off its centre or slid sideways, a width the job states) is left to the full fit
    (not settled)."""
    q = {k: v for k, v in r.items() if k not in ("lines", "text_short")}
    q.update(text=letter.font_safe(text, fpath), max_size=size, min_size=size)
    if not q.get("_own_margin"):                                    # the clear space the full fit keeps at this size
        q["margin"] = max(float(q["margin"]), letter.EDGE_GAP * size)
    fit = letter._fit_core(q, mask, fpath, 1.0, shift=False)        # the first thing the full fit tries
    if fit is not None and fit["off"] == 0.0 and not fit.get("over_cap") and float(q.get("_sx", 1.0)) == 1.0:
        return fit, True
    if fit is None:
        fit = letter.fit_region(q, mask, fpath, 1.0)                # slid sideways
    if fit is None and centred_on == "source lettering":           # the full fit also tries the shape's own centre
        fit = letter.fit_region({k: v for k, v in q.items() if k != "center"}, mask, fpath, 1.0)
    return fit, fit is None


def _at_size(fit, hyph: bool, size: float, raw: dict) -> bool:
    """Set at the full size, at the face's own width, with no word broken."""
    return (fit is not None and fit["size"] >= size - 1e-6 and not hyph
            and fit.get("sx", 1.0) >= float(raw.get("scale_x") or 1.0) - 1e-6)


def measure(r: dict, raw: dict, mask, fpath: str, centred_on, size: float, words_asked: list[int] | None) -> dict:
    """One region's capacity at `size`, and the size a longer line would set at."""
    def holds(n: int):
        fit, settled = _at_exactly(r, mask, fpath, centred_on, filler(n), size)
        if settled:
            return fit
        fit, hyph = _set(r, raw, mask, fpath, centred_on, filler(n), size)
        return fit if _at_size(fit, hyph, size, raw) else None

    best, lo, hi = None, 0, 1                     # lo words fit (0: none tried yet), hi words do not
    while hi <= MOST:
        f = holds(hi)
        if f is None:
            break
        best, lo, hi = f, hi, hi * 2
    hi = min(hi, MOST + 1)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        f = holds(mid)
        if f is not None:
            best, lo = f, mid
        else:
            hi = mid
    lines = [ln.upper() if r.get("caps", True) else ln for ln in best["lines"]] if best else []
    out = {"size": round(size, 1), "words": lo, "chars": len(filler(lo)) if lo else 0, "lines": len(lines),
           "chars_per_line": max((len(ln) for ln in lines), default=0), "line_chars": [len(ln) for ln in lines],
           "sample": filler(lo) if lo else "", "min_size": float(r["min_size"])}
    # In a narrow balloon one long word decides what fits, and the count of characters says much less.
    out["narrow"] = bool(lo) and out["chars_per_line"] <= NARROW
    # with nothing asked: one and a half times and twice what it holds; for a region that holds next to nothing
    # (large source characters in a narrow balloon), short lines of the lengths dialogue has
    asked = words_asked or (sorted({math.ceil(lo * 1.5), lo * 2}) if lo >= 4 else [4, 8, 12])
    out["at_words"] = []
    for n in asked:
        fit, hyph = _set(r, raw, mask, fpath, centred_on, filler(n), size)
        out["at_words"].append({"words": n, "chars": len(filler(n)),
                                "size": round(float(fit["size"]), 1) if fit is not None else None,
                                "width": round(float(fit.get("sx", 1.0)), 2) if fit is not None else None,
                                "hyphenated": hyph if fit is not None else None})
    return out


def cmd_capacity(a) -> None:
    page = load_rgb(a.image)
    H, W = page.shape[:2]
    if a.job:
        if not os.path.isfile(a.job):
            die(f"no job file at {a.job}: give the job whose regions have a \"shape\", or the interiors themselves with --mask")
        with open(a.job) as f:
            job = json.load(f)
        base_dir = os.path.dirname(os.path.abspath(a.job))
    elif a.mask:
        base_dir = os.getcwd()
        job = {"regions": [{"id": os.path.basename(m).split(".")[0], "shape": {"mask": os.path.abspath(m)}} for m in a.mask]}
        ids = [r["id"] for r in job["regions"]]
        if len(set(ids)) != len(ids):               # b1.int.png and b1.text.png would both be "b1"
            for r, m in zip(job["regions"], a.mask):
                r["id"] = os.path.splitext(os.path.basename(m))[0]
    else:
        die("capacity needs the regions to measure: --job job.json (regions with a \"shape\"), or --mask FILE once per balloon interior")
    for key, val in (("font", a.font), ("style", a.style)):
        if val:
            for r in job["regions"]:
                r.setdefault(key, val)
    if a.min_size or a.margin is not None:
        job["defaults"] = {**job.get("defaults", {}), **({"min_size": a.min_size} if a.min_size else {}),
                           **({"margin": a.margin} if a.margin is not None else {})}
    defaults, styles, sheets = letter.load_sheet(job, base_dir, getattr(a, "styles", None))
    only = set(a.only.split(",")) if a.only else None
    try:
        asked = sorted({int(x) for x in a.words.split(",") if x.strip()}) if a.words else None
    except ValueError:
        die(f"--words takes whole numbers separated by commas (--words 12,20), not {a.words!r}")
    if asked and min(asked) < 1:
        die("--words counts words: give numbers of 1 or more")
    acronyms = typeface.ACRONYMS | {str(x).upper() for x in job.get("acronyms", [])}
    src: dict = {}
    rows = []
    for raw in job["regions"]:
        if only and raw.get("id") not in only:
            continue
        if raw.get("skip") or "shape" not in raw or raw.get("quad") is not None or raw.get("mode") == "place":
            continue                                  # only what `letter` fits into a shape has a capacity
        letter.require_styles([raw], styles, sheets, base_dir)     # measured in a default face it would promise the wrong room
        r, st_def, fpath, _ = letter.resolve_region(raw, job, defaults, styles, base_dir, (H, W), src)
        r["_acronyms"] = acronyms
        mask, centred_on, _ = letter.place_in_shape(r, raw, base_dir, (H, W), job)      # a lobe keeps its wider margin at the cut
        if not mask.any():
            die(f"region {raw['id']}: its shape is empty on this {W}x{H} page; check the mask file or the shape's coordinates")
        top = float(r["max_size"])
        if a.size:
            size, size_from = float(a.size), "--size"
        elif "max_size" in raw or "max_size" in st_def or not r.get("_like"):
            size = top
            size_from = "the region" if "max_size" in raw else "its style" if "max_size" in st_def else "the job's defaults"
        else:
            # Set like its source: `letter` lets the English grow a quarter past the source characters and
            # comes down from there in half pixels. The size to plan for is the source characters' own, taken
            # on those same half-pixel steps so that `letter` passes through exactly it.
            glyph = float(r["_like"]["glyph"])
            size = max(float(r["min_size"]), top - 0.5 * math.ceil((top - glyph) / 0.5 - 1e-9))
            size_from = f"its source lettering (characters about {glyph:g} px)"
        row = {"id": raw["id"], "font": os.path.basename(fpath), "style": raw.get("style"), "size_from": size_from,
               **measure(r, raw, mask, fpath, centred_on, size, asked)}
        text = str(raw.get("text") or "").strip()
        if text:                                      # a line already written: how it stands against the figure
            row["text_chars"] = len(text)
            row["text_over"] = max(0, len(text) - row["chars"])
        rows.append(row)
    if not rows:
        die("no region to measure: capacity takes regions that have a \"shape\" (mask, ellipse, box or poly); "
            "sound effects, lettering on a surface and skipped regions have none"
            + (f"; --only {a.only} matched nothing" if only else ""))
    for row in rows:
        line = f"  {row['id']:<8} {row['size']:g}px  "
        if row["words"]:
            line += (f"holds about {row['chars']} characters ({row['words']} words) in {row['lines']} line(s) of up to "
                     f"{row['chars_per_line']}")
        else:
            line += "holds no whole word at this size"
        more = []
        for w in row["at_words"]:
            if w["size"] is None:
                more.append(f"{w['words']} words ({w['chars']} ch) do not fit at {row['min_size']:g}px")
            else:
                how = "".join([f", narrowed to {w['width']:.0%}" if w["width"] < 1.0 else "", ", a word hyphenated" if w["hyphenated"] else ""])
                more.append(f"{w['words']} words ({w['chars']} ch) set at {w['size']:g}px{how}")
        line += "   |   " + "; ".join(more)
        if row.get("narrow"):
            line += (f"\n             narrow: a word of more than about {row['chars_per_line']} letters will not sit on one line at this size,"
                     f" and the count is rougher here (on drawn test balloons this narrow, other wordings held from 0.6 to 1.5 times the figure)")
        if row.get("text_over"):
            line += f"\n             its line is {row['text_chars']} characters: about {row['text_over']} over at this size (`letter --dry-run` measures the line itself)"
        print(line)
    out = a.out or os.path.join(base_dir, "capacity.json")
    write_json({"image": os.path.abspath(a.image), "job": os.path.abspath(a.job) if a.job else None,
                "typesetter": typeface.TYPESETTER_VERSION,
                "unit": "chars counts every character of a line, spaces and punctuation included; it is a rough unit, "
                        "for choosing between two wordings, never for cutting meaning",
                "regions": rows}, out)
    sizes = sorted({row["size"] for row in rows})
    print(f"capacity of {len(rows)} region(s) at {', '.join(f'{s:g}' for s in sizes[:6])}{'...' if len(sizes) > 6 else ''} px -> {out}")
    print("  Characters are a rough unit (letters differ in width, lines break differently). Use the figure to choose "
          "between two wordings; never cut meaning to meet it.")
