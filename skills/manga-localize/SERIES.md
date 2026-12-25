# A series — how to run a hundred chapters

SKILL.md is one page, CHAPTER.md is one chapter. This is two thousand pages: what has to
be decided once, how the work is handed out, what keeps agents working apart consistent,
and what was tried and decided against. The chapter runner (`rig/run.py`, set up in
`docs/quickstart.md`) is the bookkeeping; this file is the method round it. Costs, times
and what gets through are in `docs/results.md`.

## The idea

1. **Decide once** what would otherwise be decided 2,000 times: names, voices, recurring
   signs and sounds, the lettering styles. (The series files.)
2. **One agent on every page, always.** Designs that keep agents off most pages were
   measured and decided against (below).
3. **Agents work apart, so consistency comes from shared files.** Every job gets the same
   glossary and style sheet, may not change them, and proposes additions.
4. **A person reviews**, the pages with the most findings first, and sends corrections
   back cheaply (`docs/review.md`).

## Before anything: rights

The person who starts a run is responsible for having the right to work on every page in
it. No tool here fetches chapters. Pages, crops, views and results stay local; the calls
that send image data to a model endpoint or a restore worker are listed in SKILL.md.

## The series files

They live in the run folder (`rig/run.py init` creates the first, empty, and the third
as a list of questions):

- `glossary.json`: four lists, `characters`, `terms`, `signs`, `effects`. An entry is
  `{"ja": "<source text>", "en": "<the ONE English rendering>", "note": "<who they are and
  how they speak; for a sign or effect, how it is set or drawn when that is constant>"}`.
  A sound that means the same thing is the same word in chapter 3 and chapter 80; a
  recurring signboard is set the same way every time. `"locked": true` marks an entry a
  human reviewer set (`review.py rule`); its `"was"` list holds the renderings the reviewer
  ruled out, which are never used again. `"variants": ["..."]` (optional) lists other forms
  that are also right, a short form or a nickname, so the review check that compares
  finished lines with the glossary does not ask about them.
- `styles.json`: every KIND of lettering the series uses (FONTS.md section 2). One style,
  one face, one weight.
- `series.md`: the rules particular to this series, added to every page agent's brief.
  `init` writes it as nine decisions to make once, each a question with an example
  inside a comment (`prompts/series.template.md`): honorifics suffix by suffix, name
  order, romanisation, address terms, the spelling of interjections, laughs and
  stutters, each dialect speaker's treatment, translator's notes, wordplay, and units,
  money and food. Write each answer under its comment. Comments (`<!-- -->`) are left
  out of the brief, so an unanswered file adds nothing to it. Nothing checks finished
  pages against these decisions yet; they are instructions to the agents.
- `synopsis.md` (optional, for you and for a read agent): who is who and what has
  happened, a paragraph per chapter. Page agents do not get it; what they get of the
  story is the chapter carry-in, and nothing longer.
- `context/<chapter>.md` (optional): the **chapter carry-in**, the one piece of story a
  page agent is given. About 150 words under four labels: `Just happened:`, `On stage:`,
  `Open referents:` (who "he" or "that" points back to going in) and `Withheld:` (what
  the story is hiding, which nobody may give away in a pronoun). `<chapter>` is the
  chapter's name as `run.py status` and `out/` show it. When the file exists the runner
  puts it in the brief of every group of that chapter, marked as background that is not
  to be lettered. Only its first 150 words are given (`[context] max_words` in
  `run.toml`), and the run log warns when a file was cut. Write it yourself or let the
  skim write it (Order, step 2), then correct it: it is plain text, anything inside
  `<!-- -->` stays yours, and the skim never replaces a file that exists. It is short on
  purpose. One published comparison of context lengths for manga translation (a single
  2024 model, 214 pages) found that a short running summary helped and that longer
  context did not; that is a reason to keep this small, not proof that it works here.

### Two keys for the whole series

`conventions` (a text or a list) holds what goes for every page's wording: how names and forms of address are done, what stays untranslated, how a running joke works.
`this_chapter` holds the same for the chapter in hand. Both go to whoever writes the English and to the letterers. What was decided about the look belongs in
`series.md`, which the writer, the letterers and the readers all get.

### The cast sheet

A `characters` entry may carry typed fields beside its name. They are where the things
agents working apart get wrong about a person are decided once: the pronoun, what one
character calls another, a voice that drifts. All are optional, and one line each: long
notes make a model invent.

| Field | What it holds |
|---|---|
| `pronoun` | the English pronoun for them: `he`, `she`, `they`. Or `withheld` when the story hides it: their lines and every line about them are then written with no gendered pronoun and no gendered word, until a person changes the field |
| `first_person` | the Japanese self-reference (俺, 僕, あたし, わし, their own name) and how it is voiced in English |
| `speech` | habits to keep: register, a tic, sentence endings, a laugh, how a dialect is treated |
| `address` | what this character calls other people, honorifics included: `{"<their English name>": "<what>"}`, or one line |
| `voice` | two or three English lines a person approved as sounding like them. Agents match the voice; they do not reuse the lines |

