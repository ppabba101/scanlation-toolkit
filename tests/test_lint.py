"""`mt lint`: faults in a page's English that a rule can name. Made-up lines only; no model, no network."""
import json
import os
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
from mtlib import lint  # noqa: E402

MT = [sys.executable, os.path.join(TOOLS, "mt.py")]


def mt(cwd, *args):
    return subprocess.run(MT + [str(a) for a in args], cwd=cwd, capture_output=True, text=True)


def region(rid, text, ja="こんにちは", **more):
    return {"id": rid, "ja": ja, "text": text, **more}


def codes(findings, rid=None):
    return sorted(f["code"] for f in findings if rid is None or f["region"] == rid)


def find(job, **kw):
    return lint.text_findings(job, **kw)


# ------------------------------------------------------------------------------------------------ one line, one rule

@pytest.mark.parametrize("text, code, write", [
    ("WAIT....", "ellipsis", "WAIT..."),
    ("WAIT..", "ellipsis", "WAIT..."),
    ("WAIT…", "ellipsis", "WAIT..."),
    ("WAIT. . .", "ellipsis", "WAIT..."),
    ("LISTEN---", "dash", "LISTEN--"),
    ("YOU DID WHAT!?", "interrobang-order", "YOU DID WHAT?!"),
    ("YOU DID WHAT!!?", "interrobang-order", "YOU DID WHAT?!!"),
    ("LET'S GO  HOME", "double-space", "LET'S GO HOME"),
    ("LET'S GO HOME ", "double-space", "LET'S GO HOME"),
    ("LET'S GO HOME !", "space-before-punct", "LET'S GO HOME!"),
    ("WELL , I NEVER", "space-before-punct", "WELL, I NEVER"),
    ("I DON'T KNOW ...", "space-before-punct", "I DON'T KNOW..."),
    ("I SAW THE THE DOG", "repeated-word", "I SAW THE DOG"),
])
def test_a_fault_is_named_and_carries_the_corrected_line(text, code, write):
    got = find({"regions": [region("b1", text)]})
    assert codes(got) == [code], got
    f = got[0]
    assert f["region"] == "b1" and f["level"] == "error" and f["text"] == text.replace("\n", " / ") and f["reason"]
    assert f["replace"] == write


@pytest.mark.parametrize("text, code", [
    ("NO... (I THINK", "unpaired"),
    ("HE SAID \"NO AND LEFT", "unpaired"),
    ("AND THAT WAS THAT.\"", "unpaired"),
    ("WAIT - WHAT", "dash"),
    ("HELLO<br>THERE", "markup-leak"),
    ("HELLO **THERE**", "markup-leak"),
    ("HELLO\\nTHERE", "markup-leak"),
    ("HELLO, {name}!", "markup-leak"),
    ("[TODO: translate]", "markup-leak"),
    ("EN: HELLO THERE", "markup-leak"),
    ("null", "markup-leak"),
    ("HELLO&nbsp;THERE", "markup-leak"),
])
def test_a_fault_with_no_certain_correction_is_named_without_one(text, code):
    got = find({"regions": [region("b1", text)]})
    assert codes(got) == [code] and "replace" not in got[0], got


@pytest.mark.parametrize("text", [
    "WAIT...", "...AND THEN?", "I... I DON'T KNOW.", "END. ...AND THEN", "HA HA HA!", "NO NO NO!", "I KNOW THAT THAT IS SO.",
    "WHAT?!", "REALLY?!!", "WELL-KNOWN", "IT'S 3 - 2 TO US", "1990–1995", "U.S.A.", "IT COSTS $5.50, 100% SURE",
    "<I AM NOT FROM HERE>", "TODO-SAN!", "NONE.", "(HE'S LATE.)", "\"THE CITY SLEPT.", "HE SAID \"NO\" AND LEFT.",
    "WAIT--WHAT?", "SO THE THEATER IS OPEN", "...", "!!", "?",
])
def test_ordinary_lettering_is_left_alone(text):
    assert find({"regions": [region("b1", text)]}) == []


def test_every_certain_correction_on_a_line_is_in_each_replacement():
    """Confirming one finding must not put back what another on the same line would have corrected."""
    got = find({"regions": [region("b1", "WAIT ....  WHAT !?")]})
    assert codes(got) == ["double-space", "ellipsis", "interrobang-order", "space-before-punct"]
    assert {f["replace"] for f in got} == {"WAIT... WHAT?!"}


# ------------------------------------------------------------------------------------------------ forced lines

