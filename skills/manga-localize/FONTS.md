# Fonts — which face, when, and how to stay consistent

`letter` sets text in a ROLE (`"font": "dialogue"`), not a file. The role says what the
lettering is; the role table in `tools/mtlib/letter.py` says which face that is on this
machine (a licensed professional family if one is installed, else the bundled open ones;
SKILL.md lists the bundled face for each role). So an agent's job is only to decide what
each piece of source lettering IS. This file is how to decide, and how a whole chapter
comes out the same.

## 1. Decide from the source, in this order

Look at the Japanese at a zoom (3x for a balloon, 6x for an aside). Ask the questions in
order and stop at the first that fits.

| # | What you see in the source | Role | Notes |
|---|---|---|---|
| 1 | Not printed type: written by hand, small, beside a character or squeezed in a corner | `hand` | thicker marker-like pen: `hand-bold`; faint thin pen: `hand-thin`; wild, uneven scrawl: `hand-messy`. Mixed case (`"caps": false`). Always typeset, never the image model: it fails at small handwriting |
| 2 | Large hand-DRAWN lettering that is the point of the balloon (a scream brushed across it) | image model | `"drawn": true` in the balloon tool; never a font |
| 3 | Lettering on a thing in the scene: sign, label, screen, document, phone | `sign` | a hand-drawn title card that carries the story: image model. A logo or brand mark: left as drawn |
| 4 | NOT speech, and set in a plainly different typeface from the page's speech: narration, a letter or document, set in mincho (thin horizontals, thick verticals, wedge ends) | `serif` | Speech in a balloon never takes the serif face, however bold or mincho-like its type: it stays in the dialogue family, bolded or italicised |
| 5 | A caption box or text with no balloon that tells the story (not spoken) | `narration` | if it is mincho, rule 4 wins |
| 6 | Thought: cloud balloon, bubble tail, a boxed thought, or a line floating beside a silent character | `thought` | bold gothic thoughts stay `thought` in a style of their own (e.g. `inner-voice`), not `heavy` |
| 7 | Rounded, soft type (maru gothic), cute or childish speech | `round` | a heavy rounded shout: `round-heavy` |
| 8 | Even-stroked type (gothic), clearly the HEAVIEST on the page, usually large, in a burst or spiky balloon | `heavy` | a scream. If the source itself is display lettering rather than type: `scream` |
| 9 | Even-stroked type, clearly bolder or larger than the page's ordinary dialogue | `shout` | raised voice, emphasis. The TYPE decides: ordinary type in a spiky or flash balloon is still `dialogue` (the balloon already says it is loud) |
| 10 | Everything else in a balloon | `dialogue` | the default; when unsure between 9 and 10, it is `dialogue` |

Effects set in type (small ones the image model is not needed for): `sfx` for a clean
comic effect, `brush` for a fast brushed one, `marker` for a blunt marker, `scrawl` for a
scratchy one, `outline` for a hollow one, `horror` for a dripping or shaky one.

Telling mincho from gothic: look at a KANJI, not at kana. Large kana in a gothic face have
swelling curves that pass for mincho; a kanji's horizontals are hair-thin in mincho and as
thick as its verticals in gothic.

`shout` and `heavy` can resolve to the same face when a licensed family with one bold is
installed; they then differ in size, which comes from the source. A chapter that needs them to look different remaps one in `styles.json`
(`"fonts": {"heavy": "LuckiestGuy-Regular.ttf"}`).

One rule outranks the table: **keep to one family.** Loud, bold or emphatic
speech is the dialogue face bolded or italicised. Reach for a different face only when the
source lettering is plainly a different design from the rest of the page (handwriting, a
brush, rounded type, a narration typeface), never because it is merely heavier.

A line the source set very large that English can only replace at about half the size
(a tall narrow strip holds one 63 px column, not 63 px words) takes the bold of the same
family, whatever the source's own weight: set regular it looks thin beside what it
replaced. `letter` prints a NOTE for it. In a style sheet that is a style of its own
(`monologue-giant`), not an exception inside a regular-weight style: one style, one weight.

What NOT to decide from: the English you wrote (an exclamation mark does not make a line
`shout`; the source's weight does), or how much room there is (a tight balloon is solved
by rewording and hyphenating, not by a thinner face; the typesetter narrows type to 90% of
its width at most, and reports a line that needs more as not fitting).

Weight is relative. Japanese pages differ in how heavy their ordinary dialogue is: compare
a balloon with the other balloons ON ITS PAGE, not with a memory of another page.
`mt style SOURCE --mask ...` prints measured size and weight for several masks at once;
`letter` prints a NOTE when a region set as `dialogue` measures far heavier and larger
than the page's ordinary dialogue, or one set as `shout`/`heavy` measures just like it.

## 2. One chapter, one style sheet

Consistency does not come from every agent applying section 1 well. It comes from deciding
once. The chapter's read pass writes `styles.json` in the chapter folder: each KIND of
lettering that occurs in this chapter, how to recognise it, and how it is set. A region in
a page's job then names a style, not a font:

```json
{"id": "b7", "text": "Silence, woman!!", "style": "bluster", "like": "masks/b7.text.png", ...}
```

