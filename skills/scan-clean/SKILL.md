---
name: scan-clean
description: Clean scanned manga pages (yellowed paper, washed-out blacks, compression noise, skew, low resolution) into print-clean pages, black-and-white and colour, with optional 2x upscaling by networks trained on manga. Use when asked to clean, level, deskew, denoise or upscale raw scans.
---

# Cleaning scanned manga pages

`tools/scanclean.py` takes a folder of raw scans and writes cleaned pages to a new folder. The originals are
never modified. Everything runs on this machine and nothing is uploaded, unless you choose the Modal runner
at the end of this file. This file is the method and the reasons; the tool's `--help` is the reference.
Commands are run from this skill's folder. Only clean pages you have the right to work on.

```
python tools/scanclean.py survey IN_DIR --out survey.json     # classify and measure every page; changes nothing
python tools/scanclean.py clean  IN_DIR OUT_DIR --resume       # OUT_DIR/2x and OUT_DIR/1x, plus scanclean.log.json
python tools/scanclean.py clean  IN_DIR OUT_DIR --scale 1      # clean only, no networks
python tools/scanclean.py sheet  BEFORE AFTER --out s.png --box x0,y0,x1,y1 --zoom 2     # look at a detail
python tools/scanclean.py models --fetch                       # download the networks (about 600 MB) on a new machine
```

Needs numpy, OpenCV and Pillow (`pip install -e .` from the repository root). Upscaling also needs torch and
spandrel: `pip install -e ".[scanclean]"`. `--scale 1` needs neither.

## Before anything: look and measure

Run `survey`, then LOOK at three or four pages at full size and at 3x: a plain page, the darkest, one with pale
screentone over a large area, and each kind of colour page. What to learn before choosing settings:

- **The paper's cast.** Old stock is yellow. Every page then reads as "coloured" by raw saturation, so colour
  pages are found by what is left AFTER the paper is made neutral (`classify`). Pages between 0.6% and 3% colour
  are printed by `survey`: look at them. On one set, under 1% was colour fringing in screentone
  (black-and-white) and over 1.2% was a real spot ink.
- **Which channel is clean.** On yellowed paper the blue channel holds the cast and most of the compression
  noise (measured: paper noise 7.8 in blue, 5.4 green, 4.9 red). Grey is taken from red and green only.
- **What kinds of page there are.** A volume is not one kind: full-colour covers, a contents page in one spot
  colour, an opening chapter in black plus red, black-and-white, near-blank pages, ink-wash illustrations.
- **Skew.** Half a degree is invisible on a whole page and obvious along a panel border. In one set a fifth of the
  pages were turned by 0.6 degrees or more.

## What each kind of page gets, and in what order

Black and white: grey from red+green -> deskew -> flatten the paper -> levels -> remove dust -> **then** upscale.
Colour: deskew -> smooth -> neutralise the paper cast -> levels -> **then** upscale.

The order is the method. The upscaling network must see a clean page: given a raw scan it takes paper grain for
texture and covers the white areas with stipple; given the levelled page it gives smooth strokes and crisp
screentone dots.

`--scale 2` (the default) writes two sets. `2x` is the network's output. `1x` is that page averaged back down
to the scan's size, and is NOT the same as cleaning without the network: averaging crisp 2x strokes gives the
soft-edged line of a good scan, where levels alone leave strokes ragged. Deliver `1x` when the recipient wants
the original size, `2x` when they want resolution.

## Rules that came from getting it wrong

**Bare paper and pale screentone have the same brightness. Tell them apart before whitening anything.**
Whitening without telling them apart loses whole toned areas, three ways at once:
- *Flattening.* Paper brightness was estimated from the brightest thing nearby. Inside a large pale tone that is
  the tone, so the tone was divided out to white. Paper brightness varies slowly, so it is now a smooth surface
  fitted across the page as an upper envelope (`paper_map`); a smooth surface cannot follow a tone's outline.
- *Levels.* One white point for the page clips everything within 10% of paper, which is where pale tones live.
  The white point now varies: aggressive on bare paper, gentle on tone (`paper_weight`, from the local average
  with ink left out: paper averages to paper, a tone to its grey).
- *Dust removal.* Sparse tone dots look like dust one at a time. A mark is now removed only if it is tiny, never
  really dark, on bare paper, alone, and not one of a crowd (one page lost 21,000 "specks": its screentone).

