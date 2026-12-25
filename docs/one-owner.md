# One agent owns its pages

*The way of working that `[owner] on = true` in `run.toml` switches on. It is what `run.py init` sets up.*

There are two ways to have an agent letter a page. This toolkit ships both.

**The long brief** (`on = false`) is a step-by-step instruction of several thousand words: do this, check that, write this file. It works with weaker agents and with one page at a time. Its weakness showed on long runs. An agent that has gone through all the steps believes it is done, and what it noticed on the way ends up in its report instead of on the page.

**One owner** gives an agent a few pages and says: these are yours, here is what good looks like and why, here are the tools, decide. The brief is short. In exchange the pages count as done only when somebody else says so.

## The four steps

1. **The chapter is written first** (`rig/chapter.py`). Three agent jobs: write the English of the whole chapter with every page in view, edit it, and write down what only somebody who knows the ending knows. Every group gets its lines, with a note at each line that has to stay as it is. Why this matters: [consistency.md](consistency.md).
2. **An owner letters its pages** (`rig/owner.py`, `prompts/agent-brief-owner.md`). It sees the neighbouring pages small for context. Where there is a chapter script it begins with one command, `mt prep`: the page is read, the plain balloons are cleared, every line is put in its place and lettered once as a draft, and the agent spends its time on looking.
3. **A reader who did not make them looks** (`rig/eyes.py`, `prompts/agent-brief-fresh-reader.md`). It has the finished pages beside the original, enlarged in bands, two pages to a reader, and names places a buyer of the book would stumble on, each with a box and a size.
4. **The gate** (`rig/gate.py`) puts together what the reader named, what the measuring tools found and what the first agent admitted in its own report, and gives it to an agent that mends. Then the changed places are read again.

This ends in one of three ways. *Clean*: the last look found nothing. *Held*: a place was sent three times and is still named; it goes on your list as it is. *Broken*: the reader gave no answer or the mending failed; the pages from before are kept, and the group is never called clean.

## Why it is built this way

- **"If I can see the fault, why did the agent leave it?"** We read the transcripts to find out. The agents had seen most of these faults. They had not run out of room or time. They had weighed the trouble of another try, called the spot a compromise and moved on. A better instruction changed little. A second pair of eyes, and a spot that keeps coming back, did.
- **The mender is a new agent.** Going on with the one that made the pages means paying for its whole history at every small step, and it defends its work. A similar round of mending cost about $1.51 with a new agent and about $3.40 with the old one.
- **Two pages to a reader.** With four, one reading named what the next had passed over.
- **A reader is told what was named before and what was answered.** Without that it finds five new small things every time and no group ever ends. With it, a good reason closes the matter.
- **Measurements make the agent look; they do not decide.** `mt centring` names lines that may sit badly and works out a better place. By eye that place was better about half the time. So it goes to the agent as a picture (original, now, proposed) and the agent chooses.
- **Say early what will be objected to later.** Two thirds of what the readers sent back was text too near an outline. Since the tools mention tight lines while the page is being made, groups take 26 minutes instead of 32.
- **Errands before judgement.** Agents took the same first dozen steps on every group, one by one. As one command (`mt prep`), compared over 72 groups of real pages (18 with it), a group took about 4.5 minutes less (give or take 1.6) and about $0.19 less (give or take $0.15). The time is the sure part. The draft is handed over as a draft that nobody has looked at, and the brief says what it cannot know: who shouts, where a voice would pause, which text is not in a balloon.
- **Aims, not rules.** The brief says what a reader feels and why, with examples. Lists of forbidden things made worse pages.

## What it did for us

One black-and-white series, Claude Opus 5.6 at medium effort as owner, writer and mender, and the same model at low effort as reader. Costs count every call, at list price.