An invented character, drawn up in full:

```json
{"ja": "ミオ", "en": "Mio", "note": "deckhand, 15; the lead",
 "pronoun": "she",
 "first_person": "あたし: casual; plain \"I\", always with contractions",
 "speech": "short sentences that trail off when she is flustered; never swears; \"aye\" to the captain only",
 "address": {"Doi": "Captain (never his name)", "Ren": "Ren, no honorific", "Sota": "big brother (お兄ちゃん), never his name"},
 "voice": ["AYE, CAPTAIN. I'LL HAVE IT DONE BY THE BELL.", "I DIDN'T TAKE IT. I JUST... MOVED IT."],
 "locked": true}
```

and one the story is hiding: `{"ja": "水先人", "en": "the pilot", "pronoun": "withheld",
"note": "face never shown; say \"the pilot\" again where English wants a pronoun"}`.

Who may write what:

- **You** write and correct any field, and `"locked": true` on the entry makes it final,
  exactly as it does for a rendering. `review.py rule` locks an entry when you rename a
  character, and keeps the cast fields the old entry had.
- **An agent's proposal** (a page agent's, the skim's) may supply `pronoun`,
  `first_person`, `speech` and `address` for a new character, or for an existing entry
  that lacks them and is not locked; `cast_from` on the entry records which group
  supplied which field. A field that is there is never changed. A proposal with a
  different pronoun from the one on the sheet is not taken and is written to `run.log`,
  because two readers disagreeing about who someone is deserves a look.
- **`voice` is yours alone.** The runner drops it from every proposal: lines nobody has
  reviewed, handed round as examples, pass their mistakes on.

One check reads the sheet, with no model: at `review.py index`, a finished line whose
inventory entry names a character as its `subject`, and whose English has a gendered
pronoun the sheet rules out for that character, becomes a question for the reviewer
(`docs/review.md`). It only asks.

The cast sheet has been exercised only with made-up entries in the test suite. Whether
agents follow it, and whether it stops a voice drifting, has not been tried on a real
chapter.

**One writer.** Page agents never edit these files. They write `proposals.json` beside
their copy of the glossary, in the same shape (a new name, term, sign or effect); the
runner adds each proposal whose `ja` is new and never replaces an entry (the one thing
it adds to an existing entry is a cast-sheet field that entry lacks, above). Twenty agents
writing one glossary at once is how a name comes out three ways. Two agents can still
meet the same new sign in the same minute and choose differently: `rig/audit.py RUN_DIR`
lists source strings that were worded or set differently across the run, and a reviewer
settles each with a rule.

## Order

1. **The series files** before any page is lettered. Either write them yourself, or give
   one strong agent `prompts/agent-brief-series-bible.md`: it reads the first chapters in
   full and samples later ones.
2. **Optionally, a skim in order**: `python rig/run.py skim RUN_DIR`. One agent per
   chapter, strictly in chapter order, each given the chapter's pages shrunk and the
   note the agent before it left (`prompts/agent-brief-series-skim.md`). It letters
   nothing. It leaves the carry-in for the NEXT chapter (`context/<next chapter>.md`)
   and proposes names for the glossary, which the runner merges as it does a page
   agent's. A translation needs what came before, and reading a hundred chapters in
   full in order would take days; the skim is the cheap sequential part that lets
   everything else run in parallel. Run it before the run, not during (it refuses
   beside a live runner), and read what it wrote: a wrong note misleads every agent of
   its chapter. It stops at the first chapter whose agent leaves no note; chapters
   already skimmed are not redone. What it does not give: the first chapter has no note
   unless you write one, and a group in the middle of a chapter still knows nothing of
   that chapter's earlier pages.
3. **One short chapter with one agent.** Look at every page of it. This is where you
   find what `series.md` and the glossary still need to say; every rule added now is
   applied two thousand times.
4. **The run.** Raise the number of agents step by step, sampling finished pages by eye
   as it goes. A per-chapter read pass (CHAPTER.md, step 1) is optional here: with the
   runner each page agent reads its own pages.
5. **Consistency**, as chapters finish: `rig/audit.py`, `mt stylecheck`, names and
   registers against the glossary. Re-lettering from a job file is free.
6. **Review.** `tools/review.py serve RUN_DIR`. The reviewer's time is the one cost that
   does not parallelise: at a minute a page, 2,000 pages is 33 hours, so the order in
   which pages are shown matters more than anything else on this list. When every page
   cannot be read, `tools/review.py sample RUN --rate 10 --seed 7` marks one page in ten of
   every chapter, chosen by the seed alone, to be read in full whatever the checks found;
   `sample RUN` then counts, by chapter and by agent lane, how many sampled pages a person
   passed and how many had a confirmed defect. It estimates how many pages are bad; it
   does not find them (`docs/review.md`). `[pack] require = "sampled"` keeps a chapter out
   of the library until its sampled pages are approved (`docs/library.md`).

## Parallelism: what actually limits it

- **Model capacity.** Rate limits, or a subscription's allowance, usually set the number
  of agents. A second provider buys parallel slots, not faster pages.