**Check for that failure on every page, not by eye.** `clean` compares block brightness before and after and
records `tone_blocks_lost`; pages with a patch of lost tone are listed at the end of the run. A full run with
any such page is not finished.

**Measure skew by sharpness of projection, not by counting lines.** Counting long straight segments found too
few on most pages to trust. Turning the page in small steps and keeping the angle where row and column sums are
sharpest works on every page with panel borders and takes 0.03 s. Pages with no straight borders give a low
confidence and are left alone; so is anything under 0.4 degrees, because a rotation resamples the page.

**Smoothing before levels does nothing useful on black-and-white.** Tried at four strengths: no visible gain.
Ragged strokes at this size are a resolution limit; the network fixes them, a filter does not.

**Colour needs smoothing BEFORE the network.** A coarse print screen (a red tint over half a page) survives the
network as a grid unless the page is smoothed first (`--colour-denoise 8`); weaker smoothing leaves the grid.

**Which network.** Black-and-white: the manga model nearest the page height (they are trained per height).
Colour: the larger denoise model. The small denoise model left flat areas blotchy; the de-JPEG models keep the
print screen. All compared by eye on the same crops.

**Never neutralise a page that shows no paper.** On a cover printed to the edge the brightest thing is artwork;
making it white bleaches the picture. Such a page is only levelled (`white_reference`).

**Paper is a property of the VOLUME, not of the page.** Two failures come from deciding "what is paper" one
page at a time:
- *A page with no bare paper* (solid black with white lettering). The brightest large area is ink; taken for
  paper and divided out, a flat black page became a black-to-white gradient. `paper_map` now falls back to the
  page's true white when the fitted level is far below it.
- *A page printed with a flat tinted background* (tan, pink, orange title pages). One page cannot tell that from
  yellowed paper; it was "corrected" to white. Each folder's normal paper colour is now measured first
  (`paper_reference`), and a page clearly MORE tinted than its volume's paper is a colour page whose background
  is kept (`background_is_print`). Less tinted is fine: covers are on better stock. Flat tinted pages get light
  smoothing only, or pale lettering on the tint is eroded.

**Solid black is a range, not a value.** With the black point a fixed step above the ink, JPEG noise and mottled print
came out of the network as white pinpricks in black hair. It is now measured on each page from the areas that are
dark all round (the holes of a dark tone are not). `--black-margin` sets a fixed step instead.

**The cleaner checks its own result against the scan.** After levelling, any page where a dark area came out
light or a light one dark is redone against a plain constant white (`raw_check`, the `fallback` field). A
broken page is not something to fix one at a time: it should not come out of the cleaner at all.
`recheck` holds finished runs to the current rules and removes the outputs of pages an older version got wrong.

**The paper estimate is an upper envelope, so it sits ABOVE the paper on grainy stock. Recentre it.**
The symptom is grey noise and smudging all over a cleaned page. The fitted paper surface follows the bright end
of the grain; on grainy stock that can be 5% above the paper's usual value. Everything downstream then reads
bare paper as "a little below paper", which is how a pale tone reads: too little of the page counts as bare
paper, the rest is levelled gently, and the network sharpens the grain left there into dots and grey blotches
over faces, clothes and balloons. Four
steps now, all on by default (`--no-paper-fix` turns them off):
- `recentre`: scale the page so the most common bare-paper value is 1.0, looked for only as far below 1.0 as the
  measured grain can explain.
- `demottle`: divide out slow blotches (uneven yellowing) that a smooth surface cannot follow.
- `line_guard`: fine drawn lines are levelled as a tone is, or their soft edges clip and the network breaks
  them into dashes. Found by growing from plainly drawn pixels, not by one threshold (a blurred hairline sits
  right at any threshold and comes out dashed).
- `pale_specks`: after the network, small marks that never get dark and touch no ink go to white. The network
  draws screentone dots dark; what it makes of leftover grain stays pale.
Two things the fix must NOT touch, both found by testing pages chosen for what could go wrong before any
full run: an ink-wash illustration (soft greys a few percent below paper: `wash_share`, such pages stay on the
old path and are logged `wash_page`) and a pale screentone whose dots never get dark (`dot_tone`: many compact
dots packed close, which grain cannot imitate). Compare old and new output block by block when changing levels:
`tone_check` passes a wash that was bleached, because it measures against the same paper estimate.

