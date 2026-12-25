# One voice from many agents

*How to keep names, terms and returning lines the same when many agents letter a book at the same time. All examples are invented.*

You split a chapter into groups of a few pages and give each group to an agent. Every page comes out well, and the chapter still reads as if ten people made it. On page 6 the ferryman says "The river keeps what it is given." On page 41 the heroine remembers him, and now it is "Whatever the river gets, it won't return." The harbour master is a captain in one scene and an officer in the next.

The agents are not careless. They work at the same moment, so none of them can know what the others are writing. Of 149 late corrections that pointed to an earlier page of another group, that group had finished in time for only 11. No instruction and no better glossary cures that. What does is settling the words before the agents start.

## The short version

| What has to agree | Who settles it | When | Model needed |
|---|---|---|---|
| Lines, echoes, who is who in this chapter | one writer who sees the whole chapter | before lettering | 2 calls a chapter |
| What the reader must not know yet | the same writer, as notes at the lines | before lettering | 1 call a chapter |
| Lines quoted from earlier chapters | a lookup in the finished book, given to that writer | before lettering | none |
| Names, voices, house choices across the series | the glossary | all the time | none |
| What still slipped through | two first-time readers and one editor of the finished chapter | after lettering | 3 agent jobs a chapter, two of them small |

## 1. Write the chapter first

1. **Read the pages.** Ask a model for the lettering on every page: a box, the source text, and whether it is speech, a sign or a drawn sound. The agents need this anyway, so keep the answers and hand them on.
2. **List what returns, by counting.** Every run of five or more characters that stands on two pages. This takes a second.
3. **Write.** One call gets all pages as small pictures (1000 pixels high is enough to see who is speaking), the numbered lines, the glossary entries that occur here and the list from step 2. It returns the cast and how each person talks, the English of every line, and the wordings that must agree, with the reason.
4. **Edit.** A second call reads the script as a story and mends what makes a reader stop. A small program refuses an edit that breaks an echo.
5. **Hand out.** Each agent gets the cast, its own lines, and for a returning line the wording on the other pages. A program places the lines by matching the source text and names those it could not place.
6. **Letter.** The agent sees the page large, so it has the last word. The script is a very good draft, not an order. It changes a returning line only if it is wrong or cannot fit, and notes the change.
7. **Compare, by counting.** List the shared lines that were lettered in other words than the script's. Only those need a look.

The writer has to see the pictures. A reader of the words alone will make "the lamp is out" agree with "the lamps are out" from another page. The drawing shows one lamp.

Run steps 1 to 4 a few chapters ahead. A chapter without a script yet starts the old way, so nobody waits.

### What to tell the writer
Aims, reasons and examples, not rules:

- **Say the thing, do not translate the sentence.** Without this the script is correct and a little stiff.
- **Before settling a line that returns, look at every place where it has to work.** "Mind the step, it bites" is a fine line on page 3 and useless on page 30, where a child says it at a grave.
- **You know the ending; the reader does not.** If the source hides until page 28 that the visitor is a woman, so does the script.
- **Same source, same English. Where the source changes a word on purpose, change it too.** Everyday phrases are free.
- **Say what to answer for things that stay as drawn** (a logo, a page number), or they will be translated.

## 2. Keep what the story knows beside the line

Japanese and Korean leave out who, how many, he or she. English has to say it, so somebody decides, and the right decision may rest on a page far away. The writer of the chapter knows that page. But a line passes through many hands after it is written, and each of them improves what looks odd.

Page 5, a neighbour at the door: 「まだ帰ってないの」. Page 40 shows that the one who is not back is the dog. The writer puts "Not back yet?" Somebody who sees only page 5 asks who isn't back. A helpful editor makes it "Isn't he back yet?", and the joke on page 40 is dead.

Of 25 such faults we traced, 14 were right lines that a later worker had changed. So the reason has to travel with the line. After the script, a third call lists what only a reader of the whole chapter knows: what is true, what a first-time reader takes it for, until when, which lines it touches, and what the wording there may and may not do. The note goes to everybody who may still change the line: letterer, reader, mender.