def test_punctuation_alone_on_a_forced_line_joins_the_line_above():
    got = find({"regions": [region("b1", "REALLY ?!", lines=["REALLY", "?!"])]})
    assert codes(got) == ["lone-punct-line"] and got[0]["replace"] == "REALLY?!"
    got = find({"regions": [region("b1", "IS THAT SO?!", lines=["IS THAT", "SO", "?!"])]})
    assert got[0]["replace"] == "IS THAT\nSO?!", "the breaks that were right are kept"
    assert find({"regions": [region("b1", "... WHAT?", lines=["...", "WHAT?"])]}) == [], "a beat of silence on its own line is deliberate"
    assert find({"regions": [region("b1", "!!", lines=["!!"])]}) == []


def test_a_doubled_word_across_a_forced_break_keeps_the_break():
    got = find({"regions": [region("b1", "I SAW THE THE DOG", lines=["I SAW THE", "THE DOG"])]})
    assert codes(got) == ["repeated-word"] and "across a line break" in got[0]["reason"] and got[0]["replace"] == "I SAW THE\nDOG"


def test_a_forced_break_inside_a_glossary_name_is_reported():
    gl = {"characters": [{"ja": "x", "en": "Tessa Marlow", "variants": ["Tess"]}, {"ja": "y", "en": "Hoshigaki"}],
          "terms": [{"ja": "z", "en": "Student Council"}]}
    got = find({"regions": [region("b1", "x", lines=["IT WAS TESSA", "MARLOW AGAIN"])]}, glossary=gl)
    assert codes(got) == ["name-split"] and "Tessa Marlow" in got[0]["reason"] and got[0]["level"] == "question" and "neither size nor room" in got[0]["reason"]
    # a long title breaks naturally in front of "of": set whole on one line it came out smaller, narrowed and close to the outline
    gl["characters"].append({"ja": "t", "en": "Left Warden of Dawn"})
    assert find({"regions": [region("b1", "x", lines=["SAY, LEFT WARDEN", "OF DAWN."])]}, glossary=gl) == []
    assert codes(find({"regions": [region("b1", "x", lines=["SAY, LEFT", "WARDEN OF DAWN."])]}, glossary=gl)) == ["name-split"]
    # A name alone, broken once with a hyphen, is what the name rule prescribes where one line would be undersized:
    # it is asked about, not refused. (It used to be an error telling the agent to set the name smaller on one line.)
    got = find({"regions": [region("b1", "x", lines=["HOSHI-", "GAKI!"])]}, glossary=gl)
    assert codes(got) == ["name-split"] and got[0]["level"] == "question" and "broken once" in got[0]["reason"]
    assert "smaller on one line" not in got[0]["reason"] and "UNDERSIZED" in got[0]["reason"]
    # hyphenated inside a longer line it is still an error
    got = find({"regions": [region("b1", "x", lines=["HELLO HOSHI-", "GAKI, HOW ARE", "YOU TODAY?"])]}, glossary=gl)
    assert [(f["code"], f["level"]) for f in got if f["code"] == "name-split"] == [("name-split", "error")], got
    assert "stands alone" in got[0]["reason"]
    # broken twice, alone or in a longer line: the rule is to break a name ONCE
    for lines in (["HO-", "SHI-", "GAKI!"], ["HELLO HO-", "SHI-", "GAKI, HOW ARE YOU?"]):
        got = find({"regions": [region("b1", "x", lines=lines)]}, glossary=gl)
        assert [(f["code"], f["level"]) for f in got] == [("name-split", "error")] and "broken 2 times" in got[0]["reason"], (lines, got)
    ok = [["HOSHIGAKI-", "SAN IS LATE"], ["TESSA MARLOW", "IS LATE"], ["THE STUDENT", "COUNCIL MET"], ["TESSA", "IS HERE"],
          ["HO-", "SHI-", "MOTO IS LATE"]]
    for lines in ok:
        assert find({"regions": [region("b1", "x", lines=lines)]}, glossary=gl) == [], lines
    assert find({"regions": [region("b1", "x", lines=["IT WAS TESSA", "MARLOW AGAIN"])]}) == [], "no glossary, no names"


# ------------------------------------------------------------------------------------------------ dashes

def test_a_page_that_writes_a_dash_two_ways_is_told_which_lines_differ():
    job = {"regions": [region("b1", "WAIT--"), region("b2", "BUT--"), region("b3", "NO—"), region("b4", "FINE.")]}
    got = find(job)
    assert [(f["region"], f["code"], f.get("replace")) for f in got] == [("b3", "dash", "NO--")]
    assert "two ways" in got[0]["reason"]
    one_way = {"regions": [region("b1", "WAIT—"), region("b2", "BUT—")]}
    assert find(one_way) == [], "one way of writing a dash is not a fault, whichever it is"
    assert [(f["region"], f["replace"]) for f in find(one_way, dash="double")] == [("b1", "WAIT--"), ("b2", "BUT--")]
    assert [(f["region"], f["replace"]) for f in find(job, dash="em")] == [("b1", "WAIT—"), ("b2", "BUT—")]
    # three hyphens become the dash the page already uses
    got = find({"regions": [region("b1", "WAIT—"), region("b2", "BUT---")]})
    assert [(f["region"], f["replace"]) for f in got] == [("b2", "BUT—")]