**A guard that protects a rare thing must be tested on the common thing it could be fooled by.**
The symptom is a light grey haze left on pages after the paper fix. `dot_tone` (the guard for pale screentone)
at first asked only for five small compact dots in a 25 px window. Blotchy grain supplies those: the guard
claimed large parts of plain grainy pages, whitening was off there, and the network drew the leftover grain as
grey stipple on shirts, faces and balloons. It had been checked against the one page it was written to save and
never against plain grainy paper.
What separates them is the GRID: on a printed screen every dot's nearest neighbour is one pitch away, so
count x distance^2 / window area is 1; for scattered specks it is 0.25 (measured: 0.48 inside a real pale tone on
grainy paper, 0.24 on blotchy paper). The number is averaged over a neighbourhood before the cut at 0.36, because
window by window the two overlap. Two things that did NOT work: a spectrum peak test
(the scan's JPEG blocks are an 8 px grid of their own, so plain paper scores as regular) and a per-window cut
(holes in the real tone, specks of false tone). To find such a misfire: the log's `pale_tone_share` and
`bare_paper_share`; a story page under 45% bare paper with a pale tone share over 5% is worth a look.

**On colour pages the paper's cast is not one colour: fit it across the page.**
The symptom is yellowing left on one side of a colour page. One white
reference per page makes the page neutral where the reference was taken and leaves the rest: old stock is
yellower toward one edge, blue varying by 10 to 17% across a page. `paper_map_colour` fits a smooth surface per
channel to tiles that are plainly paper and divides it out; on by default with the paper fix. What it must NOT
touch, each found by looking at flagged pages before any full run:
- *A printed background.* A cream cover came out white with its greys turned blue; a tan back cover came out
  cream; a pale blue cover came out white. Three guards: never on a page already known to have a printed or
  flat tinted background; only on a page whose own white matches the VOLUME's yellowed paper (covers and
  inserts are on whiter stock, a tenth or more apart in blue; story pages sit within 0.05); and "paper" is only
  what lies as close to the page's white as yellowing goes, so a tan or cream print is not a candidate.
- A test folder of picked pages cannot measure its volumes' paper, so the guard above compares against
  nothing real. Either clean from the whole volume folders and pick the pages to write with `--only`
  (the paper is measured from every page of each folder whatever `--only` selects), or hand in the real
  volumes' references: `scanclean.py paperref VOLUMES_DIR > refs.json`, then `--refs-file refs.json`.
Block counts cannot tell leftover yellowing from a pale tint (both are "pale, slightly coloured"): the pages
with the most "tint lost" were the ones with the most cast removed. Look at them.
The lettering toolkit has the same step for a page already cleaned: `mt.py deyellow` (it refuses a page that
is under 35% bare paper, which is what a cover or full-bleed picture is).

**Not every set needs cleaning.** Judge each volume first, by eye on a few pages: clean sources need nothing;
only washed-out blacks, grain or low resolution earn any processing.

## Checking a run

1. The run's last line and `scanclean.log.json`: failures, pages listed for lost tone, how many were deskewed.
2. Contact sheets of every tenth page, before and after, at reduced size: anything that stands out.
3. At 2-3x: the pages `survey` put near the colour line, the darkest page, the page with the most pale tone,
   one of each colour kind, the most turned page along a panel border.

## Known limits

- A small, strongly compressed JPEG keeps some fine dots along its lines at 200% zoom: the network takes the noise
  beside a line for tone. We tried smoothing that noise first, with a filter and with a network. What removed it
  also damaged screentone, and at reading size the versions could not be told apart, so it stays.
- Fine fold lines and hatching thinner than a pixel in the scan come out dashed; that is the scan's resolution.
- A pale screentone on a grainy page can keep small white gaps where its dots fade into the grain.
- Wash illustrations keep their paper grain (they are left on the gentler path on purpose).
- Show-through from the reverse side is removed on bare paper but not inside toned areas, and a blank page can
  keep a faint ghost of it.
- A wash illustration with faint shading at the very edge of the page can keep a pale smudge in its margin.
- Colours are what the scan holds once the paper cast is removed; faded ink is not re-saturated.

## Many pages on cloud GPUs (optional)

`tools/scanclean_modal.py` runs the same cleaner on Modal: `modal run tools/scanclean_modal.py --in-dir IN_DIR
[--out-dir OUT_DIR] [--limit N] [--keep-1x] [--refs-file refs.json]`. Its docstring has the one-time setup (the
networks go into a Modal Volume). It uploads the page images to your own Modal account and is billed there,
with nothing capping the bill: try `--limit` first. `scanclean.py clean` does the same job with nothing
leaving the machine.
