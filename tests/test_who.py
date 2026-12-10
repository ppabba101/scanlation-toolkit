"""Speaker, addressee and omitted subject per line, and the reviewer's question when the agent wrote `unclear`.
Made-up pages, no model, no paid call."""
import json
import os
import sys

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(os.path.dirname(TOOLS), "..", "..", "examples"))
import review  # noqa: E402
from demo_pages import B2, make_page  # noqa: E402
from mtlib import who  # noqa: E402


def page(tmp_path, name, **fields):
    """A drawn, lettered page whose inventory gives region id -> who-fields."""
    d = str(tmp_path / "ch1" / name)
    make_page(d)
    inv = json.load(open(os.path.join(d, "inventory.json")))
    for e in inv["regions"] + inv["sfx"]:
        e.update(fields.get(e["id"], {}))
    json.dump(inv, open(os.path.join(d, "inventory.json"), "w"), ensure_ascii=False)
    return d


def test_unclear_in_any_who_field_becomes_one_question_for_the_reviewer(tmp_path):
    asked = page(tmp_path, "p001", b1={"speaker": "Mio", "to": "Doi"},
                 b2={"speaker": "Doi", "to": "Unclear: Mio or Ren", "subject": "unclear"})
    quiet = page(tmp_path, "p002", b1={"speaker": "Mio", "to": "Doi", "subject": "Sota"}, b2={"speaker": "an unclear voice from the hold"})
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([asked, quiet]) == (2, 1)
    n = next(iter(rv.notes().values()))
    assert (n["page"], n["region"], n["status"], n["by"], n["kind"], n["box"]) == ("ch1/p001", "b2", "proposed", "check:who", "wording", list(B2))
    assert n["say"] == ("the agent could not tell who is being spoken to (Mio or Ren), or who or what the sentence is about "
                        "(the Japanese leaves its subject out): check that the English has the right person")
    assert "replace" not in n, "it is a question: no wording is proposed, nothing is changed"
    regs = rv.regions(rv.page("ch1/p001"))
    assert (regs["b1"]["speaker"], regs["b1"]["to"]) == ("Mio", "Doi") and "subject" not in regs["b1"]
    assert rv.index([]) == (2, 0), "asked once"
    rv.status(n["id"], "dismissed")
    assert rv.index([]) == (2, 0), "and not again once the reviewer has said the English is right"


def test_pages_without_the_fields_raise_no_question(tmp_path):
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([page(tmp_path, "p001"), page(tmp_path, "p002", b1={"speaker": 7, "to": None, "subject": ["unclear"]})]) == (2, 0)
    assert all(k not in r for r in rv.regions(rv.page("ch1/p002")).values() for k in who.WHO)


def test_a_line_the_reviewer_reworded_is_not_asked_about_again(tmp_path):
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([page(tmp_path, "p001", b1={"speaker": "unclear"})])[1] == 1
    asked = next(iter(rv.notes().values()))
    fix = rv.new_note("ch1/p001", "wording", "b1", replace="HELLO, CAPTAIN", say="it is Mio speaking")
    assert rv.apply(fix["id"]) == "applied"
    rv.accept(fix["id"])
    rv.status(asked["id"], "dismissed")
    assert rv.index([])[1] == 0, "the inventory still says unclear, but a person has worded the line since"


def test_a_drawn_line_is_asked_about_as_wording_too(tmp_path):
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([page(tmp_path, "p001", s1={"speaker": "unclear"})])[1] == 1
    n = next(iter(rv.notes().values()))
    assert n["region"] == "s1" and n["kind"] == "wording" and "who is speaking" in n["say"]


def test_what_counts_as_unclear():
    assert who.unclear("unclear") == "" and who.unclear(" UNCLEAR (Mio, or her mother) ") == "Mio, or her mother"
    assert who.unclear("Mio") is None and who.unclear("not unclear") is None and who.unclear(None) is None and who.unclear(["unclear"]) is None


# ---- a pronoun that goes against the cast sheet, for the line's own stated subject

SHEET = {"characters": [{"ja": "水先人", "en": "the pilot", "pronoun": "withheld", "locked": True},
                        {"ja": "ミオ", "en": "Mio", "variants": ["Mi"], "pronoun": "she"},
                        {"ja": "ドイ", "en": "Doi"}]}


