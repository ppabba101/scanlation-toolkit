# scanlation-toolkit

Tools, briefs and a runner with which LLM coding agents translate and re-letter Japanese comic pages into
English, and a review loop for the human who signs the pages off.

It is not a one-click translator. A coding agent (Codex, Claude Code, Gemini's Antigravity CLI, pi, or any agent
that can read a brief and run shell commands) does a page the way a letterer would: reads it, lists every piece
of lettering, masks it, erases it, typesets the English, redraws the sound effects, and checks its own work with
tools that measure instead of guessing. You then review the result and send corrections back cheaply.

**You must have the right to work on the pages you feed it.** Nothing in this repository fetches, includes or
distributes manga, and the chapter runner will not start until you confirm that right in its settings.

## Why it is built this way

The usual design for this job is a pipeline: detect text, OCR it, translate it, inpaint, render, each stage a
fixed program handing structured data to the next, with a model called at set points. This project is the
opposite, on purpose.

- **A small toolkit, not a pipeline.** Each tool does one plain thing to a picture (crop, mask, erase, typeset,
  compare) and writes an image you can look at. There is no hidden state between them and nothing decides for
  the agent what a page contains.
- **Run in a harness the model already knows.** Coding agents are trained to read a document, run shell
  commands, look at the result and try again. That is exactly how a page gets lettered, so the method is a
  document (`SKILL.md`) and the interface is the command line. Nothing has to be taught about a framework.
- **Judgement stays with the model, measuring stays with the tools.** A page that breaks the pattern (a shout
  drawn across two panels, lettering on a curved sign) is handled the way a person would handle it: look closer,
  pick another tool. A pipeline has to have foreseen it.
- **It parallelises by starting more agents.** Jobs are independent folders. Twenty agents on a chapter is the
  same setup as one, and consistency comes from shared files (a glossary, a style sheet) instead of shared code.
- **It is easy to change.** Most changes to how pages are done are edits to a brief or a rule in the method, not
  to code. A series with odd needs gets its own rules file.

The use this was shaped by is working through long runs of older series that never had an English release:
thousands of pages, done unattended, where the cost of a page and the ability to keep many agents busy matter
more than shaving seconds off one page. This is the author's view of the trade, not a benchmark: the price is
that an agent spends minutes of model time per page (figures in [docs/results.md](docs/results.md)), and that
quality depends on the agent you give it.

## What is in here

| Path | What it is |
|---|---|
| `skills/manga-localize/` | The method (`SKILL.md`, `BUBBLES.md`, `FONTS.md`, `CHAPTER.md`, `SERIES.md`), the agent briefs (`prompts/`), 29 openly licensed font families, and the page tools: `tools/mt.py` (31 subcommands), plus `pack.py` for archives |
| `skills/manga-localize/tools/review.py` | Human review: notes on regions, free re-typesetting, agent fixes, accept, undo, a proofreading sheet, a random sample of pages to read in full |
| `skills/scan-clean/` | Cleaning and upscaling raw scans before lettering |
| `rig/` | The chapter runner (`run.py`) with its token ledger, status page and watchdog, an optional scheduler for subscription allowances (`schedule.py`), agent wrappers |
| `docs/` | [quickstart.md](docs/quickstart.md); [review.md](docs/review.md), the review loop; [views.md](docs/views.md), what an agent looks at and how large it is; [context.md](docs/context.md), story context for agents that work apart; [operations.md](docs/operations.md), leaving a run unattended; [library.md](docs/library.md), archives a reader app can use; [compute.md](docs/compute.md); [gateway.md](docs/gateway.md); [scheduling.md](docs/scheduling.md); [results.md](docs/results.md), what was measured |
| `tests/` | The test suite (no model, no paid call), one opt-in paid smoke test, and the release gate |

## How a page is done

1. **Read.** The agent looks at the page at several scales and writes `inventory.json`: every balloon, caption,
   sign and drawn sound effect, with its box, the Japanese and the English.
2. **Mask and erase.** Lettering inside a balloon is filled with the balloon's own white. Lettering over art is
   masked and the art behind it restored by an inpainting network (LaMa), on this machine or a GPU you point it at.
3. **Typeset.** `mt letter` sets the English from `job.json` deterministically: balloon-shaped line breaking, one
   size per kind of lettering, fonts by role. No model is involved, so a change of wording later costs nothing.
