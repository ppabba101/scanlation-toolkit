"""The cast sheet: the typed fields a glossary `characters` entry may carry, and how agents' proposals may add to them.

  pronoun       the English pronoun for the character: he, she, they; or `withheld` when the story hides it
  first_person  the Japanese self-reference and how it is voiced in English
  speech        habits to keep: register, tics, sentence endings
  address       what this character calls other people, honorifics included ({"<their name>": "<what>"} or one line)
  voice         two or three English lines a person approved as sounding like the character

Agents working apart misgender a character, change what one calls another between groups, and let a voice drift;
the sheet is where those are decided once (SERIES.md, "The cast sheet"). The runner's part is small and one-way: a
proposal may supply a field an entry lacks, never change one that is there, and never touch an entry the reviewer
locked. `voice` is the reviewer's alone, because unreviewed lines used as examples pass their mistakes on.
"""
FILLABLE = ("pronoun", "first_person", "speech", "address")       # what a proposal may supply
REVIEWER = ("voice", "cast_from")                                 # what it may not: dropped from every proposal
FIELDS = FILLABLE + ("voice",)


def fill(row, proposal, gid, say=None):
    """Add to ROW the cast fields PROPOSAL has and ROW lacks; the number added. Where each came from is kept under
    `cast_from`. A different pronoun for a character who has one is not taken, and is logged: two readers disagreeing
    about who someone is, is worth a person's look."""
    if row.get("locked"):
        return 0
    n = 0
    for f in FILLABLE:
        v = proposal.get(f)
        if not v or not isinstance(v, (str, dict)):
            continue
        if row.get(f):
            if f == "pronoun" and say and str(v).strip().lower() != str(row[f]).strip().lower():
                say(gid, f"proposes pronoun {str(v)[:20]!r} for {row.get('en') or row.get('ja')}; the glossary has {str(row[f])[:20]!r}, kept")
            continue
        row[f] = v
        row.setdefault("cast_from", {})[f] = gid
        n += 1
    return n
