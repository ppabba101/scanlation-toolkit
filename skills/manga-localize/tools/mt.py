#!/usr/bin/env python3
"""mt — a manga lettering toolkit an agent drives by looking.

All coordinates are source-page pixels. Boxes are x0,y0,x1,y1. Point lists are
"x,y;x,y;...". Masks are page-size PNGs, white = selected.

  look      grid, crop, sheet, spots (several places of several pages, source beside result), tiles (every region)
  know      story (what the glossary says about these pages)
  select    ink, flood, hollowmask, shape, union, probe (what is at a point, before it is used as a seed)
  clean     balloons, fill, whiten, deyellow, restore (LaMa), inpaint, paint, edit (image model)
  letter    letter, mend (change some lines, keep the rest), look (what the series has for lettering that comes back), style, sfxdescribe, quad (lettering on a surface in perspective)
  check     diff, check, lint, stylecheck, sfxstyle, secondread and readback (a vision model)
  setup     doctor (what is installed and reachable; no paid call without --try)

Pictures written for looking at (grid, crop, sheet, tiles, probe, every --preview) are fitted to a view budget, MT_VIEW_MAX or
--view-max, default 1568,1.15mp (longest edge in px, megapixels), and each prints its size and scale: mtlib/budget.py.

Needs: Python 3.11+, pillow, numpy, opencv-python-headless, fonttools. `restore` needs torch or a restore
backend (MT_RESTORE_BACKEND). `edit`, `secondread` and `readback` make paid calls to an OpenAI-compatible
endpoint (/images/edits, /chat/completions): MT_IMAGE_BASE_URL and MT_IMAGE_API_KEY, see mtlib/model.py.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import findpython  # noqa: E402

findpython.need()
from mtlib import again, balloons, budget, capacity, centring, checks, doctor, earlier, erase, glosscheck, glosspick, inkcolour, inked, lama, letter, lint, looks, masks, model, motion, over, prep, probe, proofread, read, samesize, script, style, styletest, surface, tiles, verify, view  # noqa: E402
from mtlib import judge  # noqa: E402

model.settings()                                                    # before the commands read their defaults


LETTER_FIELDS = """What a region in job.json may say (everything but id, text and a place is optional; what you state wins over what is measured):
  id, ja, text          "text": "" leaves the place as drawn. "text_short": a shorter wording, used only if the full one comes out small
  shape                 where the text may stand: {"mask": "masks/b4.int.png"} | {"ellipse": [x0,y0,x1,y1]} | {"box": [x0,y0,x1,y1]} | {"poly": [[x,y],...]}
  like                  the mask of the Japanese that was here (masks/b4.text.png): its place, size, weight and colour are copied
  center                [x, y], the middle of the text, by you      center_on   a mask to centre on instead
  lines                 ["OFF TO", "AMERICA!"], your own breaks     keep_lines  true: also where they break or stack a word
  max_size, min_size    px, the largest and smallest type allowed; neighbours with the same max_size come out alike
  joined_with           the regions whose text stands in the other half of the same balloon: set together, one size, each in its half
  margin                px kept clear of the outline                line_spacing, tracking, scale_x (0.9 is as narrow as looks right)
  style                 a style from styles.json                    font, fill, stroke {"width": 3, "color": "auto"}, caps true/false
  loud                  false: a line drawn large stays in the plain face (otherwise it is set in the bold of its family)
  rotate                degrees counter-clockwise, for type that was drawn on a slant
  quad                  "auto" with "like": type lying on a board or a wall in perspective (SKILL.md, Lettering on a surface)
  hollow                on a "quad": letters as an ink line round the bare board, true, or {"width", "color", "rough"} (0 even, 1 scratchy); from "like" if not stated
  sides                 on a "quad" with "like": "source" (default) lays the line between the board's drawn edges and leans it as the source's strokes; "quad" keeps your corners
  clip                  on a "quad": the letters only here (a mask, a box, or outline points): behind smoke or a figure, cut by the panel's edge
  skip                  true: pass over it this time
A small word beside a drawn effect that stays: {"id": "s1", "mode": "gloss", "text": "Rattle", "beside": [x0,y0,x1,y1] of the kana, "why": "series keeps effects"}
  at [x, y] the middle of the word (a wish) + "at_fixed": true (an order)      size px      lines      panel [x0,y0,x1,y1] it must stay in
