"""`mt script`: the dialogue of a run of pages read as one scene, by an editor who asks whether anybody would say it like that.

A page translated region by region comes out correct and stiff: every line follows the shape of its own Japanese sentence ("This is the second floor",
"As for the umbrella, it was forgotten"), and every later check compares with the Japanese, which only pulls it closer. Nobody reads the English as English.
So this pass reads the whole scene in order, with the pages in view, and rewrites the lines a native speaker would not say. A second question then compares
each new line with the Japanese and puts back the old one where the new one changed what is said.
Model output is evidence: what it proposes is written to a file, with the old wording, and set by the typesetter like any other text."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from . import way

EDIT = """You are the English script editor of a manga publisher. The pages in the picture (read right to left; numbered above) were translated one balloon at a time: correct, but often stiff, because each line follows the shape of its own Japanese sentence. Make it a script that reads as if the scene had been written in English, by a good writer, and is a pleasure to read aloud.

{notes}
Read the whole scene first: who is talking to whom, what they want, how they feel, what was just said. Then for every line ask: would this person, in this moment, say it like that? Rewrite the ones where the answer is no. Typical faults:
- the Japanese sentence shape kept in English ("This is the terminal station" to somebody asleep on a train, for "Last stop, sir"; "If we are late it will be terrible")
- set phrases carried over word for word (do your best; it can't be helped; as expected; I'm counting on you; how annoying; that person)
- a feeling named where English would just show it; an interjection nobody uses; every sentence the same length and shape
- a sentence running over several balloons that does not join up when read on; an answer that does not answer the question before it
- everybody sounding the same: a teenager, an old farmer, a clerk and an old spirit do not talk alike. Old or formal speech stays old or formal, but it must be good old or formal English; and only those who speak so in the Japanese do: an ordinary modern person never says "what of him?" or "I must indeed"
- narration that explains instead of telling
Keep in mind the whole time who is talking to whom, and what they are to each other. That is half of what makes dialogue sound true. People who live together talk differently from people who met today; the same man is one person with his mother, another with his boss, a third with the friend he grew up with. The Japanese shows it in its verb endings, its words for "I" and "you", its particles and its politeness; English shows it in contractions, in words left out, in how direct a request is, in slang, in names, in how long the sentence is. The same Japanese words come out differently:
- 大丈夫？ A mother to her son: "You all right?" His best friend: "You good?" A shop clerk to a customer (大丈夫ですか): "Are you all right, sir?" An old retainer to his young lord: "You are unharmed, I trust?"
- 何してるの A girl to her little brother: "What're you doing?" The same girl, catching him in her room: "And what do you think you're doing?" A teacher to a pupil after hours: "What are you still doing here?"
- 帰るぞ A father to his kids: "Come on, we're going home." A gang leader: "We're done here." A tired boss to his team: "Let's call it a night."
- 知らない A sulking girlfriend: "Fine. Do what you want." A stranger asked the way: "Sorry, no idea." A suspect to a detective: "I don't know anything about it."
- すみません Bumping into somebody: "Sorry!" Calling a waiter: "Excuse me?" An employee who lost the account: "I have no excuse, sir."
These are examples to tune your ear, not rules or renderings to copy. Use your judgement for these people in this scene, with what the notes say about them. Some things worth hearing for: family or friends who suddenly talk like a textbook ("They are waiting for us" for "They're waiting"); everybody equally casual; a polite person who turns blunt, or a blunt one who turns polite, where the switch is the point of the line; slang that this person, or the time of the story, would not have; somebody made ruder or cuter than they are. A grandfather, a teenager and a mother can all be relaxed and still not sound alike.
What must stay: what is said and who says it; facts, names, numbers and the renderings in the notes; what is left vague on purpose; jokes; how loud and how polite it is; a trailing or broken-off line where it carries hesitation. Each balloon keeps its own part of the thought, so that nothing is given away earlier than in the original. Add no quips or information of your own. Do not make a line stronger or cuter than it is.
Clear comes first. Japanese leaves out what both speakers know, and English that leaves out the same thing makes a reader stop. A boy whose drawing got wet says 別にいいよ どうせ下手だったし: "Mine was bad anyway" (my what?) and "It was only bad" (what was?) both copy the gap; "It's okay. It wasn't a very good drawing anyway" is what the boy means. Read each line as somebody who has only the English and the drawing.
Many lines are already good, and those are best left alone: list only the lines you change. Say the old and the new aloud, and change a line when the new one is plainly better, not merely different. Trying to be colourful is how good lines get worse: for a neighbour's 遅くまでうるさくてすみません, "Beggin' your pardon for the ruckus" is a dialect she does not speak, where "Sorry we were so loud last night" is just right; 傘だよ is right as "It's an umbrella" and wrong as "A trusty umbrella", which adds a quality nobody mentioned. But "Is that how it is?" to "Oh. Really?" is a real gain where a child answers.
Keep each within its "max" characters: the balloon is that big.
{before}
The lines, in reading order, as {{"p": page, "id": id, "kind", "ja", "en", "max"}}:
{rows}

