# Review: notes in, checked fixes out

`skills/manga-localize/tools/review.py` is how a person sends a correction back without redoing a page.

## The idea

- **A note points at a region.** Click the lettered page; the smallest listed region under the click is chosen
  (drag a rectangle where nothing is listed). Pick the kind of problem, type the English you want or a few words.
- **The tool works out the cost, not you.**
  - *Free*: new wording, bigger or smaller, another style, for anything the typesetter set. `job.json` is patched,
    that one region is re-set over the kept plate, and you see before and after within a second or two.
  - *Agent*: everything else (lettering left on the page, a drawn effect, damaged art, a line with no plate
    kept). `review.py stage` writes a folder and a one-page brief; any agent can run it; `review.py ingest`
    checks the result.
- **A fix is a candidate.** It may change pixels only where its note points. A free fix that touched anything
  outside its region is discarded; an agent that changed anything outside its notes' boxes loses the whole page.
  Nothing replaces the finished page until you accept. Accepting copies in exactly the pixels that fix changed, so
  two fixes on one page do not undo each other; if another accepted fix has since changed the same spot, the
  later one is marked stale instead of being pasted over it.
- **Every accept can be undone.** The page, its job file and its inventory as they were are kept under
  `review/versions/`; `review.py revert NOTE` (Undo in the viewer) puts them back, newest first.
- **An approval belongs to an image.** Approve a page and later accept a fix on it: the approval lapses.
- **Check findings join the same queue.** What the page's own checks found (lettering that did not fit, a line
  the typesetter marked UNDERSIZED beside its source or squeezed below nine-tenths of its width, an
  effect whose letters read out of order, a large leftover, Japanese characters in an English line) arrives as
  *proposed* notes: confirm or dismiss. Nothing is ever fixed on a machine finding alone. A dismissed finding
  does not come back unless the line it was about has been reworded since.
- **Two checks read every page's lines side by side, with no model.** *Glossary*: a line that uses a rendering a
  locked glossary entry rules out (its `was` list), or a line whose Japanese is exactly a glossary entry and whose
  English is neither its `en` nor one of its `variants`. *Consistency*: the same Japanese given different English
  in different places; the commonest rendering is proposed for the others. Sound effects are compared whatever
  their length, spoken lines only from six characters up, because short replies rightly vary with context. On a
  typeset line the finding carries the wording that would settle it, so Confirm re-sets the line on the spot at
  no cost; on a drawn effect it is only a question, since fixing it costs image calls. These run at
  `review.py index`, and have been tried on drawn test pages only, not on a real chapter.
- **A line the agent was unsure whose it is comes to you as a question.** An inventory region may say who speaks
  (`speaker`), to whom (`to`) and, where the Japanese leaves the subject out, who the sentence is about
  (`subject`). Where the agent wrote `unclear` for one of them, `review.py index` files a *proposed* note on that
  line, with the candidates the agent named. Look at the panel. If the English has the right person, dismiss it;
  if not, save a wording note on the line with the English you want (a free fix) and dismiss the question.
  Confirming it instead sends the line to an agent. It is asked once, and not again after you have worded the line
  yourself. Pages whose inventories lack the fields raise nothing. Tried on drawn test pages only.
- **A pronoun that goes against the cast sheet is a question too.** Where a line's `subject` names a character
  whose glossary entry has a `pronoun`, two things are asked about: any "he", "she", "him", "her", "his" in the
  line when the sheet says `withheld` (or `they`), and the other sex's "he" or "she" when the line has none of
  the character's own. Only the line's own stated subject is tested, so a pronoun is never matched to a person
  by guesswork, and a line without a `subject` is never asked about. It is a question, with no wording proposed:
  the "her" may be someone else's. Tried on drawn test pages only.
