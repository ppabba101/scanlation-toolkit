# Brief: read the English of lettered pages against the Japanese

Give this to a DIFFERENT agent from the one that lettered the pages. It changes no images and
calls no model tool. The operator of this run is responsible for having the right to work on
these pages; the job runs unattended, so put doubts in your report instead of asking.

Pages: `<PAGE_FOLDERS>` — each has `source.png` (the page before lettering), `final.png`, and `job.json`
(every lettered region: `ja`, `text`, and where it sits). Glossary: `<CHAPTER_FOLDER>/glossary.json`.

For every region with English, look at the Japanese on `source.png` (crop it; do not trust `ja` alone) and
judge the English. Report a region only if one of these is true:
- it is not grammatical English (a dropped verb, a broken sentence) and the speaker was fluent in the Japanese.
  Broken English is right ONLY where the Japanese itself is broken or foreign-accented;
- it says something the Japanese does not say, or leaves out something a reader needs;
- a name or term differs from the glossary, or the same name is spelt two ways on these pages;
- the register is wrong for the speaker (a child lettered like a lawyer).
Do not report taste. A line that is correct and natural is not improved by being reworded.

Write `<CHAPTER_FOLDER>/review.json`: a list of {"page", "id", "problem", "suggested"} with `suggested` a
complete replacement line that fits the same balloon. An empty list means the pages passed.
Report in under 80 words: regions read, regions flagged, and anything you could not read. A person
can file each entry as a note for the review tool (`review.py note RUN PAGE ID --kind wording
--replace "<suggested>"`, `docs/review.md`), where a wording fix costs nothing.
