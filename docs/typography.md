# One hand from many agents: consistent typography

*How a series gets its typefaces, and how they stay the same when many agents letter it at once. All examples are invented. `FONTS.md` says which face suits which lettering; this chapter says how everybody comes to pick the same one.*

Two agents letter pages 12 and 13. A woman is thinking, with no balloon round the words. One agent sets her thoughts slanted, because they are thoughts. The other sets them upright, because loose text is narration. Both followed the style sheet. The sheet had an entry for each, and her line fitted both.

That is how most mixed typography comes about. The agents are not careless and the faces are not wrong. The sheet leaves room for two answers. So the work is in the sheet, not in reminding agents to be consistent.

## What the faces are for

A reader should be able to tell speech from thought, a shout from a remark, and a letter from the person reading it, without noticing the type at all. The original already did this. The aim is to carry over the *differences* the original makes: **what is printed alike there looks alike here, and what the original sets apart stays apart.**

That one sentence settles most doubtful cases. A ghost's words, remembered later in the same plain type as the narration around them, stay in the narration face. Give them a bookish face because a ghost once said them, and they look like a letter being read aloud.

## 1. Look before you write the sheet

Take about ten pages from different parts of the book: talk, a quarrel, narration, a flashback, something uncanny. Put enlarged pieces of the original lettering side by side and answer:

- What does ordinary speech look like here?
- What does a **thought** look like? Look at balloons with a trail of small bubbles, and at loose text.
- What does narration look like, in boxes and without?
- Which voices got a typeface of their own? Spirits, a telephone, a machine, a document?
  Whoever writes the chapter's script lists such a voice with all its lines and one style, and every letterer is told. Without that, two of our agents lettered one caller in two faces, and each page looked right alone.
- What is written by hand?

Know the ordinary faces first. Some artists print every thought in a thinner type than speech. An agent that doesn't know this sees "a different typeface" and gives a plain thought the face meant for documents.

See a habit on three pages before you write it down as this artist's habit.

## 2. Write entries that cannot overlap

Each entry of `styles.json` has a `when`. Three things make it work.

**Describe what can be seen, not who speaks or what it means.** Balloon or none, box or none, trail of bubbles, which source typeface. "A spirit's words" is a guess about the story. "No balloon, over art, printed in another typeface than the narration" is something two agents will agree on.

**Say where the neighbour begins.** After writing an entry, find the one it could be confused with, and name the border in both.

**Give one example that went wrong.** One real mistake with its reason teaches more than three more adjectives.

| Leaves room for two answers | Leaves one |
|---|---|
| thought: "inner voice, cloud balloon, or loose text that is somebody's thoughts" | thought: "inside a balloon of its own, a cloud or one with a trail of bubbles. With no balloon it is `narration-loose`, whoever thinks it" |
| spirit-voice: "words of a spirit or a dead person" | spirit-voice: "no balloon, and the original gives it a typeface of its own. In the narration's type it is `narration-loose`" |
| document: "serif type that is not speech" | document: "a page, letter or book being read, printed in another typeface than the narration. This artist's thinner type for thoughts is not that" |

**Test the sheet before the run.** Take ten awkward pieces of lettering from the book and write down which face each should get. Then ask three agents, separately, to pick an entry for each from the sheet alone. Where they differ, two entries overlap. Where they agree with each other but not with you, an entry says something you did not mean. Agreement by itself proves nothing: with our first sheet, four agents agreed with one another on all ten pieces and were wrong on nearly all of them. `mt styletest styles.json pieces.json` does this: it cuts the pieces out, asks several times, and prints where the answers split and where they differ from yours. It takes seconds. Repeat it on pieces that you did not use while correcting the sheet.

End the sheet with the tie-break: *if two entries still seem to fit, put the line beside the narration on the same page, enlarged. Printed alike, set alike.*

## 3. Decide recurring voices once, for the whole series

Groups lettered side by side can't see each other. In one the river spirits speak in serif, in the next in heavy italics. The face of a voice that returns belongs beside that character in the glossary, decided once. Two things to know when choosing:

- For long speeches take the lighter face. A heavy one looks right on three words and crowds a balloon with twenty.
- Small sounds that the source set in a font get a style of their own, `effect-typed`, also in a series whose drawn effects are replaced: decide it here, once, with its face, weight and case. Left out of the sheet, every group invents its own hand for them.
- The name of an attack or a spell, written large across the art, is lettering made by hand as often as not: strokes that swell and taper, a slant, a fade. Its colours are easy to write down and its strokes are easy to miss. One such title kept its gold and its glow exactly and still looked like a label, because the sheet gave it the plain face for signs. Put the face beside the original, enlarged, and ask whether the same hand could have written both. If no face has that stroke, have it drawn like an effect (a name of a few words is short enough; read its spelling afterwards) and save the picture with `mt look save`, so that the next time it is drawn in the same hand.
- One plain look for notes beside drawn sound effects, on every page. They are annotations. If each is styled to match its effect, they compete with the art and never match one another.

