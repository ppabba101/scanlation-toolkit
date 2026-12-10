"""Who a line belongs to: the optional `speaker`, `to` and `subject` fields of an inventory region.

Japanese leaves the subject out of a sentence, and an agent that sees four pages of a chapter often cannot know
who is meant. When it guesses wrong the English still reads well, so no later check, and no reader of the English
alone, can tell. The fields make the agent say whom it took each line to be by, to and about, and the value
`unclear` (optionally followed by the candidates: "unclear: Mio or her mother") lets it say that the page did not
settle it. This module turns each `unclear` into a question for the reviewer. It reads text only: no model, no
picture. A region without the fields produces nothing.
"""
WHO = ("speaker", "to", "subject")
ASKS = {"speaker": "who is speaking", "to": "who is being spoken to",
        "subject": "who or what the sentence is about (the Japanese leaves its subject out)"}


def unclear(value):
    """None unless VALUE says the agent could not tell; else what it added after the word (its candidates), or ''."""
    if not isinstance(value, str) or not value.strip().lower().startswith("unclear"):
        return None
    return value.strip()[len("unclear"):].strip(" :;,.-()[]")


def questions(regs_of):
    """(page id, region id, the question) for every region with `unclear` in one of its who-fields.
    REGS_OF is {page id: {region id: region}} as review.py builds it."""
    for pid, regs in regs_of.items():
        for rid, r in regs.items():
            parts = [ASKS[k] + (f" ({hint})" if hint else "") for k in WHO for hint in [unclear(r.get(k))] if hint is not None]
            if parts:
                yield pid, rid, "the agent could not tell " + ", or ".join(parts) + ": check that the English has the right person"
