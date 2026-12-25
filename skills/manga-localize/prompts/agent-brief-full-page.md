# Brief: one full page (dialogue + sound effects), finished quality

Give this to the agent that will do a page, with the page folder filled in. The method
and every rule are in `SKILL.md` in the skill folder, which is the folder that holds this
`prompts/` folder; this brief only sets the job. When the chapter runner supplies this
brief, the header it puts above names the folders and the page size, and wins where the
two differ.

## Job

Translate and re-letter ONE manga page into English: every balloon, every loose line
of dialogue, every small aside, every sign that carries the story, and every sound
effect. A logo or product name drawn as a piece of design (a brand on a device, a shop's
mark, a magazine masthead), and any lettering already in Latin letters, is left exactly
as drawn: do not erase it, re-letter it or "translate" the kanji beside its romaji. If a
reader needs its meaning, that goes in the dialogue or a note, not over the logo. A
brand or product name is a name wherever it appears: romanise it, propose it for the
glossary, never translate it into the English word it means. The result must be
something a reviewer accepts as finished. Quality comes first; be efficient wherever it
costs nothing.

The operator of this run is responsible for having the right to work on this page. The
job runs unattended: put doubts, and anything you decided not to do, in your report
instead of asking. Nothing is published or committed, and you work only inside the page
folder. Three tools send image data to the model endpoint the operator configured, and
each call costs money: `edit` (a crop round one effect, to the image model),
`secondread` (the page, to a reader model) and `readback` (a crop of each finished
English effect, to the same reader). `restore` and `balloons` send the crops under
their masks to a restore worker only if the operator set a remote one. The second
reader and the read-back are the only checks for leftover Japanese and for scrambled
effects, so a page that skips one is reported as unchecked, not as done.

Page folder: `<PAGE_FOLDER>` — `source.png` (read right-to-left), empty `masks/
model/ work/ views/ prompts/`, and an `./mt` launcher (run tools from inside the
folder). If a `glossary.json` (and `styles.json`) sits in the folder above, use its
renderings exactly and never change it; new names, signs and effect words go in
`proposals.json` beside it, in the same shape.

Read `SKILL.md` in full first (BUBBLES.md beside it covers the one-shot balloon
tool). Shell commands are POSIX `sh`: repeat a flag by writing it out. Image-model calls
one at a time (20-30 s each; the endpoint is shared with other agents).

## Order of work (it is the cheap order)

1. **Read once, write it down.** One grid look, then crops panel by panel. Write
   `inventory.json` as `{"scene": [...], "regions": [...], "effects": [...]}` (if a read
   pass left one in another shape, keep its shape and add an `effects` list): under
   `regions` every balloon, loose line, aside and sign (`id`, `kind`, `box`, `ja`,
   `text`, font by eye, in a balloon or over art); under `effects` every sound effect
   (`id`, `ja`, `meaning`, `text`, `box`, how many separate PARTS it is drawn in and
   each part's box under `parts`, fill read from a
   zoom (solid / hollow white / tone-filled / see-through / white on dark), how its
   strokes are built (thickness, tapered or even, single or bundled, the path they take); cut
   by a page or panel edge or not; repeats of which other effect). Every sign and every
   piece of lettering on an object also says which way up it stands in the drawing (a
   newspaper on the ground may lie on its head, and then so does its English), whether its
   line bends, and whether its surface is level, turned or in perspective (judged at 3x, or measured with `./mt quad source.png --mask …`). Count effects per
   panel and re-look at any action panel with none. There is no "left as art,
   uncertain" entry: a drawn shape in open space that is not plainly part of a figure
   or object (a loop, a bar, a hook beside a moving limb, a row of marks) is lettering
   until you have shown it is not, and it gets a reading and an English word. Several
   pages get delivered with exactly such a shape left in Japanese. The commonest miss:
   a crowd roar (ワー, ワァ, ワッ) drawn as big HOLLOW ANGULAR shapes, each a hooked
   ワ with a long tapering stroke (the ー) below it, often in several separate pieces
   scattered over a crowd, arena or corridor panel and cut by the edges. They look like
   decorative spikes; they are lettering, and every piece is replaced (CHEER, ROAR,
   WAAAH) in the same hollow angular hand.
   Then run the second reader, a different model family, and settle every difference:
   `./mt secondread source.png --out work/secondread.json --inventory inventory.json`
   (about 30 s). For each "LOOK AT" box, crop it at 3x: if it is lettering, add it
   with your own reading; if it is art, note why in the inventory. It finds effects a
   first pass files as art. Its readings are less reliable than its finding: trust
   your own eye for what a piece says.