Answer with a JSON list only: [{{"p": page, "id": id, "who": "speaker to listener, how casual, in a few words", "en": "new wording"}}]"""

CHECK = """The picture shows manga pages. Below are lines whose English was rewritten to read naturally. For each, compare "new" with the Japanese in its scene. List a line ONLY where a reader of the English would be told something different: a fact, who does what, a name, number or fixed term, a feeling turned into another one, somebody made much ruder, politer or more casual than the Japanese has them, something the story needs left out, or an answer that no longer fits what was asked. A saying or pun carried over into English, freer wording, a lost shade of emphasis and a sentence built another way are right and must not be listed.
{notes}
{rows}

Answer with a JSON list only, [] if all are right: [{{"p": page, "id": id, "what": "what is wrong, at most 15 words"}}]"""


AGAIN = """You are the English script editor of a manga publisher (pages in the picture). You reworded the lines below; a reader sent them back, each with the reason ("what"): either the English says something else than the Japanese, or somebody who has only the English could not follow it or did not believe it. Some of them you had not touched. Write each once more: natural spoken English that also says what the Japanese says. Keep within "max" characters. Mend only what the reason names: a joke, a play on a saying or a turn of phrase that works stays. Where the "old" wording is already the best that can be done, leave the line out.
{notes}
The whole scene, for the thread: 
{scene}

The lines sent back:
{rows}

Answer with a JSON list only: [{{"p": page, "id": id, "en": "new wording"}}]"""


COLD = """You are reading a manga in English for pleasure. You do not read Japanese; the pages in the picture (read right to left) only show you who is speaking and what is happening. Below is what the balloons say, in order. Some lines come in two wordings, "a" and "b".
For each line with two wordings, say which one you would rather read there: the one that is clear at once and that this person would really say. "same" if you do not care.
Also name any line, with one wording or two, that made you stop: you had to read it twice, could not tell what it refers to, or nobody would say it like that. Lines that trail off, run on into the next balloon, are old-fashioned because of who speaks, play on a saying ("isn't built in a day"), or hold back something on purpose are fine.
{rows}

Answer with a JSON list only, one entry for each line with two wordings and one for each other line that made you stop: [{{"p": page, "id": id, "pick": "a" or "b" or "same", "stop": "why it made you stop, at most 15 words; leave out if it did not"}}]"""


def _cold(changed: list, rows: list, settled: dict, dump, im, reader: str, timeout: int) -> tuple[list, list, int]:
    """A reader who has only the English chooses between the old and the new wording without knowing which is which, and names what is unclear.
    Returns the changes that were liked better, the lines that need another try, and how many went back to the old wording."""
    now = {(c["p"], c["id"]): c for c in changed}
    def flip(k):                                 # which of the two is "a" differs from line to line, and is the same every time
        return hashlib.md5("|".join(k).encode()).digest()[0] % 2
    show = []
    for x in rows:
        k = (x["p"], x["id"])
        two = (x["en"], now[k]["en"]) if k in now else None
        show.append({"p": x["p"], "id": x["id"], **({"a": two[flip(k)], "b": two[1 - flip(k)]} if two else {"en": settled.get(k, x["en"])})})
    said = {(str(e.get("p")), str(e.get("id"))): e for e in _put(COLD.format(rows=dump(show)), im, reader, None, timeout)}
    keep, again, back = [], [], 0
    for x in rows:
        k = (x["p"], x["id"])
        e, c = said.get(k) or {}, now.get(k)
        new_liked = c is not None and (e.get("pick") not in ("a", "b") or (e["pick"] == "a") == (flip(k) == 1))
        if new_liked and not e.get("stop"):
            keep.append(c)
        elif e.get("stop"):
            again.append({"p": x["p"], "id": x["id"], "ja": x["ja"], "old": x["en"], "en": c["en"] if new_liked else x["en"], "liked": bool(new_liked), "what": "a reader of the English stopped here: " + str(e["stop"])})
        else:
            back += 1 if c is not None else 0
    return keep, again, back


FRESH = """You translate manga for a living, and readers love you because nobody notices it was translated. In the picture is one page (read right to left). You know the scene so far; now do this page, without hurry.
{notes}
The scene so far, in your English:
{before}

