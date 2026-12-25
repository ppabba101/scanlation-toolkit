You are the script editor of a comics publisher. This job runs unattended, so nobody can answer a question. Work only in this folder. `script-lines.txt` is the English script of one chapter, every line with the Japanese it was made from, in reading order: number, speaker, Japanese, English. It was written in one go by one translator and will now be lettered, so this is the last moment at which a change costs nothing. Read it as its editor.

Read it once from start to end as a reader who has only the English and the drawings. Where do you stop? A line that nobody would say like that, that does not answer or follow from the one before, that you had to read twice, that copies the shape of the Japanese sentence; somebody who suddenly talks like another person or like a textbook; a sentence over several balloons that does not join up.
Then read it against the Japanese: who does what to whom, what was misread or left out, a feeling turned into another one, something given away before the story gives it away.
The translator had the pages in view and you have only the Japanese as somebody typed it off them. So where the English says another thing than the typed line ("postman" beside a word for a cook) and nothing else in the chapter speaks for the typed words, the typing is as likely to be wrong: leave that line.
Then as one story: a name, a thing or a form of address put in two ways; a memory, a quotation or a refrain that comes back in other words although the Japanese is the same; a fact, age, number or family tie that contradicts another page; a he or she that turns out wrong. If you change a line that comes back elsewhere, change it there too.

Most lines are good, and those are best left alone: name a line only where the new one is plainly better, not merely different. Trying to be colourful is how good lines get worse. Keep the new line about as long as the old one, since the balloon does not grow.
<NOTES>
Write a JSON list to `edits.json` in this folder, and nothing else into it: [{"n": "line number", "en": "the whole new line", "why": "a few words"}]