**Lettering that comes back with a look of its own.** The text of a status window, a chat, a letter being read, the chime that belongs to the window: a glow, a gradient or a brush that somebody has to work out. Left to themselves, ten agents work it out ten times, and the sheet written before the run cannot hold it, because nobody had seen it yet. So looks are shared while the work is going on:

- `mt look --out looks.png` lists what the series has, each with a picture, also what somebody saved a minute ago. `mt prep` shows the list at the start of each group.
- `mt look save NAME --job job.json --region b2 --page final.png --when "what one sees"` takes a region that has come out right, puts its settings under a name and cuts its picture. All groups have it from that moment, and all later chapters.
- A second look that a reader could not tell from the first is refused, with the name of the one to use.
- A drawn effect is saved as a picture (`--box`), and `mt edit … --look NAME` sends that picture along, so that the next one is drawn in the same hand.
- `mt letter` says when a region has a look of its own without a name.

Text with a wording to keep is always set in type. An image model draws it a little differently every time, and no picture sent along changes that for whole sentences.

## 4. Size belongs to typography too

- One size for ordinary speech on a page. A balloon with more words gets shorter wording or better breaks before it gets smaller type.
- The two halves of a joined balloon share one size, unless the original clearly differs.
- Narration is not larger than speech unless the original's is.
- The size has to match across the chapter as well. In a test, one agent thought the tool's size too large and set its pages at 26 px; the next kept to the tool's 34. Each page was good alone, and side by side they looked like two books. The runner now tells every group what size the finished pages have, and those lettered at the same time to stay near the size the tool chooses. Lettering by hand or with your own script, write the size down after the first few pages.
- Limit how far type may be narrowed (we stop at 90% of its width). Past that it looks like another font.
- Room around the text counts for more than size. When it is tight, go 5 to 10% smaller rather than touch the outline.

**Punctuation.** `mt letter` writes quotation marks as curly ones and trailing dots as three, however the line was typed, so that many agents make one
page style. A balloon that holds only dots keeps the number it was given: there the artist's count is the length of the silence.

## 5. Changing the sheet during a run

Sooner or later an entry turns out wrong. If you only correct the pages, the next agent makes the mistake again.

1. Correct the entry, and its neighbour if the border was unclear. Add the example.
2. Ask whether the new wording invites a *different* mistake. Ours did: "a typeface of its own" was clearer about ghosts, and now caught every thought. Try it on the awkward pieces from section 2 again.
3. Count how many finished lines are set the wrong way, before deciding whether to go back. Sometimes it is one.
4. Note from which group on the new sheet applies. Groups already under way still have the old one.

This differs from an agent lettering a page: it should add a missing style or report a wrong one, and leave existing entries alone, because other pages are being set in them at that moment.

## 6. Check the chapter, cheaply

- **Count.** `mt stylecheck <chapter>` shows a page that uses a style far more or less than its neighbours.
- **Look at the rare ones.** Mistakes gather in the styles used least. Put every line set in an unusual face beside its original on one sheet. A chapter has a handful, so it takes a minute.
- **Look at the common ones by kind.** All loose thoughts of a chapter in one row: do they look like one person's?

Each difference has one of two answers. Either the original differs there too, and it stays, or it does not, and then both the page and the sheet need correcting.

## What we saw

One long black-and-white series, 32 finished chapters, about 22,000 set texts.

- Two models lettered the same page and differed on two lines. Neither had ignored the sheet. Three of its entries overlapped.
- The overlap had also split one model's own work: loose thoughts were upright in most groups and slanted in a few.
- 122 texts stood in one of the two serif styles. We listed them all and compared the doubtful ones with the original: one was wrong, a thought in thinner type.
- Of 238 pages with quoted lines, 10 used more than one style for them. We have not compared those with the original.
- The sheet test, four agents on ten pieces, against answers written down beforehand: the first sheet led to the expected entry on 0 pieces of 10, the corrected one on 7. On the other three we looked again and sided with the agents: two were loose lines in a flashback panel, which we had taken for caption boxes, and one was handwriting on white, not on tone. That second look came after seeing their answers, so 7 is the fair figure. One of the ten pages was named in the corrected sheet as an example. On finished pages the first sheet did far better than this test suggests, because there an agent sees the whole page and what its neighbours look like.
