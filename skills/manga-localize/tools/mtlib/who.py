"""Who a line belongs to: the optional `speaker`, `to` and `subject` fields of an inventory region.

Japanese leaves the subject out of a sentence, and an agent that sees four pages of a chapter often cannot know
who is meant. When it guesses wrong the English still reads well, so no later check, and no reader of the English
alone, can tell. The fields make the agent say whom it took each line to be by, to and about, and the value
`unclear` (optionally followed by the candidates: "unclear: Mio or her mother") lets it say that the page did not
settle it. This module turns each `unclear` into a question for the reviewer, and asks one more: a line whose
stated `subject` is a character on the cast sheet, and whose English uses a pronoun the sheet rules out for them.
It reads text only: no model, no picture. A region without the fields produces nothing.
"""
import re

WHO = ("speaker", "to", "subject")
ASKS = {"speaker": "who is speaking", "to": "who is being spoken to",
        "subject": "who or what the sentence is about (the Japanese leaves its subject out)"}


def unclear(value):
    """None unless VALUE says the agent could not tell; else what it added after the word (its candidates), or ''."""
    if not isinstance(value, str) or not value.strip().lower().startswith("unclear"):
        return None
    return value.strip()[len("unclear"):].strip(" :;,.-()[]")


GENDERED = ("he", "she", "him", "her", "his", "hers", "himself", "herself")


def _words(en):
    return re.findall(r"[a-z]+", str(en or "").lower().replace("’", "'"))


def _cast(characters):
    """{a name a region may use for a character: that character's entry}, for the entries that state a pronoun."""
    cast = {}
    for x in characters if isinstance(characters, list) else []:
        if isinstance(x, dict) and isinstance(x.get("pronoun"), str) and x["pronoun"].strip():
            for name in [x.get("en"), x.get("ja")] + [v for v in x.get("variants") or []]:
                if isinstance(name, str) and name.strip():
                    cast.setdefault(" ".join(name.lower().split()), x)
    return cast


def against_the_sheet(r, cast):
    """The question, or None, for one region whose `subject` is a character with a stated pronoun.
    Only the line's own stated subject is tested, so a pronoun in a line is never matched to a person by guesswork;
    and only two cases are asked about: a gendered word where the sheet withholds the pronoun (or has `they`), and
    the other sex's "he" or "she" with none of the character's own. A line that has both is left alone: it is about
    two people."""
    x = cast.get(" ".join(str(r.get("subject") or "").lower().split()))
    if not x:
        return None
    words, pronoun, name = _words(r.get("en")), x["pronoun"].strip().lower(), x.get("en") or x.get("ja")
    whose = "" if x.get("locked") else " (the sheet entry is not locked: it may be the sheet that is wrong)"
    if pronoun in ("withheld", "they"):
        hit = next((w for w in words if w in GENDERED), None)
        if hit:
            how = "withholds the pronoun of" if pronoun == "withheld" else 'has "they" for'
            return f'the cast sheet {how} {name}, and this line, whose subject the inventory gives as {name}, has "{hit}"{whose}'
    elif pronoun in ("he", "she"):
        other = "she" if pronoun == "he" else "he"
        if other in words and pronoun not in words:
            return f'the cast sheet has {name} as "{pronoun}", and this line, whose subject the inventory gives as {name}, says "{other}"{whose}'
    return None


def questions(regs_of, characters=None):
    """(page id, region id, the question): one for every region with `unclear` in one of its who-fields, and one
    for every region whose English goes against the cast sheet's pronoun for its stated subject.
    REGS_OF is {page id: {region id: region}} as review.py builds it; CHARACTERS the glossary's list."""
    cast = _cast(characters)
    for pid, regs in regs_of.items():
        for rid, r in regs.items():
            parts = [ASKS[k] + (f" ({hint})" if hint else "") for k in WHO for hint in [unclear(r.get(k))] if hint is not None]
            if parts:
                yield pid, rid, "the agent could not tell " + ", or ".join(parts) + ": check that the English has the right person"
            say = against_the_sheet(r, cast) if cast else None
            if say:
                yield pid, rid, say
