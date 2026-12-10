# Brief: skim the series in order

ONE agent, chapters strictly in order. It letters nothing and writes no inventories. Its
only purpose is to let everything after it run in parallel, each job knowing what came
before. Method: `SERIES.md` in the skill folder (the folder that holds this `prompts/`
folder). This brief is a design that has not yet been run on a real series.

Run folder: `<RUN_FOLDER>` (it holds `glossary.json`, and `synopsis.md` if a bible
exists). Chapters: `<PAGES_FOLDER>`, one folder of page images per chapter; skim
`<FROM>` to `<TO>`. The tool is `python <skill folder>/tools/mt.py`.

The operator of this run is responsible for having the right to work on these pages.
The job runs unattended: put doubts in your report instead of asking. Nothing is
published or committed. You call no model tool: `grid` and `crop` are local.

For each chapter, in order:

1. Look at every page once at grid size (`mt grid PAGE --out <RUN_FOLDER>/skim/views/…`),
   reading the dialogue. Do not stop for effects, signs or small asides; the page
   agents do those.
2. Write `<RUN_FOLDER>/skim/<chapter>.json`:
   - `synopsis`: at most 150 words: what happens, who appears, who speaks to whom in
     what tone, and anything a later chapter will call back to (a promise, a nickname
     coined, a running joke)
   - `carry_in`: what a reader must already know to translate this chapter's first page
   - `proposals`: new names and terms in the glossary's own shape, `{"characters":
     [...], "terms": [...]}` with entries `{"ja", "en", "note"}`, each note giving the
     page where it first appears
   - `page_turns`: sentences that run across a page or chapter boundary
   - `speakers_off_panel`: page and box, and who it is
3. Do not edit `glossary.json` or `synopsis.md`: one keeper merges your files
   (`agent-brief-series-bible.md`, job B).

Budget: three to five tool calls a chapter. If a chapter needs more, say why and move on.

Report (100 words): chapters skimmed, names proposed, and anything that will be hard to
translate without the author's later reveal (a character whose gender or name is withheld,
a pun that pays off later), with chapter and page.
