# Brief: the series files, and keeping them

Two jobs for ONE strong agent each. Neither letters anything. Method: `SERIES.md` in the
skill folder (the folder that holds this `prompts/` folder). These briefs are designs
that have not yet been run on a real series.

## Job A: write the series files (once, before any page is lettered)

Run folder: `<RUN_FOLDER>` (made by `rig/run.py init`: it holds `run.toml`, an empty
`glossary.json`, and `series.md` as a list of questions in comments). Chapters: `<PAGES_FOLDER>`, one folder of page images
per chapter. The tool is `python <skill folder>/tools/mt.py`.

The operator of this run is responsible for having the right to work on these pages.
The job runs unattended: put doubts in your report instead of asking. Nothing is
published or committed; do not open anything outside those two folders and the skill
folder. You call no model tool: `grid` and `crop` are local. You may search the web for what the series refers to (a real place, a period, a craft, a dialect, the usual spelling of a real name); not for a translation of it or for its later story.

1. Read the first three chapters in full (grid, then crops), and one chapter in ten after
   that at a skim: enough to meet the cast, the settings and the lettering the series
   uses.
2. Write `glossary.json`: four lists of entries `{"ja": "<source text>", "en": "<the ONE
   English rendering>", "note": "..."}`:
   - `characters`: each with ONE English name; in `note`, the reading it comes from, who
     they are, how they speak (register, dialect, tics; a quirk stays a quirk in
     English), and how others address them. For the main cast also fill the cast-sheet
     fields (`SERIES.md`, "The cast sheet"): `pronoun` (`withheld` when the story hides
     it), `first_person`, `speech`, `address`, one line each. Leave `voice` out: those
     are lines the reviewer approves
   - `terms`: places, techniques, organisations, running jokes, each with ONE rendering
   - `signs`: signboards, plaques and banners that recur, with how each is set
   - `effects`: each sound that recurs, with ONE English word; in `note`, what it is the
     sound of and how it is drawn when that is constant. A sound that means the same
     thing is the same word in every chapter
3. Write `series.md`, the rules every page agent is given. It holds one question per
   decision, each inside a comment: answer every one that applies in a line or two
   under its comment, outside the comment marks (honorifics suffix by suffix with an
   example, name order, romanisation, address terms, how interjections, laughter,
   stutters and trailing off are spelled, each dialect speaker's treatment, notes,
   wordplay, units), then anything else about this series a letterer new to it would
   get wrong. Short: everything outside the comments is added to every brief.
4. Write `styles.json` (FONTS.md section 2, template in `prompts/styles.template.json`):
   one style for each KIND of lettering the series uses. One style, one face, one
   weight. Name styles for the voice, not the look.
5. Write `synopsis.md`: a cast list, and a paragraph per chapter read.

Report (150 words): cast size, styles, recurring sounds, and what you were unsure of with
chapter, page and box.

## Job B: keep them (between chapters)

The chapter runner already adds every agent proposal whose source text is new to
`glossary.json`, and a reviewer's rule locks an entry. What is left for a keeper:

- The skim's notes (`context/<chapter>.md`, written by `rig/run.py skim`; its glossary
  proposals are merged by the runner too): read them in chapter order against
  `synopsis.md`. Each is given to every page agent of its chapter, so a wrong name in
  one is a wrong name on twenty pages: correct the file itself, and keep it under 150
  words.
- Two entries for one thing (the same name proposed twice under different source
  spellings, an effect given two English words): keep the earlier, and list the pages
  that used the other so they can be re-lettered, in your report.
- A correction to an existing rendering: change it ONLY if the page and box cited show
  it is wrong, never if it is `"locked"`, and list every chapter already lettered that
  used the old rendering. A style is never changed, only added to: pages are already
  set in it.

You are the only writer of these files while you work: do it between runs, not while
page agents are running. Report in 100 words: added, refused (and why), corrections and
the pages they touch.