`letter` reads `styles.json` from the job's folder or the folder above it, applies the
style's settings (the region's own keys still win), and prints a NOTE for a region with no
style while a sheet exists and for a font given by file name. A style a region names that
is in no sheet it can find is an **error**: `letter` stops before setting anything and
prints where it looked. It never sets such a region in a default face, because the same
job would then give a different page in a folder that has the sheet and in one that has
not. So a page folder copied or moved takes its `styles.json` with it, or names it with
`--styles PATH` (read before the usual places, so its styles win; `capacity` takes it too;
the review page passes the sheets it offers this way). The letter report
(`final.png.letter.json`, `"style_sheets"`) records each sheet that was read: its file
name, whether it sat beside the job, one folder up or was given with `--styles`, and its SHA-256.
Rules for the sheet, the same as for the glossary:

- Read it before lettering. Use it. Add a style when you meet lettering it does not cover.
- NEVER change an existing style: other pages are already set in it. If one is wrong, say
  so in your report.
- A style's key says what the lettering is (`narration-box`, `crowd-whisper`,
  `phone-screen`, `flashback-speech`), not what it looks like (`bold-italic`).
- Name styles for the voice: `speech`, `emphatic`, `full-voice`, `bluster`, `inner-voice`,
  `whisper-marks`, `child-voice`. About ten styles cover a chapter.
- Give a recurring character a style of their own only when the source letters them
  differently (a robot in a square face, a monster in a shaky one).

`styles.json` (template in `prompts/styles.template.json`):

```json
{
 "styles": {
  "speech":        {"when": "ordinary balloon text, even strokes", "font": "dialogue"},
  "raised-voice":  {"when": "bolder or larger than ordinary speech, spiky balloon", "font": "shout"},
  "scream":        {"when": "the heaviest type on the page, burst balloon", "font": "heavy"},
  "thought":       {"when": "cloud balloon or bubble tail", "font": "thought"},
  "narration-box": {"when": "caption boxes", "font": "narration"},
  "aside":         {"when": "small handwriting beside a character", "font": "hand", "caps": false},
  "aside-on-tone": {"when": "small handwriting over screentone", "font": "hand", "caps": false,
                    "fill": "auto", "stroke": {"width": 2, "color": "auto"}},
  "sign":          {"when": "printed signs and labels in the scene", "font": "sign"}
 }
}
```

Check the chapter as a whole with `mt stylecheck <chapter folder>`: it tabulates which style
or face every page used and prints LOOK for a page that uses one far more or less than
its neighbours (without a sheet, agents working apart set one page two thirds heavy
against a median of a quarter, use `shout` where no other page does, or name a font
file). Settle each LOOK by putting those balloons' SOURCE lettering beside a
neighbouring page's: same lettering, same style.

## 3. Styling that belongs to a style

- Text over screentone or art keeps what the source had: an outline in the paper's colour
  (`"stroke": {"width": 2, "color": "auto"}`; on small type a thicker one merges into a
  plate behind the block), never a box. White text on a dark ground:
  `"fill": "auto"`.
- A slanted aside or banner: `"rotate"` in degrees, as the source slants.
- Size is not part of a style. `"like"` takes it from each balloon's own source text, and
  sets faces whose letters are small for their nominal size (handwriting, rounded, sign and
  outline faces, most of all in mixed case) larger by the difference, so a breath in a
  handwriting face looks as big as the kana it replaced. Do not correct for that by hand.
- Slanted lettering (a tilted sign or cover): measure the slant on the page (two points on
  a baseline at a zoom), do not estimate it; `"like"` measures slanted as well as
  horizontal source text.
- Lettering on a surface seen at an angle (a signboard, wall, vehicle, banner): not
  `"rotate"` but `"quad"`, which turns, leans AND narrows the type with the surface.
  SKILL.md section 5, "Lettering on a surface". `"quad": "auto"` with `"like"` reads the
  corners off the source lettering.
- Do not bold single words unless the source marks them (dots beside the characters, a
  heavier weight for that word).

## 4. A page on its own (no chapter)

Use section 1 directly and put the roles in `"font"`. Keep to the ten roles in the table;
give a font by file name only for a one-off the roles cannot express, and say so in the
report.

## 5. Changing what a role looks like

Faces are picked by eye (every bundled one is in `fonts/`, one folder per family with its
licence). To change a face for one job: `"fonts": {"shout": "LuckiestGuy-Regular.ttf"}` in
the job or in `styles.json`. To change it everywhere: edit the role's list in
`tools/mtlib/letter.py`. A licensed comic-lettering family you own, dropped into `fonts/`,
is picked up by the `dialogue`, `shout`, `heavy` and `thought` roles ahead of the bundled
faces when its file names match the patterns in that list; its licence is yours to keep to,
and it must not be committed.

A face is set with its own pair kerning, read from the font file (its GPOS `kern` feature, or
the older `kern` table). `letter` prints which it found for each face, or `none` for a face
that carries no kerning: such a face is set letter by letter at its plain advances, which is
what its designer shipped. Ligatures and contextual alternates are not applied.

**The capital I.** In all-capitals lettering the I with a bar at top and foot belongs to the
pronoun "I", its contractions and acronyms only; every other word takes the plain stroke.
Faces made for comic lettering carry both: the barred form on the capital key, the plain
stroke on the lowercase key. `letter` reads a face's glyphs to see whether it is built that
way and, if so, follows the convention without anything in the job (SKILL.md, "What the
typesetter does with the face"). None of the bundled faces is built that way. Comic Neue,
Comic Relief, Sriracha, Chewy and Lilita One have a barred capital I and no plain one, so
dialogue set in them has a bar on every I, and `letter` prints a NOTE saying so; the fix is
a lettering face you are licensed to use, dropped into `fonts/`, not an edited glyph. A plain
stroke that a face keeps somewhere else (a stylistic alternate, the bar key) is not used.
