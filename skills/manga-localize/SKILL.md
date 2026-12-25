---
name: manga-localize
description: Translate and re-letter a manga page by hand, as an agent — read the page, erase the source lettering and restore the art behind it, typeset English dialogue with real fonts, and replace sound effects with English lettering in the artist's own style using an image model. Use when asked to translate, typeset, clean, re-letter or localize a comic or manga page, or to replace SFX.
---

# Manga localize

You are the letterer. There is no detector and no OCR: you look at the page, decide
what is lettering, and drive small tools that do exactly what you tell them. Every
tool takes page-pixel coordinates and writes an image you then look at. Nothing is
accepted until you have looked at it zoomed in.

Three engines, each used only for what it is good at:

- **LaMa** (an inpainting network) erases lettering and *continues the art behind
  it*: speed lines, hatching, tone, hair.
- **An image-editing model** hand-letters what the artist drew by hand, in the style
  of the page: sound effects, and large hand-drawn shouts and screams inside balloons.
  Only its letter strokes are kept. It is never trusted to translate, and restores art only through `restore --model redraw`, which measures what comes back against the page.
- **Real fonts** set dialogue that is printed type in the source, so it is verbatim by
  construction. Small handwritten asides are set in a handwriting face too.

**Match the medium.** Look at how each piece of text was made. Printed type gets a
font. Large lettering drawn by hand, however it is enclosed, gets drawn. Typesetting a
hand-drawn scream in a font is as wrong as leaving it in Japanese.

**The one rule with no exception: no box, plate or panel is ever drawn behind lettering
to make it fit.** Filling a balloon the artist drew and erasing lettering under a mask
are the method; a new container is not. English that does not fit is shortened, and if
it still does not fit the region is reported for review.

## Rights, and what leaves the machine

The person who runs this is responsible for having the right to work on the pages; the
tools cannot check it. Nothing is published or committed by any tool. Three tools send
image data to the model endpoint the operator configured, and each call costs money:

| Tool | Sends | Why |
|---|---|---|
| `edit` | a crop of the page round one effect (and a reference crop with `--ref`) | the image model draws the English lettering |
| `secondread` | the whole page | a model from another family lists the lettering it sees |
| `readback` | a crop of each finished English effect | the same reader boxes the letters so their order can be judged |
| `secondread --translation` | the whole source page, each line's Japanese and English, and the glossary entries that occur on the page | the same reader says where the English does not say what the Japanese says |

`restore`, and `balloons` when it restores a toned balloon, run LaMa on this machine
unless the operator set a remote restore backend; then the crops under the mask go to
that worker. Every other tool is local arithmetic. A crop of a page is the page: keep
crops, views and results as private as the pages.

## Setup

`mt` below means `python <skill folder>/tools/mt.py`; `mt <command> -h` lists a
command's options. The chapter runner puts a `./mt` launcher in each page folder;
working by hand, type the path or make one.

- Install from the repository root: `pip install -e .` (numpy, OpenCV, Pillow), and
  `pip install -e ".[restore]"` for torch if art is restored on this machine. Use that same Python for scripts of your own; a computer's default `python3` often has no numpy. `mt doctor`
  says what is missing and makes no paid call.
- `restore` downloads the LaMa weights once (about 200 MB) to `~/.cache/manga-localize/` (another folder: `MT_CACHE`, the same for everything that runs on this computer).
  The default is a manga-tuned model; `--model big-lama` is the general one (the two
  scored about the same on cases with known art). Restoring on another machine:
  `docs/compute.md`.
- `edit`, `secondread` and `readback` need an OpenAI-compatible endpoint:
  `MT_IMAGE_BASE_URL` and `MT_IMAGE_API_KEY` (or `LLM_*`, `OPENAI_*`), in the environment
  or a `.env` in a folder above the pages. `MT_IMAGE_MODEL` names the image-editing model
  and `MT_READ_MODEL` the reader; `mt doctor` shows what will be used. `docs/gateway.md`.

One folder per page: `source.png`, `masks/`, `model/`, `work/`, `views/`, `job.json`,
`inventory.json`, and a `steps.sh` you append every command to, so the page replays
from the source. Shell examples are POSIX `sh`: repeat a flag by writing it out, not
by expanding a variable.

| | command | what it is for |
|---|---|---|
| look | `grid`, `crop --box [--mask] [--rotate]`, `sheet a b [c]` | coordinates, zooms with rulers (or turned, to read slanted lettering level), side-by-sides |
| | `tiles SRC FINAL --regions` | every region on numbered sheets, source beside result: the final check, and a reviewer's view |
| select | `ink --box` | thresholds ink and **numbers the components**; keep/drop by id. `--min-stroke N` keeps brush strokes and drops thin lines; `--tips N` follows frayed stroke tips |
| | `hollowmask --seed` | a hollow effect (white bodies in a dark outline), one seed point per body |
| | `flood --seed`, `shape --like PAGE --poly/--rect/--ellipse/--brush` | a balloon interior or black burst; a mask drawn by hand, with `--add/--sub/--intersect/--erode/--dilate` |
| | `union` | several masks into one |
| | `probe --at "x,y"` | what is at a page point, before it is used as a seed or a pick: grey level, ink or paper, distance to the nearest stroke, inside which masks; `--out` draws the point on a view |
| clean | `balloons --regions` | every balloon in one go: finds lettering and interior, paints out, writes masks and `job.json` (BUBBLES.md) |
| | `restore --mask` | LaMa: erase under the mask, continue the art |
| | `restore --mask --model redraw` | the same where the lettering stood on dense line art (rubble, leaves, hatching, a crowd): the image model carries the drawing on, and only what is under the mask is taken, in the page's own tones and grain |
| | `fill --mask` | flat tone (white balloon paper, a black burst) |
| | `whiten`, `deyellow` | scan grain in an area meant to be white; an uneven paper cast on a colour story page |
| | `paint --ops` | hand painting: lines, polygons, clone-stamp, restore-from-source |
| letter | `sfxdescribe` | measures a source effect and saves a zoomed view (up to 6x), for the prompt |
| | `edit` | image-model lettering of one sound effect, composited as whole letter components |
| | `quad --mask / --pts` | the four corners of lettering that lies on a surface in perspective, for a region's `"quad"` |
| | `style --mask` | measured size and weight of source lettering |
| | `capacity --job / --mask` | before the wording is settled: how many characters and lines of English each balloon holds at the dialogue size |
| | `letter --job` | typeset dialogue from `job.json` |
| check | `diff a b --allow` | did anything change outside the masks you declared |
| | `check [--interiors masks]` | old lettering left behind, art whited out, blank patches where art should continue; with `--interiors`, ink inside a balloon that is not the new lettering |
| | `lint job.json --page final.png` | faults a rule can name, in the English (punctuation, spacing, forced breaks, dropped figures) and in the set lettering (overlap, on the outline, squeezed, tight lines, uneven sizes) |
| | `sfxstyle` | does a new effect match the one it replaces: footprint, fill, stroke weight, colour |
| | `secondread`, `readback` | what another model family sees on the page; whether an English effect reads in English order |
| | `again` | parts of the page that are the very picture of a page already finished in this series (title card, memory, recap): finds them (`prep` does so by itself) and takes the finished lettering over |
| | `look`, `look save NAME` | the series' looks for lettering that comes back, with pictures, shared at once with everybody lettering it |
| | `sizes PAGE…` | the size of every ordinary line on several pages side by side, and which stand apart although the original prints them alike |
| | `earlier CHAPTER:PAGE`, `earlier --find WORD` | a page of the book before yours, original beside English, or every earlier line with a word |
| | `stylecheck CHAPTER` | which style or face each page of a chapter used, and where pages disagree |

