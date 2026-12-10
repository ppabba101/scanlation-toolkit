# Views: what the agent looks at, and how large it is

An agent works on a page by looking at pictures the tools write: the whole page with a coordinate grid, a zoomed
crop, two pages side by side, a preview of a mask. This page says how large those pictures are, why, and how to
change it.

## The problem

A vision model does not receive a large picture at the size it was written. It is reduced on the way, by the
model's own input rules and possibly by the program that hands it over, and nothing tells the model that this
happened. A scanned manga page is often 2,000 by 3,000 pixels. Written whole, it can reach a model at well under
half size. Two things then go wrong at once: the numbers on the rulers, drawn 11 pixels tall, shrink until they
cannot be read, and the agent judges lettering at a small fraction of its size while believing it is looking at
the page.

## What the tools do about it

Every picture written for looking at is fitted to a **view budget** before anything is drawn on it. Rulers, grid
numbers, region ids and component numbers are drawn after the fit, so they are full size in the picture the model
receives. The numbers on a ruler are always page pixels, whatever the scale, so a coordinate read off any view
can be typed straight into another command.

Every such command then prints what it wrote:

```
views/grid.png: page 2000x3000, grid every 100px, shown at 0.424x
  view 890x1292 px at 0.424x the page (1 view px = 2.36 page px) -> views/grid.png
  REDUCED from 1x to fit the view budget 1568,1.15mp (the default): detail finer than about 3 page px is lost
  in this picture. To see more, crop a smaller box: `mt crop IMAGE --box x0,y0,x1,y1 --scale 1` shows up to
  about 1030x1030 page px at 1x.
```

The `REDUCED` line appears only when the budget made the picture smaller than was asked for. A view is never
enlarged beyond what was asked, and a picture that already fits is left alone.

## The setting

One setting, read in this order: `--view-max` on the command, `MT_VIEW_MAX` in the environment, the default.

| Value | Meaning |
|---|---|
| `1568` | the longest edge of a view, in pixels |
| `1.15mp` | the pixel count of a view, in megapixels |
| `1568,1.15mp` | both; this is the default |
| `none` | no budget: views are written at the scale asked for |

```bash
export MT_VIEW_MAX=2576,3.7mp                      # for every command in this shell
mt grid source.png --view-max none --out views/full.png   # for one command
```

**The default is a stated choice, not a measurement.** `1568,1.15mp` sits at or under the smallest standard
image limits that the makers of vision models publish. It was chosen by arithmetic from those published rules.
How any particular agent program resizes a picture before the model sees it has not been measured here. So:

- if you know your model and program pass larger pictures through untouched, raise it and the agent sees more
  of the page at once;
- if ruler numbers in the views still come out too small to read, lower it;
- if you run several kinds of agent on the same pages, set it for the one with the smallest input.

A smaller budget costs looks, not correctness: the agent crops more often. A budget that is too large brings the
original problem back without any message, which is why the default errs low.

## Which pictures are fitted, and which are not

Fitted: `grid`, `crop`, `sheet`, the sheets of `tiles`, the view of `probe`, the `--preview` of `ink`, `flood`, `shape`, `hollowmask`, `balloons` and `quad`,
the numbered letters preview that `edit` writes beside its letters mask, and the zoomed view `sfxdescribe`
saves.

Never resized: masks, cleaned pages, plates, lettering layers and finished pages. The budget is for looking; it
does not touch anything another command reads as a page.

Kept at page size on purpose: the heat maps of `diff` and `check`, and the `--debug` picture of `letter`. They line
up with the page pixel for pixel, so they can be given to `crop` with the same box as the page. `diff` and
`check` print a line when their heat map is over the budget; look at such a picture through
`mt crop HEAT --box ...`, not whole.

Not affected: the pictures `secondread` and `readback` send to the reading model. Those go to a model endpoint
with their own `--scale`, not to the agent's eyes.

## Slanted and sideways lettering: `mt crop --rotate`

Lettering drawn on a slant, or running up or down the page on its side, is easy to misread when it is looked at
tilted. `mt crop IMAGE --box x0,y0,x1,y1 --rotate DEG` turns the crop so the lettering reads level.

