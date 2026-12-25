# Brief: read a chapter before anyone letters it

Give this to ONE agent with the chapter folder filled in. It letters nothing. The skill
folder is the folder that holds `SKILL.md` and this `prompts/` folder.

## Job

Chapter folder: `<CHAPTER_FOLDER>` — one folder per page in reading order, each with
`source.png` and an `./mt` launcher. Read `SKILL.md` sections 1 and 2 (reading and
translating) and the reading rules under "Rules that came from getting it wrong".

The operator of this run is responsible for having the right to work on these pages.
The job runs unattended: put doubts, and anything you decided not to do, in your report
instead of asking. Nothing is published or committed, and you work only inside the
chapter folder. One tool you use sends image data to the model endpoint the operator
configured, and each call costs money: `secondread` (the page, to a reader model). It
is the one check for lettering your own eye filed as art, so a page read without it is
reported as unchecked.

1. Look at every page (grid, then crops of anything small or drawn into the art).
2. For every page run the second reader and settle each box it reports:
   `./mt secondread source.png --out work/secondread.json`
3. Glossary. If `<CHAPTER_FOLDER>/glossary.json` exists, it is binding: use it and do not
   edit it; write what it lacks to `<CHAPTER_FOLDER>/proposals.json` in the same shape.
   If there is none, write it. The shape is four lists, `characters`, `terms`, `signs`,
   `effects`, of entries `{"ja": "<source text>", "en": "<the ONE English rendering>",
   "note": "..."}`:
   - `characters`: every character with ONE English name; in `note`, who they are and
     one line on how they speak (register, dialect, verbal tics; a quirk stays a quirk
     in English)
   - `terms`: every nickname, place, technique, recurring term and running joke
   - `signs`: every signboard, plaque or banner that recurs, with how it is set
   - `effects`: every sound that recurs, with ONE English word; in `note`, what it is
     the sound of
   The honorifics policy for this chapter (kept, dropped, or mapped, with one example)
   goes in your report, for the series' rules file.
4. Write `<CHAPTER_FOLDER>/styles.json` from `prompts/styles.template.json`, following
   `FONTS.md` (if one exists, add to it; never change a style): one style for each KIND
   of lettering this chapter contains (ordinary speech, raised voice, screams, thoughts,
   narration, each sort of handwritten aside, signs, any character lettered in a face
   of their own), each with a `when` line that lets another agent recognise it. In
   every page's inventory give each balloon, line and sign its `style`.
5. Write `<CHAPTER_FOLDER>/pages.json`, one entry per page:
   - `mode`: `bubbles` (dialogue only or a few small effects) or `full` (effects that
     matter: large, many, over art)
   - `effects`: count, and for each large one its Japanese, where it is, how many
     separate parts it is drawn in
   - `carry`: anything a page agent must know from other pages (who is speaking
     off-panel, a sentence that runs over the page turn, a callback)
6. Write each page's `inventory.json`: `{"page", "size", "scene", "regions": [...],
   "effects": [...]}`, every piece of lettering in reading order. This file is what the
   page agents and the tools start from, so its fields are fixed:
   - under `regions`: `id`; `kind`, exactly one of `balloon` (anything with an outline
     of its own: speech, thought, burst, caption box), `loose` (a line with no outline:
     narration, monologue over art), `aside` (small handwriting beside a character),
     `sign` (lettering on a thing in the scene), `drawn` (large hand-drawn text that is
     the point of a balloon), `leave` (logos, product names drawn as design, anything
     already in Latin letters, and other lettering left as drawn, with why) or `art` (a
     shape you checked and settled is not lettering)
   - `box`: the LETTERING itself, x0,y0,x1,y1 in page pixels, every stroke inside it
     (reading aids, trailing dots, the last small character); `balloon_box` if it has one
   - `ja`, `text` (the English you would letter; dots and marks only: leave it empty),
     `speaker`, `style` (a key of `styles.json`); for a sign, `surface`: `level`,
     `turned` or `perspective`, and `way_up` when the writing does not stand upright in the
     drawing (on its head, tops to the right, tops to the left) or its line bends
   - under `effects`, each sound effect: `id`, `box`, `ja`, `text`, `meaning`, each
     part's box in `parts` when it is drawn in pieces, `fill` (solid black / hollow
     white / tone-filled / see-through / white on dark), `strokes` (thickness, tapered
     or even, single or bundled, the path they take), `over` (what art runs under it),
     `cut` (by a page or panel edge), `repeat_of`
   The English is a real first translation, written for the balloon's space: the page
   agent starts from it.

## What page agents find wrong in read-pass inventories

- A box that misses part of its lettering: the column of dots beside a balloon's text, a
  small trailing character, a second row of dots inside an effect. Box the whole thing.
- A slant given by eye. Measure it: two points on a baseline.
- An effect's line weight understated, and a frame line running under loose text not
  listed. Say what crosses under each piece of lettering over art.
- One style covering two weights (a giant heavy line filed with ordinary monologue).
  A style is one face at one weight; lettering plainly heavier or far larger gets its own.

## Report (at most 150 words)

Pages by mode; the names and terms you wrote or proposed; the honorifics policy;
sentences that run across a page turn; a paragraph on what happened in the chapter, for
the series synopsis; anything you could not read, with page and box. Do not quote the
pages' text beyond single words needed to identify a region.