# ------------------------------------------------------------------------------------------------ what is not prose

def test_sound_effects_and_drawn_text_are_read_for_leaked_markup_only():
    job = {"regions": [region("s1", "BOOM !!", mode="place", size=40, center=[10, 10]),
                       region("s2", "KRAK....", font="sfx"),
                       region("d1", "NOOO !?", drawn=True),
                       region("b9", "AAAH !?")],
           "sfx": [{"id": "s3", "ja": "ドン", "text": "THUD....."}, {"id": "s4", "ja": "ガ", "text": "<b>KLANG</b>"}]}
    inv = {"regions": [{"id": "b9", "kind": "drawn", "box": [0, 0, 5, 5]}], "effects": [{"id": "s5", "box": [0, 0, 5, 5], "text": "FWIP  !?"}]}
    got = find(job, inventory=inv)
    assert [(f["region"], f["code"]) for f in got] == [("s4", "markup-leak")]
    assert codes(find(job)) == ["interrobang-order", "markup-leak", "space-before-punct"], "without the inventory b9 is an ordinary line"


def test_a_region_left_as_drawn_and_a_short_wording_are_handled():
    job = {"regions": [region("b1", ""), region("b2", "A LONG LINE THAT IS FINE.", text_short="SHORT ...."), {"id": "b3", "skip": True, "text": "X  Y"}]}
    got = find(job)
    assert codes(got) == ["ellipsis", "space-before-punct"] and all("text_short" in f["reason"] and "replace" not in f for f in got)


# ------------------------------------------------------------------------------------------------ questions

def test_a_figure_in_the_japanese_with_none_in_the_english_is_a_question():
    def gone(ja, en):
        return lint.missing_numbers(ja, en)
    assert gone("3時に来て", "COME AT NOON") == ["3"]
    assert gone("２５歳です", "I'M OLD") == ["25"], "full-width digits count"
    assert gone("100点だ", "PERFECT!") == ["100"]
    for ja, en in [("3時に来て", "COME AT THREE"), ("3時に来て", "COME AT 3"), ("25歳です", "I'M TWENTY-FIVE"), ("2人で", "THE BOTH OF US"),
                   ("1人で行く", "I'LL GO ALONE"), ("3万円", "THIRTY THOUSAND YEN"), ("1,500円", "FIFTEEN HUNDRED YEN"), ("10000円", "10,000 YEN"),
                   ("17歳", "A SEVENTEEN-YEAR-OLD"), ("30分後", "IN HALF AN HOUR"), ("3.5キロ", "THREE AND A HALF KILOS"), ("13日", "THE 13TH"),
                   ("三人で", "NOBODY")]:
        assert gone(ja, en) == [], (ja, en)
    got = find({"regions": [region("b1", "COME AT NOON", ja="3時に来て")]})
    assert codes(got) == ["number-missing"] and got[0]["level"] == "question"


def test_a_line_far_longer_or_shorter_than_the_pages_others_for_its_japanese_is_a_question():
    usual = [region(f"b{i}", "THIS IS ABOUT THE USUAL LENGTH", ja="これは普通の長さの文です") for i in range(5)]
    dropped = region("b8", "YES.", ja="それは本当に素晴らしい考えだと私は思いますよ")
    padded = region("b9", "WELL NOW, I REALLY COULD NOT POSSIBLY SAY ONE WAY OR THE OTHER ABOUT ANY OF THAT, YOU SEE", ja="さあどうかな")
    got = find({"regions": usual + [dropped, padded]})
    assert [(f["region"], f["code"], f["level"]) for f in got] == [("b8", "length-ratio", "question"), ("b9", "length-ratio", "question")]
    assert "dropped" in got[0]["reason"] and "added" in got[1]["reason"]
    assert find({"regions": usual + [region("b8", "HUH?", ja="え？")]}) == [], "a short reply varies freely"
    assert find({"regions": usual[:3] + [dropped]}) == [], "too few lines to say what is usual on this page"


# ------------------------------------------------------------------------------------------------ spelling

def test_spelling_is_skipped_and_says_so_when_no_word_list_is_installed(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "spellchecker", None)            # as on a machine without the optional package
    known, _, why = lint.word_list(None)
    assert known is None and "pyspellchecker" in why and "--words" in why
    assert lint.word_list(None, use_package=False)[0] is None


