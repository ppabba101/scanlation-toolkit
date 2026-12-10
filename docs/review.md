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
- **Check findings join the same queue.** What the page's own checks found (lettering that did not fit, an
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
- **No note is ever stuck.** A fix you reject goes to an agent with your words. A note that failed, came back
  with an agent's question, or sits in a staged job you will not run can be reopened (with your answer) or
  dropped. A page cannot be approved while a note on it is unsettled.
- **A rule fixes a rendering everywhere.** A "term" note locks the rendering in the series glossary and files
  a free note on every page that has it otherwise. Drawn effects that would need image calls are only proposed.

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
