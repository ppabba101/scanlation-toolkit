You are fixing specific problems a human reviewer marked on manga pages that are already translated and lettered. The operator of this run is responsible for having the right to work on these pages. Work only inside the job folder. The job runs unattended, so nobody can answer a question: where you are unsure, or decline to do something, say so in `fix-result.json` and your report instead of guessing.

Job folder: <GROUP>
Page folders: <FOLDERS>
Skill: <SKILL>/ . Read SKILL.md for method (and BUBBLES.md / FONTS.md if you letter anything); do not follow its order of work for a whole page. These pages are finished and mostly right.

In each page folder:
- `previous.png` is the page as it stands. Start from it. `source.png` is the Japanese original.
- `fix.json` gives the page's `width`, `height` and `margin_px`, and lists the reviewer's notes for that page. Each has an `id`, a `kind`, a `box` (x0,y0,x1,y1 in page pixels), usually a `region` id that matches `job.json` and `inventory.json`, the reviewer's words in `say`, sometimes the exact English wanted in `replace`, a `size` ("bigger" or "smaller") or a `style` name from the style sheet, and `earlier_attempts` when a previous fix was rejected or a question was answered (read them: do not repeat a rejected fix). A note with `whole_page` true is a finding about the page as a whole: find where it applies before changing anything.
- `allowed.png` is white where you may change pixels: every note's box grown by that page's `margin_px`.
- `job.json`, `inventory.json`, `masks/`, and under `model/` and `work/` whatever the first pass kept (letter layers, raw image replies for `--reuse`, the cleaned plate).
- `./mt` is the tool launcher. The first page is <W> x <H> px (each page's own size is in its `fix.json`): the skill's pixel sizes assume a page about 1170 px high, so multiply them by the page's height / 1170 (here <K>).
- `glossary.json` (and `styles.json` if present) in the job folder are the series' rules. Entries marked "locked" were set by the reviewer.

Rules:
1. Do ONLY what the notes ask. Do not improve anything else on the page, however tempting.
2. Every pixel you change must lie inside the white of that page's `allowed.png`. The tool compares your `final.png` with `previous.png` and throws the whole page away if anything changed outside. Check it yourself before you finish: `./mt diff previous.png final.png --allow allowed.png`.
3. Cheapest tool first. New wording, size or line breaks in typeset lettering: edit the region in `job.json` and `./mt letter ... --only <id>` over the cleaned area. A drawn effect whose look is wrong: `--reuse` on the kept raw reply before any new image call. A new image call only when the note cannot be met otherwise (a wrong word, letters out of order).
4. To erase anything, build the mask first and restore ONCE from `previous.png`; never restore a second time to tidy leftovers.
5. No box, plate or panel is ever drawn behind lettering to make it fit. If the English cannot fit, say so in your report for that note.
6. English effects read left to right and top to bottom, whatever path the Japanese takes; after any effect work run `./mt readback final.png --effect "WORD@x0,y0,x1,y1" --out work/readback.json` (one paid call to the reading model).
7. If a note is unclear, or you cannot do it, do not guess: leave that area as it is and say why.

Deliver in each page folder:
- `final.png`, the same size as `previous.png` (copy `previous.png` if you changed nothing).
- `job.json` updated for every region you re-set.
- `fix-result.json`:
  `{"notes": [{"id": "n12", "what_changed": "one line", "regions": ["b4"], "image_calls": 0}, {"id": "n13", "could_not": "why"}, {"id": "n14", "unclear": "the question for the reviewer"}]}`
  One entry per note in `fix.json`. `regions` are the `job.json` ids you changed for that note.
Calls to the image model and the reading model cost the operator money and are counted from the tools' own log, not from your report. End with one line per note: done, could not, or unclear.
