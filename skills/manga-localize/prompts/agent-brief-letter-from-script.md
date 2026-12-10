# Brief: letter pages from a finished script

> For when a person supplies the translation: each page folder has a `script.json` written or
> corrected by a translator (format: `agent-brief-script.md`). Lettering a script that another
> MODEL wrote, with nobody in between, was tried and decided against (SERIES.md, "Tried and
> decided against").

Give this to an agent with up to four consecutive pages that each have a `script.json`. The
method is `BUBBLES.md` in the skill folder; the job is `agent-brief-bubbles.md` with the
differences below. Append that brief after this one. Fill in the `<...>` parts.

## What is particular to this job

You are LETTERING. The translation is done: you do not translate, reword, add or drop
anything, and you do not change names. `glossary.json` in the chapter folder is the
translator's and is binding; `styles.json` is yours to write.

- Each page folder has `script.json`: every line to letter, in reading order, with `at`
  (the page-pixel centre of the Japanese), `where`, `ja`, `en`, `en_short`, `kind`, `voice`
  and `note`. Find each line on the page from `at` and `where` and draw your own box round
  its Japanese.
- **In `regions.json` put the script's `en` in `"text"` and its `en_short` in
  `"text_short"`, both exactly as written. Do not choose between them.** The typesetter
  tries the full line first and takes the short one only when the full line cannot be set
  at a readable size; its report says which it used and why. (Given the choice, a
  lettering agent takes the short line far more often than it needs to, and the
  characters' voices go with it.)
- A line you place by hand at a fixed size (no shape to fit: a loose line on art, an
  aside) gets no such help. Use `en`; use `en_short` only if `en` plainly cannot go there.
- You may choose where lines break (`"lines"`), but only between words or at a hyphen the
  tool would make. Never break a word across two lines without a hyphen.
- `kind: leave` lines stay exactly as drawn. Lettering on the page that the script does
  not list (sound effects on the art) also stays exactly as drawn: remove ONLY the Japanese
  of the script's lines. Where an effect crosses a balloon, letter in the room that is
  left, never on top of the effect.
- A script line whose `note` says it is a sound, drawn by hand inside or beside a balloon,
  is left as drawn unless the job says effects are in scope.
- `voice` tells you the style to choose (`FONTS.md`): plain, raised, shout, whisper,
  thought, narration, handwritten.
- Dialogue on the page that the script missed: do not translate it. List it in your
  report with its location.
- Art or tone under removed lettering is restored, never left as a white or flat patch.
- The second reader on each finished page is not optional
  (`./mt secondread final.png --out work/final.read.json`). If it fails, say so in the
  report with the error; do not report the page as checked.

At the end of your report add, per page: lines lettered, how many the typesetter set from
`text_short`, and tool calls; and for the whole job the wall-clock minutes.

## What goes wrong when lettering from a script

- One small character of Japanese left beside a balloon's English, or a stray stroke
  under a line: the second reader finds these, which is why it is not optional.
- A short word broken across two lines with no hyphen, by hand.
- The short wording taken where the full line fitted (it is the typesetter's call).
- Hand-drawn sound words in small balloons replaced with type because the script listed
  them as dialogue (the script's `note` marks them).
