# Brief: dialogue pages of a chapter (balloons only)

Give this to an agent with up to four consecutive pages. The method is `BUBBLES.md`
(chapter mode) in the skill folder, which is the folder that holds `SKILL.md` and this
`prompts/` folder; this brief only sets the job. When the chapter runner supplies this
brief, the header it puts above names the folders and the page size, and wins where the
two differ.

## Job

Page folder(s), in reading order: `<PAGE_FOLDER>` — each with `source.png`, empty
`masks/ work/ views/ model/`, and an `./mt` launcher (run tools from inside each
folder). Glossary: `glossary.json` in the folder above the page folders. Read it first
and use its renderings exactly; never change it. New names and terms go in
`proposals.json` beside it, in the same shape (lists `characters`, `terms`, `signs`,
`effects`; entries `{"ja", "en", "note"}`). If a read pass left an `inventory.json` in a
page folder or a `pages.json` beside the glossary, start from their lines and notes.

The operator of this run is responsible for having the right to work on these pages.
The job runs unattended: put doubts, and anything you decided not to do, in your report
instead of asking. Nothing is published or committed, and you work only inside these
folders. Two tools send image data to the model endpoint the operator configured, and
each call costs money: `secondread` (the page, to a reader model) and `edit` (a crop, to
the image model; only for a large hand-drawn balloon). `balloons` sends the crops under
its masks to a restore worker only if the operator set a remote one. The second reader
is the one check for leftover Japanese, so a page that skips it is reported as
unchecked, not as done.

Translate and letter every balloon, caption, loose line and small aside. Sound effects
drawn on the art are out of scope for this mode: leave them, and list them in your
report so they can be done in a second pass. Signs that carry the story are in scope.
What is left exactly as drawn in every mode (logos, product names drawn as design,
anything already in Latin letters), and how names are romanised: SKILL.md section 2.

What dialogue pages most often fail review for, so check each before reporting:
- text set small: fix every line `letter` marks TOO SMALL, and any balloon whose English
  is visibly smaller than the Japanese was; reword shorter, or hyphenate a long word.
  A person's name or a one-word shout goes on ONE line where it fits there at a readable
  size, unsqueezed. Where one line would be undersized (the typesetter prints
  UNDERSIZED), break it ONCE at a syllable boundary with a hyphen: a four-syllable name
  in a tall narrow balloon is set as two lines, `"lines": ["TAKA-", "HASHI"]`. It is
  never squeezed (`"scale_x": 1` holds it at full width) and never delivered
  undersized.
- text off-centre in its balloon
- bold or handwritten source text set in the plain face, or speech set in a serif face:
  choose by `FONTS.md`, and give every region a `"style"` from the `styles.json` beside
  the glossary when there is one (add a style if the sheet lacks one; never change one).
  Clear every NOTE `letter` prints about them
- a handwritten aside left in Japanese: every one is typeset in a `hand` face
- Japanese left anywhere inside a balloon. Your own eye misses a single small character
  sitting under the new English (the last character of a column that hung below your
  box). So when each page is finished, run the second reader on it:
  `./mt secondread final.png --out work/final.read.json`. Every piece it reads as
  Japanese inside or beside a balloon is either removed (widen the box in
  `regions.json`, re-run) or named in your report as a sound effect left on purpose.

Deliver per page: `final.png` at the page's own size, `regions.json`, `job.json`,
`work/diff.clean.json`, `work/final.read.json`. Keep `work/clean.png` and `masks/`: a
reviewer's correction to one balloon is re-set from them with no model call.
Budget: about 25 tool calls a page.

## Report (at most 150 words)

Balloons per page; anything left in Japanese and why; flags you could not clear; the
effects you left for a second pass, by page; what you proposed for the glossary; known
flaws with page and location; anything you declined to do and why. Do not quote the
pages' text beyond single words needed to identify a region.