The page's lines in reading order:
{rows}
What comes on the next page, so that you know where it is going: {after}

First look at the page: who is there, what has just happened, what each of them feels and wants, what they are to each other. Then for every line work out what this person means here, in plain words, with what the Japanese leaves out put back in (who, what, whose, why). Only then write what this person would say in English at that moment, to that listener. Do not translate the sentence; say the thing. Some examples of what that does:
- A boy whose drawing got wet, to the friend who spilled the tea: 別にいいよ どうせ下手だったし. Meaning: don't worry, I was not proud of that drawing. "It's okay. It wasn't a very good drawing anyway."
- A girl to her brother, who feels bad about her missed train: いいって 次のがすぐ来るし. "Don't worry about it. There's another one in a minute."
- A line that plays on a saying ("this mess wasn't made in a day"): sayings, puns and echoes are worth hearing for; carry them over where English lets you.
- Two halves of one joined balloon: the right one comes first, but where the left one stands higher many readers start there. It helps when each half is a whole thought that works in either order: "They say this bridge gets icy, / so I took the long way round" trips a reader who begins on the left; "This bridge gets icy, they say. / I took the long way round this time..." does not.
Plain is good: most lines people say are short and ordinary. How casual a line is comes from who says it to whom: family and friends drop words and use contractions, a clerk does not talk like a brother, an old spirit does not talk like a student.
Keep facts, names and the renderings in the notes, what is held back on purpose, and which balloon says what. Where the Japanese leaves open something the reader is meant to wonder about, or that you cannot know (whether a companion is a man or a woman), leave it open too. "max" is about how many characters fit the balloon.
Then read the page through from the first line as a reader who has only the English, and mend what makes you stop.

End your answer with a JSON list, one entry a line: [{{"id": id, "means": "the plain meaning in this scene", "en": "the English"}}]"""


def lines_of(job: dict) -> list:
    """The spoken and narrated lines of a page's job, in the job's order. Effects and signs are not dialogue."""
    out = []
    for r in job.get("regions", []):
        if r.get("mode") == "gloss" or r.get("skip") or not r.get("ja") or not str(r.get("text") or "").strip():
            continue
        if any(k in str(r.get("style")) + str(r.get("kind")) + str(r.get("role")) for k in ("effect", "sfx", "sign")) or r.get("quad"):
            continue
        en = re.sub(r"\s*\n\s*", " ", str(r["text"])).strip()
        out.append({"id": str(r["id"]), "kind": str(r.get("style") or "speech"), "ja": str(r["ja"]).replace("\n", ""), "en": en, "max": int(r["room"]) if r.get("room") else max(int(1.2 * len(en)), len(en) + 8)})
    return out


def sheet(pages: list, height: int = 1500) -> Image.Image:
    """The pages side by side, numbered, first page at the right."""
    from PIL import ImageDraw, ImageFont
    ims = []
    for name, arr in pages:
        im = Image.fromarray(arr).convert("RGB")
        im = im.resize((int(im.width * height / im.height), height), Image.LANCZOS)
        z = Image.new("RGB", (im.width + 12, height + 44), "white")
        z.paste(im, (6, 44))
        ImageDraw.Draw(z).text((10, 4), str(name), fill="red", font=ImageFont.load_default(34))
        ims.append(z)
    out = Image.new("RGB", (sum(i.width for i in ims), height + 44), "white")
    x = out.width
    for i in ims:
        x -= i.width
        out.paste(i, (x, 0))
    return out


KEEP: str | None = None                       # a folder where every answer is kept, so that a step cut off half way goes on from there when it is run again


def _put(prompt: str, im: Image.Image, model: str, cmd: str | None, timeout: int) -> list:
    """One question with the picture; the answer's JSON list."""
    f = os.path.join(KEEP, hashlib.md5(im.tobytes() + f"{prompt}|{cmd or model}".encode()).hexdigest() + ".json") if KEEP else None
    if f and os.path.exists(f):
        with open(f) as fh:
            return json.load(fh)
    got = _call(prompt, im, model, cmd, timeout)
    if f:
        os.makedirs(KEEP, exist_ok=True)
        with open(f + ".new", "w") as fh:
            json.dump(got, fh, ensure_ascii=False)
        os.replace(f + ".new", f)
    return got


def command_words(cmd: str) -> list:
    """The command split into words. Claude Code keeps a log of every question it is asked; these are asked once and never taken up again,
    and on a long run thousands of such logs filled gigabytes, so it is told not to keep them."""
    w = shlex.split(cmd)
    if w and os.path.basename(w[0]) == "claude" and {"-p", "--print"} & set(w) and "--no-session-persistence" not in w:
        w.insert(1, "--no-session-persistence")
    return w


