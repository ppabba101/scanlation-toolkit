# scanlation-toolkit

**Point your coding agent at a folder of untranslated manga or manhwa, and get back pages that read as if they were drawn in English.**

![Before and after: a drawn crash and a shout, in Japanese and in English](examples/give-my-regards-to-black-jack/english/effect.jpg)

The balloons, the signs and the drawn sound effects, with the art behind them put back.

## Try it

You need the right to translate your pages, and a coding agent such as Claude Code or Codex. Clone this repository, open
your agent in it and say:

> I have these images in `~/scans/my-series`. I want to scanlate this series.

That's all. The agent reads [AGENTS.md](AGENTS.md), looks at your pages, asks you a few questions and does one chapter
for you to judge before it goes on.

<details>
<summary><b>Rather set it up by hand?</b></summary>

```bash
git clone <this repository> && cd scanlation-toolkit
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[restore,dev]"            # numpy, opencv, pillow; torch for local art restoration; pytest
pytest -q                                  # a few minutes, nothing paid (one opt-in paid test is skipped)
python skills/manga-localize/tools/mt.py doctor
```

Then the [quickstart](docs/quickstart.md): the review page on made-up pages in two minutes, one real page with an agent,
a chapter with the runner.
</details>

## What it looks like

A fresh agent that had only this repository made these from two untouched pages, in about 35 minutes, setup included.
No person corrected them.

![A whole page, Japanese on the left and English on the right](examples/give-my-regards-to-black-jack/english/page-017.jpg)

| Balloons and a snore | Effects in the artist's own style |
|:---:|:---:|
| <img src="examples/give-my-regards-to-black-jack/english/balloons.jpg" alt="Two speech balloons and a drawn snore, before and after" width="520"> | <img src="examples/give-my-regards-to-black-jack/english/scrub.jpg" alt="Three drawn scrubbing sounds, before and after" width="280"> |

<sub>**Give My Regards to Black Jack** by **SHUHO SATO** (ブラックジャックによろしく, 佐藤秀峰), used under the publisher's
[free-use terms](https://densho810.com/free/). English lettering added. [Credit and terms](examples/give-my-regards-to-black-jack/CREDIT.md).</sub>

## What it does

- **Cleans the scans.** Sorts files into chapters, spots missing pages, takes out yellowing and dust, enlarges small scans.
- **Translates the whole chapter first.** Names, voices and running jokes are settled before a single page is lettered.
- **Letters like a letterer.** Text sits in the middle of its balloon at one steady size. Signs keep their slant and curve.
- **Handles sound effects your way.** Redraw them in English, or keep the originals with a small word beside each.
- **Checks its own work.** A second agent that didn't make the page compares it with the original and sends faults back.
- **Works through a series.** Many agents side by side, sharing one glossary and one style sheet.
- **Leaves the last word to you.** Click a line in the review page, type a better one, and it is set again while you watch.

It reads Japanese right to left, and colour webtoons in long strips.

## How it works

```mermaid
flowchart LR
    A[Your scans] --> B[Sort and clean]
    B --> C[Write the chapter<br>in English]
    C --> D[Letter the pages<br>many agents at once]
    D --> E{Fresh reader<br>compares with<br>the original}
    E -- fault found --> D
    E -- good --> F[You review]
    F --> G[Finished chapter]
```

There is no fixed pipeline deciding what a page contains. The agent looks at the page, picks a tool, looks at the result
and tries again, the way a person would. Two rules hold everywhere: no box is ever drawn behind text to make it fit, and
nothing a model says is trusted until it has been checked.

[How it works in full](docs/how-it-works.md)

## What it costs, and what still goes wrong

| | Per page | Time |
|---|---|---|
| Effects kept, small English word beside each | $2.00 to $3.00 at list price (Claude Opus 5.6), checks and repairs included | 16 to 30 minutes for a group of 4 to 6 pages |
| The older long brief, effects redrawn | about $0.90 at list price (a GPT-class model), image calls not included | about 32 minutes for 4 pages |

A Claude or ChatGPT subscription can carry the work instead ([gateway](docs/gateway.md), [scheduling](docs/scheduling.md)).

Be ready for this:

- **Black-and-white manga** is the best tested: a few thousand pages with these tools and methods.
- **Webtoons** went the whole way on first chapters or stretches of fifteen series. None has been carried over many chapters yet.
- Redrawn red effects can come out a little too bright, and pale outlined handwriting is still weak.
- The runner in this repository was tried on single chapters, not yet on a long run of its own.

All the measurements: [results](docs/results.md). Every mistake we met, with its cause and cure: [lessons](docs/lessons.md).

## Find your way round

| I want to… | Read |
|---|---|
| start | [quickstart](docs/quickstart.md), or let your agent read [AGENTS.md](AGENTS.md) |
| know how pages are made and checked | [how it works](docs/how-it-works.md), [one owner per page](docs/one-owner.md), [what an agent looks at](docs/views.md) |
| keep names, voices and story straight | [consistency](docs/consistency.md), [story context](docs/context.md) |
| give a series one look | [typography](docs/typography.md) |
| correct pages myself | [the review loop](docs/review.md) |
| run a whole series unattended | [operations](docs/operations.md), [scheduling](docs/scheduling.md), [computers and GPUs](docs/compute.md), [model access](docs/gateway.md) |
| read the result in a comic app | [library](docs/library.md) |
| see what was measured and what went wrong | [results](docs/results.md), [lessons](docs/lessons.md) |

The tools live in `skills/manga-localize/`: `tools/mt.py` (51 subcommands), the prompts, and 33 openly licensed font
families. `skills/scan-clean/` cleans scans, and `rig/` runs many agents.

## Rights and licence

**Only work on pages you have the right to use.** The toolkit fetches no comics, and the runner won't start until you
confirm that right. The few sample pages in `examples/` are free to share; [SOURCES.md](examples/SOURCES.md) says where each is from.

The code is [MIT](LICENSE). Fonts and downloaded models keep their own licences ([THIRD_PARTY.md](THIRD_PARTY.md)). One matters in
practice: the enlarging models used by `skills/scan-clean` are for non-commercial use only. No code from GPL projects is included.
