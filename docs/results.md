# Results: what it does, what it costs, where it fails

Figures are from the authors' own use and are stated with what they were measured on. Nothing here is a
benchmark against other tools. Pages belong to their owners and are not reproduced.

## One long run

One series, cleaned 2x scans (pages about 2,000 by 3,000 px), dialogue **and** sound effects, four pages per
agent job, up to 20 agents at a time on one 18 GB laptop with art restoration sent to a GPU.

| Agent | Jobs | Pages | Median minutes per job | Median, four-page jobs only | Agent tokens at list price |
|---|---|---|---|---|---|
| Codex CLI on a subscription (two models, see below) | 520 | 1,889 | 32 | 35 (425 jobs) | about $0.90 a page |
| Claude Code, Claude Opus 5.5 | 48 | 174 | 47 | 50 (39 jobs) | about $3.90 a page |
| pi on a metered key, GPT-6.2 Sol, high effort | 6 | 20 | 29 | 32 (4 jobs) | about $0.75 a page counted from logs; about $1 a page billed, failed jobs included |
| Claude Code, Claude Fable 5.2 | 1 | 4 | 55 | 55 | about $4.60 a page |
| Antigravity CLI, Gemini Neon, medium effort | 1 | 4 | 28 | 28 | not priced |

- The Codex jobs were not all one model. The runner named GPT-6.1 Sol until partway through the run and GPT-6.2
  Sol at high effort after that: about 1,003 pages on the first (median 42 minutes a job on the first day) and
  886 on the second (median 26 minutes, about $0.89 a page). The queue does not record a model per job; the split
  is taken from dated copies of the runner.
- Minutes are wall-clock per job with up to 20 jobs running at once. A job is one to four pages; most are four.

- 2,094 pages finished in 577 jobs. One job failed: it was stopped at the time limit with three of its four pages
  filed (those three are in the total and in no row above).
- Dollar figures are what the agents' tokens would cost at list price; the subscription jobs were not billed that.
  Image-model and reader calls are not in those figures. They ran on a subscription through a gateway and were not priced.
- At 20 agents the run used about 8.8 points of a weekly subscription allowance an hour.
- On the same machine, restoring art locally with many agents at once ran it out of memory; that is why
  restoration has remote backends.

## Earlier, smaller measurements

On pages of a public research dataset, before the long run. Costs are list price from token counts. Model names
are given because the figures mean nothing without them; expect them to date.

Single pages, one Claude Opus-class model at default effort:

| Mode | Tool calls a page | Time a page | Estimated cost a page |
|---|---|---|---|
| Dialogue only, four pages per agent | about 25 | about 9 min | about $1.25 |
| Dialogue only, one page per agent | 28–36 | 9–12 min | $1.40–1.70 |
| Full page with sound effects | 90–130 | 40–70 min | about $7 |

Dialogue only, 26 pages, two models compared:

| Agent | Cost a page | Time a page |
|---|---|---|
| The strongest model available (Claude Fable 5.2) | $2.05 | 8.2 min |
| A cheaper GPT-class model (GPT-6.1 Sol) | $0.41 | 6.9 min |

One six-page chapter end to end, the first time a chapter was done as a chapter (four effects-heavy pages on the
strongest model, two lighter ones on the next):

| Step | Tool calls | Agent time | Estimated cost |
|---|---|---|---|
| Read pass (six pages, second reader on each) | 56 | 15 min | about $6.50 |
| Four effects-heavy pages | 97–145 each | 30–41 min each | about $10–11 each |
| Two lighter pages | 86–92 each | 14–19 min each | about $4 each |
| Consistency pass (style sheet, re-lettering, read-through) | 45 | 19 min | about $9 |
| Total | about 750 | about 3.3 h of agent time | about $66, $11 a page |

All 52 annotated effect pieces and all 68 dialogue blocks were found. The consistency pass is the lesson of that
chapter: with no style sheet from the start, six agents chose lettering faces six ways, a character was named
wrongly on one page and stutters were written two ways.

One hard page (17 effects, loose dialogue over art): the Opus-class model took 129 calls, 71 minutes and about $7
and the result was rejected (Japanese left, tiny text, collisions); the strongest model took 172 calls, 61 minutes
and about $17 plus one reviewed fix pass of 14 calls, and was accepted. For such pages quality outranks cost.

The long run's full pages are far cheaper than these because of what was learned in between: one restore per
page, free re-composites before any new image call, a shared glossary and style sheet, four pages per job, and a
GPT-class agent at high effort that turned out to do the work at a fraction of the token price.

## Quality

There has been **no complete human review** of the long run's output. Pages were sampled by eye throughout
(two or three pages an hour while it ran). Most sampled pages needed nothing. The defects below were all found
by sampling and are the reason the review loop exists.

| Defect | How often | What catches it now |
|---|---|---|
| A sound effect's English letters laid along the Japanese reading path, so it reads scrambled (STOMP as OTS / OMP) | 1 of 48 effects checked after it was found | `mt readback`: 1 true flag, 0 false on those 48 |
| Lettering squeezed or stretched to fit a narrow balloon | seen on sampled pages | squeezed type now has a floor: the typesetter narrows a line to 90% of its width at most (it used to go to 65%) and reports a line that needs more as not fitting, with how much to cut. Tried on drawn test pages only; the pages of the long run were set before the floor. Stretched lettering is still a brief rule with nothing automatic; `mt lint --page` also reports every block set under 90% of its width, from the typesetter's own report (tried on drawn test pages only) |
| The same sign or sound effect worded or set differently by agents working apart | 14 lines, 4 treatments and 3 effects over the 46 pages whose job files were still on disk when the audit ran | the series glossary, `rig/audit.py`, a review rule |
| Source lettering left behind, or art smeared where it was removed | seen; rate unknown | `mt check` flags a leftover, but on large pages it flagged 498 pages and the largest six looked at were all correctly restored art. It is a pointer, not a verdict. `mt check --interiors` lists ink left inside a balloon that the masks did not cover, such as furigana; it lists scan grain and small drawings too, and has been tried on drawn test pages only |
| Small hand-written asides redrawn badly by the image model | consistent | typeset them in the `hand` face instead |
| A second restore over a first, to tidy leftovers, turning art into grey ghosts | consistent when done | the one-restore rule; `restore` warns |

What the tools cannot judge at all: whether the translation is right, whether a joke survived, whether a
character's voice is consistent. A second reader from another model family finds missed lettering; it does not
find a mistranslation that reads well. `mt secondread --translation` (see [review.md](review.md)) was added after
the runs on this page to ask that reader a closed list of questions about each line. It has been tried on drawn
test pages only, so nothing here measures it.

## What moved quality and cost most

- Reasoning effort: low effort cut tool calls by a third to two thirds and lost nuance. Not worth it.
- Prompt wording for the image model moved effect quality more than the choice among seven image-model versions
  (28 saved edits replayed on each, 196 calls, scored blind by two model judges): overall scores 7.2–7.9 from one
  judge and 6.9–7.4 from the other, the judges disagreeing on the best. One version spelled all 28 correctly for
  both judges and became the default.
- Splitting translation from lettering across two agents was measured and decided against: the letterer needs to
  see what the translator saw.
- Group size: four pages per job shares the reading of the method documents across pages.

## What has not been measured

Other languages, colour-heavy pages at scale, double-page spreads, how the review loop performs on a full real
chapter, and the generic runner and scheduler in this repository on a real subscription run (they are the
private rig's logic rewritten and tested with stand-in agents).
