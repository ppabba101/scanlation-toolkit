# Start here if you are an agent

Somebody has cloned this repository, pointed you at a folder of comic pages and said something like *"I have these images, I want to scanlate this series."* This page takes you from there to finished chapters. Each stage names the document with the detail. Read that one when you get to it, not all of them now.

## What good looks like

- The page reads as if it had been drawn in English. Text sits in the middle of its balloon with room on every side, and nothing the artist drew is missing.
- The English says what the original says, the way that person would say it. What the original keeps from the reader, the English keeps too.
- A name, a remembered line, a voice and a typeface are the same on page 5 and page 150.
- If you can see a fault, so can the reader. Mend it, or say plainly that it is still there and why.

Two limits are firm. No box or plate is drawn behind text to make it fit. And only work on pages the person has the right to use; ask if you don't know. The rest is guidance with its reasons. Where a page doesn't fit it, keep to the reason and use your judgement.

## Before you start: look, then ask

Look at the folder first. Count the files, open about ten from different places, and find out what you can for yourself: language, colour or black and white, single pages, double pages or long strips, how good the scans are, whether numbers are missing. Then ask only what the pictures can't tell you:

1. Do you have the right to work on these pages?
2. Which series is it, and are there earlier volumes or an existing translation to stay consistent with?
3. Sound effects: replace the drawn ones with English, or leave them and put a small word beside each? The second is much cheaper and keeps the art.
4. What may it use: which subscription or API account, how much of it, and how much of this computer? A Claude Code login alone is enough if the drawn effects stay (`docs/gateway.md`); replacing them needs an image model.

Say one thing yourself, because people assume otherwise: the page pictures go to the company whose model reads them (Anthropic for a Claude login, OpenAI for a ChatGPT one). If effects are replaced, crops of them go to the image model's company too. Cleaning, erasing and typesetting run on this computer, and so does art restoration unless you set up a rented GPU for it.

Say what you found and what you will do first. Then do one chapter before you promise anything about the whole series.

## The way from raw images to finished chapters

| Stage | What you do | Detail |
|---|---|---|
| 1 Sort | `python rig/intake.py look RAW --out WORK` says what is there: order, gaps, duplicates, double pages, strips, whether the scans need cleaning. Look at its sheets, mark the chapters in `plan.json`, then `intake.py sort`. The originals are never changed | `python rig/intake.py --help` |
| 2 Clean | Only if the scans need it: yellowed paper, grey blacks, noise, tilt, low resolution. Try three pages and look, then do the rest | `skills/scan-clean/SKILL.md` |
| 3 Know the series | Who is who, how each person talks, names and how they are read. Look up what the story refers to (a film, a custom, a dialect) instead of guessing. Keep the glossary small | `docs/consistency.md`, `docs/context.md` |
| 4 Settle the look | How this artist prints speech, thoughts, narration and shouts, and the style sheet that follows from it | `docs/typography.md` |
| 5 Set up the run | `python rig/run.py init RUN --pages CHAPTERS`, then fill in `RUN/run.toml` and `RUN/series.md` from the answers above. Stages 6 to 8 then happen by themselves with `run.py run RUN` | `docs/quickstart.md`, section 3 |
| 6 Write the chapter | The whole chapter's English in one go, with all pages in view, before any page is lettered. Note what the story hides until when | `docs/consistency.md`, sections 1 and 2 |
| 7 Letter | Erase, restore the art, set the text, deal with the effects. One agent owns a small group of pages from start to finish | `skills/manga-localize/SKILL.md`, `BUBBLES.md`, `FONTS.md` |
| 8 Check | A reader who did not make the pages looks at them beside the originals, and what they name is mended. Then the chapter is read once as a story; what no line can carry goes on a page of notes after it | `docs/one-owner.md`, `docs/review.md`; `docs/consistency.md`, sections 5 and 6 |
| 9 First chapter: stop | Look at every page with the person. Sort what is wrong by cause, correct the cause, try again on *other* pages | `docs/lessons.md` |
| 10 Run | Many agents at once, unattended, inside the limits from question 4 | `docs/operations.md`, `docs/scheduling.md` |
| 11 Pack | Archives a reader app opens | `docs/library.md` |
| Later | Early chapters look weaker than the newest? `python rig/run.py revise RUN CHAPTER` goes over finished pages and leaves the drawing alone | `docs/one-owner.md` |

One page to try things out needs only stages 2 and 7. `python skills/manga-localize/tools/mt.py doctor` says what is missing on this machine, and with `--try` it also shows the page reader one small picture (one small call); run it before the first page.

## When something goes wrong

Don't only mend the page. Ask why an agent as capable as you left the fault: did it not see it, not know it, or have no way to mend it? Those need a better picture, a better brief or a better tool. `docs/lessons.md` has the faults we met, with their causes. Add yours.