| | |
|---|---|
| Test before the long run | 40 pages nobody had tuned on, judged by eye: no fault a reader would notice |
| Five chapters since, script first | 245 pages, $2.00 to $3.00 a page, mean about $2.45 |
| Where the money goes | making 29%, mending 23%, fresh reader 21%, page checks 27% |
| Time for a group | 16 to 30 minutes for 4 to 6 pages |
| Places named a page over all rounds | 2.4 to 3.3; left open at the end 0 to 0.06 |

GPT-6.2 Sol at high effort did the same job acceptably. Judged blind on 12 pages, Opus was preferred on 8 and Sol on 4, mostly for its English. A smaller model (Sonnet 5.6) was slower and came out dearer a page than the large one ($2.77 against $2.20), which is worth checking before you choose the cheap model.

The runner in this repository is a clean rewrite of the private one these figures come from. It is tested with stand-in agents. **It has not done a long run of its own yet.**

## Going over finished chapters again

Your fiftieth chapter will be better than your first. You know the people by then, the tools have improved, and the early pages show it. They don't have to be made anew: the drawing is usually fine, and it was the slow part.

```bash
python rig/run.py revise RUN CHAPTER
python rig/run.py run RUN
```

The chapter's script is written if it has none. Remove `RUN/script/CHAPTER` first if you want a new one. Then an owner takes each group with another brief (`prompts/agent-brief-revise.md`): these pages are finished, go over them as an editor does for a new edition. It gets `compare.txt`, every line as it is printed beside the line of the script, with a note where the story hides something. It changes lines with `mt mend`, so what it does not name stays to the pixel. The reader and the gate follow as always. What the chapter's last read settled the first time stands beside each line in `compare.txt`, with its reason, and when the go-over is done the chapter is read as a story once more.

The pages as they were are kept in `RUN/before/`, and each group's `changes.json` lists what was changed and why. Read that list for the first chapter you do. A good one is short and gives reasons: a wrong meaning, a name that differs from page to page, a line nobody would say, a text too near the outline. If half of it says "more natural", the brief is not being followed.

What to expect, from one chapter of 20 pages (Claude Opus 5.6, list price): $1.57 a page with every check, and perhaps $1.30 without a reading that we had to repeat. Making pages costs about $2.45, so it is cheaper than starting again but not cheap: the checks and the mending cost more than twice the first pass over the pages. Of 186 lines, 110 were worded anew and 69 only set anew. The gain in room and size was plain on nearly every page. The new wording was mostly better and now and then only different, so if you like the English you have, say so in `series.md` and ask for lettering only.

It needs the cleaned pictures, which `[run] keep_for_review = true` keeps. Without them, `run.py requeue` makes the group anew.

## Settings

```toml
[owner]
on = true
chapter_script = true
script_command = ""      # the best translator you have; empty = [agent] command
reader_command = ""      # a lower effort was enough
mend_command = ""
rounds = 4
direction = "rtl"        # "ltr" for manhwa
language = "Japanese"    # "Korean", "Chinese": what the pages are written in
```

Every job is a folder with a `brief.txt` in which your command is started, so any agent that reads pictures and runs commands can do any of them, and different jobs can go to different agents. Five things to know:

- **More agents run than `workers` says.** While a group is being looked at, up to four short readers run in place of its agent. Start with few workers and watch the memory. `[run] max_agents` sets a limit for all of them together.
- **`group_pages`.** Groups of up to six pages took 15 to 20% less time a page than groups of four, and we found no fault worth mending on the 144 pages made that way. Beyond that we have not tried.
- **Chapters are cut evenly.** Nine pages at four a group become five and four, not four, four and one. A group of one page costs an agent's whole start-up, and that page has no neighbours to match.
- **`max_minutes` covers the whole way**, mending included.
- **The three parts work alone.** `run.py script RUN` only writes scripts. `python rig/eyes.py RUN GROUP` prints one reading. `python rig/gate.py RUN GROUP --dry` says what would be sent back.

## When to use the long brief instead

With an agent that loses the thread without steps, for single pages by hand, or when you cannot afford the second look. Then sample pages yourself: [review.md](review.md).