- **Lint findings join it too.** In a page folder, `mt lint job.json --page final.png --json work/lint.json`
  names, with no model, faults in the English (an ellipsis that is not three dots, a dash of the wrong length
  or two ways of writing one on a page, `!?` for `?!`, stray spaces, THE THE, an unpaired quotation mark or
  bracket, a forced line of punctuation alone, a forced break inside a glossary name, leaked markup) and in
  the set lettering (two blocks on each other, lettering on or past its balloon's outline, type set under 90%
  of its width, lines that run together, two regions whose interior masks run into each other). It also asks questions: a figure in the Japanese with none in the
  English, a line far longer or shorter for its Japanese than the page's others, dialogue sizes that differ
  by more than half again, lettering on a ground almost its own colour, and, where the optional word list is
  installed (`pip install -e ".[spell]"`), a word in no word list. The runner's brief asks every agent to run
  it and correct what it can; `review.py index` reads what `work/lint.json` still lists and files each as a
  proposed note. The certain corrections on one line arrive as ONE note carrying the corrected line, so
  Confirm re-sets it on the spot at no cost; everything else is a question about the region. A finding on a
  line that has been reworded since is dropped. `mt check --interiors masks`, which lists ink inside a
  balloon that is not the new lettering (left-over furigana, a stroke outside the mask), is for the agent:
  it is printed and written to `work/check.json` and does not join this queue. The limits behind these
  findings are starting values, and all of this has been tried on drawn test pages only, not on a real
  chapter.
- **What the second reader saw joins it too.** An agent runs `mt secondread` twice on a page and is told to
  settle every box it reports, and `review.py index` reads both files to see what it left. From
  `work/secondread.json` (the source page) it files a proposed note for each piece that neither the inventory
  nor any region covers: lettering that may never have been translated. From `work/secondread-final.json` (the
  finished page; `work/final.read.json` is read too) it files one for each piece the reader did not read as
  English: lettering still in Japanese. Each carries the reader's box, which is rough, and is only a question:
  the reader takes art for lettering, and a sign may have been kept on purpose. Confirming one sends it to an
  agent; a dismissed one does not come back. Tried on drawn test pages only.
- **No note is ever stuck.** A fix you reject goes to an agent with your words. A note that failed, came back
  with an agent's question, or sits in a staged job you will not run can be reopened (with your answer) or
  dropped. A page cannot be approved while a note on it is unsettled.
- **A rule fixes a rendering everywhere.** A "term" note locks the rendering in the series glossary and files
  a free note on every page that has it otherwise. Drawn effects that would need image calls are only proposed.
  A rule for a name the glossary already has (the same English) updates that entry, adding the new wrong rendering
  and keeping its other fields; where two entries share the English with different Japanese, give `--ja`.

## The viewer

```bash
python skills/manga-localize/tools/review.py serve RUN_DIR      # http://127.0.0.1:8770, this machine only
```

| Key | Does |
|---|---|
| `j` / `k` | next / previous page |
| hold `space` | show the Japanese original in place |
| `z` | full size instead of fitted to the window |
| `b` | show region boxes |
| click, or drag | choose a region, or mark an unlisted area |
| `1`–`9` | kind of problem |
| Ctrl/Cmd+Enter | save the note (a free fix is made at once) |
| `y` / `n` | accept / reject the first fix shown |
| `Y` | accept every free fix on the page that fits without a warning |
| `a` | approve the page and go to the next |

Over SSH, `serve --no-open` and forward the port (`ssh -L 8770:127.0.0.1:8770 host`). The server answers only
requests addressed to this machine by name, and has no login: do not expose the port.

## Proofreading a chapter as text

```bash
review.py sheet RUN ch1 --out ch1.txt      # every line: region id, the Japanese, the English
$EDITOR ch1.txt                            # change the English; a line break forces that break
review.py sheet RUN --read ch1.txt         # each changed line becomes a note
review.py apply RUN && review.py accept RUN --free
```

Changed typeset lines are re-set with no model call; a changed drawn effect becomes a note for an agent. Reading
the same file twice files nothing new. The file holds the pages' text: keep it as private as the pages.

Tick "most to look at first" to sort a chapter by open notes.

## Asking a second model about the translation