4. **Sound effects.** A drawn effect is redrawn by an image-editing model on a crop; only the new strokes are
   composited back, so the art around it cannot change.
5. **Check.** Pixel diff limited to the masks, leftover-lettering and lost-art measures, a second reader from
   another model family, a read-back of every English effect letter by letter.
6. **Review.** A person looks. `review.py serve` shows each page; click a region, type the line you want, and it
   is re-set while you watch. What needs an agent is staged with a short brief and comes back as a candidate.

Two rules hold everywhere: **no box, plate or panel is ever drawn behind lettering to make it fit**, and **a
model's output is evidence, not truth**: every paid call leaves a receipt and is checked afterwards.

Around those steps. Each of these was tried on drawn test pages or with stand-in agents only, unless its own
document says otherwise:

- **Views sized for a model.** Every picture a tool writes for looking at is fitted to a stated budget and prints
  its scale. `mt tiles` puts every region on numbered sheets, source beside result; `mt crop --rotate` shows
  slanted lettering level; `mt probe` says what is at a point before a mask is grown from it.
  [docs/views.md](docs/views.md)
- **Checks that need no model.** `mt lint` names faults in the English and in the set lettering, `mt check
  --interiors` lists ink left inside a balloon that is not the new lettering, and `mt capacity` says how much
  English each balloon holds before the wording is settled.
- **A second model on the translation.** `mt secondread --translation` shows a model from another family the
  page with each line's Japanese and English; what it reports is a question for the reviewer, never a change.
  [docs/review.md](docs/review.md)
- **Story context for agents that work apart.** A carry-in for each chapter, a cast sheet in the glossary, and
  for each line who speaks, to whom and about whom, with `unclear` going to the reviewer as a question.
  [docs/context.md](docs/context.md)
- **Runs left unattended.** What each group's agent used in tokens, and in money at prices you supply; a status
  page; the time and budget printed to the agent after every tool command; a notice or a stop for an agent that
  has written nothing. [docs/operations.md](docs/operations.md)
- **A library a reader app can use.** Chapters packed into a series folder with metadata, a record of how the
  pages were made, a check of each archive against the finished pages, and a random sample of pages for a person
  to read in full. [docs/library.md](docs/library.md)
- **Typesetting.** Pair kerning read from the font file, the right capital I for all-capitals lettering, type
  never narrowed below 90% of its width, a joined balloon cut where its lobes meet, and a name that would be
  undersized broken once at a syllable.

## Start

```bash
git clone <this repository> && cd scanlation-toolkit
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[restore,dev]"            # numpy, opencv, pillow; torch for local art restoration; pytest
pytest -q                                  # a few minutes, nothing paid (one opt-in paid test is skipped)
python skills/manga-localize/tools/mt.py doctor
```

Then [docs/quickstart.md](docs/quickstart.md): the review loop on made-up pages in two minutes, one real page
with an agent, a chapter with the runner.

## What it costs and how good it is

Measured on one long run (2,094 pages of one series, dialogue and sound effects, four pages per agent job): a
median of 32 minutes per four-page job and about $0.90 a page in agent tokens at list price on a GPT-class model
at high effort, image-model calls not included. Dialogue-only pages are several times cheaper. Sampled pages are
mostly clean; the defects that get through, and what catches them, are listed in [docs/results.md](docs/results.md).
Read it before you plan a series.

## Compute

Everything but art restoration and the model calls is plain Python on a laptop. Restoration runs locally (CPU or
GPU, about 200 MB of model), on any GPU box with `tools/restore_server.py`, or as a Modal app; see
[docs/compute.md](docs/compute.md). Model calls go to one OpenAI-compatible endpoint of your choice; a gateway
that serves your subscriptions is described in [docs/gateway.md](docs/gateway.md).

## Licence

MIT (`LICENSE`). Fonts and downloaded models keep their own licences: `THIRD_PARTY.md`. One of them matters in
practice: the upscaling models that `skills/scan-clean` downloads are CC BY-NC 4.0, so that one feature is for
non-commercial use. No code from GPL projects is included.

## Status

A first release. The page tools and the method were used on a few thousand pages; the generic runner, the
scheduler and the review loop in this repository are rewrites of a private rig, covered by tests with stand-in
agents and drawn pages, and have not yet carried a real run of their own. [docs/results.md](docs/results.md) says
what was measured and what was not.