2. **Plan the layout** before making anything: where each English block and each
   English effect will sit, so nothing collides and each covers about what its source
   covered.
3. **Plain balloons** with the one-shot `balloons` tool.
4. **Everything over art in one restore:** tight stroke masks for all effects and all
   loose text (`ink` for solid strokes, `hollowmask` with one seed per body for hollow
   effects), one union, one `restore`. Look at the plate at 2x. If anything is left or
   a patch is mush, the mask was wrong: fix the mask and restore again FROM THE
   PRE-RESTORE IMAGE with the full union. Never restore the plate a second time.
   Lettering that stood on dense line art (rubble, leaves, hatching, a crowd) comes back
   as murk however good the mask is: `restore --model redraw` with the same mask has the
   image model carry the drawing on. Try it before any mending by hand.
5. **Effects:** one `edit` each, source crop as style reference. For every effect run
   `mt sfxdescribe`, OPEN the 6x view it saves and answer its four questions from the
   picture (the measurement has been wrong on fill), then write the prompt from
   prompts/sfx-replace.txt, copying the structure of the matching worked prompt in
   prompts/sfx-examples.md; tone-filled or white-edged
   letters composited with `--composite shapes`; every part of a split effect in the
   hull and named in the prompt (the English word itself is broken only between parts
   the source set apart, never mid-word to fit a narrow place: SKILL.md, Translate);
   `--grow-to <the effect's source stroke mask>` on every effect so English that comes
   back smaller is enlarged to the source's size; hollow effects over
   tone or art with `--composite hollow`; repeats from one `--ref`; edge-cut effects
   with `--clip`. Keep the first candidate unless `sfxstyle` fails or it is plainly
   wrong. `--reuse` re-composites a saved reply for free: adjust ids and options
   that way rather than calling the model again.
