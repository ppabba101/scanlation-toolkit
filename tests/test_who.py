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