Nothing above checks whether the English says what the Japanese says. This does, and what it finds comes to you
as questions:

```bash
mt secondread source.png --translation --inventory inventory.json --out work/translation-check.json
```

Run in a page folder, it makes one paid call to the reader endpoint ([gateway.md](gateway.md)) with the source
page, each line's Japanese and English, who speaks to whom where the inventory records it (`speaker`, `to`,
`subject`), and the glossary entries that occur on the page. The reader may report only seven things:

| Kind | Means |
|---|---|
| `polarity` | a negation or a question is flipped |
| `speaker` | the line is attributed to, or addressed to, the wrong person |
| `pronoun` | wrong person or gender for a subject the Japanese leaves out |
| `dropped` | content in the Japanese is missing from the English |
| `added` | the English states content that is not in the Japanese |
| `name` | a name or term is not as the glossary has it |
| `number` | a figure is different |

It is told never to write English, and the tool keeps only four fields of each finding: the line, the kind, one
sentence of reason, and what in the panel or the Japanese supports it. A rewrite has no field to arrive in, and
nothing from the reader is ever applied to a page. A finding of any other kind, about a line that is not in the
inventory, or with no support named, is dropped and counted. A reply that does not parse is an error with the raw
reply kept, and on the review page it shows as one note saying the page was not checked.

`review.py index` files each finding as a *proposed* note that begins with its kind ("polarity: ..."). Confirm or
dismiss it like any other finding; a confirmed one is an ordinary note, and the wording is yours to type. A
finding about a line that has been reworded since it was made is not filed.

- **Use a different model family.** The point is a reader that did not make the translation: a model is lenient
  with its own family's work. Set `MT_READ_MODEL` to a model from another family than the page agents.
- **Every page or a sample: you choose.** By hand, run it on the pages you want. In a chapter run, `[run]
  translation_check = N` in `run.toml` has the agents run it on every Nth page of each chapter (1 is every page;
  0, the default, is off). Each call costs money and counts toward `max_paid_calls`.
- **Not measured.** It has been tried against a stand-in endpoint on drawn test pages only. It has not been run on
  a real page, so how often it raises a false alarm is unknown. Your confirms and dismissals of the notes marked
  `check:translation` in `notes.jsonl` are what will measure that; until then every finding is a question.
- **What it cannot do.** It sees one page and nothing of earlier ones. It is shown the English and can be led by
  it. Its own Japanese may be the weaker reading. It says nothing about style, voice or whether a joke survived.

## A sample to read in full

The viewer shows flagged pages first, so the pages nobody reads are the ones the automatic checks liked. A check
can be wrong in the same way on every page, and you would never see it. A sample answers that: pages chosen by
chance, read in full whatever the checks said.

```bash
review.py sample RUN --rate 10 --seed 7     # one page in ten of every chapter, at least one a chapter
review.py sample RUN                        # how the sample is doing
```

The pages are chosen from the seed, the rate and the page names alone. The same three always give the same
pages, so anyone can check the draw was not steered, and nothing found on a page can move it in or out. Leave
`--seed` out and one is made up and printed. Pages finished later join the sample by the same rule. The viewer
marks sampled pages, can list them alone ("the sample only"), and says on each one to read the whole page.

For each sampled page the outcome is yours:

