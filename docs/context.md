# Story context for agents that work apart

The runner cuts a chapter into groups of a few pages and gives each group to a separate agent. That agent knows
nothing of the pages before its own. Japanese leaves out subjects, and when the agent picks the wrong person the
English still reads well, so nobody notices afterwards. This page is about the small amount of story the runner
can hand each agent.

**None of this has been run on a real chapter.** It is covered by tests with a stand-in agent and made-up
files. Whether it changes what page agents write, and what it costs, has not been measured.

Everything here is optional. A run folder without these files behaves as it did before they existed.

## The chapter carry-in

`RUN_DIR/context/<chapter>.md` is a short note on what came before a chapter. `<chapter>` is the chapter's name
as `run.py status` and the `out/` folder show it: a folder "Volume 1 preview" is `Volume-1-preview` there. When the file exists, the runner puts it in the brief of every
group of that chapter, marked as background that is not on the pages and is not to be lettered.

About 150 words, under four labels. An example with invented people:

```
Just happened: Mio found the unsigned letter in her brother's desk and hid it before Captain Doi came in. Doi
has ordered the whole crew ashore by morning.
On stage: Mio (deckhand, 15), Captain Doi (her guardian, curt with her), Ren (the cook, on Mio's side).
Open referents: "that" and "the paper" are the letter. "He" in Mio's thoughts is her brother Sota, who has not
appeared yet. Doi's "you two" means Mio and Ren.
Withheld: who wrote the letter. Whether the pilot is a man or a woman: use no pronoun for the pilot.
```

- **The limit is enforced.** Only the first 150 words reach the agents (`[context] max_words` in `run.toml`).
  A longer file is cut there, the cut is marked in the brief, and `run.log` carries a warning naming the file.
- **Why so short.** One published comparison of context lengths for manga translation (a single 2024 model, 214
  pages) found that a short running summary helped and that more context than that did not. That is a reason to
  keep this small. It is not proof that it helps here.
- **It is yours to edit.** Plain text. Anything inside `<!-- -->` is left out of the brief, so you can keep
  notes to yourself in the file.
- **What it cannot do.** It describes what came before the chapter. A group in the middle of a chapter still
  knows nothing of that chapter's earlier pages.

## Writing the carry-ins with a skim

```bash
python rig/run.py skim runs/my-series
```

```
ch-001: 18 pages skimmed in 4 min; carry-in 131 words -> context/ch-002.md; +3 glossary
ch-002: 20 pages skimmed in 5 min; carry-in 148 words -> context/ch-003.md
ch-003: 19 pages skimmed in 4 min; carry-in 140 words, kept in skim/ch-003/carry-in.md (no later chapter in this run)
3 chapter(s) skimmed, 0 already done, 2 carry-in file(s) written under runs/my-series/context. ...
```

(The figures above show the shape of the output. They are not measurements.)

The skim starts one agent per chapter, strictly in chapter order, one at a time. Each gets its chapter's pages
shrunk to 1400 px high, the glossary, and the note the agent before it left, and writes the note for the
**next** chapter plus any names it proposes for the glossary. The brief it is given is
`skills/manga-localize/prompts/agent-brief-series-skim.md`.

- Run it **before** the run. It refuses to start beside a live runner, so that every group of a chapter gets
  the same note.
- **Read what it wrote** before starting the run. Each note goes to every agent of its chapter, so one wrong
  name in it is a wrong name on every page of that chapter.
- It **never replaces** a `context/` file that exists, and it does not skim a chapter whose following chapter
  already has its file. Chapters already skimmed are not skimmed again. To have one redone, remove
  `skim/<chapter>/` and the following chapter's file.
- It **stops at the first chapter whose agent leaves no note**, with a non-zero exit, because every later note
  would be built on a gap. The message names the agent's log. Fix the command and run it again, or write that
  one file yourself and the skim carries on from there.
- The first chapter gets no note unless you write `context/<first chapter>.md` yourself.
- It uses the `[agent]` command unless `[context] skim_command` names another (a cheaper model is a reasonable
  thing to try here). A wrapper of your own that decides it is finished by looking for page folders is the
  wrong command for a skim, whose folder has none: it would resume a skim that is done. `rig/agents/pi-agent.sh`
  takes a folder with no page folders for a skim and a written `carry-in.md` for its end; that was tried with a
  stand-in `pi` only.
- The skim agent's own tokens cost what your agent costs. The runner does not count them: `max_paid_calls`
  counts image-model and reader calls only, and a skim makes none.

Settings, in `run.toml`:

```toml
[context]
max_words = 150      # words of a carry-in that reach the agents
skim_command = ""    # the agent the skim starts; empty = the [agent] command
skim_height = 1400   # the skim agent gets the pages shrunk to this height in pixels
```

Whether 1400 px is enough to follow a chapter's dialogue on your scans is untested. If the skim's notes say it
could not read the pages, raise it.

## The cast sheet

A character's entry in `glossary.json` may carry typed fields beside the name: `pronoun` (or `withheld` when the
story hides it), `first_person`, `speech`, `address` and `voice`. They are described, with one invented character
drawn up in full, in `skills/manga-localize/SERIES.md` under "The cast sheet". In short:

- You may write any of them, and `"locked": true` on the entry makes it final, as it does for a rendering.
- An agent's proposal may fill in `pronoun`, `first_person`, `speech` or `address` where an entry lacks them and
  is not locked. It can never change a field that is there. A proposal that disagrees with the pronoun on the
  sheet is not taken, and `run.log` says so.
- `voice` (two or three English lines that sound like the character) is taken only from you, never from an agent.
- Renaming a character with `review.py rule` locks the entry and keeps its cast fields.

A glossary without these fields is read and merged exactly as before.

## Who speaks, to whom, about whom

Each page agent is asked to write three more things beside a line in `inventory.json`: `speaker` (who says it),
`to` (who it is said to) and, when the Japanese sentence leaves its subject out, `subject` (who or what the
sentence is about). Where the page does not settle one, it is asked to write `unclear`, with the candidates if it
has them, instead of a guess:

```json
{"id": "b7", "kind": "balloon", "box": [412, 96, 540, 270], "ja": "...", "text": "TAKE IT BELOW.",
 "speaker": "Doi", "to": "unclear: Mio or Ren", "subject": "the letter"}
```

`review.py index` turns every region with `unclear` in one of the three into a question in the review queue,
pointing at that line (see [review.md](review.md)). You settle exactly the lines the agent could not, and nothing
is changed on the question alone. An inventory without the fields raises no question.

One more question joins the two files. Where a line's `subject` names a character whose cast-sheet entry has a
`pronoun`, and the English uses a pronoun the sheet rules out for them ("he" for a character whose pronoun is
`withheld`, "he" for a character the sheet has as "she"), the line is put to you as well. A line with no
`subject` is never tested: the check does not guess whom a pronoun refers to.

Beyond that, this does not find the lines where the agent was confidently wrong about who is meant. Nothing
here does.

## The decisions file

`run.py init` writes `series.md` as nine questions, each inside a comment with an example answer: honorifics
suffix by suffix, name order, romanisation, address terms, how interjections, laughs and stutters are spelled,
each dialect speaker's treatment, translator's notes, wordplay, and units, money and food. Write each decision
under its comment. Everything outside the comments is added to every page agent's brief; the comments are not,
so a file you have not answered adds nothing. Nothing checks finished pages against these decisions yet.
