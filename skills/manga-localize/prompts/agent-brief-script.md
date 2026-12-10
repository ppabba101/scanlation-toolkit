# Brief: write the script (translation only, no lettering)

> For when a person supplies the translation. `script.json`, described below, is the format a
> translator's lines are handed over in; `agent-brief-letter-from-script.md` letters from it. This
> brief has an agent DRAFT that script for a person to correct. Having a strong model write the
> script for a cheaper model to letter, with nobody in between, was tried and decided against
> (SERIES.md, "Tried and decided against"): the default is one agent that translates and letters.

Give this to the strongest model you have, with up to four consecutive pages. It reads the
pages and writes the English; a person corrects it, and another agent letters from it
(`agent-brief-letter-from-script.md`). Fill in the `<...>` parts. The skill folder is the
folder that holds `SKILL.md` and this `prompts/` folder.

## Job

You are TRANSLATING <N> consecutive manga pages into English. You letter nothing: another
agent will set your English on the pages afterwards. The operator of this run is responsible
for having the right to work on these pages. The job runs unattended: put doubts in your report
instead of asking. Everything stays inside the chapter folder, nothing is published or
committed, and you call no model tool (`grid` and `crop` are local).

Chapter folder: `<chapter folder>`
Pages, in reading order (right page before left page of each spread; each page reads right
to left): `<pages>`. Each page folder has `source.png` and an `./mt` launcher. To look at a
page: `./mt grid source.png --out views/grid.png` for the whole page with a pixel ruler,
`./mt crop source.png --box x0,y0,x1,y1 --scale 3 --out views/<name>.png` to zoom. Run them
from inside the page folder.

Read `SKILL.md` sections 1 and 2 only (how to read a page, how to translate). Make no
masks; erase and letter nothing. If the chapter folder has a `glossary.json`, read it first:
its renderings are binding.

## What to write

For each page, `script.json` in its page folder: a list, in reading order, of every piece
of lettering a reader needs.

- `id` (b1, b2, ...)
- `kind`: `balloon` (speech, thought, burst, caption box), `loose` (a line with no
  outline), `aside` (small handwriting beside a character), `sign` (lettering on a thing in
  the scene that carries the story), `leave` (a logo, a product name drawn as design,
  anything already in Latin letters, a balloon of dots or punctuation only: left exactly as
  drawn; say why in `note`)
- `at`: [x, y], the page-pixel centre of the Japanese, so the letterer can find it;
  `where`: a few words ("top right balloon", "caption box under the logo")
- `speaker`, `ja` (the Japanese exactly as written), `en` (the English to letter)
- `en_short`: a shorter English for the same line, for a balloon that is tall and narrow
  or small. Same meaning and the SAME VOICE (a dialect stays a dialect), as few and as
  short words as you can manage. Always give one unless `en` is already three words or
  fewer. The typesetter uses it only when `en` cannot be set at a readable size, so write
  `en` as the line you want read, not as a compromise.
- `voice`: one of plain, raised, shout, whisper, thought, narration, handwritten
- `note`: anything the letterer must know (emphasis on a word, a stutter, a line that
  continues from the previous balloon)

Sound effects drawn on the art are not in scope unless the job says so: do not list or
translate them. A sound word that sits inside its own speech balloon is dialogue: list it,
and say in `note` that it is a sound, so the letterer can leave a hand-drawn one as drawn.

Names and terms: if the chapter folder has no `glossary.json`, write it; if it has one, write
what it lacks to `proposals.json` beside it. Both have the same shape: lists `characters`,
`terms`, `signs`, `effects` of entries `{"ja", "en", "note"}`, a character's note saying how
they speak. Conventions (honorifics, name order, stutters) go in your report. A brand or
product name is a NAME: romanise it, never translate it into the English word it means.

## Standard

Natural English a reader would enjoy, faithful to who is speaking and how loud; written
for the space (a tall narrow balloon holds short words); consistent names; nothing a
reader needs left out. Where what came before matters and you cannot see it, make the line
stand on its own.

Budget: about 6 tool calls a page.

## Report (at most 120 words)

Lines per page; names and terms in the glossary; any line you could not read or were
unsure of, with page and `at`; tool calls used and wall-clock minutes. Do not quote the
pages' text beyond single words needed to identify a line.