def ask(tmp_path, lines):
    """Index one drawn page per (English of b2, its who-fields); the questions raised, as (page, region, words)."""
    dirs = []
    for i, (text, fields) in enumerate(lines, 1):
        d = str(tmp_path / "ch1" / f"p{i:03d}")
        make_page(d, text2=text)
        inv = json.load(open(os.path.join(d, "inventory.json")))
        inv["regions"][0].update(subject="The  Pilot")              # b1 reads HELLO THERE: "he" inside a word is not a pronoun
        inv["regions"][1].update(fields)
        json.dump(inv, open(os.path.join(d, "inventory.json"), "w"), ensure_ascii=False)
        dirs.append(d)
    rv = review.Review(str(tmp_path / "run"))
    review.dump(SHEET, rv.glossary_path())
    rv.index(dirs)
    return rv, sorted((n["page"], n["region"], n["say"]) for n in rv.notes().values() if n["by"] == "check:who")


def test_a_gendered_pronoun_for_a_character_whose_pronoun_is_withheld_is_a_question(tmp_path):
    rv, asked = ask(tmp_path, [("HE'S LATE AGAIN", {"subject": "the pilot"}),            # asked
                               ("THE PILOT IS LATE AGAIN", {"subject": "the pilot"}),    # no pronoun: fine
                               ("HE IS LATE AGAIN", {"subject": "Doi"}),                 # Doi has no pronoun on the sheet
                               ("HE IS LATE AGAIN", {"speaker": "the pilot"}),           # the pilot speaks of someone else
                               ("TELL HER I'M LATE", {"subject": "水先人", "to": "Mio"})])  # asked: named by the source text
    assert [(p, r) for p, r, _ in asked] == [("ch1/p001", "b2"), ("ch1/p005", "b2")]
    assert asked[0][2] == 'the cast sheet withholds the pronoun of the pilot, and this line, whose subject the inventory gives as the pilot, has "he"'
    assert 'has "her"' in asked[1][2]
    n = next(n for n in rv.notes().values() if n["page"] == "ch1/p001" and n["by"] == "check:who")
    assert n["status"] == "proposed" and n["kind"] == "wording" and "replace" not in n, "a question: the line is not reworded by a check"


def test_the_other_sexes_pronoun_for_a_character_is_a_question_unless_the_line_has_both(tmp_path):
    _, asked = ask(tmp_path, [("HE IS LATE AGAIN", {"subject": "mi"}),                   # asked: Mio is "she" (a variant names her)
                              ("SHE IS LATE AGAIN", {"subject": "Mio"}),                 # right
                              ("SHE SAID HE WAS LATE", {"subject": "Mio"}),              # two people in the line: left alone
                              ("HIS BOAT IS LATE AGAIN", {"subject": "Mio"}),            # "his" may be anyone's: only he/she is tested
                              ("HE IS LATE AGAIN", {"subject": "unclear: Mio or Doi"})])  # not a name: the unclear question only
    assert [(p, r) for p, r, s in asked if "cast sheet" in s] == [("ch1/p001", "b2")]
    assert asked[0][2] == ('the cast sheet has Mio as "she", and this line, whose subject the inventory gives as Mio, says "he" '
                           "(the sheet entry is not locked: it may be the sheet that is wrong)")
    assert [(p, r) for p, r, s in asked if "could not tell" in s] == [("ch1/p005", "b2")]


def test_without_a_cast_sheet_or_without_subjects_no_pronoun_is_asked_about(tmp_path):
    rv = review.Review(str(tmp_path / "run"))
    d = page(tmp_path, "p001", b2={"subject": "the pilot"})
    assert rv.index([d]) == (1, 0), "no glossary: nothing to go against"
    review.dump(SHEET, rv.glossary_path())
    d2 = str(tmp_path / "ch1" / "p002")
    make_page(d2, text2="HE IS LATE AGAIN")
    rv.index([d2])                                                  # (the two pages word one line differently: that check still asks)
    assert [n["by"] for n in rv.notes().values()] == ["check:consistency"], \
        "a sheet, but the inventory names no subject: a pronoun is never matched to a person by guesswork"