- **The note is for the worker, never for the page.** Otherwise the hidden name ends up in the balloon.
- **Where nothing is noted, nothing is hidden.** Say so. Otherwise one man who is merely late becomes "they" and everybody becomes "that person".
- **It is worth its price.** In a trial of 53 right lines that somebody objected to, 23 were spoiled without the note and 8 with it.
- **A glossary does not do this job.** A role written from four pages is what those four pages showed. "The landlady" may turn out to be a ghost. Write where it was seen, not that it is so.

## 3. Look things up in the book

Keep every finished line in one file: page, source, translation, speaker. Correct it when a line is changed later. Before a chapter is written, compare its lines with the whole file by the rare character runs they share, and give the writer the best thirty or forty hits. "Good morning" brings nothing, "the river keeps" brings page 6. For fifteen thousand lines this takes a fraction of a second and needs no model.

A group's agent is handed less: its lines, the pages just before and after its own (at the start of a chapter, the end of the last one), the glossary and the looks. It can ask for more. `mt earlier ch3:12 --out earlier.png` shows any page before its own, original beside English, and `mt earlier --find WORD` lists the lines that hold a word, in either language. So a sign or a remembered scene can be checked against the page it comes from, and nobody pays to look at pages that do not matter. Pages after the agent's own are not shown: others may be lettering them at that moment, and the script already says what is to come.

## 4. Keep the glossary small

A glossary helps with names, and with words inside a chapter. For everyday words in other chapters it did nothing in our count.

- **Keep** people (how the name is read, who they are, how they talk, who calls them what), names of places and things, and deliberate choices with their reason.
- **Leave out** sentences, pronouns, everyday words and sounds. Once "indeed" stands there for a common word, a six-year-old says "Indeed!" at the fair.
- **Do not let the first entry win in silence.** Keep the rival and let the finished pages show which one the book uses. A person's decision stands above the count: counting measures habit, not truth.
- **Audit it now and then.** A program lists entries that the pages do not follow. Read the list; most differences have a good reason.

## 5. Still read the finished chapter

One call reads all lines of the finished chapter as a story and names what a reader would stop at; a second look at the page confirms each change before it is set. With the script in place it should find little. It is also the only guard against the weakness of this method: a mistake in the script stands on every page that repeats it.

A sharper form of the same, where a chapter hides a lot: let a small model read the finished English a few pages at a time, as somebody who does not know the story, and write down whom it takes each person for. Let another do the same with the original. They must not be able to look ahead: whoever has the whole chapter knows the ending, and can no longer say what page 5 made them believe. A small program hands them the next pages once the notes on the last ones are written. Where the two believe different things on the same page, look at the line that did it. Give both notebooks to one capable reader who has the whole chapter. It costs under a cent a page and finds other things than the first read does. Look at the picture before you change anything: of 44 findings 3 were wrong and 12 a matter of taste.

## 6. A note after the chapter, for what no line can carry

Some things cannot be said in the line: a pun the plot then leans on, a name that is also a word, a quotation everybody there knows. The keeper of the story (section 2) often writes these down, and the letterers use it to keep a joke alive, but the reader never hears of it. In one ghost story every bad pun turned on "four" and "death" sounding alike; the script's notes said so, the English puns were decent, and a reader still could not see why they frighten the hero.

With `[owner] notes_page = true` the editor of section 5 also asks where the English reader is left with a question that the reader of the original does not have. In this order:

1. **Mend the line.** "The dead come home tonight" inside the balloon beats any note.
2. **If no line can do it, a note after the chapter.** One plain page behind the last one, with the page number, the line as printed, and one to three sentences. It is set like a page of a book, in a serif text face and not in one of the comic's: here the translator speaks, not the story. It never touches the art, spoils nothing, and whoever does not care does not turn the page.
3. **A small line on the page as well, where the scene cannot be followed without it.** The reader sees somebody take fright and cannot tell why until the chapter is over: then the bare key, twelve words at most, stands in the margin of that page, and the note after the chapter still says the rest. Most chapters have no such place.