- **Chapter order.** Only the skim is sequential: one agent at a time.
- **This machine's memory.** Every page agent runs the mask tools here, and the
  inpainting network is a local model unless a remote restore backend is set. Many
  agents restoring at once can exhaust a laptop's memory within minutes. Send restores
  to a GPU elsewhere, or limit how many run at a time (`docs/compute.md`).
- **The image endpoint.** 20-30 s a call, a few calls for each effect. It is shared by
  every agent: raise the count gradually, do not flood it.
- **Stalled jobs.** The runner stops a job that runs past its time limit and files it as
  failed; it never retries by itself (`run.py requeue`).

## Tried and decided against

Kept as two lines each so nobody tries them again without a new reason.

- **A no-agent pass** (one read pass, then the tools letter every balloon with nobody
  looking). With a cheap model reading, about 8% of balloons came out wrong on 16 test
  pages, and the read alone cost most of what a whole page costs.
- **Splitting translation from lettering** (a strong model writes the script, a cheap
  one letters it). By eye the pages were worse than the cheap model's alone, at more than
  twice its price: the letterer needs to see what the translator saw. What came out of
  the test and stayed: `"text_short"`, the typesetter's break search and hyphenation.
  The two briefs remain for a different case, a translation supplied by a person
  (`prompts/agent-brief-script.md`, `prompts/agent-brief-letter-from-script.md`).
- **Tiering pages** so that most never see an agent. It rests on the no-agent pass.
- **Clearing any mark within a character's width of removed text** (for strokes a tight
  box missed): it erased the arrows of a diagram.
- **Growing every read-pass box a few pixels**: the boxes then reach the balloon
  outlines, and hard flags more than doubled.
- **Low reasoning effort** to save tool calls: it lost nuance in the translation.

## Packing chapters for reading (`tools/pack.py`)

Finished pages become reader archives with `tools/pack.py`; the same tool repacks an existing
archive into another format or down to a size. The runner can do it as chapters finish
(`[pack]` in `run.toml`).

```
python tools/pack.py make out/c203 --out "Series v18 c203 - Title.cbz"     # bytes untouched
python tools/pack.py make library/*.cbz --out-dir small --target-mb 10     # each at most 10 MB
python tools/pack.py make a.cbz --format cb7 --preset lossless             # other container, lossless WebP
python tools/pack.py info library/*.cbz
python tools/pack.py verify library/c203.cbz --pages out/c203 --preset lossless   # the archive holds those pages
python tools/pack.py selftest
```

- Formats: cbz/zip and cbt/tar are written directly; cb7/7z through `bsdtar` or `7z`; cbr/rar
  only when RARLAB's `rar` is on the PATH (nothing open-source writes RAR, and the tool refuses
  rather than writing a zip under a `.cbr` name). Every one of them is read, by content.
- Size comes from the images, not the container: `--preset original|lossless|high|medium|small|tiny`,
  or `--target-mb N`, which picks the best-looking setting that fits and fails loudly if none does.
  WebP by default, lossless WebP for `--preset lossless`; `--image jpeg` is for readers that
  refuse WebP inside an archive, `--image png` with the lossless preset for exact PNG.
- Measured on one 16-page chapter of 1880x2804 RGB PNG (61.4 MB): lossless WebP 23.4 MB, lossless
  PNG 49.0 MB, target 10 -> 9.6 MB (WebP q89 at 2000 px high). A page with no real colour is
  stored grey by the lossy settings; "lossless" keeps every pixel as it was.
- An archive is checked after writing (page count, every entry read back) and only then moved into
  place; a damaged page stops it with the page's name.
- `verify` compares an archive with the finished pages it should hold, in order: count, size and
  pixels. Every pixel for `original` and `lossless`; for a lossy preset, block averages within 24
  grey levels of 255 (a wrong, missing, reordered or reworded page fails; a change of a few pixels
  passes). It exits 1 naming the first page that differs. The runner runs it on every archive.
- What a reader app is told: `--translator` (readers show it beside each chapter; say there that a
  machine translated the pages and whether a person reviewed them), `--language`, `--tags`,
  `--summary`, `--count`, `--web`, `--date`, `--notes`. A tag with no value is left out.
  `--provenance FILE` stores a JSON record of how the pages were made as `provenance.json`;
  `--source-type compositeWithTrainedAlgorithmicMedia` writes that IPTC source type into each
  re-encoded page's XMP (not into pages kept byte for byte by `--preset original`). The runner
  sets all of these from `[pack]` in `run.toml`: see `docs/library.md`.

## Not yet run

- The series-bible brief is a design that has not been run on a real series. The skim
  (`run.py skim`) and the chapter carry-in have been run only with a stand-in agent in
  the test suite, never on a real chapter: whether a note this short changes what page
  agents write, whether pages shrunk to 1400 px are enough to follow a chapter, and
  what a skim costs are all unmeasured, and so is the skim-then-parallel order.
- How many page agents one machine holds with restoration running locally is known
  only roughly; find it by raising the count and watching memory.