"defaults" takes the same keys for the whole page. After a run PAGE.letter.json holds every region's size, box and warnings.
After the first lettering change lines with `mt mend`: the others then stay where they are (letter fits the whole page again).
Example: mt letter work/clean.png --job job.json --out final.png --layer-out work/letters.png"""


def main() -> None:
    if sys.argv[1:2] in (["story"], ["spots"], ["mend"]):
        import importlib
        return importlib.import_module("mtlib." + sys.argv[1]).main(sys.argv[2:])
    from mtlib import runline                                       # in a chapter run, each command ends with one line: time used of
    runline.begin(sys.argv[1:])                                     # the limit, paid calls of the cap. Run by hand it does nothing
    p = argparse.ArgumentParser(prog="mt", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("grid", help="whole page with a labelled coordinate grid")
    s.add_argument("image"); s.add_argument("--step", type=int, default=100)
    s.add_argument("--scale", type=float, default=1.0); s.add_argument("--out", required=True)
    s.add_argument("--boxes", help="inventory.json / regions.json / job.json: draw every box on the page with its id "
                                   "(an inventory's sound effects and their parts too, in their own colours)")
    s.set_defaults(fn=view.cmd_grid)

    s = sub.add_parser("crop", help="zoomed crop with page-coordinate rulers; optional mask tint; --rotate to read slanted or sideways lettering level",
                       epilog="Example: mt crop source.png --box 300,410,520,640 --rotate 20 --out views/aside.png   (an aside that climbs 20 degrees to the right, shown level)")
    s.add_argument("image"); s.add_argument("--box", required=True)
    s.add_argument("--rotate", type=float, default=0, metavar="DEG",
                   help="the lettering's own angle, counter-clockwise as a region's \"rotate\" (20 = climbs to the right, 90 = reads up the page, "
                        "-90 or 270 = reads down the page): the crop is turned back by it so the lettering reads level. The box stays in page "
                        "pixels; a turned view has labelled corners instead of rulers")
    s.add_argument("--scale", type=float, default=None, help="default: fit ~900px")
    s.add_argument("--tick", type=int, default=None); s.add_argument("--lines", action="store_true")
    s.add_argument("--mask", action="append", help="tint this mask (repeatable)")
    s.add_argument("--alpha", type=float, default=0.55); s.add_argument("--out", required=True)
    s.set_defaults(fn=view.cmd_crop)

    s = sub.add_parser("sheet", help="side-by-side of same-size pages (before/after)")
    s.add_argument("images", nargs="+"); s.add_argument("--box"); s.add_argument("--scale", type=float, default=1.0)
    s.add_argument("--tick", type=int, default=None); s.add_argument("--out", required=True)
    s.set_defaults(fn=view.cmd_sheet)

    s = sub.add_parser("tiles", help="every region on numbered sheets, source beside result: the final check, and a reviewer's view",
                       description=tiles.__doc__ + "\nExample:\n  mt tiles source.png final.png --regions inventory.json --out views/tiles.png\n"
                                   "  mt tiles source.png final.png --regions inventory.json --failed work/check.json --out views/failed.png",
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("source", help="the source page"); s.add_argument("final", help="the finished page, at the page's own size")
    s.add_argument("--regions", action="append", required=True,
                   help="inventory.json, regions.json or job.json (repeatable): every entry with an id and a box, or a job region's shape")
    s.add_argument("--only", help="lay out only these region ids, comma-separated: b3,s1")
    s.add_argument("--failed", help="lay out only what this JSON flags: the file from `mt check --json` (or `mt diff --json`). "
                                    "Regions touching a flagged place are shown with it outlined in red; a flagged place in no region gets a tile of its own")
    s.add_argument("--pad", type=float, default=0.3, help="how far past a region's box its tile reaches, as a share of the box's mean side (the English may overhang the Japanese)")
    s.add_argument("--tile", type=int, default=250, help="longest side of one crop on the sheet, in sheet px; smaller = more tiles a sheet")
    s.add_argument("--zoom", type=float, default=2.0, help="enlargement of a region on a page 1170 px high; proportionally less on a larger scan")
    s.add_argument("--out", required=True, help="the first sheet; further sheets are written beside it as NAME-2.png, NAME-3.png")
    s.add_argument("--json", help="also save the index: tile number, id, box, area shown, scale, sheet, and where the two crops sit on the sheet")
    s.set_defaults(fn=tiles.cmd_tiles)

    s = sub.add_parser("probe", help="what is at a page point (grey level, ink or paper, nearest stroke, inside which masks), and the point drawn on a view",
                       description=probe.__doc__ + "\nExample:\n  mt probe source.png --at \"412,655;470,662\" --mask masks/b3.int.png --out views/seeds.png",
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("image"); s.add_argument("--at", required=True, help='page point(s): "x,y" or "x,y;x,y;..."')
    s.add_argument("--mask", action="append", help="say whether each point is inside this mask, and how far from it if not (repeatable)")
    s.add_argument("--dark", type=int, default=128, help="a pixel darker than this (0-255) counts as ink")
    s.add_argument("--radius", type=int, default=60, help="how far round the point(s) the view reaches, in page px")
    s.add_argument("--out", help="write a ruler crop with each point drawn as a numbered cross-hair (masks tinted)")
    s.add_argument("--json", help="also save the numbers")
    s.set_defaults(fn=probe.cmd_probe)

    s = sub.add_parser("ink", help="numbered ink components inside a box -> mask")
    s.add_argument("image"); s.add_argument("--box", required=True)
    s.add_argument("--polarity", choices=["dark", "light"], default="dark", help="dark ink on light ground, or light on dark")
    s.add_argument("--thresh", default="otsu", help="0-255 or 'otsu'")
    s.add_argument("--min-area", type=int, default=3); s.add_argument("--max-area", type=int, default=0)
    s.add_argument("--min-stroke", type=int, default=0, help="keep only ink at least this thick (px)")
    s.add_argument("--keep-ids"); s.add_argument("--drop-ids"); s.add_argument("--drop-border", action="store_true")
    s.add_argument("--poly", help="only ink inside this polygon"); s.add_argument("--within", help="only ink inside this mask")
    s.add_argument("--exclude", help="never ink inside this mask")
    s.add_argument("--tips", type=int, default=0, help="follow thin frayed tips this far out from the kept strokes (px)")
    s.add_argument("--dilate", type=float, default=0); s.add_argument("--add", action="append")
    s.add_argument("--out", required=True); s.add_argument("--preview"); s.add_argument("--quiet", action="store_true")
    s.set_defaults(fn=masks.cmd_ink)

    s = sub.add_parser("flood", help="same-tone region from seed point(s): balloon interior, black burst")
    s.add_argument("image"); s.add_argument("--seed", required=True); s.add_argument("--tol", type=int, default=40)
    s.add_argument("--box", help="never flood outside this box"); s.add_argument("--blur", type=float, default=0)
    s.add_argument("--close", type=int, default=0); s.add_argument("--keep-holes", action="store_true")
    s.add_argument("--hole-max", type=int, default=None); s.add_argument("--erode", type=float, default=0)
    s.add_argument("--dilate", type=float, default=0); s.add_argument("--max-frac", type=float, default=0.25)
    s.add_argument("--out", required=True); s.add_argument("--preview")
    s.set_defaults(fn=masks.cmd_flood)

    s = sub.add_parser("hollowmask", help="mask of a hollow effect (white bodies in a dark outline) from one seed point per body")
    s.add_argument("image"); s.add_argument("--seed", required=True, help="x,y;x,y;... one point inside each white body")
    s.add_argument("--box", help="never grow outside this box"); s.add_argument("--thresh", type=int, default=170, help="white is at least this light")
    s.add_argument("--dark", type=int, default=110, help="outline is darker than this")
    s.add_argument("--gap", type=float, default=1.5, help="close gaps in the outline up to twice this wide (px)")
    s.add_argument("--outline", type=float, default=7, help="how far from a body the outline may reach (px)")
    s.add_argument("--max-area", type=int, default=9000, help="a body larger than this has leaked")
    s.add_argument("--out", required=True); s.add_argument("--body-out"); s.add_argument("--preview")
    s.set_defaults(fn=masks.cmd_hollowmask)

    s = sub.add_parser("shape", help="hand-drawn mask from rect/ellipse/poly/brush, plus mask algebra")
    s.add_argument("--like", required=True, help="page image (for the size)")
    s.add_argument("--rect", action="append"); s.add_argument("--ellipse", action="append")
    s.add_argument("--poly", action="append"); s.add_argument("--brush", action="append", help="WIDTH:x,y;x,y;...")
    s.add_argument("--add", action="append"); s.add_argument("--intersect", action="append"); s.add_argument("--sub", action="append")
    s.add_argument("--dilate", type=float, default=0); s.add_argument("--erode", type=float, default=0)
    s.add_argument("--fill-holes", action="store_true"); s.add_argument("--out", required=True); s.add_argument("--preview")
    s.set_defaults(fn=masks.cmd_shape)

    s = sub.add_parser("union", help="union of masks")
    s.add_argument("masks", nargs="+"); s.add_argument("--out", required=True)
    s.set_defaults(fn=verify.cmd_union)

    s = sub.add_parser("balloons", help="every balloon in one go: find lettering and interior, paint out, write masks + job, one preview")
    s.add_argument("image", help="the page to clean (the source, or the plate after sound effects)")
    s.add_argument("--regions", required=True, help='JSON list: [{"id","box":[x0,y0,x1,y1],"ja","text", optional "font"}]; empty "text" = leave as drawn')
    s.add_argument("--job", default="job.json"); s.add_argument("--out", required=True)
    s.add_argument("--preview"); s.add_argument("--preview-scale", type=float, default=1.3)
    s.add_argument("--fresh", action="store_true", help="do not carry scene/sfx over from an existing job file")
    s.add_argument("--letter", help="also typeset the result to this file (and its @2x)")
    s.set_defaults(fn=balloons.cmd_balloons)

    s = sub.add_parser("fill", help="replace masked pixels with the surrounding flat tone")
    s.add_argument("image"); s.add_argument("--mask", required=True); s.add_argument("--color", default="auto")
    s.add_argument("--ring", type=float, default=7); s.add_argument("--grow", type=float, default=1.5)
    s.add_argument("--feather", type=float, default=0.7); s.add_argument("--grain", action="store_true")
    s.add_argument("--within", help="sample the tone only inside this mask (e.g. the balloon interior)")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=erase.cmd_fill)

    s = sub.add_parser("whiten", help="clear scan grain (pale grey dots, faint blotches) from an area that should be clean white")
    s.add_argument("image"); s.add_argument("--box"); s.add_argument("--mask")
    s.add_argument("--pale", type=int, default=110, help="a mark whose darkest pixel is lighter than this is grain, not ink")
    s.add_argument("--edge", type=float, default=1.2, help="how far from real ink a pale pixel is still that stroke's soft edge (px at a 1170 px page)")
    s.add_argument("--speck", type=float, default=5, help="dark specks up to this size (px at a 1170 px page) count as grain too; 0 = keep every dark mark")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=erase.cmd_whiten)

    s = sub.add_parser("deyellow", help="remove an uneven yellow or cream cast from the paper of a colour story page (never a cover or tinted page)")
    s.add_argument("image"); s.add_argument("--box", help="only this area (default: the whole page)"); s.add_argument("--out", required=True)
    s.set_defaults(fn=erase.cmd_deyellow)

    s = sub.add_parser("lift-ink", help="take lettering drawn in line (hollow, or thin strokes) off a plain or shaded ground: only the ink goes, the ground between the lines stays")
    s.add_argument("image"); s.add_argument("--mask", required=True, help="the letters whole; the ink inside it is found by itself")
    s.add_argument("--keep", help="a mask of lines of the drawing that must stay (a board's edges and lines that run on past the letters are found without it)")
    s.add_argument("--grow", type=int, default=1, help="px taken round each line for its soft edge"); s.add_argument("--out", required=True)
    s.set_defaults(fn=inked.cmd_lift)

    s = sub.add_parser("blur", help="lettering smeared by speed: measures the smear on the source, and gives the same to an English effect that was drawn sharp")
    s.add_argument("image", help="the SOURCE page"); s.add_argument("--mask", required=True, help="the source's letters")
    s.add_argument("--page", help="the page with the English drawn on it, sharp"); s.add_argument("--plate", help="the same page before the English was drawn: what differs is the letters. Not given: the ground behind --letters is made here, at no cost")
    s.add_argument("--letters", help="the new word's mask (model/<tag>.letters.png); otherwise, with --plate, all that differs round the source's place")
    s.add_argument("--angle", type=float, help="0 sideways, 90 up and down, 45 down to the right; measured if not given"); s.add_argument("--length", type=float, help="px")
    s.add_argument("--out")
    s.set_defaults(fn=motion.cmd_blur)

    s = sub.add_parser("recolour", help="the colour of an effect's ink and rim: measures it on the source, and shifts an English effect that was drawn in a slightly different one")
    s.add_argument("image", help="the SOURCE page"); s.add_argument("--mask", required=True, help="the source's letters")
    s.add_argument("--page", help="the page with the English on it"); s.add_argument("--letters", help="the new word's mask (model/<tag>.letters.png)"); s.add_argument("--out")
    s.set_defaults(fn=inkcolour.cmd_recolour)

    s = sub.add_parser("inpaint", help="classical inpainting (no model)")
    s.add_argument("image"); s.add_argument("--mask", required=True); s.add_argument("--method", choices=["telea", "ns"], default="telea")
    s.add_argument("--radius", type=float, default=4); s.add_argument("--grow", type=float, default=1.5); s.add_argument("--out", required=True)
    s.set_defaults(fn=erase.cmd_inpaint)

    s = sub.add_parser("restore", help="erase what is under a mask and restore the art behind it (LaMa inpainting model)")
    s.add_argument("image"); s.add_argument("--mask", required=True); s.add_argument("--grow", type=float, default=2.5)
    s.add_argument("--model", default="manga-lama", choices=[*sorted(lama.MODELS), "redraw"],
                   help="redraw: the image model draws again what is behind lettering that stood on dense line art; only what is under the mask is taken from it, in the page's tones and grain")
    s.add_argument("--pad", type=int, default=96)
    s.add_argument("--behind", default="", help="redraw: what the drawing behind the lettering shows, in a few words, when it is hard to see")
    s.add_argument("--n", type=int, default=1, help="redraw: so many pictures to choose from (OUT.v1.png, OUT.v2.png)")
    s.add_argument("--work", default="model", help="redraw: folder for the model's replies"); s.add_argument("--reuse", action="store_true", help="redraw: take the saved reply again (free)")
    s.add_argument("--box", help="only restore inside this box"); s.add_argument("--out", required=True)
    s.set_defaults(fn=lama.cmd_restore)

    s = sub.add_parser("paint", help="hand-paint lines/polys/clone-stamps from a JSON op list")
    s.add_argument("image"); s.add_argument("--ops", required=True); s.add_argument("--out", required=True)
    s.set_defaults(fn=erase.cmd_paint)

    s = sub.add_parser("over", help="lay a drawn effect across type already set: takes what DRAWN has and PLATE has not")
    s.add_argument("image", help="the page with its text set in type, lettered on PLATE")
    s.add_argument("--plate", required=True, help="the page without text and without the effect")
    s.add_argument("--drawn", required=True, help="the same page with the effect drawn on it and no text")
    s.add_argument("--mask", action="append", help="instead of finding the effect: a mask file or a box x0,y0,x1,y1 that is taken whole (a window that lies over another window's text)")
    s.add_argument("--strength", type=float, default=1.0, help="with --mask: 0.8 lets the text below shine through a little, as under a see-through window")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=over.cmd_over)

    s = sub.add_parser("edit", help="image-model lettering of one crop; only the new letter strokes come back")
    s.add_argument("image", help="the page the model sees (normally the SOURCE, so it can copy the lettering style)")
    s.add_argument("--onto", help="the page the lettering is drawn on (normally the restored plate); default: image")
    s.add_argument("--box", required=True, help="crop the model sees (2-3x the hull, for context)")
    s.add_argument("--mask", required=True, help="hull: where lettering is expected; must lie inside --box")
    s.add_argument("--prompt"); s.add_argument("--prompt-file")
    s.add_argument("--model", default=os.environ.get("MT_IMAGE_MODEL", "gpt-image-2.6-flare"))
    s.add_argument("--quality", default="high"); s.add_argument("--n", type=int, default=1)
    s.add_argument("--target-px", type=int, default=1_000_000, help="request at least this many pixels")
    s.add_argument("--ref", action="append", help="extra reference image(s) sent after the crop")
    s.add_argument("--look", help="draw it in the hand of this look of the series (`mt look`): its picture goes along, last, and the prompt says what it is for")
    s.add_argument("--ref-box", help="crop each --ref to this box first")
    s.add_argument("--composite", choices=["letters", "hollow", "shapes", "changed", "ink", "diff", "hull"], default="letters",
                   help="letters: new lettering components, taken whole and darkened on (default); "
                        "changed: for colour art, all that the model changed around the mask, glow and soft edges too, on the page itself: no cleaned plate, and --mask may be a rough box x0,y0,x1,y1 round the old and the new word; "
                        "ink/diff/hull: replace pixels inside the mask (erase-only edits)")
    s.add_argument("--keep-ids", help="letters: keep exactly these components"); s.add_argument("--drop-ids", help="letters: drop these components")
    s.add_argument("--keep-at", help="keep the component(s) at these page points, x,y;x,y (stable: ids renumber when the plate, mask or --exclude changes, points do not)")
    s.add_argument("--drop-at", help="drop the component(s) at these page points, x,y;x,y")
    s.add_argument("--exclude", action="append", help="letters: mask of pixels that are never lettering (cuts a stray stroke off a letter)")
    s.add_argument("--ink-polarity", choices=["dark", "light"], default="dark")
    s.add_argument("--ink-thresh", type=int, default=120); s.add_argument("--ink-stroke", type=int, default=4)
    s.add_argument("--ink-reach", type=float, default=None, help="how far thin tips are followed from a thick stroke (px)")
    s.add_argument("--darker", type=int, default=60, help="letters: new ink must be this much darker than the page")
    s.add_argument("--edge", type=float, default=2, help="letters: soft edge taken round each stroke (px)")
    s.add_argument("--halo", type=float, default=0, help="letters: also take a light outline up to this wide, for lettering over dark art")
    s.add_argument("--no-fill", action="store_true", help="letters: do not carry over the white body of hollow (outlined) letters")
    s.add_argument("--min-area", type=int, default=12)
    s.add_argument("--white", type=int, default=185, help="hollow: the model's pixels at least this light are letter body")
    s.add_argument("--ring", type=float, default=0.45, help="hollow: a body must have at least this fraction of dark round it")
    s.add_argument("--no-weld", action="store_true", help="hollow: leave the fine lines where the model joined two slabs of one letter")
    s.add_argument("--clip", help="hollow: mask where the letters are cut off (the page or panel edge the source effect is cut by)")
    s.add_argument("--thicken", type=int, default=0, help="hollow: make the outline this much heavier inward and redraw the shapes with smooth edges (small effects)")
    s.add_argument("--fatten", type=int, default=0, help="hollow: make the outline this much heavier outward, with smooth edges")
    s.add_argument("--body", choices=["white", "tone", "black"], default="white",
                   help="hollow: what fills the letters. white (default); tone = dot tone sampled from the source (--tone-box); black = solid. tone/black re-ink the shapes with a line and a white edge")
    s.add_argument("--tone-box", help="hollow --body tone: x0,y0,x1,y1 of flat dot tone in the source")
    s.add_argument("--white-edge", type=float, default=3, help="hollow --body tone/black: white edge drawn outside the line (px)")
    s.add_argument("--line", type=float, default=2, help="hollow --body tone/black: line thickness (px)")
    s.add_argument("--must", help="ink/diff: pixels replaced whatever the model does")
    s.add_argument("--diff-thresh", type=int, default=40); s.add_argument("--diff-grow", type=float, default=2)
    s.add_argument("--feather", type=float, default=0.8); s.add_argument("--mask-grow", type=float, default=0)
    s.add_argument("--no-align", action="store_true"); s.add_argument("--no-mask", action="store_true", help="do not send the mask to the model")
    s.add_argument("--reuse", action="store_true", help="reuse a saved raw reply instead of calling the model")
    s.add_argument("--grow-to", help="letters/hollow/shapes: the SOURCE effect's stroke mask. If the English came back smaller, it is enlarged to the source's longest side (free with --reuse)")
    s.add_argument("--grow-max", type=float, default=1.4, help="most the lettering is enlarged by --grow-to")
    s.add_argument("--timeout", type=int, default=600)
    s.add_argument("--work", default="model"); s.add_argument("--tag", required=True); s.add_argument("--out", required=True)
    s.set_defaults(fn=model.cmd_edit)

    s = sub.add_parser("lift", help="after `edit`: take whole hollow letters out of the model's picture by one point in each, and lay them on a clean plate")
    s.add_argument("receipt", help="model/TAG.receipt.json of the call")
    s.add_argument("--onto", required=True, help="the cleaned page the letters go on")
    s.add_argument("--seeds", required=True, help='one page point inside each letter\'s light body: "x,y;x,y;..."')
    s.add_argument("--outline", type=int, default=12, help="the most px of ink followed out from a body (default 12). Points of large letters cut off: raise it to 14-16. A light fringe or art carried along over dark ground: lower it to 6-8")
    s.add_argument("--color", action="store_true", help="a colour page: keep the fill's colour")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=lambda a: __import__("mtlib.lift", fromlist=["cmd_lift"]).cmd_lift(a))

    s = sub.add_parser("quad", help="the four corners of lettering that lies on a surface in perspective (a sign, a wall, a van's side), for a region's \"quad\"")
    s.add_argument("image", help="the SOURCE page")
    s.add_argument("--mask", action="append", help="stroke mask of the source lettering on the surface: the quad follows its outline")
    s.add_argument("--pts", help="or four corners read off the surface itself: \"x,y;x,y;x,y;x,y\" (any order unless --as-given)")
    s.add_argument("--top", help="a surface that BENDS (a page lying on rubble, a flag, a label round a bottle): points along the text's own top edge, first letter to last: \"x,y;x,y;…\"")
    s.add_argument("--bottom", help="and along its bottom edge, in the same direction")
    s.add_argument("--as-given", action="store_true", help="--pts are already top-left, top-right, bottom-right, bottom-left OF THE TEXT")
    s.add_argument("--turn", type=int, choices=[0, 90, 180, 270], default=0, help="name the next corner clockwise top-left: for text that runs up or down the surface")
    s.add_argument("--inset", type=float, default=0, help="shrink the quad by this fraction of its size on every side (corners of a board -> where its lettering sits)")
    s.add_argument("--out", help="JSON to save; a region then says \"quad\": \"<this file>\"")
    s.add_argument("--preview", help="picture of the quad with a grid, to check it lies on the surface")
    s.add_argument("--scale", type=float, default=1.5)
    s.set_defaults(fn=surface.cmd_quad)

    for n, h in (("story", "what the glossary says that matters to these pages: story, people, names, signs and sounds, on one screen"),
                 ("spots", "several places of several pages on one picture, source beside result"),
                 ("mend", "change some lines on some pages, keep every other line where it is, and see the changed places")):
        sub.add_parser(n, help=h, add_help=False)               # they read their own arguments: see the top of main()
    s = sub.add_parser("letter", help="typeset a job file onto a cleaned page", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=LETTER_FIELDS)
    s.add_argument("image"); s.add_argument("--job", required=True); s.add_argument("--out")
    s.add_argument("--scale", type=float, default=1.0, help="output scale; lettering is drawn natively at it")
    s.add_argument("--only", help="comma-separated region ids"); s.add_argument("--dry-run", action="store_true")
    s.add_argument("--layer-out"); s.add_argument("--report"); s.add_argument("--debug")
    s.add_argument("--styles", action="append", metavar="PATH",
                   help="a style sheet to read before the usual places (styles.json beside the job, then one folder up); its "
                        "styles win. Repeat for more. e.g. --styles ../../styles.json")
    s.set_defaults(fn=letter.cmd_letter)

    s = sub.add_parser("capacity", formatter_class=argparse.RawDescriptionHelpFormatter,
                       help="before translating: how many characters and lines of English each balloon holds at the dialogue size",
                       description="How much English each balloon holds, measured by the typesetter itself before the English is written.\n"
                                   "For every region with a shape it prints, and writes as JSON: the characters, words and lines of ordinary\n"
                                   "English that set at the dialogue size, and the size a longer line would come down to.",
                       epilog="example:\n"
                              "  mt capacity work/clean.png --job job.json --words 12,20 --out work/capacity.json\n"
                              "  mt capacity source.png --mask masks/b1.int.png --mask masks/b2.int.png --font dialogue --size 14\n\n"
                              "The size is each region's own largest size (from its \"like\" source lettering, its style's or the job's\n"
                              "max_size) unless --size is given. A line within the figure sets at that size when `letter` is run with\n"
                              "the same job.\n\n"
                              "Characters are a rough unit: letters differ in width and lines break differently, so two lines of one\n"
                              "length can fit differently. The figure is for choosing between two wordings. Meaning is never cut to\n"
                              "meet it: a line that must be longer is set smaller, or reported, and that is the right outcome.")
    s.add_argument("image", help="the page (any version of it: only its size is used, and the job's source page for \"like\")")
    s.add_argument("--job", help="job.json whose regions have a \"shape\"; their text may still be empty")
    s.add_argument("--mask", action="append", help="or a balloon interior mask, once per balloon (the id is the file's name up to its first dot)")
    s.add_argument("--only", help="comma-separated region ids")
    s.add_argument("--size", type=float, help="measure at this size in page px (the chapter's dialogue size) instead of each region's own largest size")
    s.add_argument("--words", help="also say what size a line of this many words would set at, e.g. 12,20 (default: one and a half times and twice what the region holds)")
    s.add_argument("--font", help="with --mask: the role or font file to measure in (default: the dialogue role)")
    s.add_argument("--style", help="with --mask: a style from styles.json to measure in")
    s.add_argument("--styles", action="append", metavar="PATH",
                   help="a style sheet to read before styles.json beside the job and one folder up, as `letter --styles` does")
    s.add_argument("--min-size", type=float, help="smallest size a longer line may come down to (default: the job's, else 8)")
    s.add_argument("--margin", type=float, help="clear space kept inside the shape's edge, px (default: the job's, else 4)")
    s.add_argument("--out", help="JSON to write (default: capacity.json beside the job, or in this folder with --mask)")
    s.set_defaults(fn=capacity.cmd_capacity)

    looks.arguments(sub)
    samesize.arguments(sub)
    again.arguments(sub)
    earlier.arguments(sub)

    s = sub.add_parser("stylecheck", help="across a chapter's pages: which style or face each page used, and where pages disagree")
    s.add_argument("chapter", help="chapter folder holding <page>/job.json (and styles.json)")
    s.set_defaults(fn=letter.cmd_stylecheck)

    s = sub.add_parser("styletest", help="is a style sheet clear: awkward pieces of lettering are shown to a reader several times, and what is counted is how often it picks the same entry")
    s.add_argument("styles", help="styles.json"); s.add_argument("pieces", help='JSON: [{"image", "box": [x0,y0,x1,y1], "meant": "style-name"}], paths beside this file')
    s.add_argument("--times", type=int, default=3); s.add_argument("--sheet", help="save the picture the reader sees")
    s.add_argument("--model", default=os.environ.get("MT_READ_MODEL", "gpt-6.2-sol")); s.add_argument("--timeout", type=int, default=300)
    s.set_defaults(fn=styletest.cmd_styletest)

    s = sub.add_parser("sfxstyle", help="does a new sound effect match the one it replaces: footprint and fill style")
    s.add_argument("--source", required=True); s.add_argument("--final", required=True)
    s.add_argument("--glyph", required=True, help="mask of the source effect"); s.add_argument("--letters", required=True, help="letters mask of the new effect")
    s.add_argument("--json")
    s.set_defaults(fn=verify.cmd_sfxstyle)

    s = sub.add_parser("secondread", help="a second reader from another model family lists the page's lettering; compared with your inventory. "
                       "With --translation it checks the English against the Japanese instead",
                       epilog=judge.HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("image"); s.add_argument("--out", required=True, help="JSON of what the second reader found")
    s.add_argument("--inventory", action="append", help="your inventory.json / job.json / regions.json: pieces it does not cover are printed")
    s.add_argument("--model", default=os.environ.get("MT_READ_MODEL", "gpt-6.2-sol"))
    s.add_argument("--scale", type=float, default=1.6); s.add_argument("--min-overlap", type=float, default=0.15)
    s.add_argument("--timeout", type=int, default=300)
    s.add_argument("--ahead", action="store_true", help=argparse.SUPPRESS)
    s.add_argument("--translation", action="store_true", help="check the translation: the reader is shown the SOURCE page and each line's Japanese and "
                   "English from --inventory, and may report only " + ", ".join(judge.CATEGORIES) + " (a paid call; see below)")
    s.add_argument("--glossary", help="--translation: the series glossary (default: glossary.json beside the inventory or one folder up)")
    s.add_argument("--reuse", action="store_true", help="--translation: read the saved reply again instead of calling the model (free)")
    s.set_defaults(fn=lambda a: judge.cmd_translation(a) if a.translation else read.cmd_secondread(a))

    s = sub.add_parser("readback", help="does each finished English effect read in English order: the second reader boxes its letters, the order is judged by position")
    s.add_argument("image", help="the finished page"); s.add_argument("--out", required=True, help="JSON of what was read and the verdicts")
    s.add_argument("--inventory", action="append", help="inventory.json: every effect it lists with English and a box is read back")
    s.add_argument("--effect", action="append", help='one effect by hand: "WORD@x0,y0,x1,y1" (page pixels)')
    s.add_argument("--model", default=os.environ.get("MT_READ_MODEL", "gpt-6.2-sol"))
    s.add_argument("--pad", type=float, default=0.15, help="how far past the box the crop reaches, as a share of the box")
    s.add_argument("--timeout", type=int, default=240)
    s.add_argument("--source", help="the Japanese page; default source.png beside the image. With it and --inventory, looks for strokes left behind")
    s.add_argument("--again", action="store_true", help="ask about every spot anew. Without it a spot that has not changed since the last readback keeps its answer")
    s.set_defaults(fn=read.cmd_readback)

    s = sub.add_parser("doctor", help="is this machine set up: packages, fonts, the model endpoint, restore backends (no paid call without --try)")
    s.add_argument("--try", dest="try_it", action="store_true", help="show the page reader one small picture as well, and see that it reads it (one small call)")
    s.add_argument("--image-model", default="gpt-image-2.6-flare"); s.add_argument("--read-model", default="gpt-6.2-sol")
    s.set_defaults(fn=doctor.cmd_doctor)

    s = sub.add_parser("centring", help="lines that do not sit well in their balloon, each with a better place worked out; no model")
    s.add_argument("pages", nargs="+", help="page folders with final.png, work/letters.png and job.json")
    s.add_argument("--sheet", help="a picture of all of them: original | now | proposed"); s.add_argument("--out", help="the same list as JSON")
    s.set_defaults(fn=centring.cmd_centring)

    s = sub.add_parser("glosscheck", help="a series that keeps its drawn effects: has every one its small English word, the right one, in a good place, and is the drawing whole")
    s.add_argument("image", help="the finished page"); s.add_argument("--out", required=True, help="JSON of every effect found")
    s.add_argument("--source", help="the Japanese page; default source.png beside the image")
    s.add_argument("--model", default=os.environ.get("MT_READ_MODEL", "gpt-6.2-sol")); s.add_argument("--timeout", type=int, default=150)
    s.set_defaults(fn=glosscheck.cmd_glosscheck)

    s = sub.add_parser("script", help="the dialogue of several pages read as one scene and rewritten where nobody would say it like that; the meaning is checked against the Japanese")
    s.add_argument("jobs", nargs="+", help="job.json files, in reading order")
    s.add_argument("--glossary", help="glossary.json: who the people are, how they talk, fixed renderings")
    s.add_argument("--ask", action="store_true", help="print the editor's questions and the lines for you to answer yourself; no call is made")
    s.add_argument("--fresh", action="store_true", help="translate every line anew from the Japanese, a page at a time, the meaning first (needs --cmd or --model); the English in the jobs is not shown to the translator")
    s.add_argument("--chapter", help="chapter-script.json: the English written for the whole chapter beforehand; each line is put where its Japanese is, and no call is made")
    s.add_argument("--answer", help="a JSON file of rewritten lines [{p, id, en}]: they are checked, not written anew")
    s.add_argument("--apply", action="store_true", help="write the accepted lines into the jobs")
    s.add_argument("--model", default="gpt-6.2-sol", help="who rewrites")
    s.add_argument("--cmd", help="a command that rewrites instead of --model: gets the prompt on standard input and is told where the picture is")
    s.add_argument("--checker", default="gpt-6.2-sol", help="who compares the new lines with the Japanese")
    s.add_argument("--no-check", action="store_true")
    s.add_argument("--timeout", type=int, default=600)
    s.add_argument("--out", default="work/script.json")
    s.set_defaults(fn=script.cmd_script)
    s = sub.add_parser("proofread", help="a second reader goes over the whole finished page beside its source and names every fault: lettering, language and drawing")
    s.add_argument("image", help="the finished page"); s.add_argument("--out", required=True); s.add_argument("--source", help="default source.png beside the image")
    s.add_argument("--keeps-effects", action="store_true", help="the drawn effects stay in Japanese with a small word beside each")
    s.add_argument("--model", default=os.environ.get("MT_READ_MODEL", "gpt-6.2-sol")); s.add_argument("--timeout", type=int, default=180)
    s.set_defaults(fn=proofread.cmd_proofread)

    s = sub.add_parser("prep", help="before anybody opens the pages: reader's list, draft inventory, balloons measured and cleared, the scene translated, a first lettering (work/draft.png)")
    s.add_argument("pages", nargs="+", help="page folders with source.png, in reading order"); s.add_argument("--glossary")
    s.add_argument("--translator", default="gpt-6.2-sol", help="the model that translates, or none"); s.add_argument("--cmd", dest="by", help="a command that translates instead, as for `script`")
    s.add_argument("--chapter", help="the chapter's script (chapter-script.json): its lines, speakers and numbers are used, and nobody is asked to translate")
    s.add_argument("--out", default="script.json", help="the translated lines"); s.add_argument("--report", default="prep.json")
    s.set_defaults(fn=prep.cmd_prep)

    s = sub.add_parser("checks", help="every check on every finished page of the group, all at the same time (secondread, proofread, readback or glosscheck, lint); prints what they found",
                       epilog="Run it from the group folder: p1/mt checks p1 p2 p3 p4\nA check that is newer than the page is not run again, and spots that did not change keep their answer.", formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("pages", nargs="+", help="page folders, each with final.png, source.png, job.json, inventory.json")
    s.add_argument("--keeps-effects", action="store_true", help="the drawn effects stay in Japanese with a small word beside each")
    s.add_argument("--again", action="store_true", help="also run checks that are newer than the page"); s.add_argument("--timeout", type=int, default=420)
    s.set_defaults(fn=checks.cmd_checks)

    s = sub.add_parser("glosspick", help="a series that keeps its drawn effects: a reader who sees the drawing picks the best of the places the planner offers for each small word, and the job is updated; run it before `letter`")
    s.add_argument("image", help="the page as `letter` gets it: cleaned, without the small words")
    s.add_argument("--job", required=True); s.add_argument("--styles", action="append"); s.add_argument("--model", default=os.environ.get("MT_READ_MODEL", "gpt-6.2-sol"))
    s.add_argument("--timeout", type=int, default=150); s.add_argument("--show", help="write the sheets the reader judged from, PREFIX-0.png and so on")
    s.set_defaults(fn=glosspick.cmd_glosspick)

    s = sub.add_parser("sfxdescribe", help="measure a source effect and print the style sentence for the image prompt")
    s.add_argument("source"); s.add_argument("--glyph", required=True, help="stroke mask of the source effect")
    s.add_argument("--box", help="the crop that will be sent to the model, so sizes are given in the picture it receives")
    s.add_argument("--target-px", type=int, default=1_000_000)
    s.add_argument("--view", "--out", dest="view", help="where to save the zoomed look at the effect, the one file this command writes "
                                                         "(default views/sfx-<mask>-zoom.png)")
    s.set_defaults(fn=verify.cmd_sfxdescribe)

    s = sub.add_parser("style", help="how the source lettering under a mask was set: size, weight, serif or not")
    s.add_argument("image", help="the SOURCE page"); s.add_argument("--mask", action="append", required=True)
    s.set_defaults(fn=style.cmd_style)

    s = sub.add_parser("diff", help="what changed between two pages, and was it all inside the allowed masks")
    s.add_argument("a"); s.add_argument("b"); s.add_argument("--allow", action="append")
    s.add_argument("--grow", type=float, default=0); s.add_argument("--tol", type=int, default=0)
    s.add_argument("--heat"); s.add_argument("--json")
    s.set_defaults(fn=verify.cmd_diff)

    s = sub.add_parser("check", help="numeric check for the classic failures: old lettering left behind, art whited out",
                       epilog="example:  mt check --source source.png --final final.png --glyph masks/all.text.png --letters work/letters.png "
                              "--interiors masks --json work/check.json   (--interiors lists, balloon by balloon, ink that is not the new lettering: "
                              "a list to look at, not a verdict)")
    s.add_argument("--source", required=True); s.add_argument("--final", required=True)
    s.add_argument("--glyph", action="append", required=True, help="mask(s) of the source lettering that was removed")
    s.add_argument("--letters", action="append", help="mask(s) or RGBA layer(s) of the new lettering")
    s.add_argument("--max-residue", type=int, default=150); s.add_argument("--max-lost", type=int, default=150)
    s.add_argument("--max-blob", type=int, default=15, help="any single leftover or whited-out blob this big fails the page")
    s.add_argument("--min-continuity", type=float, default=0.45, help="restored-ink / surrounding-ink ratio below which a region counts as blank")
    s.add_argument("--interiors", action="append", help="also sweep each balloon interior on the finished page for ink that is not the new lettering "
                                                        "(left-over furigana, a stroke outside the glyph mask): a folder of <id>.int.png (masks/), or mask files; repeatable. "
                                                        "Scan grain and small drawings inside a balloon are listed too: it prints sizes and boxes to look at, not a verdict")
    s.add_argument("--min-interior", type=int, default=6, help="--interiors: a mark smaller than this many pixels is not listed")
    s.add_argument("--heat", help="a picture of the page with what was found marked on it; page size, so `mt crop` takes it with the page's own boxes")
    s.add_argument("--json")
    s.set_defaults(fn=verify.cmd_check)

    # Every command that writes a picture for looking at fits it to one budget (mtlib/budget.py) and says what it wrote.
    for name in ("grid", "crop", "sheet", "ink", "flood", "hollowmask", "shape", "balloons", "edit", "quad", "sfxdescribe", "diff", "check", "tiles", "probe", "earlier"):
        sub.choices[name].add_argument(
            "--view-max", metavar="BUDGET",
            help=f"largest view this command may write: {budget.FORMS}. Default: {budget.ENV} in the environment, else "
                 f"{budget.DEFAULT}. Views are fitted to it before rulers and labels are drawn. Example: --view-max 2576,3.7mp")

    s = sub.add_parser("lint", help="faults in the page's English that need no model to name: punctuation, spacing, breaks, figures",
                       formatter_class=argparse.RawDescriptionHelpFormatter,
                       description="Reads the English in a page's job file and lists what breaks a lettering convention (!) and what\n"
                                   "only deserves a look (?). It changes nothing: correct job.json and run `letter` again.\n"
                                   "Sound effects and drawn text are read for leaked markup only.\n\n"
                                   "With --page it also measures the finished lettering from the typesetter's report and the page.\n\n"
                                   "example:  mt lint job.json --page final.png --json work/lint.json\n\nrules for the text:\n"
                                   + "\n".join(f"  {k:<19} {v}" for k, v in lint.RULES.items())
                                   + "\nrules for the finished lettering (--page):\n"
                                   + "\n".join(f"  {k:<19} {v}" for k, v in lint.LAYOUT_RULES.items()),
                       epilog="Exit status 1 when a line marked ! was found; questions alone leave it 0.")
    s.add_argument("job", help="the page's job.json")
    s.add_argument("--inventory", help="inventory.json: says which regions are effects or drawn text, and gives the Japanese where the job has none (default: the one beside the job)")
    s.add_argument("--glossary", help="the series glossary: its names are not broken across lines, its words are not spelling mistakes (default: glossary.json beside the job or one folder up)")
    s.add_argument("--dash", choices=["double", "em"], help="how this series writes a dash: two hyphens, or the dash character. Without it only a wrong length and a page that mixes the two are reported")
    s.add_argument("--words", action="append", help="a word list for the spelling rule, one word a line (repeatable); default: pyspellchecker when it is installed")
    s.add_argument("--no-spell", action="store_true", help="do not run the spelling rule")
    s.add_argument("--page", help="the finished page: also measure the set lettering (blocks that overlap, lettering on its balloon's outline, squeezed type, tight lines, sizes that differ)")
    s.add_argument("--letter", help="the typesetter's report for that page (default: PAGE.letter.json)")
    s.add_argument("--layer", help="the lettering layer `letter --layer-out` wrote (default: work/letters.png beside the job)")
    s.add_argument("--masks", help="folder of balloon interiors, <region id>.int.png (default: masks/ beside the job)")
    s.add_argument("--json", help="write the findings here (work/lint.json is where the review tool looks)")
    s.set_defaults(fn=lint.cmd_lint)

    a = p.parse_args()
    if a.cmd == "letter" and not a.dry_run and not a.out:
        p.error("letter needs --out (or --dry-run)")
    from mtlib import turn                                           # so many heavy commands at a time on one machine, and a line on what each cost
    turn.receipt(a.cmd)
    turn.place(a.cmd)
    a.fn(a)


if __name__ == "__main__":
    main()