The editor writes the line, and the program finds the place (`rig/notes.py`), since that is a matter of measuring: paper that is blank to the edge of the page, or an empty band between two pictures of a strip; as near to its line as can be, below it rather than above; clear of the art, of the page's edge and of every lettered line, because right above or below loose speech it is read as speech. Small serif italics of one size, so that nobody takes it for speech or for a sound, and no box. A night sky that runs off the page is not paper. Where nothing is free near the scene the line is left out, the page after the chapter says it alone, and `run.py notes` says so: a line at the head of the page gives away the joke at its foot. On 24 manga pages picked at random it found a place on 20, on 24 pieces of webtoons on 23. The finished pages in `out/` are not changed: the line is set on the copy that goes into the archive, so take it out of the notes file and it is gone.

No note for a joke that already works, for what the drawing shows, for food and forms of address, or to show how clever the original is. Tried on seven chapters: two got none, five got one or two each, and most of what the editor named could be mended in the line instead, which is the better half of the exercise.

`RUN/notes/<chapter>.json` holds the notes. Change or delete them by hand; the archive is packed again. `run.py notes RUN CHAPTER` draws it to look at, with every page that got a line in its margin.

## The other way: a relay

If you cannot send a whole chapter in one call, let a group start when the *words* of the one before are written, not when its pages are done, and give it the lookup of section 3 and the last thirty lines before its first page. Translating is only the first minutes of a group's work, so many still run side by side. It agrees well and reads slightly livelier, but a mistake is handed on, and nobody knows what is still to come.

## What we measured
One black-and-white series, Japanese to English, pictures included.

| | agents apart | relay | chapter first |
|---|---|---|---|
| changes the final read wanted | 69 (3 chapters) and 42 (2 chapters) | 6 (of the 42) | 0 to 2 (of the 69) |
| cost of the English, a page | $0.22 | $0.22 | $0.03 |

- Relay against chapter first, 60 pages, judged blind: the relay's line was preferred 283 to 232, and 13 of its lines were wrong against 1.
- Chapter first against agents apart, 24 pages: one judge preferred the script 111 to 92, the other the agents 113 to 91. Wrong lines: 17 against 50, and 1 against 6.
- The second judge is the model that wrote the lines, and it was far too kind on wrong ones. **Take a judge from another family.**
- An earlier trial with a weaker prompt preferred page by page. Compare on your own pages before you switch.

**Live run:** 245 pages in five chapters. The read at the end wanted 1 to 5 changes in each of the four that have been read, where it had wanted about 22 a chapter with agents working apart. The cost of a page did not fall ($2.45 on average, against $2.52 for a chapter done the old way). The script pays in a story that holds together, not in money.

## Pieces
| | |
|---|---|
| `rig/chapter.py`, `run.py script RUN` | sections 1 and 2; the runner starts it by itself with `[owner] chapter_script = true` |
| `run.py script RUN --after CHAPTER` | step 7: returning lines that were lettered in other words |
| `prompts/agent-brief-chapter-script.md`, `-edit.md`, `-story.md` | what the writer, the editor and the keeper of the story are told |
| `rig/notes.py`, `run.py notes RUN CHAPTER`, `prompts/agent-brief-chapter-notes.md` | section 6 |
| `mt script --chapter`, `mt story` | put the script's lines into a page's `job.json`; print what the glossary says about these pages |
| `mt earlier` | any page or line of the book before one's own, for whoever letters now |
| `mt gloss` | list, merge and mend glossary entries |
| `rig/book.py`: the lookup | section 3; the chapter's writer gets it by itself. `run.py book RUN find WORDS` is the same for a person |
| `run.py book RUN apart [CHAPTER]` | section 4: names, forms of address, returning lines and drawn sounds that the finished pages put in two ways. Counting only; most of what it lists is good writing |
| `run.py book RUN read CHAPTER [--mend]` | section 5, with the two first-time readers. `--mend` sends each finding to an agent that looks at the page before it changes a word |

The runner starts `read --mend` by itself when all pages of a chapter are done, while the next one is in work (`[owner] end_read = true`). By hand it works on any finished chapter. We tried it with real agents on a drawn five-page strip with one false line planted in it: the line was found and set right, for $0.64 at list price. On our own book private scripts with the same prompts do this job.
