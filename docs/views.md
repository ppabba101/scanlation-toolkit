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

Fitted: `grid`, `crop`, `sheet`, the `--preview` of `ink`, `flood`, `shape`, `hollowmask`, `balloons` and `quad`,
the numbered letters preview that `edit` writes beside its letters mask, and the zoomed view `sfxdescribe`
saves.

Never resized: masks, cleaned pages, plates, lettering layers and finished pages. The budget is for looking; it
does not touch anything another command reads as a page.

Kept at page size on purpose: the heat maps of `diff` and `check`, and the `--debug` picture of `letter`. They line
up with the page pixel for pixel, so they can be given to `crop` with the same box as the page. `diff` prints a
line when its heat map is over the budget; look at such a picture through `mt crop HEAT --box ...`, not whole.

Not affected: the pictures `secondread` and `readback` send to the reading model. Those go to a model endpoint
with their own `--scale`, not to the agent's eyes.

## What was tried

The fitting, the printed lines and the size of the ruler numbers are covered by tests on drawn pages
(`tests/test_views.py`). They were tried only on drawn test pages. Whether a given model reads the rulers
better at this budget than at another has not been measured.