def _call(prompt: str, im: Image.Image, model: str, cmd: str | None, timeout: int) -> list:
    prompt = way.words(prompt)
    if cmd:                                    # a reader on the command line: the prompt on its standard input, the picture as a file it is told to open
        with tempfile.TemporaryDirectory(prefix="script-") as d:
            f = os.path.join(d, "pages.jpg")
            im.save(f, quality=88)
            env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}       # an agent may be the one who calls
            o = subprocess.run(command_words(cmd), env=env, input=f"First open the picture {f}\n\n" + prompt, cwd=d, capture_output=True, text=True, timeout=timeout)
            said = o.stdout
    else:
        from .chat import ask, text_of
        b = io.BytesIO()
        im.save(b, "JPEG", quality=88)
        said = text_of(ask(model, prompt, b.getvalue(), timeout, "script", 16000)[0])
    return listed(said)


def listed(said: str) -> list:
    """The entries of the JSON list in an answer; of all of them, in order, when it came in several (one a line, or a first go and then a better one: the
    later entry for a line counts). An answer that cannot be read is an error, never an empty list."""
    for t in (said, re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", said)):       # as it is; then with a lone backslash in a text mended, the usual slip
        got, at, read = [], t.find("["), False
        while at >= 0:
            try:
                some, end = json.JSONDecoder().raw_decode(t, at)
            except ValueError:
                if re.match(r'\[\s*\{\s*"', t[at:]):                       # a list of entries, and broken
                    read = False
                    break
                end = at + 1                                            # a bracket in the talk around it
            else:
                if all(isinstance(e, dict) for e in some):
                    got, read = got + some, True
            at = t.find("[", end)
        if read:
            return got
    raise ValueError("no list that can be read in the answer: " + said[:200])


def edit(pages: list, notes: str = "", before: list | None = None, model: str = "gpt-6.2-sol", cmd: str | None = None, checker: str | None = "gpt-6.2-sol",
         timeout: int = 600, answer: list | None = None) -> dict:
    """pages: [(name, picture as an array, job)]. Returns {"changed": [{p, id, ja, old, en}], "refused": [...]}. `before`: the last lines ahead of
    these pages, as {"p", "en"}, for the thread of the talk. `answer`: rewritten lines somebody already has; they are only judged."""
    rows = [{"p": str(n), **x} for n, _, job in pages for x in lines_of(job)]
    if not rows:
        return {"changed": [], "refused": []}
    im = sheet([(n, a) for n, a, _ in pages])
    notes = f"Notes on the series, to be kept:\n{notes}\n" if notes else ""
    ahead = "\nJust before these pages:\n" + "\n".join(f"- {x['en']}" for x in before) + "\n" if before else ""
    dump = lambda z: "\n".join(json.dumps(x, ensure_ascii=False) for x in z)
    by = {(x["p"], x["id"]): x for x in rows}
    first = answer if answer is not None else _put(EDIT.format(notes=notes, before=ahead, rows=dump(rows)), im, model, cmd, timeout)
    changed, refused = _judge(first, rows, by, notes, dump, im, checker, timeout)
    back = 0
    if checker:
        changed, unclear, back = _cold(changed, rows, {}, dump, im, checker, timeout)
        refused = [r for r in refused if (r["p"], r["id"]) not in {(u["p"], u["id"]) for u in unclear}] + unclear
    if refused and answer is None:              # one more try at these, told what was wrong: the line as it was is the last resort
        again = _put(AGAIN.format(notes=notes, rows=dump([{**{k: v for k, v in r.items() if k != "liked"}, "max": by[(r["p"], r["id"])]["max"]} for r in refused]), scene=dump([{"p": x["p"], "id": x["id"], "ja": x["ja"], "en": x["en"]} for x in rows])), im, model, cmd, timeout)
        now = {(r["p"], r["id"]) for r in refused}
        more, still = _judge([e for e in again if (str(e.get("p")), str(e.get("id"))) in now], rows, by, notes, dump, im, checker, timeout, changed)
        if checker and more:
            more, _, b = _cold(more, rows, {(c["p"], c["id"]): c["en"] for c in changed}, dump, im, checker, timeout)
            back += b
        got = {(c["p"], c["id"]) for c in more}
        changed, refused = changed + more, [r for r in refused if (r["p"], r["id"]) not in got]
    better = [r for r in refused if r.get("liked")]              # not perfect, but right in meaning and liked better than the line as it was
    changed += [{k: v for k, v in r.items() if k not in ("liked", "what")} for r in better]
    return {"changed": changed, "refused": [r for r in refused if not r.get("liked")], "kept_old": back}


def fresh(pages: list, notes: str = "", before: list | None = None, model: str = "gpt-6.2-sol", cmd: str | None = None, checker: str | None = "gpt-6.2-sol", timeout: int = 600) -> dict:
    """The lines translated anew from the Japanese, a page at a time and the meaning first. The English that is in the jobs is not shown to the
    translator: a line made from another English line keeps its shape. Checked for meaning, and read by somebody who has only the English; what
    they stop at is tried once more. The old English only comes back where a line stays wrong. Same answer as edit()."""
    dump = lambda z: "\n".join(json.dumps(x, ensure_ascii=False) for x in z)
    work = [(str(n), a, lines_of(job)) for n, a, job in pages]
    rows = [{"p": n, **x} for n, _, l in work for x in l]
    if not rows:
        return {"changed": [], "refused": []}
    by, new = {(x["p"], x["id"]): x for x in rows}, {}
    told = f"Notes on the series, to be kept:\n{notes}\n" if notes else ""
    said = [x["en"] for x in before or []]
    for k, (n, a, l) in enumerate(work):
        if not l:
            continue
        after = next((" / ".join(x["ja"] for x in m) for _, _, m in work[k + 1:] if m), "(not known)")
        got = {str(e.get("id")): e for e in _put(FRESH.format(notes=told, before="\n".join(said[-40:]) or "(it starts here)", after=after,
               rows=dump([{q: x[q] for q in ("id", "kind", "ja", "max")} for x in l])), sheet([(n, a)], 1900), model, cmd, timeout)}
        for x in l:
            e = got.get(x["id"]) or {}
            en = re.sub(r"\s+", " ", str(e.get("en") or "")).strip()
            if en:
                new[(n, x["id"])] = {"p": n, "id": x["id"], "ja": x["ja"], "old": x["en"], "en": en, "means": str(e.get("means") or "")[:200]}
            said.append(en or x["en"])
    if not checker:
        return {"changed": [c for c in new.values() if c["en"] != c["old"]], "refused": []}
    im = sheet([(n, a) for n, a, _ in work])

    def faults(keys):
        """Lines (of keys) that do not fit, say something else than the Japanese, or make a reader stop: {key: (reason, is it wrong)}"""
        out = {k: ("too long for its balloon", True) for k in keys if len(new[k]["en"]) > 1.1 * by[k]["max"]}
        out.update({k: (way.language() + " left in it", True) for k in keys if re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f぀-ヿ一-鿿]", new[k]["en"])})
        scene = [{"p": x["p"], "id": x["id"], "ja": x["ja"], **({"new": new[k]["en"]} if (k := (x["p"], x["id"])) in keys else {"unchanged": new[k]["en"] if k in new else x["en"]})} for x in rows]
        read = [{"p": x["p"], "id": x["id"], "en": new[k]["en"] if (k := (x["p"], x["id"])) in new else x["en"]} for x in rows]
        with ThreadPoolExecutor(2) as ex:       # two readers who do not need each other
            meant, stops = ex.map(lambda q: _put(q, im, checker, None, timeout), (CHECK.format(notes=told, rows=dump(scene)), COLD.format(rows=dump(read))))
        for b in meant:
            k = (str(b.get("p")), str(b.get("id")))
            if k in keys:
                out.setdefault(k, ("not what the Japanese says: " + str(b.get("what")), True))
        for b in stops:
            k = (str(b.get("p")), str(b.get("id")))
            if k in keys and b.get("stop"):
                out.setdefault(k, ("a reader of the English stopped here: " + str(b["stop"]), False))
        return out

    bad, refused = faults(set(new)), []
    if bad:
        first = {k: dict(new[k]) for k in bad}
        ask_for = [{"p": k[0], "id": k[1], "ja": new[k]["ja"], "means": new[k]["means"], "en": new[k]["en"], "what": w, "max": by[k]["max"]} for k, (w, _) in bad.items()]
        scene = dump([{"p": x["p"], "id": x["id"], "ja": x["ja"], "en": new[k]["en"] if (k := (x["p"], x["id"])) in new else x["en"]} for x in rows])
        for e in _put(AGAIN.format(notes=told, rows=dump(ask_for), scene=scene), im, model, cmd, timeout):
            k = (str(e.get("p")), str(e.get("id")))
            if k in bad and str(e.get("en") or "").strip():
                new[k]["en"] = re.sub(r"\s+", " ", str(e["en"])).strip()
        still = faults(set(bad))
        for k, (w, wrong) in still.items():
            if not wrong:
                continue                        # right in meaning; one reader's stumble does not undo it
            if not bad[k][1]:
                new[k] = first[k]               # the first wording was right in meaning, the second is not
            else:
                refused.append({**new.pop(k), "what": w})
    return {"changed": [c for c in new.values() if c["en"] != c["old"]], "refused": refused, "tried_twice": len(bad)}


REFIT = """You translate manga for a living. The lines below read well but do not fit their balloons (pages in the picture, read right to left): set whole, the letters come out too small to read easily, or a word has to be split over two lines. Balloons are narrow, so it is mostly ONE LONG WORD that does the harm ("frightening", "whereabouts", "together", "embarrassing"), less often the number of words.
Say each again so that it fits, with the same meaning, the same person talking to the same listener in the same mood, and just as natural: "Have you any idea when the shop opens?" becomes "Do you know when the shop opens?"; "That must be exhausting." becomes "Sounds tiring." or "How tiring." A line that has to be shorter loses filler, never a fact. Give up to three wordings, the best first. "across" is about how many letters stand side by side at a good size, so words up to that length are safe; "room" is about how many characters the balloon holds in all. They are estimates: go a letter over where the wording is much better for it. If nothing as good exists, leave the line out.
{notes}
The scene, in order (lines to say again have "across" and "room"):
{rows}

Answer with a JSON list only: [{{"p": page, "id": id, "en": ["best wording", "second", "third"]}}]"""


def refit(pages: list, tight: dict, notes: str = "", now: dict | None = None, model: str = "gpt-6.2-sol", cmd: str | None = None, checker: str | None = "gpt-6.2-sol", timeout: int = 600) -> dict:
    """Other wordings for lines that did not fit. `tight`: {(page, id): (letters across, characters in all)}; `now`: the wording each line has by now.
    Returns {"changed": [...], "refused": [...]} as fresh() does; a line's best wording that keeps to its room and its meaning is taken."""
    now = now or {}
    rows = [{"p": str(n), **x} for n, _, job in pages for x in lines_of(job)]
    rows = [{**x, "en": now.get((x["p"], x["id"]), x["en"])} for x in rows]
    if not any((x["p"], x["id"]) in tight for x in rows):
        return {"changed": [], "refused": []}
    im = sheet([(n, a) for n, a, _ in pages])
    notes = f"Notes on the series, to be kept:\n{notes}\n" if notes else ""
    dump = lambda z: "\n".join(json.dumps(x, ensure_ascii=False) for x in z)
    show = [{"p": x["p"], "id": x["id"], "ja": x["ja"], "en": x["en"], **(dict(zip(("across", "room"), tight[k])) if (k := (x["p"], x["id"])) in tight else {})} for x in rows]
    said = {(str(e.get("p")), str(e.get("id"))): [str(t) for t in (e["en"] if isinstance(e.get("en"), list) else [e.get("en")]) if t] for e in _put(REFIT.format(notes=notes, rows=dump(show)), im, model, cmd, timeout)}
    longest = lambda t: max((len(w) for w in re.findall(r"[A-Za-z'’]+", t)), default=0)
    line = {}
    for k, ways in said.items():
        if k in tight and ways:                 # those that keep to their room, best first, then the one with the shortest long word
            a, r = tight[k]
            line[k] = [t for t in ways if longest(t) <= a + 1 and len(t) <= 1.15 * r] or [min(ways, key=longest)]
    by = {(x["p"], x["id"]): {**x, "max": max(x["max"], 1.2 * tight.get((x["p"], x["id"]), (0, 0))[1])} for x in rows}
    changed, refused = [], []
    for turn in range(2):                       # a wording whose meaning is off makes way for the next one
        pick = [{"p": k[0], "id": k[1], "en": w[turn]} for k, w in line.items() if len(w) > turn and k not in {(c["p"], c["id"]) for c in changed}]
        if not pick:
            break
        good, bad = _judge(pick, rows, by, notes, dump, im, checker, timeout, changed)
        changed, refused = changed + good, refused + bad
    done = {(c["p"], c["id"]) for c in changed}
    return {"changed": changed, "refused": [c for c in refused if (c["p"], c["id"]) not in done]}


def _judge(proposed: list, rows: list, by: dict, notes: str, dump, im, checker, timeout: int, settled: list = ()) -> tuple[list, list]:
    """The proposals that fit and mean what the Japanese means, and the others with the reason."""
    changed, refused = [], []
    for e in proposed:
        x, en = by.get((str(e.get("p")), str(e.get("id")))), re.sub(r"\s+", " ", str(e.get("en") or "")).strip()
        if x is None or not en or en == x["en"]:
            continue
        new = {"p": x["p"], "id": x["id"], "ja": x["ja"], "old": x["en"], "en": en, **({"who": str(e["who"])[:120]} if e.get("who") else {})}
        if len(en) > 1.1 * x["max"]:
            refused.append({**new, "what": "too long for its balloon"})
        elif re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f぀-ヿ一-鿿]", en):
            refused.append({**new, "what": way.language() + " left in it"})
        else:
            changed.append(new)
    if changed and checker:
        now, done = {(c["p"], c["id"]): c["en"] for c in changed}, {(c["p"], c["id"]): c["en"] for c in settled}
        scene = [{"p": x["p"], "id": x["id"], "ja": x["ja"], **({"new": now[k]} if (k := (x["p"], x["id"])) in now else {"unchanged": done.get(k, x["en"])})} for x in rows]
        bad = {(str(b.get("p")), str(b.get("id"))): str(b.get("what")) for b in _put(CHECK.format(notes=notes, rows=dump(scene)), im, checker, None, timeout)}
        refused += [{**c, "what": bad[(c["p"], c["id"])]} for c in changed if (c["p"], c["id"]) in bad]
        changed = [c for c in changed if (c["p"], c["id"]) not in bad]
    return changed, refused


def notes_from(glossary, lines: str = "", leads: int = 14) -> str:
    """What an editor needs of a glossary.json (its path, or its contents) for these lines: how the people talk (the leads, and everybody the lines name),
    the conventions, and the fixed renderings of the terms that occur. The whole of a long series' glossary is too much to send, and cutting it off at a
    length had left out most of the voices."""
    if not glossary:
        return ""
    g = glossary if isinstance(glossary, dict) else json.load(open(glossary))
    out, people = [], g.get("characters") or []
    if isinstance(people, dict):
        people = [{"name": k, **(v if isinstance(v, dict) else {"voice": str(v)})} for k, v in people.items()]
    def named(c):
        ja, en = str(c.get("ja") or ""), str(c.get("name") or c.get("en") or "")
        parts = [ja] + ([ja[:2], ja[-2:], ja[-1:] if len(ja) == 3 else ""] if len(ja) >= 3 else [])
        return any(len(x) >= 1 and x in lines for x in parts if x) or any(len(w) > 2 and w in lines for w in en.split())
    cast = [c for n, c in enumerate(people) if isinstance(c, dict) and (c.get("voice") or c.get("role")) and ((n < leads and c.get("voice")) or named(c))]
    if cast:
        out.append("The people, and how they talk:\n" + "\n".join(f"- {c.get('name') or c.get('en')} ({c.get('ja')}): {str(c.get('role') or '')[:220]} VOICE: {c.get('voice') or 'not noted'}" for c in cast[:40]))
    if g.get("this_chapter"): out.append("This chapter: " + str(g["this_chapter"]))
    v = g.get("conventions")
    if v:
        out.append("Conventions: " + (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))[:12000])
    terms = [t for t in g.get("terms") or [] if isinstance(t, dict) and t.get("ja") and str(t["ja"]) in lines]
    if terms:
        out.append("Fixed renderings: " + "; ".join(f"{t['ja']} = {t.get('en')}" + (f" ({str(t['note'])[:240]})" if t.get("note") else "") for t in terms[:80]))
    return "\n".join(out)


