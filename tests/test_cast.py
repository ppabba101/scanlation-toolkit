"""The cast sheet: typed fields on a character's glossary entry. Made-up characters, no model, no paid call."""
import json
import os
import sys

from test_runner import make_run, rig

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
import review  # noqa: E402

MIO = {"ja": "ミオ", "en": "Mio", "note": "deckhand, the lead", "pronoun": "she", "first_person": "あたし: plain I, contractions always",
       "speech": "short sentences; never swears", "address": {"Doi": "Captain, never his name"},
       "voice": ["AYE, CAPTAIN. BY THE BELL."]}


def merge(root, proposals, gid="ch1-01"):
    gd = root / "groups" / gid
    gd.mkdir(parents=True, exist_ok=True)
    json.dump(proposals, open(gd / "proposals.json", "w"), ensure_ascii=False)
    n = rig.Run(str(root)).merge_glossary(str(gd), gid)
    return n, json.load(open(root / "glossary.json"))


def test_a_new_character_keeps_its_cast_fields_but_not_voice_lines_from_an_agent(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    n, gl = merge(root, {"characters": [{**MIO, "cast_from": {"pronoun": "the reviewer"}, "locked": True}]})
    want = {k: v for k, v in MIO.items() if k != "voice"}
    assert n == 1 and gl["characters"] == [{**want, "from": "ch1-01"}], "voice lines are the reviewer's: unreviewed lines are not examples"


def test_a_proposal_fills_what_an_entry_lacks_and_changes_nothing_that_is_there(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    json.dump({"characters": [{"ja": "ミオ", "en": "Mio", "pronoun": "she", "speech": "short sentences"}, {"ja": "ドイ", "en": "Doi"}],
               "terms": [{"ja": "鐘", "en": "the bell"}]}, open(root / "glossary.json", "w"), ensure_ascii=False)
    n, gl = merge(root, {"characters": [{"ja": "ミオ", "en": "Mio-chan", "pronoun": "he", "speech": "long speeches", "first_person": "あたし: plain I",
                                         "voice": ["I NEVER SAID THAT"]},
                                        {"ja": "ドイ", "en": "Doi", "pronoun": "withheld", "address": ["a list is not an address"], "speech": ""}],
                         "terms": [{"ja": "鐘", "en": "the bell", "pronoun": "it"}]}, gid="ch1-02")
    mio, doi = gl["characters"]
    assert n == 2
    assert mio == {"ja": "ミオ", "en": "Mio", "pronoun": "she", "speech": "short sentences", "first_person": "あたし: plain I",
                   "cast_from": {"first_person": "ch1-02"}}
    assert doi == {"ja": "ドイ", "en": "Doi", "pronoun": "withheld", "cast_from": {"pronoun": "ch1-02"}}
    assert gl["terms"] == [{"ja": "鐘", "en": "the bell"}], "only characters have a cast sheet"
    log = (root / "run.log").read_text()
    assert "proposes pronoun 'he' for Mio; the glossary has 'she', kept" in log and log.count("proposes pronoun") == 1
    assert merge(root, {"characters": [{"ja": "ドイ", "en": "Doi", "pronoun": "he"}]}, gid="ch1-03")[1]["characters"][1]["pronoun"] == "withheld"


def test_a_locked_character_is_never_added_to(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    locked = {"ja": "ミオ", "en": "Mio", "locked": True, "by": "reviewer"}
    json.dump({"characters": [locked]}, open(root / "glossary.json", "w"), ensure_ascii=False)
    n, gl = merge(root, {"characters": [{"ja": "ミオ", "en": "Mio", "pronoun": "he", "speech": "gruff"}]})
    assert n == 0 and gl["characters"] == [locked]


def test_a_glossary_with_no_cast_fields_merges_as_it_always_did(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    before = {"characters": [{"ja": "ミオ", "en": "Mio", "note": "the lead"}], "terms": [], "signs": [], "effects": []}
    json.dump(before, open(root / "glossary.json", "w"), ensure_ascii=False)
    stamp = os.path.getmtime(root / "glossary.json")
    n, gl = merge(root, {"characters": [{"ja": "ミオ", "en": "Mio", "note": "another note"}]})
    assert n == 0 and gl == before and os.path.getmtime(root / "glossary.json") == stamp and not (root / "run.log").exists()


def test_a_reviewers_rename_keeps_the_characters_cast_sheet_and_locks_it(tmp_path):
    rv = review.Review(str(tmp_path / "run"))
    review.dump({"characters": [{**MIO, "en": "Myo", "cast_from": {"speech": "ch1-01"}}, {"ja": "ドイ", "en": "Doi", "pronoun": "he"}]}, rv.glossary_path())
    rv.rule("Mio", was=["Myo"], section="characters")
    doi, mio = json.load(open(rv.glossary_path()))["characters"]
    assert doi == {"ja": "ドイ", "en": "Doi", "pronoun": "he"}
    assert mio == {"ja": "ミオ", "en": "Mio", "was": ["Myo"], "locked": True, "by": "reviewer", "note": MIO["note"], "pronoun": "she",
                   "first_person": MIO["first_person"], "speech": MIO["speech"], "address": MIO["address"], "voice": MIO["voice"],
                   "cast_from": {"speech": "ch1-01"}}


def test_a_rule_keeps_every_field_of_the_entry_it_replaces_that_it_was_not_asked_to_change(tmp_path):
    rv = review.Review(str(tmp_path / "run"))
    old = {"ja": "ドイ", "en": "Doy", "note": "the captain", "variants": ["Doi-san", "Doi", "Cap"], "was": ["Doee"], "from": "ch1-01", "pronoun": "he"}
    review.dump({"characters": [old, {"ja": "ミオ", "en": "Mio", "note": "the lead"}], "terms": [{"ja": "鐘", "en": "the bell", "note": "ship's bell"}]},
                rv.glossary_path())
    rv.rule("Doi", was=["Doy"], section="characters")              # the rule names the wrong rendering only
    mio, doi = json.load(open(rv.glossary_path()))["characters"]
    assert mio == {"ja": "ミオ", "en": "Mio", "note": "the lead"}, "an entry the rule is not about is untouched"
    assert doi == {"ja": "ドイ", "en": "Doi", "was": ["Doee", "Doy"], "locked": True, "by": "reviewer", "note": "the captain",
                   "variants": ["Doi-san", "Cap"], "from": "ch1-01", "pronoun": "he"}
    rv.rule("the Bell", ja="鐘", section="terms")                   # found by its Japanese; a new Japanese spelling replaces the old one
    assert json.load(open(rv.glossary_path()))["terms"] == [{"ja": "鐘", "en": "the Bell", "was": [], "locked": True, "by": "reviewer", "note": "ship's bell"}]
    rv.rule("Dooy", was=["Doi", "Cap"], ja="土井", section="characters")   # what the rule does state replaces what was there
    doi = json.load(open(rv.glossary_path()))["characters"][-1]
    assert doi["ja"] == "土井" and doi["en"] == "Dooy" and doi["was"] == ["Doee", "Doy", "Doi", "Cap"] and doi["variants"] == ["Doi-san"]
    assert doi["note"] == "the captain" and doi["pronoun"] == "he" and len(json.load(open(rv.glossary_path()))["characters"]) == 2