**How large a view is.** A picture you open is not always the size it was written: a
large image is reduced somewhere before a vision model receives it, and nothing says
so. So every picture these tools write for looking at (`grid`, `crop`, `sheet`, `tiles`, each
`--preview`) is fitted to a view budget first, and its rulers, ids and numbers are drawn
afterwards, at full size. Each command prints what it wrote, for example `view 890x1292
px at 0.424x the page (1 view px = 2.36 page px)`, and a `REDUCED` line when the budget
made the picture smaller than you asked for. Read that line. At 0.4x a 20 px character
is 8 px tall: such a view FINDS things, it does not read or judge them. To read or judge,
crop a smaller box; the `REDUCED` line says how large a box still shows at the scale you
asked for. Ruler numbers are page pixels at every scale. The budget is `MT_VIEW_MAX` in
the environment, or `--view-max` on one command: a longest edge in px (`1568`), a pixel
count (`1.15mp`), both (`1568,1.15mp`, the default) or `none`. The default is a
conservative stated limit, not a measurement of your model: `docs/views.md`. Masks,
plates, lettering layers and pages are never resized, and a heat map stays page size
because it lines up with the page: look at it through `crop`.

## The loop

### 1. Read the page — scene first
Write one line per panel, in reading order, saying what physically happens: who does
what to whom. Sound effects name actions, so the scene decides how an effect is read.

Then `grid` the page and `crop` every area that might hold lettering, and write
`inventory.json`: `{"scene": [...], "regions": [...], "effects": [...]}`. Every entry
has `id`, `kind`, `box` (the lettering itself, x0,y0,x1,y1), `ja`, `text` (the English)
and what is behind it. Kinds under `regions`: **balloon** (anything with an outline of
its own), **burst** (light text on a dark shape), **loose** line, **aside** (small
handwriting), **sign**, **drawn** (large hand-drawn text that is the point of a
balloon), **leave** (punctuation-only bursts, logos, anything already in Latin letters,
with why). Sound effects go under `effects`, each with its `parts` when it is drawn in
pieces.