def _plain(t) -> str:
    return re.sub(r"[\W_]+", "", str(t))


def place(regions: list, lines: list) -> tuple[dict, list, list]:
    """Which line of a script belongs to which region, by likeness of the Japanese; each line is used once, and where the same words stand twice on a page the
    order decides. Returns ({region id: line}, regions without a line, lines without a region)."""
    from difflib import SequenceMatcher
    R, pairs, got, used = [r for r in regions if r.get("ja") and r.get("mode") != "gloss"], [], {}, set()
    for i, r in enumerate(R):
        for j, x in enumerate(lines):
            a, b = _plain(r["ja"]), _plain(x.get("ja"))
            s = 1.0 if a == b else SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0
            if s >= 0.75:
                pairs.append((-round(s, 2), abs(i / max(1, len(R)) - j / max(1, len(lines))), i, j))
    for _, _, i, j in sorted(pairs):
        if i not in got and j not in used:
            got[i] = j
            used.add(j)
    return ({str(R[i].get("id")): lines[j] for i, j in got.items()}, [r for i, r in enumerate(R) if i not in got],
            [x for j, x in enumerate(lines) if j not in used and str(x.get("en") or "-") != "-"])


def from_chapter(a) -> None:
    """The English of a script written for the whole chapter goes into the jobs. No call is made: the lines are found by their Japanese."""
    from .common import write_json
    of, out = {}, []
    for x in json.load(open(a.chapter))["lines"]:
        of.setdefault(re.sub(r"\D", "", str(x["p"]).split("_")[-1]), []).append(x)
    for f in a.jobs:
        job, n = json.load(open(f)), os.path.basename(os.path.dirname(os.path.abspath(f)))
        got, alone, over = place(job["regions"], of.get(re.sub(r"\D", "", n), []))
        for r in job["regions"]:
            x = got.get(str(r.get("id")))
            if x and r.get("mode") != "gloss" and str(x.get("en") or "-") != "-":
                out.append({"p": n, "id": str(r["id"]), "ja": r["ja"], "old": str(r.get("text") or ""), "en": x["en"], "who": x.get("who"), **({"returns": x["returns"]} if x.get("returns") else {}), **{k: x[k] for k in ("story", "voice") if x.get(k)}})
                if a.apply and not (r.get("shape") is None and not str(r.get("text") or "").strip() and not re.search(r"\w", x["en"])):
                    r["text"] = x["en"]                    # dots that `balloons` left as they are drawn stay so: there is no shape to set them in
                    r.pop("lines", None)
                    if (x.get("voice") or {}).get("style") and not r.get("style"):
                        r["style"] = x["voice"]["style"]  # one voice, one look: the pages between its lines are set by people who cannot see each other's
        if a.apply:
            write_json(job, f)
        print(f"{n}: {len(got)} lines from the chapter's script")
        for r in alone:
            print(f"  {r.get('id')} {r['ja']}: not in the script, yours to write")
        for x in over:
            print(f"  {x['n']} {x['ja']} = {x['en']}: in the script, and no region has this Japanese (a balloon missed, or two lines in one region?)")
        for c in out:
            if c["p"] == n and c.get("story"):
                print(f"  {c['id']} story: " + " | ".join(c["story"]))
            if c["p"] == n and c.get("voice"):
                v = c["voice"]
                print(f"  {c['id']} voice: {v['voice']} ({v.get('why')}), also {', '.join(v['also'][:8])}" + (f": set in style {v['style']} everywhere" if v.get("style") else ""))
            if c["p"] == n and c.get("returns"):
                print(f"  {c['id']} returns: {c['en']}  <->  " + "; ".join(f"{y['n']} {y['en']} ({y.get('why')})" for y in c["returns"][:2]))
    write_json({"changed": out, "refused": [], "chapter": True}, a.out)


