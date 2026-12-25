# Quickstart

## 0. Install and check

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[restore,dev]"
pytest -q
python skills/manga-localize/tools/mt.py doctor
```

`mt doctor` makes no paid call. It lists what is missing: packages, the model endpoint, where art restoration
will run, and which agent command-line tools it found. A model on the endpoint's list may still refuse pictures or be out of
allowance, so before the first page run `mt doctor --try` once: it shows the reader one small picture and says whether it was read.

To prove the endpoint end to end before a run, there is one test that is off unless you ask for it. It draws a
made-up panel with a Japanese sound effect, asks the image model to re-letter it once, and checks that the call
was logged once, the reply was saved with a receipt, and nothing outside the crop it sent changed:

```bash
MT_PAID_SMOKE=1 MT_PAID_SMOKE_KEEP=smoke-out pytest -q -s tests/test_paid_smoke.py   # ONE paid image edit
```

Then look at `smoke-out/final.png`: the test checks the plumbing, your eyes check the word.

## 1. The review loop, with no manga and no model (two minutes)

```bash
python examples/demo_pages.py review-demo
python skills/manga-localize/tools/review.py serve review-demo/run
```

Three drawn pages open in the browser. Click a balloon, type a new line, press Ctrl/Cmd+Enter: the typesetter
re-sets that balloon and shows before and after. `y` accepts, `n` rejects, `a` approves the page. Click the small
"BOOM" and describe a problem: that note is one for an agent (see [review.md](review.md)).

## 2. One real page, with an agent

You need a page you have the right to work on, an agent CLI, and, for sound effects, a model endpoint. Two
public-domain pages from a 1926 Japanese children's comic are in `examples/sho-chan-1926/` (balloons and captions
in katakana, colour, no sound effects: a fair first test of dialogue mode, not of effects). Two pages of modern
manga with shouts and hand-drawn sound effects over art are in `examples/give-my-regards-to-black-jack/`
(*Give My Regards to Black Jack*, SHUHO SATO; read `CREDIT.md` there before reusing them).

```bash
mkdir -p work/p001 && python -c "from PIL import Image; Image.open('examples/sho-chan-1926/022.jpg').save('work/p001/source.png')"
# or your own page: cp /path/to/your/page.png work/p001/source.png
cat > .env <<'ENV'
MT_IMAGE_BASE_URL=https://api.openai.com/v1      # or your gateway: docs/gateway.md
MT_IMAGE_API_KEY=sk-...
ENV
```

Give your agent this task (the path form depends on the agent; this is the whole instruction):

> Read `skills/manga-localize/SKILL.md` in full. Then follow `skills/manga-localize/prompts/agent-brief-full-page.md`
> for the page folder `work/p001`. The tool is `python skills/manga-localize/tools/mt.py`.

For dialogue only (no image model, far cheaper) use `prompts/agent-brief-bubbles.md` and `BUBBLES.md`.
The agent leaves `final.png`, `job.json`, `inventory.json` and its masks in the page folder. Review it:

```bash
python skills/manga-localize/tools/review.py index work/run work/p001
python skills/manga-localize/tools/review.py serve work/run
```

Expect a full page with several sound effects to take a strong model 30 to 70 minutes and dozens of tool calls
the first time. That is the method working, not a hang. See [results.md](results.md).

To see how much English each balloon of that page holds, once the agent has made the balloon masks:

```bash
python skills/manga-localize/tools/mt.py capacity work/p001/source.png --job work/p001/job.json --words 12,20
```

It prints, per balloon, the characters, words and lines that set at the balloon's size and the size a longer
line would come down to, and writes `capacity.json` beside the job. The agents use it to choose between two
wordings. The count is rough (in a narrow balloon one long word decides), it has been tried on drawn test pages
only, and it is not a limit to cut a line down to: a line that has to be longer is set smaller.

Where a sound effect or a sign could not be replaced (the image-model edit failed twice, or the sign is too
ornate to recreate), the agent may leave the Japanese as drawn and set small English beside it: a region with
`"mode": "gloss"` in `job.json`. It is a fallback and never the first choice. Only the letters and a thin outline
are drawn; nothing is erased and no box or plate is ever put behind them. Every use is marked
`"subtitled": true` on its region in `final.png.letter.json`, with the reason and the share of the ground under the text that is
line or tone, so you can find and look at each one. The chapter runner puts each one to the reviewer as a question
("left as drawn with an English gloss beside it"), never as a failure, and louder where the gloss lies on the Japanese,
leaves its panel or sits on art. The tool picks the nearest clear ground from that one
figure; it cannot see a face. Tried on drawn test pages only.

## 3. A chapter or a series, with the runner

The runner wants one folder a chapter, with file names in reading order. From a folder of raw images or archives:

```bash
python rig/intake.py look /path/to/raw --out work/intake   # a report, numbered thumbnails, and plan.json
$EDITOR work/intake/plan.json                              # where chapters begin, what to leave out, double pages to split
python rig/intake.py sort work/intake /path/to/chapters    # copies; the originals are not changed
```

The pieces of a long vertical strip (manhwa, webtoons) are joined and cut again in the empty bands between panels.
A strip in short slices has the shape of ordinary pages; it is recognised by the drawing that goes on from one image to
the next. Look at the sheet of cuts before you go on: the tool
sees empty bands, not sentences, and it can put a caption on another page than its picture. `sort --at` sets the cuts by hand.
Set `direction = "ltr"` and `language = "Korean"` under `[owner]`. Then:

```bash
python rig/run.py init runs/my-series --pages /path/to/chapters
$EDITOR runs/my-series/run.toml            # confirm your right to the pages; the agent command; how many agents
$EDITOR runs/my-series/series.md           # this series' own rules: names, honorifics, tone
python rig/run.py script runs/my-series    # optional: write the chapters' English now and read it first; `run` does it anyway
python rig/run.py run runs/my-series       # safe to stop and start again
python rig/run.py status runs/my-series    # or open runs/my-series/status.html, which the runner keeps up to date
python skills/manga-localize/tools/review.py serve runs/my-series
```

A new run is set up for [one agent owning its pages](one-owner.md): the chapter is written first, and a reader who
did not make the pages looks at them before they are filed. Set `[owner] on = false` for the long brief without that
look. There, `run.py skim` writes a short background note for each chapter ([context.md](context.md)). `[series] mode`
says what happens to drawn sound effects: `"full"` replaces them, `"notes"` keeps them and sets a small English word
beside each, `"dialogue"` leaves them alone.

**With a Claude Code login and nothing else**, these lines are enough. The drawn effects stay, and nothing is billed
beyond the plan:

```toml
# run.toml
[agent]
command = "sh /path/to/scanlation-toolkit/rig/agents/claude-agent.sh"
[owner]
reader_command = "CLAUDE_EFFORT=low sh /path/to/scanlation-toolkit/rig/agents/claude-agent.sh"
[series]
mode = "notes"
[run]
max_agents = 4            # all agents together: a laptop with 18 GB ran 14 with little else open
```

```bash
# .env in the same folder
MT_READ_MODEL=claude:claude-opus-5-6:low
```

Start with `workers = 1`, one short chapter (`only = ["ch-001"]`) and a `max_paid_calls` you are comfortable
with: that cap stops new groups once the run's agents have made that many image-model and reader calls. It does
not cap what the agents themselves cost: `run.py cost` shows the tokens they used, and `max_usd` caps them,
by what Claude Code reports or by prices you supply ([operations.md](operations.md)). Look at every page of it before starting more: the first chapter
is where you find what `series.md` and the glossary need to say. Tested agent command lines are in
[`rig/agent-commands.md`](../rig/agent-commands.md).

What the runner does and does not do:

- It cuts chapters into groups of `group_pages`, keeps `workers` agents busy, files finished pages under `out/`,
  merges each agent's glossary proposals, and lists pages for review.
- It stops starting groups on a `PAUSE` file, low disk, the paid-call cap, your own `[stop]` command, or five jobs
  in a row that end at once with nothing (a broken command, an expired login). It never retries a failed group
  by itself: `run.py requeue GROUP` (the last attempt's files are set aside under `groups/.old/`, not deleted).
- `run.py revise RUN CHAPTER` goes over a finished chapter once more: the drawing stays, weak lines and badly placed text are
  changed, and the old pages are kept ([one-owner.md](one-owner.md)).
- It will not start until `rights_confirmed = true` in `run.toml`. Agents run your command unattended with
  whatever permissions you gave their CLI: run it in a folder, user account or container you are content for an
  agent to have.
- With `[pack] preset` set it packs each finished chapter into a reader archive, labelled as machine translation
  with how far a person's review has gone, and checks the archive against the finished pages:
  [library.md](library.md).
- It keeps each page's cleaned plate, raw image replies and a PNG copy of its source until you approve the page
  (`review.py prune` drops them), so most corrections cost nothing. Budget roughly 5 MB a page for the plate and
  the replies, and the size of the page again for the source copy; the figures are estimates.

## 4. Scans first?

Raw scans with grain, yellowing or low resolution letter badly. `skills/scan-clean/SKILL.md` describes the
cleaning pass. Judge a few pages by eye before cleaning a whole set: clean sources need nothing.