Every spoken or thought line may also say whose it is (a chapter run's brief asks for it):
`speaker` (who says it), `to` (who it is said to; left out for narration and private
thought) and, when the Japanese sentence leaves its subject out, `subject` (who or what
the sentence is about: whoever you are making the English subject). Name people as the
glossary does. Follow the balloon's tail; a tailless or off-panel line is placed by the
panels either side of it. Where the page does not settle one of the three, write
`unclear` for it, with the candidates if you have them (`"unclear: the captain or the
cook"`), instead of a guess. English with the wrong "he" or "you" in it reads just as
well, so a guess cannot be caught later; an `unclear` becomes a question the human
reviewer answers (`review.py index`).

Lettering on a slant or on its side is misread when read tilted: `crop --box … --rotate
DEG` turns the crop so it reads level. DEG is the lettering's own angle,
counter-clockwise (20 climbs to the right, 90 reads up the page, -90 down it), the same
number a region's `"rotate"` takes, so the angle that levels the view is the angle to
set the English at. A turned view has labelled corners, not rulers: read it, then take
coordinates from the same crop without `--rotate`. Upright characters stacked in a
column need no turning.

**Lettering or streak?** Compare texture, not shape. Speed lines are thin, ruled and
clean. A thick mark with the same brush texture as lettering you have already found is
lettering until you can say what else it is. **One sound is often split into pieces
drawn far apart**, strung along the motion: a huge first character in one corner, the
trailing character across the figure. A lone character that reads as a clipped
half-sound means the rest is elsewhere in the panel: find it before you translate.

After the inventory, run `mt secondread source.png --inventory inventory.json --out
work/secondread.json` and look at every box it reports that the inventory lacks. Its
finding is better than its reading: trust your own eye for what a piece says.

### 2. Translate
Translate from the page: who speaks, what just happened, how loud. Write for the
space. The English must be correct, natural English in the speaker's voice; a dialect,
a lisp or a catchphrase stays one. Record source and English for every region in
`job.json`, including the ones you leave.

A brief from the chapter runner may carry a "Background to this chapter" note: a few
lines on the pages before yours, so that you know who is on stage and who a "he" or
"that" points back to. Use it to decide who a line is about. It is not on your pages
and is never lettered, and where a page plainly shows otherwise the page wins.

**Know the space before you settle the wording.** As soon as the balloon interiors exist
(`flood`, or `balloons`), `mt capacity <page> --job job.json` (or `--mask
masks/b1.int.png --mask …` before there is a job) prints for each balloon how many
characters and words of ordinary English set at the dialogue size, in how many lines
and how long a line, and with `--words 12,20` the size a line of that many words would
come down to. The same goes to `capacity.json`. The size is each balloon's own largest:
its style's `max_size`, or the size of its source characters when the region has
`"like"`; `--size N` measures every balloon at one chapter-wide dialogue size instead.
The typesetter itself does the measuring, on the region as `letter` will set it, so a
line within the figure does set at that size.

Use the figure to choose between two wordings that both say what the Japanese says:
take the one that fits. It is a rough unit. Letters differ in width and lines break
differently; in a balloon wide enough for twenty characters a line, other wordings came
within about a tenth of the figure on drawn test balloons, and in a narrow one (eight
characters a line) anywhere from 0.6 to 1.5 times it, because there one long word
decides. `capacity` marks those `narrow` and says how long a word still sits on a line.
**Meaning is never cut to meet the figure.** A line that needs the room is set smaller;
`letter` then says by how much it is over, and that is the right outcome for a line
that cannot be said shorter.

Each effect gets a real English effect that fits the action; read them back in panel
order: they should tell the sequence (catch, then slam), and two effects saying the
same thing means one is misread. **Never break an effect word to make it fit.** An
effect the source drew as ONE column or row is one unbroken English word: for a tall
narrow source run the word down its long axis (one letter per level), do not stack
"THU / NK!". Only an effect the source itself drew in parts set APART keeps a split,
and then break it where it can be said (SLA / SH!, KRA / KOOM), never leaving a piece
with no vowel (CK!, NK!); parts that touch or sit side by side take the whole word
across their joint footprint. When the parts are far apart with a figure between, say
so in your report, because half-words read slowly.

Names: a logo or product name drawn as a piece of design, and any lettering already
in Latin letters, is left exactly as drawn. A brand or product name is a NAME wherever
it is spoken or printed: romanise it and record it in the glossary; never turn it into
the English word it happens to mean. Signs and title cards that carry the story (a
game's title on a screen) are translated.

### 3. Sound effects
0. **Typed or drawn?** Compare the same character in two effects at 3x. If it has the same
   shape both times, with even strokes on an even baseline, the source set it in a font, as
   webtoons mostly do with small sounds. Then set the English in type as well: one style for
   all of them (`effect-typed` in styles.json), `mt letter` on the cleaned art, letters about
   as tall as the source's characters even where the word runs wider than they did. The steps
   below are for lettering that was drawn by hand. An image model asked for a word 15 px high
   gives a different hand each time, and smaller than the source.
1. **Stroke mask, per effect.** `ink SRC --box … --min-stroke 5 --tips 12 --dilate 3
   --preview v.png`. Look at the numbered preview and re-run with `--keep-ids` /
   `--drop-ids`; cut a stroke free of hair or a burst with `--poly`. Ids belong to one
   run: any change of box, polygon or threshold renumbers them. A hollow effect
   (white bodies in a dark outline): `hollowmask SRC --seed "x,y;x,y" --box B --out M
   --preview P`, one seed per body; it grows each seed through the white of its own
   body, closes small outline gaps (`--gap`), reports a leak per body and adds the
   outline. A body that touches the page or box edge is reported as leaked: draw it
   with `shape --poly`. Thick outline ends stick out past the mask: dilate until the
   tinted preview covers every stroke. A seed or a pick point read off a view can be a
   few pixels out, and a seed that lands on the outline selects the outline: before a
   `hollowmask`, a `flood` or an `edit --keep-at`, `probe SRC --at "x,y;x,y" --out
   views/seeds.png` says for each point whether it is on ink or paper and how far the
   nearest stroke is, and shows the points on a crop.
2. **Plate: ONE restore.** Build the masks for every effect and every piece of loose
   text on the page first, `union` them, look at the union tinted over `source.png`
   (`crop --mask`), and only then `restore <page so far> --mask all.png --out
   work/plate.png`. Look: the lettering is gone and the lines run on underneath. A
   surviving tick means the mask missed a tip. **Never restore a plate a second time to
   tidy leftovers**: the network continues the leftover fragments as art and the area
   turns into dashed outlines and grey ghosts. Widen the mask and restore again from
   the pre-restore image with the full union, then re-composite the effects with
   `--reuse`, which is free. `restore` warns when it is patching a plate.
3. **Describe, then letter, per effect.** `sfxdescribe SRC --glyph <its stroke mask>
   --box <the crop you will send>` prints the effect's size, stroke thickness and fill
   and saves a zoomed view, saying at what scale. OPEN the view and answer its questions
   from the picture; if it says the view was REDUCED, crop one letter at 6x as it tells
   you, because fill and edge cannot be judged below that. Fill
   in `prompts/sfx-replace.txt` (worked prompts for each kind of construction:
   `prompts/sfx-examples.md`), then

   `edit SRC --onto <page so far> --box <2-3x the area> --mask hull.png --prompt-file … --grow-to <its stroke mask> --tag s1 --out next.png`

   The model sees the *source* crop, so it copies the lettering style; its new strokes
   are found as components, taken **whole**, and darkened onto the plate. The hull
   (`shape --poly`) only says where lettering is expected: nothing is clipped at its
   edge. `--grow-to` enlarges English that came back smaller than the source. Read the
   component table and open the preview:
   - a component that is not a letter (a redrawn bit of art, a leftover stroke) →
     `--drop-at "x,y"`; one fused to a letter → `--exclude mask.png`. Pick components by
     a page point (`--keep-at`, `--drop-at`), not by id: ids renumber whenever the
     plate, the mask or an `--exclude` changes. `--keep-at` keeps ONLY the listed
     components;
   - `RUNS OFF THE CROP` → widen `--box` and re-run; wrong word, illegible, wrong
     style → re-prompt (drop `--reuse`), saying what was wrong; `--n 2` for options;
   - over dark art add `--halo 3` to keep the light outline the model drew.
   Re-running with `--reuse` re-composites the saved reply at no cost. Chain: each
   `edit` takes the previous output as `--onto`.
4. **Which composite.** Read the fill from a zoom, never from memory or a reduced
   view: solid black; an outline with a white body; an outline filled with dot tone;
   white on dark; an outline with the art showing through.
   - solid ink on a light ground: the default (`letters`); it carries an outlined
     letter's white body across automatically;
   - hollow letters over screentone or dark art: `--composite hollow`. It finds the
     white bodies first, paints them opaque and takes only the outline hugging them.
     `--clip MASK` cuts the letters where the source effect is cut by a page or panel
     edge; `--fatten 1-2` / `--thicken 1` redraw a small effect's thin, stair-stepped
     outline heavier and smooth; `--body tone --tone-box X0,Y0,X1,Y1` (a patch of flat
     tone in the source) or `--body black`, with `--line` and `--white-edge`, when the
     source's letters are tone-filled or solid with a white edge. Read the kept/dropped
     list it prints before reaching for points;
   - tone-filled or white-edged letters drawn by the model itself: `--composite
     shapes`, which carries each letter across whole (line, tone body, white edge); a
     stray is removed with `--exclude`, since touching letters come as one shape;
   - see-through letters (an outline only): `--no-fill`.
   - **colour art** (a glow, a gradient, a blur, letters that cross a balloon's edge or lie
     over a see-through balloon): `--composite changed`, prompt from
     `prompts/sfx-replace-colour.txt`. Give `--mask` as a rough box `x0,y0,x1,y1` round the
     old and the new word: no stroke mask, no cleaned plate. The model removes the old word
     and draws the new one in one call, and all it changed there comes across whole, glow
     and soft edges included, while the art between and around the letters stays the page's
     own pixels. Do not cut the reply out along the old strokes (`hull`): English letters
     stand elsewhere, and come back in slices. Before writing the prompt, zoom in and name
     every layer behind the word, front to back, for the model has to continue each of
     them. A small or repeated effect is better set in type with `"glow"` and `"gradient"`
     (Styling a region) on art mended with `mt restore`. Longer texts too: the image model
     spells short words well and long or mirrored ones badly ("Raader's"). A system window is
     therefore set in the `system` face, `"mirror": true` when it is seen from behind; flip
     your crop to read it.
   - **letters smeared by speed** (edges fade in one direction and stay sharp in the other):
     look for it before you write the prompt; `mt blur SOURCE --mask <source strokes>` says
     which way and how far. Asked for motion blur, an image model gives a soft edge all round
     or brush streaks. So have the word drawn with crisp edges, and then
     `mt blur SOURCE --mask <source strokes> --page DRAWN --letters model/<tag>.letters.png
     --out FINAL` smears it as the original is, colour and outline together. It makes the
     ground behind the word itself, in seconds and at no cost (`--plate` if you have it).
     A cry set in type takes `"motion": {"angle": 90, "length": 11}`.
   - **the ink's own colour**: `mt recolour SOURCE --mask <source strokes>` measures the
     rim and the ink; put those codes in the request. Judged by eye, a plain white rim was
     asked for as "ivory" and came back cream. If the drawn word is a little off all the
     same, the command with `--page FINAL --letters model/<tag>.letters.png --out FINAL`
     shifts it at no cost. Ink that fades from one colour to another it only reports.
   - **an effect that lies across a text** (a chime over a status window, a crash over a
     caption): build it in the artist's layers. Asked for both at once, the image model
     avoids the overlap: it pushes the text into a corner or makes it smaller, and its
     lettering is a little different each time. So: (1) one `--composite changed` call that
     takes the text away, leaves the windows empty and draws the effect where it stood;
     (2) a second call on that result that takes the effect away, which gives the plate;
     (3) the text set with `mt letter` on the plate, each block with its middle where the
     source's was and at the source's size, also where the effect will hide part of it;
     (4) `mt over LETTERED --plate PLATE --drawn FIRST --out FINAL` lays the effect back on
     top. A window that covers part of another window's text goes over it the same way:
     letter the lower one first, then `mt over … --drawn PLATE --mask X0,Y0,X1,Y1`
     (`--strength 0.7` where the text shows through). Then compare with the source: the
     same words half covered, by about as much, nothing moved aside.
   - **an effect that comes back** (the same chime in every chapter): save the
     first good one with `mt look save ding --page final.png --box … --en DING --when …`, and
     draw the next with `mt edit … --look ding`: its picture goes along as a reference for
     the letters, while place, size, slant and colours come from the page. Without it every
     chapter gets a new hand.
5. **The footprint is part of the style.** Measure the source effect's whole box,
   including long-vowel bars, trailing small characters and marks, and make the
   English cover that ground. A tall effect stays tall. Elongation in the source
   becomes elongation in the English: a long bar under a character is a drawn-out
   vowel, so draw the vowel out; do not delete the bar and set a small word where the
   first character was. If the English ends up under about two-thirds of the source's
   height or width, it is wrong; re-prompt with the box's proportions.
6. **English reads in English order, whatever path the Japanese takes.** Japanese
   effects run top to bottom and right to left, often on a slant from upper right to
   lower left. Never map English letter for letter onto that path. Cover the same
   ground with the order turned: one row, left to right; a slant that travels left to
   right; a column with exactly one letter on each level; or, for an effect in
   separate parts, the first letters in the upper part and the rest in the lower. Say
   in the prompt where the FIRST letter sits (the left end, or the top). Never scale
   lettering by different amounts in width and height: if a reply does not fit, the
   layout is wrong, not the size.
7. **Repeats must match.** When one effect recurs across a page, letter the first,
   get it right, then crop it (`crop <page> --box … --scale 1 --out ref.png`) and pass
   `--ref ref.png` to every later call, telling the model the second image is a style
   reference to copy exactly: same letterforms, weight, outline and spelling. Still
   read the component table: with a reference the model sometimes leaves a source
   stroke in.
8. **Prove it matches.** After each effect run
   `sfxstyle --source SRC --final <page> --glyph <source stroke mask> --letters model/<tag>.letters.png`.
   It fails on SMALLER (under 80% of the source's span), THICKER, FILL CHANGED,
   STROKES EVENED OUT and COLOUR OFF (its line has the command that mends it). Fix every failure by laying the English out again; a sentence in
   the report does not clear one.
9. **Every effect.** A page with effects still in Japanese is not finished. If you
   run out of budget, say which remain; do not present the page as done.
10. **The fallback: a gloss.** Replacement is the default and stays the default. A gloss
   leaves the Japanese exactly as drawn and sets small English beside it. It is allowed
   in two cases only: **the image-model edit for that effect has failed twice**, or **a
   sign is too ornate or calligraphic to recreate**. It is never the first choice, and
   every use is listed for the reviewer. In the job:
   `{"id": "s3", "mode": "gloss", "text": "Crash", "beside": [x0, y0, x1, y1], "why": "two failed edits"}`
   (`"why"` is `"two failed edits"` or `"ornate sign"`; `letter` refuses a gloss without
   one. `"beside"` is the Japanese's box or its mask.) `letter` draws the glyphs and a
   thin outline in the ground's own tone and nothing else: no retouch, and no box, plate
   or backing of any kind, on any ground. It proposes the nearest clear ground beside the
   box, inside the panel and off the other regions, and prints **the share of the ground
   under the text that is line or tone**. That figure is all it knows: it cannot tell a
   face from a wall. Look at every gloss at 2x. If it sits on something that matters, or
   is flagged `OVER ART`, give `"at": [cx, cy]` yourself (the other places it found are
   printed), and `"panel": [x0, y0, x1, y1]` when it says it found no panel border. The
   size is 0.7 of the job's dialogue size (`defaults.max_size`) unless the job gives
   `"gloss": {"size": N}` or the region a `"size"`; that 0.7 is a starting guess, not a
   measured convention, so judge it against the page's dialogue. Tried on drawn test
   pages only. A glossed region counts as lettered for the page, and is recorded as
   subtitled in `final.png.letter.json` (its row has `"subtitled": true`): say in your report which regions
   were glossed and which of the two reasons applies.

### 4. Bursts and balloons
Plain balloons are done in one go by `balloons` (BUBBLES.md). By hand:
- **Burst**: `ink --polarity light --thresh 110 --poly <text only>` → `fill --color
  "#000000" --grow 3` (the grow removes ghost halos).
- **Outline balloon**: `ink --thresh 205` in a box **clear of the outline on every
  side** → `fill`.
- **Text over tone or art**: a stroke mask (`ink`, `hollowmask`, the balloon tool),
  never a box, in the page's one `restore`. A box-shaped mask invents everything
  inside it as blank; `restore`, `fill` and `check` print a WARNING for a mask that is
  a solid block instead of strokes.
- **Large hand-drawn text in a balloon** (a brushed scream filling it): erase it as
  above, then letter it with `edit` exactly like a sound effect, with the balloon
  interior as the hull. Afterwards spell the result back letter by letter against the
  English you asked for. In a balloon more than about twice as tall as wide, stack it
  one letter per level, each about as tall as a source character.
- **Small handwritten asides** (a muttered remark beside a character, a whisper along
  a balloon's edge, a scrawl on the art): typeset, in a `hand` face (FONTS.md), with
  `"rotate"` for a slant and `"stroke": {"width": 2, "color": "auto"}` over tone. Never
  the image model: it fails at small handwriting. Every such mark goes in the
  inventory; none may be left in Japanese.
- **Interior for typesetting**: `flood --seed`. If its bbox reaches your `--box`, the
  outline has a gap and it leaked: draw the interior with `shape --poly`.

### 5. Letter
Write `job.json`, run `letter --dry-run`, clear what it prints, then `letter <cleaned
page> --job job.json --out final.png --layer-out work/letters.png`. Deliver `final.png`
at the page's own size. Keep the cleaned page you ran `letter` on: a later correction
to one balloon is re-set from it with `letter --only <id>` and no model call.

**Set it like the source.** Give every typeset region `"like": "masks/<its
removed-lettering mask>.png"`. The typesetter then reads the source lettering and:
centres the English where the Japanese sat; lets it grow as large as the source's
characters; stops it covering more of the balloon than the source did; sets white text
where the source was light on dark; and uses the heavy face where the source is
plainly heavy. Anything you state in the region (`font`, `margin`) wins. **Size comes
from `"like"`:** do not put a `max_size` in `defaults` (a page-wide cap is why balloons
look underfilled), and give one only to a region that has no source mask to be like.
Font size is not letter height: a size of N px draws capitals about 0.65 N tall, so a
cap chosen by eye comes out far smaller than the Japanese it replaces.

**Which face** is FONTS.md's question: what the source lettering IS, in a fixed order
of questions; in a chapter a `"style"` from the shared `styles.json`. What the tool
cannot measure, so you must look, is bold against regular; `style SRC --mask …` prints
the size and weight it measured. Speech in a balloon never takes a serif face. Margins
are not copied from the source: vertical Japanese leaves wide side gaps that horizontal
English cannot keep without shrinking.

**When it does not fit.** In order: reword shorter (or give `"text_short"` beside
`"text"` and let the tool choose); force the breaks with `"lines"`; hyphenate one long
word at a syllable (HOST- / ESS), since a single long word in a tall narrow balloon
sets the size for the whole balloon; accept smaller type. A word is never broken across
lines without a hyphen. The tool's own hyphen falls only where both parts can be said
(BATTLE- / FIELD, never BAT- / TLEFIELD); it works from rules, not a dictionary, so read
each break it prints and give `"lines"` where you would break the word elsewhere.

A person's name or a one-word shout goes on ONE line where it fits there at a readable
size, unsqueezed. Where one line would be undersized (the typesetter prints UNDERSIZED),
break it ONCE at a syllable boundary with a hyphen: a four-syllable name in a tall
narrow balloon is set as two lines, `"lines": ["TAKA-", "HASHI"]`. It is never squeezed
and never delivered undersized.

English is read level: never turn a line sideways to fit a narrow
balloon; rotate only what the source itself draws on a slant. `letter` marks type
under 8 px (at a page about 1170 px high) TOO SMALL. It prints UNDERSIZED only when
the line is far under its source's size AND another setting it can compute itself is
clearly larger (other breaks, or one hyphen break of the longest word); the line names
that setting and its size, and the page is not finished until it is taken. Where
nothing sets the line larger it prints "small for its source ... but as large as this space": that is
not a warning, and rewording away from the meaning to clear it is wrong. Both are
fields of the letter report (`undersized`, `small_for_source`, `remedy`). It narrows type to 95% or 90% of
its width when that is what a line needs, and no further: narrower than that the
upright strokes thin and the line looks squeezed. A region that does not fit at 90% is
NOT LETTERED, and its line says how far off it is: about what share too long at
`min_size`, about how many characters to cut, and the size the wording would set at as
written. Reword by those numbers. The
source lettering is put back there when the region has `"like"`, and the region is left
empty when it has not. The one exception is yours to state, on that region only, for a
line that truly cannot be reworded (a name, a title): `"scale_x": 0.85`. `letter` sets
it and prints SQUEEZED beside it; a `scale_x` in `defaults` or a style is ignored. So read `letter`'s last line
after every run, and after any change of style or face re-run it on every page. A
region that still does not fit is reported for review; it is never boxed.

**Centring.** `"like"` centres the English on the Japanese, and where the Japanese sat
near the middle of the balloon, on the middle exactly. A loose line stays where the
Japanese was; the typesetter moves a block only when holding the place would cost
about a third of the size. `"center_on": "masks/<mask>.png"` names the place yourself.
`letter` prints `OFF-CENTRE` for a block well away from the middle of its shape: fix
the shape or add `center_on`, then look at `--debug`.

**Lettering on a surface (a signboard, a wall, a van's side, a banner, a book cover).**
Type that lies on something in the scene takes that thing's angle: it turns with it,
leans with it and narrows with it as it recedes. Level type on a board drawn at an angle
looks pasted on. The same goes for a floating window or a screen that leans away: when its
left and right edges are not parallel, the letters on the left lean one way and those on
the right the other, and text set straight reads as lying on the page and not in the
window. Take the four corners of the window's frame, and `"within"` for the part the text
fills; it goes together with `"mirror"` and `"glow"`. Such a region gets a `"quad"` instead of a `"shape"`: the four page
points where the corners of the TEXT's own rectangle land, in the text's frame
(top-left, top-right, bottom-right, bottom-left as a reader of it names them). The
typesetter lays the text out flat and projects it. One description covers a turn, a
slant and a true tilt.

1. In the inventory, every sign and every piece of lettering on an object says
   `"surface": "level" | "turned" | "perspective"`. Decide it from a 3x crop: are the
   lettering's top and bottom lines, and its left and right sides, parallel to the page
   edges? Parallel to each other but turned: turned. Not parallel to each other (the
   characters get smaller or closer along the board): perspective. If in doubt, measure:
   `mt quad source.png --mask masks/<its stroke mask>.png` prints which it is.
   Say also which way up the writing stands in the drawing (`"way_up"`: upright, on its
   head, tops to the right, tops to the left) and whether its line bends: that is what
   gets lost, and a reader sees it at once.
2. Erase as usual: a stroke mask of the lettering, in the page's one `restore` (a plain
   white or black board: `fill`).
3. Corners. Normally `"quad": "auto"` with `"like": "masks/<stroke mask>.png"`: the
   corners are read off the source lettering's own outline, so the English takes exactly
   its place. Use the BOARD's corners instead when the source lettering is too sparse to
   show the plane (one or two characters, a ragged block): read the four corners of the
   board off a zoom and `mt quad source.png --pts "x,y;x,y;x,y;x,y" --inset 0.08
   --out work/s1.quad.json --preview views/s1.quad.png`, then `"quad": "work/s1.quad.json"`.
   LOOK at the preview: the pink grid must lie on the surface, its lines along the board's
   own edges; TL must be where the first letter's top-left goes.
4. Direction. The quad is in the text's frame. Text that runs DOWN a surface (letters on
   their side, tops to the right): `"turn": 90`; running UP it: `"turn": 270`. Upside down
   in the drawing (a newspaper on the ground, a page the person opposite is reading):
   `"turn": 180`, and the English stands on its head too. The drawing says how that paper
   lies, and English the right way up on it looks stuck on. Afterwards hold the finished
   sign beside the original: the same way up, the same end first? A surface that BENDS
   (a page lying over rubble, a flag, a label round a bottle): with `"like"` the tool reads
   the bend off the source's own letters and the English follows it (`letter` prints
   "bent"; `"bend": false` keeps it stiff). Where it misses the bend or gets it wrong,
   read points along the text's own top and bottom edges, both from its
   first letter to its last, `mt quad source.png --top "x,y;x,y;…" --bottom "x,y;x,y;…"
   --out work/s1.quad.json --preview views/s1.quad.png`, and the letters follow the bend;
   for a text on its head the top edge is the lower one on the page. What makes such a line
   look printed there and not laid over it: letters that fill the band from edge to edge
   as the source's characters do (capitals, a face of the source's weight, `"stretch"`,
   a few pixels of `"surface_margin"`), the source's own colour and grain (taken from it
   by itself; letters the artist filled with dots or hatching inside an outline are filled
   with that same print, so leave `"fill"` out there), and only the letters erased, so that the band keeps
   its drawn edges. A short
   name on a tall board is neither: it is STACKED, one upright letter a row, as such
   boards are lettered, `"stack": true` (chosen automatically for a word of up to 12
   letters on a surface more than 2.2 times as tall as wide). Follow what the source did:
   upright stacked characters -> stack; characters on their side -> turn.
5. Several lines on one board (a name and a smaller line under it) are several regions on
   the SAME quad file, each with `"within": [u0, v0, u1, v1]`, the part of the board it
   takes in fractions of the board's width and height. They then share one perspective.
6. Face and fill. Sign lettering fills its board: a display face as heavy as the source
   (`serif-bold` for mincho-like boards, `heavy-condensed`, `sign`), `"stretch": true` to
   fill a wide board both ways; stacked letters are widened to the board automatically
   (`"max_stretch"`, default 2.2). `"fill": "auto"` and `"stroke": {"width": 2, "color":
   "auto"}` work as elsewhere.
   HOLLOW letters, drawn as an ink line with the bare board inside (common on shop signs in a
   line drawing): `"hollow": true`, no `fill` and no `stroke`. The line takes the source's
   width and ink from `"like"` and wanders a little, as a pen does. A dark fill with an even
   outline in their place reads as a grey patch. To clear such letters, or any drawn in thin
   line on a plain or shaded board, `mt lift-ink source.png --mask masks/s1.png --out
   work/plate.png` takes only the ink and leaves the board between the lines as the artist
   drew it, light, wear and grain; a redrawn board comes back a shade off. The board's edges
   and lines that run on past the letters stay; `--keep` holds one that it took all the same.
   PLACE: give `"like"`, and a line of text is laid between the board's own drawn edges, as
   far from each as the source's was, and leans as its strokes do; `letter` says what it
   changed. The outline of the text alone is a poor guide to the corners: its first and last
   characters end where they end. Then look: the foot of the letters runs with the edge of
   the board, and there is as much board above them as the source had.
   PARTLY HIDDEN (smoke, a figure, the panel's edge): erase the cut-off characters too, a
   stroke of one is easily missed; give the quad of the whole name and `"clip"`, the part in
   sight (a mask, a box or outline points), so that the letters go behind what stands in
   front. When the reader has just seen the sign whole, that is enough: no small word beside.
   At a panel's edge the board goes on behind the frame. Its hidden corners lie where its own
   edges would run on to (points outside the panel are fine), and the text keeps the lines
   and the size the original has: two columns with the second half out of sight stay two
   lines, the second one cut through its letters. The whole name shrunk into the strip in
   sight looks like a label pasted on. Keep enough in view that the sign can still be read:
   the word that matters goes in the line that is whole. `letter` says STOPS SHORT when the
   original is cut by a border and the English is not, and OFF THE BOARD when a side of the
   text runs 4 degrees or more off the drawn edge beside it.
7. `letter` prints, for each such region, the surface size, the letter height and
   warnings: NOT WHERE THE SOURCE LETTERING WAS (corner order or a missing `within`), a
   TALL surface lettered across its width, lettering that spans little of its place, and,
   for a sign set the ordinary way, FLAT ON A TILTED SURFACE. Clear every one, then look
   at the sign at 2x beside the source: same angle, same narrowing, same weight.

A hand-drawn or decorated title (brush lettering with its own look) that carries the
story is still an `edit` with the image model; say in the prompt that the lettering lies
on the surface and recedes with it. `quad` is for lettering that was TYPE on a surface.
Look at a logo at 3x for things drawn into it: a column standing for a stroke, a star for a
dot, a leaf on the last letter. They are half of what the title says, and plain type loses
them; have the same thing drawn into the English word, on a letter whose shape allows it.

### 6. Check
1. `diff SRC work/clean.png --allow <stroke masks, letters masks, fill masks> --grow 7`
   → 0 px outside. `diff clean final --allow <interiors>` → 0 outside.
2. `check --source SRC --final final.png --glyph <every removed-lettering mask>
   --letters <model/*.letters.png> --letters work/letters.png --json work/check.json`.
   It reports old lettering left behind, original art whited out, and regions that are
   blank where the surrounding art says lines should continue. It is evidence, not a
   verdict: on large pages it prints FAIL for restored art that correctly comes back
   dark under a hollow effect. Look at every sizeable blob it lists beside the source
   at 2x: a fragment of old lettering is fixed by
   the one-restore rule; art that carries on, or the outline of your own new effect, is
   noted in one line of the report. `mt tiles source.png final.png --regions
   inventory.json --failed work/check.json --out views/failed.png` lays out everything it
   flagged in one picture, each place outlined in red on the result, including places
   that lie in no region you listed.

   Add `--interiors masks` to the same command and it also sweeps the inside of every
   balloon (each `masks/<id>.int.png`) for ink that is neither the balloon's paper nor
   the new lettering: furigana left beside a column, a small trailing character, a
   stroke that lay just outside the glyph mask, none of which is under the mask
   `check` looks under. It prints, balloon by balloon, each mark's box and size and
   whether it was in the source, and exits 1 when any balloon holds one. It is a list
   to look at, not a verdict: a sweat drop or heart the artist drew in the balloon, a
   mark you left as drawn and dark scan grain are listed too. Ink that runs off the
   edge of the interior, which is most often the mask lying on the balloon's own
   outline, is printed apart as "on its edge, not counted". Crop each box at 3x
   beside the source; erase what is left-over lettering (`fill --mask` in a white
   balloon) and name the rest in one line of the report.

   **Lint, with no model.** `lint job.json --page final.png --json work/lint.json` reads
   the English in the job file and measures the set lettering. In the text it lists what breaks a lettering convention, each with the region, the
   line and why: an ellipsis that is not three dots, a dash of the wrong length or two
   ways of writing a dash on one page, `!?` for `?!`, double spaces and a space before
   punctuation, THE THE, a quotation mark or bracket with no partner, a forced line
   that is punctuation alone, a forced break inside a name the glossary lists, and
   markup or a placeholder left in the text. Lines marked `!` are corrected in
   `job.json` and re-set with `letter` (free); the tool prints the corrected line where
   it is not in doubt and never changes the job itself. Lines marked `?` are questions:
   a figure in the Japanese with none in the English, a line far longer or shorter for
   its Japanese than the page's others (a dropped clause, an added explanation), a word
   in no word list. Read each beside its Japanese; if it is right, leave it. Sound
   effects and drawn text are read for leaked markup only. `--dash double` or `--dash
   em` states the series' one way of writing a dash; spelling runs only where the
   optional word list is installed (the tool says when it was skipped). It also reads
   the interior masks, so run it once before the first `letter`: `interiors-overlap`
   names two regions whose interiors share more than a tenth of the smaller one, which
   is one joined balloon masked twice. Each block is centred in its own interior, so
   the two would be set towards the join; split the masks where the lobes meet.

   With `--page` it also measures where the typesetter's blocks ended up, from
   `final.png.letter.json`, `work/letters.png` and the interiors under `masks/`:
   `text-overlap` (two typeset blocks lie on each other), `crosses-outline` (lettering
   outside its balloon's interior, or within 2 px of its edge at a page 1170 px high),
   `squeezed` (set narrower than 90% of its width), `tight-leading` (the gap between
   lines under a quarter of a capital's height), and as questions `size-spread` (the
   page's dialogue in one face differs by more than 1.5 times, every block listed) and
   `low-contrast` (lettering with no outline on a ground almost its own colour; it says
   nothing about lettering over screentone, which you judge by eye). Each prints its
   numbers and the box to look at. The fix is always in the job: shorter wording, a
   `text_short`, other breaks, a smaller size, `"fill": "auto"` or a thin outline; never a
   box behind the text. Sound effects lie over art on purpose and are measured for
   `squeezed` only. The limits are starting values tried on drawn pages: a finding is
   something to look at, like a `check` blob. Leave the last run's `work/lint.json` in
   place: the review tool turns what it still lists into questions for the reviewer.
3. Look at every region. `mt tiles source.png final.png --regions inventory.json
   --regions job.json --out views/tiles.png` puts each one on numbered sheets, source
   beside result, and prints an index: tile number, region id, its box, the area shown
   and the scale. Open every sheet it names. For each tile: is the Japanese gone, is the
   English there, in the right place, about the size of what it replaces, spelled as in
   the job? A region the index lists with no box was not shown: give it a box. A tile
   is for finding, and it is smaller than a 4x crop: then `crop` at 3–4× every effect,
   every tile the index marks as shown smaller, any small type, and anything that looked
   doubtful. Do not judge fine residue or letterforms from a tile, or from any view at 1×.
4. **Second read of the finished page.** `mt secondread final.png --out
   work/secondread-final.json` lists only non-English lettering still showing. Crop
   every piece it lists at 3x beside the source; a leftover is masked and replaced, and
   only a sign you deliberately kept may stay, named in the report.
5. **Read the English effects back.** `mt readback final.png --inventory inventory.json
   --out work/readback.json`. It reads an effect's English (`text` or `en`) and `box`
   from a list in the inventory whose key contains `effect` or `sfx`; pass any other
   effect as `--effect "WORD@x0,y0,x1,y1"` (repeatable). The last line says how many
   effects it read: if that is not every English effect on the page, the rest were not
   checked. The reader boxes each drawn letter and the tool judges the order by
   position: letters sharing a level run left to right, levels run top to bottom.
   `OUT OF ORDER` means every letter is there but an English reader meets them
   scrambled (a STOMP laid along the Japanese path reads OTS over OMP): re-prompt with
   the first letter at the left end or the top. `not confirmed` is weaker: the reader
   misreads small letters, so spell that effect back yourself from a 2x crop.
6. **The first pass is never the finished page.** Before reporting, look at the whole
   page beside the source (`sheet`: it prints the scale it could give; two whole
   scans in one picture are usually well under 1×, so this look is for layout), then each
   panel row at 2× (`sheet --box`), and write down what a
   reader would see: leftover Japanese, ghosts of erased text, mush, tiny text, text
   touching an effect, see-through letters, repeats that do not match, misspellings.
   Fix, look again, and stop only when the list is empty or what is left is beyond
   the tools; then say exactly what is left and where.

**Checking the translation (only when the operator or the brief asks for it).** `mt
secondread source.png --translation --inventory inventory.json --out
work/translation-check.json` shows the source page to the reader with each line's
Japanese and English (the English from `job.json` where the two files differ), who
speaks to whom where the inventory says (`speaker`, `to`, `subject`), and the glossary
entries that occur on the page. The reader may answer only with findings from a closed
list: `polarity` (a negation or a question flipped), `speaker` (attributed or addressed
to the wrong person), `pronoun` (wrong person or gender for a subject the Japanese
leaves out), `dropped`, `added`, `name` (not as the glossary has it), `number`. It
never writes English; anything else it says is dropped and counted. It is one paid call
a page, and only worth making when the reader (`MT_READ_MODEL`) is from a different
model family than you. It has not been run on a real page and its false-alarm rate is
unknown: a finding is a question for the reviewer (`review.py index` files it as a
proposed note), so do not reword a line on its word alone and do not run it again to
clear a finding. A reply that does not parse is an error, not a clean page; `--reuse`
reads the saved reply again for free.

If you give the page to other readers (subagents), give them pre-cut tiles (the sheets
from `mt tiles`, or crops), tell them
to use only their file-reading tool, and never tell a reader what you think the page
says. Report what you checked and what you did not; a page with a known flaw is
delivered with the flaw named.

## Lean effects (chapters)

For a chapter, do balloons first (BUBBLES.md, chapter mode), then effects per page:
1. One grid look and crops of the effects only. Add to the inventory, for each effect:
   id, ja, meaning, English, box, fill style read from a zoom, pieces.
2. Stroke masks for ALL effects from `source.png`, union them, ONE `restore final.png
   --mask <union> --out work/plate.png` on the page as the balloon tool left it; check
   the plate once.
3. One `edit source.png --onto <previous>` per effect. Keep the first candidate unless
   `sfxstyle` fails or it is clearly wrong; at most one retry. A repeated effect: letter
   the first, crop it, `--ref` it for the rest; small repeats close together may share
   one call with one hull.
4. Signs and title cards that carry the story are translated too: restore, then `edit`
   in the same spirit (section 2 says what is left as drawn).

A heavy page (17 effects and a title) took about 60 tool calls this way and a light one
about 15. Watch for effects coming out undersized.

## Fonts and text styling

Which face for which lettering, and how a chapter stays consistent: **FONTS.md**. In
short: decide what the source lettering IS (ten roles, in a fixed order of questions),
and in a chapter name a `"style"` from the shared `styles.json` instead of a font.

`letter` takes a role as `"font"`. Each role tries, in order: a licensed professional
face if you have installed one (its files are matched by pattern, so drop them in
`fonts/`), then faces installed on the machine, then the openly licensed ones bundled
in `fonts/`, one folder per family with its licence file.

| Role | For | Bundled face |
|---|---|---|
| `dialogue` | balloon text | Comic Neue Bold |
| `shout` | bold speech in a balloon | Sriracha |
| `heavy` | a scream, the heaviest type on the page | Luckiest Guy |
| `scream` | a scream drawn as display lettering | Bangers |
| `sign` | printed signs, labels, screens | Barlow Semi Condensed SemiBold |
| `heavy-round`, `heavy-condensed` | other heavy sources | Lilita One, Anton |
| `thought`, `narration` | thought balloons, captions | Comic Neue Bold Italic, Comic Neue Bold |
| `serif`, `serif-bold` | narration or documents set in mincho; never speech | Shippori Mincho (one weight; a bold serif installed on the machine is preferred for `serif-bold`) |
| `round`, `round-heavy` | rounded, soft type | Comic Neue Bold, Chewy |
| `hand`, `hand-bold`, `hand-thin`, `hand-messy` | small handwritten asides | Patrick Hand, Kalam Bold, Shadows Into Light Two, Gloria Hallelujah |
| `system` | the squarish type of game and status windows | Saira Semi Condensed, usually with a `"glow"`, `"caps": false` |
| `sfx`, `brush`, `marker`, `scrawl`, `outline`, `horror` | effects set in type | Bangers, Knewave, Permanent Marker, Rock Salt, Londrina Outline, Creepster |

Any file name works as a `"font"` too, and a job can remap roles with `"fonts": {"shout": "LuckiestGuy-Regular.ttf"}`.

**What the typesetter does with the face.** These are done for you; do not work round them.
- *Kerning.* `letter` reads each face's own pair kerning from the font file (so LT, AV and
  TO close up as the face's designer set them) and uses the same numbers to measure a line
  and to draw it. The result does not depend on the machine. Its last lines name the
  typesetter version and each face's kerning source, and `final.png.letter.json` records
  them under `"typesetter"`. A page lettered by an older version re-sets with slightly
  different sizes and breaks: after an upgrade, re-run `letter` on every page of a chapter,
  not on some.
- *The capital I.* Lettering is all capitals, and a lettering face has two capital I's: one
  with a bar across its top and foot, and a plain stroke. The barred one is for the pronoun
  "I", its contractions (I'M, I'LL, I'D, I'VE) and initials or acronyms; inside any other
  word it is the best-known mark of amateur lettering. Write the text normally. In a face
  that keeps the plain stroke on its lowercase key (the faces made for lettering do; the
  tool looks at the glyphs, not the name), `letter` sets the plain stroke inside words and
  keeps the bar where it belongs. Dotted initials (F.B.I.) and a short list of common
  initialisms keep their bars; name the series' own in the job or in `styles.json`:
  `"acronyms": ["IRS"]`. A face with no plain stroke, which includes the bundled Comic Neue,
  is set as it is and `letter` says so once: nothing is faked. `"plain_i": false` in a
  region or in `defaults` turns the rule off.

Styling a region:
- `"fill"`: any colour (`"#111"`, `"white"`, `[r,g,b]`) or `"auto"` (dark on a light ground, light on a dark one).
- `"stroke": {"width": 2, "color": ...}`: an outline in any colour, or `"auto"`: the
  page's own colour behind the text that sets the fill off (the paper of a dot tone for
  dark text, the dark of the ground for white text). This is how small asides printed
  over tone are set. **A thick halo is a plate:** a 3 px white stroke on small type
  merges into a white slab behind the block, which is an invented enclosure. The
  source's halo is a thin outline round each character: about 2 px, on type large
  enough that art still shows between the lines.
- `"weight": 0.35`: every stroke that much fatter on each side, in page pixels, fractions
  included. Webtoons print speech in a fairly bold upright sans; a regular comic face looks
  pale beside it, and its bold is often slanted and reads as shouting. Set the weight once in
  the `speech` style and compare a balloon with the original at 2x.
- Colour comics: letters that glow, fade or shade. All of these are free and exact, where an
  image call is neither, so narration with a glow, a system window or a small repeated effect
  is set in type and looks the same every time:
  `"gradient": ["#0b1c44", "#2f7fd6"]` (down the block; `"gradient_to": "right"` or degrees),
  `"glow": {"color": "#59b8ff", "width": 6, "strength": 1}` (a list sets several),
  `"shadow": {"color": "#000", "dx": 2, "dy": 3, "blur": 2, "strength": 0.6}`,
  `"motion": {"angle": 90, "length": 11}` (smeared by speed; `mt blur` measures it),
  `"soften": 1` (out of focus, px), `"opacity": 0.8`, `"mirror": true` (writing seen from
  behind). Read colour, width and strength off a 3x crop of the original, and compare the
  two crops afterwards. `"streak": {"length": 9, "strength": 0.5}` smears the letters up and down, as on a flickering screen. A look that returns is made once: `mt look` shows what the series has, `mt look save` adds one with its picture, and every page and chapter then has the same. Give a glow only
  where the original has one.
- `"rotate"`: degrees, in both fit and place modes, for asides and banners drawn on a
  slant. A slanted banner or caption strip is lettered along its slant, in a face as
  heavy as the source's, not as two small upright lines.
- `"caps": false` for handwriting set in mixed case.

## job.json

```json
{
  "scene": ["P1 (top right): …", "P2: …"],
  "defaults": {"font": "dialogue", "min_size": 8, "fill": "#111",
               "line_spacing": 1.14, "margin": 5, "caps": true},
  "regions": [
    {"id": "b4", "ja": "…", "text": "English line.", "shape": {"mask": "masks/b4.int.png"},
     "like": "masks/b4.text.png"},
    {"id": "b1", "ja": "…", "text": "HUH?!", "shape": {"mask": "masks/b1.int.png"},
     "like": "masks/b1.text.png", "font": "shout", "fill": "#fff", "margin": 12},
    {"id": "b6", "ja": "!!", "text": "", "note": "left as drawn"}
  ],
  "sfx": [
    {"id": "s1", "ja": "…", "reading": "dan", "meaning": "body hits the floor", "text": "SLAM!",
     "box": [105, 26, 258, 298], "pieces": 2, "status": "lettered"}
  ]
}
```

Sizes are in page pixels; the defaults assume a page about 1170 px high, so on a larger
page multiply every size you state (`min_size` above all) by page height / 1170.

A region with `"quad"` (`"auto"`, four points, or a file from `mt quad`) lies on a surface in
perspective; with it go `"within"`, `"turn"`, `"stack"`, `"stretch"`, `"surface_margin"`
(section 5, Lettering on a surface). Example:
`{"id": "s1", "ja": "…", "text": "Harbor Clinic", "like": "masks/s1.text.png", "quad": "auto", "font": "serif-bold"}`

`shape` is `mask`, `ellipse`, `box` or `poly`. `"lines": ["A", "B"]` forces breaks.
`"align": "left"` (or `"right"`) lines the text up on that side; never pad lines with spaces
for it. English in a balloon is set centred, also where the original was not. Line it up where
the original runs along a straight edge: a balloon cut off by the side of its panel, with the
lines starting at the cut (give it `"center"` so that the edge of the text keeps the
original's distance from the panel line), a letter, a list, a chat or a screen. A
region with `"mode": "place"` (centre, size, rotate, shear, stroke, jitter) letters a
sound effect with a font: the model-free fallback on flat ground. A region with
`"mode": "gloss"` (`beside`, `why`, and optionally `at`, `panel`, `size`) leaves the
Japanese as drawn and sets English beside it: section 3, step 10, and only then.

## Rules that came from getting it wrong

Each of these cost a page once. The procedure above already contains them; this is the
list to re-read before reporting.

- **Never invent a container.** No box or plate behind text; shorten the English.
- **Never clip the model's letters.** Cutting strokes at a mask edge, or wiping
  rectangles to remove ticks, bites chunks out of letters. Take components whole.
- **Never take the image model's background from an `edit`.** (`restore --model redraw` is the way to ask it for one.) It redraws; lines go pale or vanish
  where the old lettering sat. Restore with LaMa, then add only the new strokes.
- **Never let the image model translate.** Give it the exact English.
- **Match the medium, not the container.** Printed type → font. Large hand-drawn
  lettering → drawn, even inside a balloon. Small handwriting → a `hand` face.
- **Giant lettering looks like art, so the default is "effect".** Effects drawn
  panel-wide in slashing strokes get read as "wedges", "bars" and "sparks" and left in
  Japanese. Judging one shape at a time fails: a single blade rarely spells anything.
  Decide by cluster. In an action panel, a group of thick black blades, wedges, zigzags
  or bars that sits in open space, is not plainly part of a figure or object, and
  shares the brush of lettering you have already found, IS a sound effect. Read the
  cluster as a whole and choose the word from the action at that spot; record it with
  your confidence. Then count: a fight panel with no effects, or a page where one panel
  has five and its neighbour none, means you have filed some under art. When a human
  reviewer says effects are unconverted, believe them over your inventory.
- **The commonest miss is a crowd roar** drawn as big hollow angular shapes, each a
  hooked character with a long tapering stroke below it, often in several pieces
  scattered over a crowd or arena panel and cut by the edges. They look like decorative
  spikes; they are lettering, and every piece is replaced in the same hollow hand.
- **A shape you cannot classify is not "left".** If the rest of an effect is being
  replaced and a mark of the same hand sits beside it, it goes too.
- **Lettering stays out of balloons it does not belong to.** Dialogue goes where its
  source text was; effects keep to their own footprint.
- **Do not letter punctuation the source does not have.** Small marks beside an
  effect are usually part of its characters (voicing marks, a small trailing kana),
  not exclamation marks to be reproduced separately.
- **A repeated effect read wrong is wrong everywhere.** One misread character turns a
  cheering crowd into a hush on every panel it appears in.
- **A second reader of your own kind shares your eye.** A second pass by the same model
  catches lapses of attention (a missed piece, a mark dismissed as art); it does not
  catch a character that looks like another. For stylised hollow or brush kana, decide
  look-alikes by stroke structure, not overall shape, and write the deciding strokes
  down: does the bar sit at the top joining two strokes (ワ, ウ, フ) or do uprights
  cross through it (サ, セ, ホ)? Is there a hook, a crossing, a detached dash
  (ク/タ/ケ, シ/ツ, ソ/ン)? Then count: an effect scattered many times over several
  panels is ambient noise (a crowd, rain, wind), not a one-off reaction, whatever the
  nearest face is doing.
- **A reader from another model family does catch what you miss**, which is why
  `secondread` exists. It is asked only where there is lettering, not what you think
  the page says. Asking it what a finished effect says is not a check, though: it
  follows the slant and answers the intended word. `readback` judges order by position.
- **Clean pixels are not a correct page.** A page can pass every pixel check while its
  largest effect is misread and half of it left as "motion streaks".
- **A box that touches an outline eats the outline;** a flood that fills its limit
  box has leaked. Read what the tool printed: "1 kept; mask 47 px" for a 120 px
  stroke is the tool telling you the selection is wrong.
- **English effects drift heavier, rounder and whiter than the source**, and the
  prompt is the cause, not the image model: a prompt that describes the style in
  adjectives, or asks for a simplified stand-in to fix up afterwards, gets the model's
  default. Paste `sfxdescribe`'s measured sentence into the prompt, ask for the source's
  own fill, and add "do not draw heavier or rounder than the original".
- **Describe how the lettering is BUILT, not what it reminds you of.**
  - *Fill has four states: solid, hollow white, tone-filled, see-through.* Look at a
    zoom: is the inside of the letter paper-white, or is it the background? For
    see-through letters say "an outline only, the background shows through, do NOT
    fill them".
  - *Black with a white edge, or white with a black outline? Zoom to 6x before you
    say.* At 2x the two look the same. Ask what runs down the middle of a stroke: ink,
    or paper? Then say it both ways in the prompt ("white needles outlined in black,
    NOT black strokes").
  - *Footprint.* Say which path the original's long strokes take and that the word
    covers the same ground, start to end, in English reading order.
  - *Count the parts, and put every part in the mask.* A part can sit a hundred pixels
    away and look like a separate effect. Every part is REMOVED, and the prompt says
    which piece of the English goes where.
  - *Strokes can be bundles.* Give the blade's real thickness in px, "tapering to a
    needle at both ends", and "the longer strokes are doubled or tripled into parallel
    bundles". Measure; do not swing to the opposite adjective.
  - *Stroke construction.* Say: straight or curved, how thick at the thickest (px in
    the picture), tapering or even, and "each letter is a few such strokes".
  - *Letterform of a logo:* geometric and even, or blocky hand-drawn, or bouncy. The
    model's default "game logo" is chunky and rounded; say so if the source is not.
  - *Replaced, not added.* Say where the lettering is, what it consists of, "remove it
    and write the English in its place and nowhere else". If the prompt speaks of a
    cleared area, send the cleaned plate as the image, or the English is written beside
    the Japanese.
- **A large effect hides a lot of art, and restoring it is invention.** Keep stroke
  masks tight, and draw the English over about the same footprint, so little of the
  invented patch is ever seen. A small English word in the middle of a large restored
  patch shows the mush round it.
- **Effects cut by the page or panel edge stay cut** (`--clip`). Drawing them whole
  inside the panel changes the composition.
- **When a failed effect is fixed by a new prompt, add that prompt to
  `prompts/sfx-examples.md`**, with the page's own characters taken out.

Costs, times and what gets through: `docs/results.md` in the repository.

## Changing the tools

From the repository root, `pytest` runs every check that needs no model: the tools' own self-tests
(`tools/selftest_surface.py`, `tools/selftest_readback.py`, `tools/pack.py selftest`) and the restore
backends against a stand-in worker. Run it before and after any change to `tools/`.

The typesetter's layout (kerning, widths, what Pillow is asked to draw) is checked by
`tests/test_typeset.py`; it has no fixture set of whole pages yet. A change to `mtlib/letter.py` or
`mtlib/typeface.py` that can move a size or a break in an unchanged job raises `TYPESETTER_VERSION` in
`typeface.py` and adds a line to the list above it. After such a change, also compare by hand: `letter --dry-run` with the tools before and after the change on a
few finished pages of your own (their `job.json` and masks), and the sizes and line breaks must be
identical unless the change was meant to move them. Lettering on a surface is the exception:
`tools/selftest_surface.py` letters made-up boards through `mt letter` and measures that the lettering
lands on its surface (corners, direction, narrowing) and that the warnings fire.

Do not change the tools while page agents are running: a face can change under them mid-page.
