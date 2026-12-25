"""`mt secondread --translation`: a second model checks the English against the Japanese, and what it finds reaches
the reviewer as questions. Drawn pages and a stand-in reader on 127.0.0.1 only: no model, no paid call."""
import argparse
import base64
import io
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import review  # noqa: E402
import run as rig  # noqa: E402
from demo_pages import make_page  # noqa: E402
from mtlib import judge  # noqa: E402
from test_runner import make_run  # noqa: E402

POLARITY = {"region": "b2", "category": "polarity", "reason": "The Japanese says he is late; the English denies it.",
            "evidence": "遅い has no negative ending, and the speaker is pointing at the clock."}
SPEAKER = {"region": "b1", "category": "speaker", "reason": "The greeting is given to the man, but the tail points to the woman.",
           "evidence": "The balloon's tail runs to the figure on the right."}


class Reader:
    """A stand-in for the reader endpoint: answers every chat request with `content`, and keeps what it was sent."""

    def __init__(self):
        self.posts, self.content, self.status = [], json.dumps({"findings": []}), 200
        me = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                me.posts.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                body = json.dumps({"model": "stand-in-reader", "usage": {"total_tokens": 7},
                                   "choices": [{"finish_reason": "stop", "message": {"content": me.content}}]}).encode()
                self.send_response(me.status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def says(self, *findings, **extra):
        self.content = json.dumps({"findings": list(findings), **extra}, ensure_ascii=False)


@pytest.fixture()
def reader(tmp_path, monkeypatch):
    r = Reader()
    monkeypatch.setenv("MT_IMAGE_BASE_URL", f"http://127.0.0.1:{r.srv.server_address[1]}/v1")
    monkeypatch.setenv("MT_IMAGE_API_KEY", "k")
    monkeypatch.setenv("MT_USAGE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setattr(judge.time, "sleep", lambda s: None)
    yield r
    r.srv.shutdown()


@pytest.fixture()
def page(tmp_path):
    """A drawn page with two lettered balloons (b1, b2) and one drawn effect (s1), in a chapter folder."""
    d = tmp_path / "ch1" / "p001"
    make_page(str(d), text2="KOUSAKU IS NOT LATE")
    return d


def check(d, reuse=False, **more):
    a = argparse.Namespace(image=str(d / "source.png"), out=str(d / "work" / "translation-check.json"), inventory=[str(d / "inventory.json")],
                           model="reader-x", scale=1.0, timeout=20, glossary=None, reuse=reuse, translation=True)
    for k, v in more.items():
        setattr(a, k, v)
    judge.cmd_translation(a)
    return json.load(open(a.out))


def out_of(d):
    return json.load(open(d / "work" / "translation-check.json"))


def calls(tmp_path):
    p = tmp_path / "calls.jsonl"
    return [json.loads(line) for line in open(p)] if p.exists() else []


def test_a_wrong_line_is_reported_with_its_category_reason_and_support(page, reader, tmp_path, capsys):
    reader.says(POLARITY, SPEAKER)
    got = check(page)
    assert [(f["region"], f["category"]) for f in got["findings"]] == [("b2", "polarity"), ("b1", "speaker")]
    assert got["findings"][0]["reason"] == POLARITY["reason"] and got["findings"][0]["evidence"] == POLARITY["evidence"]
    assert got["findings"][0]["en"] == "KOUSAKU IS NOT LATE", "each finding records the English it was made about"
    assert got["source"] == "model" and got["lines"] == 2 and sum(got["dropped"].values()) == 0
    said = capsys.readouterr().out
    assert "2 finding(s) kept, 0 dropped" in said and "b2 polarity:" in said and "false-alarm rate is unknown" in said
    assert "$" not in said, "no cost estimate is printed"
    # one paid call, logged once, with a receipt that says what was sent
    assert len(reader.posts) == 1
    log = calls(tmp_path)
    assert len(log) == 1 and log[0]["kind"] == "translation" and log[0]["model"] == "reader-x" and log[0]["usage"] == {"total_tokens": 7}
    rec = json.load(open(page / "work" / "translation-check.receipt.json"))
    assert rec["model"] == "reader-x" and rec["model_reported"] == "stand-in-reader" and rec["lines"] == ["b1", "b2"] and rec["seconds"] >= 0
    assert all(len(rec[k]) == 64 for k in ("image_sha256", "lines_sha256", "prompt_sha256", "sent_image_sha256", "reply_sha256"))
    assert json.load(open(page / "work" / "translation-check.reply.json"))["choices"][0]["message"]["content"] == reader.content


def test_a_page_with_nothing_wrong_has_no_findings(page, reader, capsys):
    got = check(page)
    assert got["findings"] == [] and "error" not in got and len(reader.posts) == 1
    assert "0 finding(s) kept, 0 dropped" in capsys.readouterr().out


def test_the_reader_is_sent_the_page_its_lines_who_speaks_and_only_the_cast_on_the_page(page, reader, tmp_path):
    inv = json.load(open(page / "inventory.json"))
    inv["regions"][1].update(speaker="Hanako", to="Kousaku", subject="unclear")
    json.dump(inv, open(page / "inventory.json", "w"), ensure_ascii=False)
    json.dump({"characters": [{"ja": "耕作", "en": "Kousaku", "pronoun": "he", "first_person": "ore", "voice": "gruff and clipped"},
                              {"ja": "花子", "en": "Hanako", "pronoun": "she"}, {"ja": "太郎", "en": "Tarou", "pronoun": "he"}],
               "terms": [{"ja": "遅い", "en": "late"}, {"ja": "魔法陣", "en": "magic circle"}], "signs": [], "effects": [{"ja": "ドン", "en": "BOOM"}]},
              open(tmp_path / "ch1" / "glossary.json", "w"), ensure_ascii=False)          # one folder up, where the runner puts it
    check(page)
    text, image = reader.posts[0]["messages"][0]["content"]
    sent = Image.open(io.BytesIO(base64.b64decode(image["image_url"]["url"].split(",", 1)[1])))
    assert sent.size[0] >= 640 and sent.size[1] >= 800, "the whole page goes, with its rulers"
    t = text["text"]
    assert "[b1] box 60,60,340,240 balloon" in t and "JA: こんにちは" in t and "EN: HELLO THERE" in t
    assert "[b2] box 330,420,570,600 balloon | speaker: Hanako; to: Kousaku; subject: unclear" in t and "EN: KOUSAKU IS NOT LATE" in t
    assert "character 耕作 = Kousaku (pronoun: he; first person: ore)" in t and "character 花子 = Hanako (pronoun: she)" in t
    assert "Tarou" not in t and "magic circle" not in t and "遅い = late" in t, "only entries that occur on the page are sent"
    assert "gruff" not in t, "how a character should sound in English is style, which the reader is not asked about"
    assert "[s1]" not in t and "ドン" not in t, "sound effects are not lines"
    assert "NEVER write replacement English" in t and all(f'"{c}"' in t for c in judge.CATEGORIES)


def test_a_finding_outside_the_closed_list_is_dropped_and_counted(page, reader, capsys):
    reader.says(POLARITY, {"region": "b1", "category": "style", "reason": "Too stiff for a greeting.", "evidence": "The speaker is smiling."},
                {"region": "b1", "category": "Register", "reason": "Too formal.", "evidence": "Plain form in the Japanese."})
    got = check(page)
    assert [f["category"] for f in got["findings"]] == ["polarity"] and got["dropped"]["outside_list"] == 2
    assert "2 outside the closed list" in capsys.readouterr().out


def test_english_the_reader_wrote_for_the_page_is_discarded(page, reader, capsys):
    rewrite = "KOUSAKU IS LATE AGAIN, AS ALWAYS"
    reader.says({**POLARITY, "rewrite": rewrite, "suggestion": rewrite, "en": rewrite, "confidence": 0.9}, corrected_page={"b2": rewrite})
    got = check(page)
    assert got["findings"] == [{**POLARITY, "en": "KOUSAKU IS NOT LATE"}], "the finding stays; only its four fields and the judged English"
    assert got["discarded_fields"] == {"count": 4, "names": ["confidence", "en", "rewrite", "suggestion"]}
    assert rewrite not in json.dumps(got) and rewrite not in capsys.readouterr().out
    assert rewrite in open(page / "work" / "translation-check.reply.json").read(), "the raw reply is kept as it came"


def test_a_finding_about_a_line_that_is_not_in_the_inventory_is_dropped_and_counted(page, reader, capsys):
    reader.says({**POLARITY, "region": "b9"}, {**SPEAKER, "region": "s1"}, {"category": "dropped", "reason": "r", "evidence": "e"}, SPEAKER)
    got = check(page)
    assert [f["region"] for f in got["findings"]] == ["b1"] and got["dropped"]["unknown_region"] == 3
    assert "3 naming a line that is not in the inventory" in capsys.readouterr().out


def test_a_finding_with_no_support_or_made_twice_is_dropped(page, reader):
    reader.says({**POLARITY, "evidence": ""}, {**SPEAKER, "reason": None}, "b1 looks wrong", SPEAKER, SPEAKER)
    got = check(page)
    assert got["findings"] == [{**SPEAKER, "en": "HELLO THERE"}] and got["dropped"] == {"outside_list": 0, "unknown_region": 0, "incomplete": 3, "duplicate": 1}


def test_a_name_finding_needs_a_glossary_to_be_measured_against(page, reader, tmp_path):
    name = {"region": "b2", "category": "name", "reason": "The glossary spells the name another way.", "evidence": "耕作 in the Japanese."}
    reader.says(name)
    got = check(page)
    assert got["findings"] == [] and got["dropped"]["outside_list"] == 1
    assert 'do not report "name"' in reader.posts[0]["messages"][0]["content"][0]["text"]
    json.dump({"characters": [{"ja": "耕作", "en": "Kosaku"}]}, open(tmp_path / "gl.json", "w"), ensure_ascii=False)
    got = check(page, glossary=str(tmp_path / "gl.json"))
    assert [f["category"] for f in got["findings"]] == ["name"]


@pytest.mark.parametrize("content", ['{"findings": [{"region": "b2", "category": "polarity", "reason": "cut off he', "I found no problems on this page.",
                                     '{"verdict": "fine"}', '{"findings": null}', ""])
def test_a_reply_that_does_not_parse_is_an_error_with_the_reply_kept_not_a_clean_page(page, reader, tmp_path, capsys, content):
    reader.says(POLARITY)
    check(page)                                                     # an earlier good answer must not be left standing as this one's
    reader.content = content
    with pytest.raises(SystemExit) as stop:
        check(page)
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "NOT a page with no findings" in err and "translation-check.reply.json" in err
    got = out_of(page)
    assert "findings" not in got and got["error"] and got["reply"].endswith("translation-check.reply.json")
    assert json.load(open(page / "work" / "translation-check.reply.json"))["choices"][0]["message"]["content"] == content
    assert len(reader.posts) == 2 and len(calls(tmp_path)) == 2, "it was paid for, so it is logged; it is not asked again by itself"


def test_a_reply_wrapped_in_a_code_fence_or_a_sentence_is_still_read(page, reader):
    reader.content = "```json\n" + json.dumps({"findings": [POLARITY]}, ensure_ascii=False) + "\n```"
    assert len(check(page)["findings"]) == 1
    reader.content = "Here is the result:\n" + json.dumps([SPEAKER], ensure_ascii=False)
    assert [f["category"] for f in check(page)["findings"]] == ["speaker"]


def test_reuse_reads_the_saved_reply_again_without_a_call(page, reader, tmp_path, capsys):
    reader.says(POLARITY)
    first = check(page)
    os.remove(page / "work" / "translation-check.json")
    again = check(page, reuse=True, model="another-name")
    assert again["findings"] == first["findings"] and again["source"] == "reused" and again["model"] == "reader-x"
    assert len(reader.posts) == 1 and len(calls(tmp_path)) == 1, "no call, and nothing added to the usage log"
    assert "saved reply, no call" in capsys.readouterr().out


def test_reuse_stops_when_there_is_nothing_saved_or_the_lines_have_changed(page, reader, tmp_path, capsys):
    with pytest.raises(SystemExit):
        check(page, reuse=True)
    assert "NO paid call was made" in capsys.readouterr().err and not reader.posts
    reader.says(POLARITY)
    check(page)
    job = json.load(open(page / "job.json"))
    job["regions"][1]["text"] = "KOUSAKU IS LATE"
    json.dump(job, open(page / "job.json", "w"), ensure_ascii=False)
    with pytest.raises(SystemExit):
        check(page, reuse=True)
    assert "other lines" in capsys.readouterr().err and len(reader.posts) == 1
    assert out_of(page)["findings"][0]["en"] == "KOUSAKU IS NOT LATE", "the earlier output is left as it was"


def test_the_english_checked_is_what_was_typeset(page, reader, capsys):
    inv = json.load(open(page / "inventory.json"))
    inv["regions"][1]["text"] = "KOUSAKU ISN'T LATE YET"                # the inventory was not kept up with the job file
    json.dump(inv, open(page / "inventory.json", "w"), ensure_ascii=False)
    reader.says(POLARITY)
    got = check(page)
    assert "EN: KOUSAKU IS NOT LATE" in reader.posts[0]["messages"][0]["content"][0]["text"] and got["findings"][0]["en"] == "KOUSAKU IS NOT LATE"
    assert "1 line(s) read differently" in capsys.readouterr().out


def test_no_lines_means_no_call_and_a_dead_endpoint_writes_nothing(page, reader, tmp_path, monkeypatch, capsys):
    json.dump({"sfx": [{"id": "s1", "box": [60, 560, 260, 740], "ja": "ドン", "text": "BOOM", "kind": "sound effect"}],
               "regions": [{"id": "x1", "box": [1, 1, 9, 9], "ja": "東京", "kind": "leave"}]}, open(tmp_path / "only-effects.json", "w"), ensure_ascii=False)
    got = check(page, inventory=[str(tmp_path / "only-effects.json")], out=str(tmp_path / "none.json"))
    assert got["findings"] == [] and got["lines"] == 0 and not reader.posts and "NO paid call was made" in capsys.readouterr().out
    reader.status = 401
    with pytest.raises(SystemExit):
        check(page)
    assert "HTTP 401" in capsys.readouterr().err and not os.path.exists(page / "work" / "translation-check.json") and not calls(tmp_path)


def test_the_command_line_reaches_it_and_says_what_it_is(page, reader):
    mt = [sys.executable, os.path.join(TOOLS, "mt.py"), "secondread"]
    h = subprocess.run(mt + ["--help"], capture_output=True, text=True).stdout
    for words in ("mt secondread source.png --translation --inventory inventory.json --out work/translation-check.json", "DIFFERENT family",
                  "each call costs money", "NOT been run on", "false-alarm rate is unknown", "--reuse"):
        assert words in " ".join(h.split()), words
    assert "$" not in h
    reader.says(POLARITY)
    r = subprocess.run(mt + ["source.png", "--translation", "--inventory", "inventory.json", "--out", "work/translation-check.json"],
                       cwd=page, capture_output=True, text=True)
    assert r.returncode == 0 and "1 finding(s) kept" in r.stdout, r.stdout + r.stderr
    r = subprocess.run(mt + ["source.png", "--translation", "--out", "work/t.json"], cwd=page, capture_output=True, text=True)
    assert r.returncode == 2 and "--inventory" in r.stderr and len(reader.posts) == 1


# ---- the reviewer

def test_findings_reach_the_reviewer_as_proposed_notes_showing_category_and_reason(page, reader, tmp_path):
    reader.says(POLARITY, SPEAKER)
    check(page)
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([str(page)]) == (1, 2) and rv.index([])[1] == 0
    notes = {n["region"]: n for n in rv.notes().values()}
    n = notes["b2"]
    assert n["status"] == "proposed" and n["by"] == "check:translation" and n["kind"] == "wording" and n["box"] == [330, 420, 570, 600]
    assert n["say"] == "polarity: " + POLARITY["reason"] + " Seen: " + POLARITY["evidence"]
    assert notes["b1"]["say"].startswith("speaker: ")
    shown = rv.page_state("ch1/p001")["notes"]                      # what the viewer draws
    assert {(x["status"], x["say"].split(":")[0]) for x in shown} == {("proposed", "polarity"), ("proposed", "speaker")}
    listed = subprocess.run([sys.executable, os.path.join(TOOLS, "review.py"), "list", rv.root], capture_output=True, text=True).stdout
    assert "polarity: The Japanese says he is late" in listed
    # confirmed against dismissed is recorded per note: that is what will measure the false-alarm rate
    rv.status(n["id"], "open")
    rv.drop(notes["b1"]["id"])
    assert rv.note(n["id"])["status"] == "open" and rv.note(notes["b1"]["id"])["status"] == "dismissed" and rv.index([])[1] == 0


def test_a_clean_page_files_nothing_and_an_unread_reply_files_one_note_saying_so(page, reader, tmp_path):
    check(page)
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([str(page)]) == (1, 0)
    reader.content = "I found no problems on this page."
    with pytest.raises(SystemExit):
        check(page)
    assert rv.index([])[1] == 1
    n = next(iter(rv.notes().values()))
    assert n["status"] == "proposed" and n.get("whole_page") and "has NOT been checked" in n["say"]


def test_nothing_the_reader_wrote_can_be_applied_and_a_name_is_filed_as_a_term(page, reader, tmp_path):
    rewrite = "KOUSAKU IS LATE AGAIN, AS ALWAYS"
    json.dump({"characters": [{"ja": "耕作", "en": "Kosaku"}]}, open(tmp_path / "ch1" / "glossary.json", "w"), ensure_ascii=False)
    reader.says({**POLARITY, "rewrite": rewrite, "replace": rewrite},
                {"region": "b2", "category": "name", "reason": "The glossary spells the name another way.", "evidence": "耕作 in the Japanese."})
    check(page)
    rv = review.Review(str(tmp_path / "run"))
    rv.index([str(page)])
    notes = sorted(rv.notes().values(), key=lambda n: n["kind"])
    assert [n["kind"] for n in notes] == ["term", "wording"]
    reg = rv.regions(rv.page("ch1/p001"))["b2"]
    for n in notes:
        assert "replace" not in n and rewrite not in json.dumps(n) and rv.lane(n, reg) == "agent", "a question, not a free re-set"


def test_a_finding_about_a_line_reworded_since_is_not_filed(page, reader, tmp_path):
    reader.says(POLARITY, SPEAKER)
    check(page)
    job = json.load(open(page / "job.json"))
    job["regions"][1]["text"] = "KOUSAKU IS LATE"                       # as a reviewer's accepted fix leaves it
    json.dump(job, open(page / "job.json", "w"), ensure_ascii=False)
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([str(page)])[1] == 1
    assert [n["region"] for n in rv.notes().values()] == ["b1"]


def test_a_findings_file_written_by_hand_cannot_carry_wording_or_a_new_category(page, tmp_path):
    os.makedirs(page / "work", exist_ok=True)
    json.dump({"findings": [{"region": "b1", "category": "style", "reason": "r", "evidence": "e", "en": "HELLO THERE"},
                            {"region": "b1", "category": "added", "reason": "r", "evidence": "e", "en": "HELLO THERE", "replace": "HI"}]},
              open(page / "work" / "translation-check.json", "w"))
    rv = review.Review(str(tmp_path / "run"))
    assert rv.index([str(page)])[1] == 1
    n = next(iter(rv.notes().values()))
    assert n["say"] == "added: r Seen: e" and "replace" not in n


# ---- the runner

def brief_of(root, group=0):
    r = rig.Run(str(root))
    g = r.queue()[group]
    r.stage(g)
    return open(os.path.join(r.gdir(g), "brief.txt")).read()


def test_the_brief_asks_for_the_check_only_when_the_operator_switched_it_on(tmp_path):
    off = brief_of(make_run(tmp_path / "off", chapters=(("ch1", 5),)))
    assert "TRANSLATION CHECK" not in off and "--translation" not in off and "[translation_check]" not in off
    every = brief_of(make_run(tmp_path / "all", chapters=(("ch1", 8),), translation_check=1))
    line = next(ln for ln in every.splitlines() if "TRANSLATION CHECK" in ln)
    assert "FOR: p001, p002, p003, p004." in line and line.startswith("- ") and "[translation_check]" not in every
    assert "./mt secondread source.png --translation --inventory inventory.json --out work/translation-check.json" in line
    root = make_run(tmp_path / "third", chapters=(("ch1", 7),), translation_check=3, group_pages=4)
    assert "FOR: p003." in brief_of(root, 0) and "FOR: p006." in brief_of(root, 1)
    root = make_run(tmp_path / "none-here", chapters=(("ch1", 4),), translation_check=5)
    assert "TRANSLATION CHECK" not in brief_of(root), "a group with no sampled page is told nothing"


def test_a_bad_setting_for_the_check_is_refused(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),), translation_check="0.25")
    with pytest.raises(SystemExit, match="translation_check"):
        rig.Run(str(root))
