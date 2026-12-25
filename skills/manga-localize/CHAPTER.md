# A chapter — how to run it

SKILL.md is how to do one page. This is how to do twenty and keep them consistent. Any
harness that can run agents in parallel and show them images will do. The chapter
runner in `rig/` (`docs/quickstart.md`) automates step 2 below: it hands pages out in
groups, gives every group the same glossary and style sheet, and files the results;
with it, each page agent does its own reading.

## Pick the mode and the model per page

| Page | Mode | Brief |
|---|---|---|
| Dialogue only, or a few small effects | BUBBLES.md, chapter mode | `prompts/agent-brief-bubbles.md` |
| Effects that matter (large, many, over art) | the full procedure | `prompts/agent-brief-full-page.md` |

**Model.** Full pages go to the strongest model you have, at high reasoning effort:
pages done on weaker models or at low effort carried most of the faults a reviewer
finds (a white patch over art, a line moved from its place, leftover marks, a damaged
outline, Japanese left), and low effort lost nuance in the translation. Do not save
money there. For dialogue-only pages a cheaper model is acceptable. Costs and times:
`docs/results.md`.

## Order

1. **Read pass, one agent, whole chapter** (`prompts/agent-brief-chapter-read.md`).
   Every page viewed, every balloon and effect read. Output: `styles.json` (each kind
   of lettering in the chapter and how it is set; FONTS.md), new names and terms for
   the glossary, a page list with the mode for each page, and each page's
   `inventory.json`, which the page agents start from instead of reading from nothing.
   Nothing is lettered yet. On pages of a public research dataset with annotated
   lettering, a read pass found every annotated piece and read most dialogue exactly;
   its readings of EFFECTS were right less often, so the page agent's own eye still
   decides what an effect says.
2. **Page agents in parallel**, as many as the image endpoint, the restore backend and
   this machine's memory carry (`docs/compute.md`). Each gets its page folder, the
   glossary (use it exactly; new entries go to `proposals.json`, never into the
   glossary itself) and its brief. Dialogue pages can be batched four to an agent.
3. **Review, by a different reader.** Each finished page beside its source: every region
   on `mt tiles` sheets, then crops at 3-4x of effects, small type and anything doubtful,
   and the whole page for layout (`docs/views.md`). What pages most often fail for, in order:
   - Japanese left: a second part of a split effect, a shape filed as art, a sign
   - effects heavier, rounder, smaller or with a different fill than the source
   - dialogue set small, or off-centre in its balloon
   - mush where art was restored; ghosts of erased text
   - text touching an effect; repeats that do not match

   A person reviews with `tools/review.py` (`docs/review.md`): notes on regions, free
   re-typesetting, agent fixes checked against the note's box.
4. **Fix pass.** Corrections go back with coordinates, not adjectives. New wording,
   size or style in typeset lettering needs no agent (`letter --only`). For the rest,
   send the page back to the agent that made it if it still has the context, or stage
   a fix job (`prompts/agent-brief-fix.md`). One round is usually enough: about ten
   tool calls where one or two things are wrong. If a rule or tool changed since the
   agent read the skill, name the section to re-read.
5. **Read-through.** All pages in order: names, terms and voices consistent; and
   `mt stylecheck <chapter folder>` for the lettering: every region has a style from
   `styles.json`, no page uses a style far more than its neighbours, no font is given by
   file name. Fix by changing a region's `"style"` and re-running `letter` (the effects
   are not touched). `rig/audit.py` lists renderings that differ across a run's pages.

Write `styles.json` in the read pass and run step 5 every time. Without a style sheet
from the start, agents working apart choose faces each their own way (one page two
thirds heavy against a median of a quarter), and a read-through finds a character named
two ways, stutters written two ways and a register that drifted.

## What the tools check and what they cannot

- `diff --allow`: nothing changed outside the declared masks. Trustworthy.
- `sfxstyle`: size, fill, stroke weight, tapered or even, colour, against the source. Run it on
  every effect.
- `letter`: flags TOO SMALL, OFF-CENTRE and NOT LETTERED. Fix by rewording or
  hyphenating, not by accepting.
- `check`: old lettering left, art whited out. Noisy on hard pages; read its blob list
  rather than its verdict.
- `secondread`: a different model family lists the page's lettering; pieces missing
  from the inventory are printed. The one check aimed at the reading.
- `readback`: whether a finished English effect reads in English order.
- Nothing checks the translation. A second reader finds missed lettering; it does not
  find a mistranslation that reads well.

## Image model

`MT_IMAGE_MODEL` names it (`mt doctor` shows what will be used). Seven image-editing
models compared blind on the same saved edits did not separate; how the prompt
describes the lettering moved quality far more. See SKILL.md, "Describe how the
lettering is BUILT".