def cmd_script(a) -> None:
    from .common import load_rgb, write_json
    if getattr(a, "chapter", None):
        return from_chapter(a)
    pages = []
    for f in a.jobs:
        job = json.load(open(f))
        d = os.path.dirname(os.path.abspath(f))
        src = job.get("source", "source.png")
        pages.append((os.path.basename(d), None if a.ask else load_rgb(src if os.path.isabs(src) else os.path.join(d, src)), job))
    if a.ask:                                   # for an agent that edits the script itself: the questions and the lines, no call
        rows = [{"p": n, **x} for n, _, job in pages for x in lines_of(job)]
        print(EDIT.format(notes="Notes on the series: glossary.json.\n", before="", rows="\n".join(json.dumps(x, ensure_ascii=False) for x in rows))
              .replace("Answer with a JSON list only:", "Write your answer as a JSON file, then run the same command with --answer FILE --apply instead of --ask:"))
        return
    global KEEP
    KEEP = os.path.splitext(os.path.abspath(a.out))[0] + ".answers" if a.out else None
    said = "\n".join(x["ja"] + " " + x["en"] for _, _, job in pages for x in lines_of(job))
    if a.fresh:
        got = fresh(pages, notes_from(a.glossary, said), None, a.model, a.cmd, None if a.no_check else a.checker, a.timeout)
    else:
        got = edit(pages, notes_from(a.glossary, said), None, a.model, a.cmd, None if a.no_check else a.checker, a.timeout, json.load(open(a.answer)) if a.answer else None)
    if a.apply:
        for f, (n, _, job) in zip(a.jobs, pages):
            new = {c["id"]: c["en"] for c in got["changed"] if c["p"] == n}
            for r in job["regions"]:
                if str(r.get("id")) in new:
                    r["text"] = new[str(r["id"])]
                    r.pop("lines", None)
            if new:
                write_json(job, f)
    write_json(got, a.out)
    for c in got["changed"]:
        print(f"  {c['p']} {c['id']}: {c['old']}  ->  {c['en']}")
    for c in got["refused"]:
        print(f"  {c['p']} {c['id']}: kept as it was ({c['what']}): {c['en']}")
    print(f"script: {len(got['changed'])} lines rewritten, {len(got['refused'])} proposals refused. {'Written into the jobs: letter the pages again.' if a.apply else 'Nothing changed yet (--apply writes them into the jobs).'}")