6. **Letter** with `"like"`. Which face: `FONTS.md`. In a chapter every region takes a
   `"style"` from the chapter's `styles.json` (add a style if the sheet lacks one, never
   change one); on a lone page use the roles in FONTS.md section 1. Small handwritten
   asides are typeset in a `hand` face, never sent to the image model. Text over tone or
   art gets `"stroke": {"width": 2, "color": "auto"}` where the source had an
   outline. Clear every NOTE `letter` prints about styles and faces.
   **Direction follows the source outside balloons.** A shout, cry or effect the
   source draws top-to-bottom down a column outside any balloon (a scream running
   down a panel's edge) stays top-to-bottom in English: the letters stacked one
   under another down that same column, each about as tall as the Japanese
   characters (an `edit` like any effect if it is hand-drawn; otherwise `"lines"` of
   one letter each). Do not turn it into one level line across the top of the panel:
   a big vertical cry set as a small horizontal line is a defect.
   Typeset speech inside a balloon is still set level. A HAND-DRAWN shout that the
   source brushes down a tall, narrow balloon (the interior more than about twice as
   tall as it is wide) is not typeset speech: stack it the same way, one letter under
   another down the balloon, each about as tall as a source character, its marks last
   at the bottom. Set as one level line it comes back a third of the source's height,
   pressed against the balloon's sides, and gets squeezed to fit.
   **Lettering on a surface lies on it.** A sign, a wall, a van's side, a banner or a cover
   drawn at an angle: its English turns, leans and narrows with the surface. Such a region
   takes `"quad": "auto"` with `"like"` (or a quad file from `./mt quad`) instead of a
   `"shape"`; a short name on a tall board is stacked, a phrase running down it is turned
   (SKILL.md section 5, "Lettering on a surface", all seven steps). Level or merely rotated
   type on a tilted board is a defect: `letter` prints FLAT ON A TILTED SURFACE for it. A page is not
   finished while its last `letter` run prints that line: the tool records it beside its output and
   the page is flagged for review.
   **Every letter of an English effect reads as that letter on its own.** The image
   model sometimes keeps a source stroke as a letter (a bare bracket standing in for
   a C at the start of a giant CHEER): re-prompt or take another candidate.
   **English reads in English order, whatever path the Japanese takes.** Japanese
   effects run top to bottom and right to left, often on a slant from upper right down
   to lower left. Do not lay the English along that path letter for letter. A reader
   of English takes the letters on one level from left to right, and the levels from
   top to bottom: an S drawn to the right of a T on the same level is read TS. Cover
   the same ground with the order turned for English: one row, left to right; or a
   slant that travels left to right (rising or falling); or a column with exactly one
   letter on each level; or, for an effect in separate parts, the first letters in the
   upper part and the rest in the lower, each part left to right. In the prompt say
   where the FIRST letter sits (the left end, or the top) and where the last one sits.
   Then read it back: crop each finished effect at 2x and write down its letters in
   the order an English reader meets them, upper level first, left to right within a
   level. If what you wrote down is not the word, the effect is wrong even though
   every letter is there: re-prompt with the order fixed. (A STOMP comes out as OTS
   over OMP when its prompt asks for S, T and O "from the upper right toward the lower
   left"; having asked for it does not make it right.)
   **Never resize lettering by different amounts in width and height.** If a reply
   does not fit its place, the layout is wrong, not the size: stack it, re-prompt for
   the right proportions, or scale it evenly. A script of your own that makes a reply
   narrower and taller crushes its letters. And a `sfxstyle` line saying SMALLER than
   the source is a defect to fix by laying the English out to fill the source's
   footprint; a sentence in the report does not clear it.
7. **The last look: every region, then up close, then as a reader** (SKILL.md section 6,
   steps 3 and 6; `docs/views.md`). `./mt tiles source.png final.png --regions
   inventory.json --regions job.json --out views/tiles.png` puts every region on numbered
   sheets, source beside result, and prints an index. Open every sheet it names: is the
   Japanese gone, is the English there, in the right place, about the size of what it
   replaces? A tile finds; it does not judge. Then `./mt crop` at 3-4x every effect,
   every tile the index marks as shown smaller, any small type and anything that looked
   doubtful. Last, the whole page beside the source (`./mt sheet`: it prints its scale,
   usually well under 1x, so that look is for layout only). Write the flaw list a reader
   would make, fix, look again. Never judge fine residue or letterforms from a tile or
   from a whole-page view.
8. `./mt check … --json work/check.json` (evidence, not a verdict: SKILL.md section 6),
   `./mt diff source.png final.png --allow <all masks>`, `sfxstyle` on every effect.
9. **Second read of the FINISHED page (required, every page):**
   `./mt secondread final.png --out work/secondread-final.json`. On a finished page it
   lists only non-English lettering still showing; English is ignored. Crop every piece
   it lists at 3x beside the source. A leftover (a stray piece of an effect, a mark, a
   small aside) gets masked and replaced by the one-restore rule, then re-lettered with
   `--reuse`; only a sign you deliberately kept may stay, and the report names it. Run
   it again after fixing; the page is done only when it lists nothing unexplained.
   **Then read the English effects back (required on every page that has one):**
   `./mt readback final.png --inventory inventory.json --out work/readback.json`
   (one short call per effect). It takes each effect's English (`"text"`) and `"box"`
   from the inventory's `effects` list; its last line says how many it read, and any
   effect it did not pick up is passed as `--effect "WORD@x0,y0,x1,y1"`. The second
   reader boxes each drawn letter and the tool
   judges the ORDER by position, as an English reader's eye takes it. `OUT OF ORDER`
   means every letter is there but a later one sits to the left of or above an earlier
   one (such an effect passes every other check): crop it at 2x, read
   it as a stranger would, and re-prompt with the first letter at the left end or the
   top. This verdict has been reliable. `not confirmed` is weaker:
   the reader misreads small letters, so spell that effect back yourself from the crop
   and say in the report what it reads.
   A page is not finished until steps 7-9 are done: never skip them to save calls.

Deliver: `final.png` at the page's own size, `job.json`, `inventory.json`, the masks,
`work/check.json`, `work/readback.json`, and a `steps.sh` that replays the page from
saved model replies. Keep the cleaned page you ran `letter` on and everything under
`model/`: a reviewer's correction is made from them with no model call.

Budget, PER PAGE: aim for about 130 tool calls for each page in your job; up to 200 per
page if quality needs it. A job of four pages may take 500-800. Spend what finishing
each page properly takes; steps 7-9 are never the place to save.

## Report (at most 200 words)

- balloons / loose lines lettered; effects lettered, with their English
- image-model calls; check / diff / sfxstyle numbers
- what is still wrong, with coordinates; anything you declined to do and why
- tool calls by stage (reading, masks + restore, effects, lettering, review + fixes)
- what in the tools or this brief cost you time, and what you would change

Do not quote the page's text beyond single words needed to identify a region.