- **passed**: you approved it and confirmed no problem on it.
- **defect**: you confirmed at least one problem (a note of your own, or a check's finding you confirmed). It
  stays a defect after the fix is accepted: the count is of what the agent delivered, not of what is left.
- **not checked**: neither yet. A finding nobody confirmed is not a defect.

```
chapter  pages  sampled  passed  defect  not checked   could have a defect
ch1         20        4       4       0            0   0 to 11 of 20 pages
ch3         22        5       1       1            3   1 to 21 of 22 pages

lane     pages  sampled  passed  defect  not checked   could have a defect
codex       42        9       5       1            3   1 to 25 of 42 pages
```

What this can and cannot tell you:

- A sample **estimates how many pages have a defect. It does not find them.** Four clean pages of twenty leave
  room for up to eleven bad ones among the sixteen you did not read; that is what "0 to 11 of 20 pages" says.
- **Small samples give wide ranges.** The report prints counts and a range in pages, never a percentage: "0 of 4"
  is not "0%". To narrow the range, sample more (a lower `--rate`), or read every page.
- The range assumes the sampled pages were read as carefully as it says, and it is exact only by chapter. The
  sample is drawn by chapter, so a lane's range is rougher.
- Drawing a new sample (`--rate` again) replaces the old one; both draws stay in the log, and approvals stand.
  Drawing again until the numbers look better defeats the purpose.
- This was tried on made-up page lists and drawn pages only, not on a real run.

With `[pack] require = "sampled"` in `run.toml` the runner keeps a chapter out of the library until every sampled
page of it is approved; `"approved"` waits for every page. See [library.md](library.md).

## From a terminal (and for an agent taking dictation)

```bash
review.py note RUN ch1/012 b7 --kind wording --replace "I DIDN'T MEAN IT." --say "she is apologising"
review.py note RUN ch1/012 --kind japanese-left --box 1037,0,1202,365 --say "crowd noise, top right"
review.py plan RUN            # what the open notes would cost
review.py apply RUN           # all free fixes
review.py list RUN --status applied
review.py accept RUN n12 n13               # or: accept RUN --free
review.py reject RUN n14 --say "still too small"
review.py reopen RUN n15 --say "the small text top left, not the sign"   # answer an agent's question; retry a failure
review.py drop RUN n16
review.py revert RUN n12
review.py rule RUN --was Kousaku --en Kosaku --section characters
review.py fix RUN             # stage the agent notes, run run.toml's agent command on them, check the result
review.py approve RUN ch1/012
review.py sample RUN --rate 10 --seed 7    # one page in ten of every chapter to read in full; no --rate: the tally
review.py prune RUN           # approved pages give up their kept plates
```

If you tell a chat agent what is wrong with a page, have it file notes with these commands instead of patching
the page itself: the checks and the record are the point.

## Files

Everything is under `RUN/review/`: `pages.json` (the page list), `notes.jsonl` (the append-only log: notes,
status changes, verdicts, rules), `candidates/<note>/` (before, after, the patched job), `versions/<page>/<hash>/`
(the page, job and inventory before each accept), `jobs/<job>/` (agent fix folders). The sample is one line in
the log (its rate and seed); which pages it means is worked out from that each time. The log is the record; state is folded from it on every
read. These files hold page images and their text: keep them as private as the pages.

## Limits, stated plainly

- Placement notes (move it, break the lines there) go to an agent unless you type the lines yourself: a line
  break in the replacement text forces that break.
- A free fix needs either the kept plate or a plain white balloon holding nothing but its lettering. Without a
  plate, anything dark in the region that is not the lettering is taken for art and the note goes to an agent.
  After an agent's fix is accepted, the kept plate under that spot is no longer trusted for the same reason.
- An agent job's cost is counted from the tools' own log of image-model and reader calls, per job, not per note.
- The agent lane's check is geometric: it proves the agent stayed inside the notes' boxes, not that the fix is
  good. That judgment is yours, from the before and after.
- The viewer has been exercised on made-up pages and in the test suite; it has not yet been used to review a
  full real chapter.

## Two versions next to each other

`python rig/compare.py OUT.html "Korean=RAW/ch-01" "English=RUN/out/ch-01"` writes one page to open in a browser: both versions on one scroll
bar, a divider to drag across the picture, or one version at a time with the other on the space bar. It matches pages by file name, so it also shows an old edition beside a new
one, or two models on the same pages; give it three folders and they stand in columns, with a menu for each side in the other ways of looking. Written before the run is finished, it shows new pages after a
reload. `--embed` puts the pictures into the file, to take to a phone; that file is the pages themselves, so treat it like them. For manga pages add `--gap 12`; a strip needs none.