`DEG` is the lettering's own angle, counter-clockwise: 20 for a line that climbs to the right, 90 for one that
reads up the page, -90 (or 270) for one that reads down it. It is the same number a region's `"rotate"` takes in
`job.json`, so the angle that makes the view level is the angle to set the English at.

The box is still given and printed in page pixels. A turned view cannot carry page rulers, so it shows the box as
a blue outline with each corner labelled in page pixels; anything off the page is grey. Read the lettering in the
turned view and take coordinates from the same crop without `--rotate`.

## Checking a point before it is used: `mt probe`

`flood` and `hollowmask` grow a mask from seed points, and `edit --keep-at` and `--drop-at` pick lettering by a
point. A point read off a picture can be a few pixels out, and a seed that lands on a balloon's outline selects
the outline instead of the paper inside it. Until now that showed only after the command had run.

```bash
mt probe source.png --at "412,655;470,662" --mask masks/b3.int.png --out views/seeds.png
```

prints, for each point: the grey level there (0 black, 255 white), whether that counts as ink or paper (`--dark`,
default 128, is the dividing line), the lightest and darkest value in the 5 by 5 pixels round it, how far the
nearest dark stroke is (or, for a point on ink, the nearest paper), and for each `--mask` whether the point is
inside it and how far away it is if not. A point on ink, or within 3 pixels of a stroke, is marked with what to do
about it. With `--out` it also writes a small crop with rulers, the masks tinted and each point drawn as a
numbered cross-hair. `--json FILE` saves the numbers.

These are numbers, so they are exact where a picture is approximate: use them for questions that have a numeric
answer, and keep looking for questions of judgement.

## Every region at once: `mt tiles`

The last step of a page is to look at every region up close, and a person reviewing a page wants the same looks.
One `crop` per region is one tool call and one picture each; a heavy page has dozens.

```bash
mt tiles source.png final.png --regions inventory.json --regions job.json --out views/tiles.png
```

cuts every region out of the source page and the finished page at the same box and lays the pairs out on numbered
sheets: source on the left, result on the right (a wide region is shown source over result). Each tile carries its
number, the region's id, the page-pixel box it shows and its scale. Each sheet fits the view budget, so a page with
many regions gets several sheets, `tiles.png`, `tiles-2.png` and so on. The command prints an index:

```
    #  id      region box          shown (page px)     scale   sheet
    1  b1      120,150,290,403     57,87,352,465       0.66x   views/tiles.png
```

`--json FILE` saves the same index with the place of each crop on its sheet, for a program that wants to link a
tile back to its region.

Regions come from the lists in an `inventory.json`, a `regions.json` or a `job.json`: every entry with an `id` and
a box, or, for a job region, its shape. An entry with no box is listed as not shown.

To look only at some regions: `--only b3,s1`, or `--failed work/check.json` with the file `mt check --json` wrote.
With `--failed`, every region touching a flagged place is shown with that place outlined in red on the result, and
a flagged place that lies in no listed region gets a tile of its own. The file from `mt diff --json` works the same
way.

How large a tile is: `--zoom` (default 2) is the enlargement on a page about 1170 pixels high, and proportionally
less on a larger scan, so a sheet holds about the same number of regions whatever the resolution. `--tile` (default
250) is the longest side of one crop on the sheet; a region too large for it is shown smaller, and the index marks
it. `--pad` is how far past the region's box the tile reaches.

**What it is not good for.** A tile is smaller than a 4x crop. It shows whether a region was lettered, where, how
large and in what style, and it shows gross leftovers. A stroke tip left behind, a grey ghost, or a wrong letter in
small type can be missed at tile size: those still need `mt crop` of that region at 3 to 4 times. Tiles are page
content: keep them as private as the pages.

## What was tried

The fitting, the printed lines, the size of the ruler numbers, the turned crop, the point probe and the tile sheets
are covered by tests on drawn pages (`tests/test_views.py`). They were tried only on drawn test pages. Whether a given model reads the rulers
better at this budget than at another has not been measured, and neither has how many faults an agent finds from
tile sheets compared with one crop per region.
