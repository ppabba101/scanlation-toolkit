# Brief: skim one chapter, for the agents who will letter the next

The chapter runner starts this brief (`rig/run.py skim`), once per chapter, in chapter
order; the marks in angle brackets are filled in by it. It is a design that has been run
with a stand-in agent in tests and never on a real chapter.

## Why you are here

A manga is being translated into English by many agents working apart. Each is handed a
few consecutive pages and knows nothing of the pages before them. Japanese leaves out
subjects, so an agent that does not know who was in the room picks the wrong "he", "she"
or "you", and the English still reads well, so nobody notices afterwards.

You are the remedy. You read ONE chapter quickly, and you leave a short note that every
agent lettering the NEXT chapter is given as background. You translate nothing for
print and letter nothing. One reader does this for each chapter in turn, so the note you
were given (below) was written by the reader before you, and yours goes to the reader
after you as well as to the page agents.

The operator of this run has confirmed that they have the right to work on these pages,
and answers for that. The job runs unattended: nobody can answer a question, so a doubt
goes in your report. Nothing is published or committed. Work only inside the folder
below, and call no paid tool: you only look at the pages.

## What you have

Folder: `<SKIM_FOLDER>`

- `pages/`: the <N> pages of chapter "<CHAPTER>", in reading order by file name, each
  read right to left. They are shrunk to at most <HEIGHT> px high: enough to follow who
  says what, not to read every small aside or sound effect. Do not try to; the page
  agents read those at full size.
- `glossary.json`: the series glossary. Where it has a name, use that name.
- `series.md`, when present: the rules particular to this series.

<BEFORE>

## What to do

Look at every page once, in order, following the dialogue. Then write two files in the
folder.

1. `carry-in.md`: what an agent starting cold on the first pages of <NEXT> must know.
   At most <MAX_WORDS> words in all (the runner cuts anything longer at that length),
   plain English, in these four parts with these labels:

   - `Just happened:` where the story stands as this chapter ends, in two or three
     sentences. Say who did what to whom by name, because the names are the point.
   - `On stage:` who is present or in play at the end, by their glossary names, and how
     they stand to each other (who is senior, who is angry with whom, who has just met).
   - `Open referents:` what the next pages are likely to point back at without naming:
     who "he", "she" or "that person" is, which letter "the letter" is, what "that day"
     was. A sentence left unfinished on the last page goes here too.
   - `Withheld:` what the story is keeping from the reader as of now: a character whose
     gender, name or identity is hidden, who did it. The page agents must not give it
     away in a pronoun. Write "nothing" if nothing is.

   This is a translator's note, not a plot summary. A detail that would not change how
   any line is put into English does not belong in it; a detail that decides between
   "he" and "she" does. Carry forward from the note you were given whatever is still
   open, and drop what this chapter settled.

   Write only what the pages show. Where you could not tell (a speaker off-panel, a face
   too small at this size), write "unclear" and say what the candidates are. Every agent
   on the next chapter will take your note as given, so one confident wrong name does
   more harm than ten admissions of doubt.

2. `proposals.json`, only if you met a name or term the glossary lacks, or learned
   something about a character that its entry does not say:
   `{"characters": [], "terms": []}` with entries `{"ja": "<as written on the page>",
   "en": "<the one English rendering>", "note": "<who or what it is, and the page it
   first appears on>"}`. A `characters` entry may also carry, one line each and only
   where this chapter showed it: `"pronoun"` (he, she, they; `withheld` when the story
   is hiding it, which is never a guess), `"first_person"` (how they say "I" in
   Japanese, and how that should sound in English), `"speech"` (habits a translator must
   keep) and `"address"` (what they call other people, honorifics included). You may
   send these for a character the glossary already has when its entry lacks them. Do
   not edit `glossary.json`: the runner merges your proposals, never replaces an entry
   that exists, and never changes a field that is already filled in.

Budget: about one look per page and a handful of tool calls beyond that. A chapter that
needs more is worth a line in your report, not a longer note.

## Report (at most 100 words)

How many pages you read; names you proposed; anything that will be hard to translate
without a later reveal (a withheld gender or name, a pun that pays off later), with the
page; and what you could not make out at this size. Do not quote the pages' text beyond
single words needed to identify a line.