def test_spelling_against_a_word_list_accepts_the_glossary_and_what_is_not_a_word(tmp_path):
    words = tmp_path / "words.txt"
    words.write_text("\n".join(["received", "letter", "have", "your", "what", "going", "there", "this", "that", "from", "said", "they"]))
    known, suggest, source = lint.word_list([str(words)])
    gl = {"characters": [{"ja": "x", "en": "Hoshigaki"}], "terms": [{"ja": "y", "en": "Kendo Club", "variants": ["the Dojo"]}]}
    job = {"regions": [region("b1", "I RECIEVED YOUR LETTER, HOSHIGAKI-SAN."),
                       region("b2", "W-WHAT?! NOOOO! GOIN' THERE, 'CAUSE THEY'VE SAID... UGH."),
                       region("b3", "THE KENDO CLUB'S DOJO HAVEN'T"),
                       region("s1", "KRAKKOOM", font="sfx")]}
    got = find(job, glossary=gl, known=known, suggest=suggest)
    assert [(f["region"], f["code"], f["level"]) for f in got] == [("b1", "spelling", "question")]
    assert "RECIEVED" in got[0]["reason"] and "replace" not in got[0] and "12 words" in source


def test_spelling_uses_the_optional_package_when_it_is_there(monkeypatch):
    """The real package is not needed for the suite: this stands in for it with the two calls the rule makes."""
    class SpellChecker:
        def unknown(self, ws):
            return {w for w in ws if w not in ("received", "your", "letter")}

        def correction(self, w):
            return {"recieved": "received"}.get(w)
    monkeypatch.setitem(sys.modules, "spellchecker", types.SimpleNamespace(SpellChecker=SpellChecker))
    known, suggest, source = lint.word_list(None)
    got = find({"regions": [region("b1", "I RECIEVED YOUR LETTER")]}, known=known, suggest=suggest)
    assert source == "pyspellchecker" and codes(got) == ["spelling"] and "RECEIVED?" in got[0]["reason"]


# ------------------------------------------------------------------------------------------------ the command

def test_the_command_lists_findings_writes_them_and_fails_only_on_a_line_to_correct(tmp_path):
    job = {"regions": [region("b1", "WAIT...."), region("b2", "COME AT NOON", ja="3時に来て"), region("b3", "FINE.")]}
    (tmp_path / "job.json").write_text(json.dumps(job, ensure_ascii=False))
    r = mt(tmp_path, "lint", "job.json", "--no-spell", "--json", "work/lint.json")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "! b1" in r.stdout and "ellipsis" in r.stdout and "write: WAIT..." in r.stdout and "? b2" in r.stdout
    assert "3 line(s)" in r.stdout and "not run: spelling" in r.stdout and "not run: name-split" in r.stdout
    got = json.load(open(tmp_path / "work" / "lint.json"))
    assert got["errors"] == 1 and got["questions"] == 1 and set(got["skipped"]) == {"spelling", "name-split"}
    assert [(f["region"], f["code"], f["level"]) for f in got["findings"]] == [("b1", "ellipsis", "error"), ("b2", "number-missing", "question")]
    assert json.load(open(tmp_path / "job.json")) == job, "lint never changes the job"

    job["regions"][0]["text"] = "WAIT..."
    (tmp_path / "job.json").write_text(json.dumps(job, ensure_ascii=False))
    r = mt(tmp_path, "lint", "job.json", "--no-spell")
    assert r.returncode == 0 and "1 question" in r.stdout, "a question alone does not fail the page"
    job["regions"][1]["text"] = "COME AT THREE"
    (tmp_path / "job.json").write_text(json.dumps(job, ensure_ascii=False))
    r = mt(tmp_path, "lint", "job.json", "--no-spell")
    assert r.returncode == 0 and "clean" in r.stdout, r.stdout


def test_the_command_finds_the_inventory_and_the_glossary_where_a_run_keeps_them(tmp_path):
    page = tmp_path / "group" / "p001"
    page.mkdir(parents=True)
    (page / "job.json").write_text(json.dumps({"regions": [region("b1", "x", lines=["HELLO HOSHI-", "GAKI, HOW ARE", "YOU TODAY?"]), region("b2", "ZAAA !?")]}))
    (page / "inventory.json").write_text(json.dumps({"regions": [{"id": "b2", "kind": "drawn", "box": [0, 0, 9, 9]}]}))
    (tmp_path / "group" / "glossary.json").write_text(json.dumps({"characters": [{"ja": "x", "en": "Hoshigaki"}]}))
    r = mt(page, "lint", "job.json", "--no-spell")
    assert r.returncode == 1 and "name-split" in r.stdout and "b2" not in r.stdout and "not run: name-split" not in r.stdout, r.stdout
    r = mt(page, "lint", "nothing.json")
    assert r.returncode != 0 and "job.json" in r.stderr
    r = mt(page, "lint", "job.json", "--glossary", "missing.json")
    assert r.returncode != 0 and "glossary" in r.stderr
