"""The one call the reader tools make (mtlib/chat.py): it waits between attempts, and every attempt that may have
been charged is in the usage log. A stand-in endpoint on 127.0.0.1 only: no model, no paid call."""
import argparse
import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
sys.path.insert(0, os.path.join(ROOT, "examples"))
from demo_pages import make_page  # noqa: E402
from mtlib import chat, judge, read  # noqa: E402

ANSWER = json.dumps([{"kind": "effect", "box": [400, 120, 520, 260], "ja": "ワー"}], ensure_ascii=False)


class Endpoint:
    """Answers each chat request by the next step of `script`: "ok", "slow" (answers after the caller has given
    up), or an HTTP status to refuse with. Past the end of the script it answers "ok"."""

    def __init__(self):
        self.posts, self.script, self.content = [], [], ANSWER
        me = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                me.posts.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
                step = me.script[len(me.posts) - 1] if len(me.posts) <= len(me.script) else "ok"
                if step == "slow":
                    threading.Event().wait(1.5)
                status = step if isinstance(step, int) else 200
                body = json.dumps({"error": "refused"} if isinstance(step, int) else
                                  {"usage": {"total_tokens": 7}, "choices": [{"message": {"content": me.content}}]}).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:                                     # the caller hung up
                    pass

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture()
def ep(tmp_path, monkeypatch):
    e = Endpoint()
    e.waits = []
    monkeypatch.setenv("MT_IMAGE_BASE_URL", f"http://127.0.0.1:{e.srv.server_address[1]}/v1")
    monkeypatch.setenv("MT_IMAGE_API_KEY", "k")
    monkeypatch.setenv("MT_USAGE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setattr(chat.time, "sleep", e.waits.append)         # the pauses are recorded, not waited out
    yield e
    e.srv.shutdown()


def logged(tmp_path):
    p = tmp_path / "calls.jsonl"
    return [json.loads(line) for line in open(p)] if p.exists() else []


def test_a_call_that_times_out_is_logged_and_the_next_attempt_waits_longer_each_time(ep, tmp_path):
    ep.script = ["slow", "slow", "ok"]
    reply, _ = chat.ask("reader-x", "where is the lettering?", b"jpeg", 0.3, "secondread")
    assert chat.text_of(reply) == ANSWER and len(ep.posts) == 3
    assert ep.waits == [2.0, 4.0], "a pause before each new attempt, growing"
    log = logged(tmp_path)
    assert [x.get("answered", True) for x in log] == [False, False, True], "sent and not answered: it may have been charged"
    assert all(x["kind"] == "secondread" and x["model"] == "reader-x" for x in log) and "TimeoutError" in log[0]["why"]
    assert log[2]["usage"] == {"total_tokens": 7} and log[0]["usage"] is None


def test_four_timeouts_are_four_lines_in_the_log_and_an_error_that_names_the_limit(ep, tmp_path):
    ep.script = ["slow"] * 4
    with pytest.raises(chat.ChatError, match="--timeout 0.3"):
        chat.ask("reader-x", "p", b"jpeg", 0.3, "readback")
    assert len(ep.posts) == 4 and len(logged(tmp_path)) == 4 and ep.waits == [2.0, 4.0, 8.0], "no pause after the last attempt"


def test_a_refusal_is_not_logged_and_a_busy_server_is_given_time(ep, tmp_path):
    ep.script = [429, 503, "ok"]
    chat.ask("reader-x", "p", b"jpeg", 5, "translation")
    assert ep.waits == [5.0, 10.0] and [x.get("answered", True) for x in logged(tmp_path)] == [True]
    ep.posts.clear(), ep.waits.clear()
    ep.script = [401]
    with pytest.raises(chat.ChatError, match="HTTP 401"):
        chat.ask("reader-x", "p", b"jpeg", 5, "translation")
    assert len(ep.posts) == 1 and not ep.waits and len(logged(tmp_path)) == 1, "a wrong key is not tried again, and costs nothing"


def test_a_refused_parameter_is_tried_at_once_under_its_other_name(ep, tmp_path):
    ep.script = [400, "ok"]
    chat.ask("reader-x", "p", b"jpeg", 5, "secondread", max_tokens=3000)
    assert "max_tokens" in ep.posts[0] and ep.posts[1].get("max_completion_tokens") == 3000 and "max_tokens" not in ep.posts[1]
    assert not ep.waits and len(logged(tmp_path)) == 1


def test_an_endpoint_that_cannot_be_reached_is_waited_for_and_never_logged(ep, tmp_path, monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))                                        # a port with nothing listening on it
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setenv("MT_IMAGE_BASE_URL", f"http://127.0.0.1:{port}/v1")
    with pytest.raises(chat.ChatError, match="refused"):
        chat.ask("reader-x", "p", b"jpeg", 5, "secondread")
    assert ep.waits == [2.0, 4.0, 8.0] and not logged(tmp_path), "nothing was sent, so nothing can have been charged"


def test_an_answer_that_is_not_json_is_logged_and_returned_not_asked_for_again(ep, tmp_path):
    class Bare(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            ep.posts.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))))
            self.send_response(200)
            self.send_header("Content-Length", "9")
            self.end_headers()
            self.wfile.write(b"<html>no ")

        def log_message(self, *a):
            pass

    ep.srv.RequestHandlerClass = Bare
    reply, _ = chat.ask("reader-x", "p", b"jpeg", 5, "secondread")
    assert reply == {"unreadable_body": "<html>no "} and chat.text_of(reply) == "" and len(ep.posts) == 1 and len(logged(tmp_path)) == 1


def test_the_three_reader_commands_all_go_through_it(ep, tmp_path, capsys):
    d = tmp_path / "ch1" / "p001"
    make_page(str(d))
    ep.script = ["slow", "ok"]                                      # secondread: one timeout, then its answer
    read.cmd_secondread(argparse.Namespace(image=str(d / "source.png"), out=str(d / "work" / "secondread.json"), inventory=None,
                                           model="reader-x", scale=1.0, min_overlap=0.15, timeout=0.3))
    assert len(json.load(open(d / "work" / "secondread.json"))["pieces"]) == 1
    ep.content = json.dumps([{"ch": c, "box": [20 + 30 * i, 20, 45 + 30 * i, 60]} for i, c in enumerate("BOOM")])
    ep.script += ["slow", "ok"]                                     # readback: the same
    read.cmd_readback(argparse.Namespace(image=str(d / "final.png"), inventory=None, effect=["BOOM@60,560,260,740"], model="reader-x", pad=0.15,
                                         timeout=0.3, out=str(d / "work" / "readback.json"), source=str(d / "source.png")))
    assert json.load(open(d / "work" / "readback.json"))["effects"][0]["verdict"] == "OK"
    ep.content = json.dumps({"findings": []})
    ep.script += ["slow", "ok"]                                     # the translation check: the same
    judge.cmd_translation(argparse.Namespace(image=str(d / "source.png"), out=str(d / "work" / "translation-check.json"), inventory=[str(d / "inventory.json")],
                                             model="reader-x", scale=1.0, timeout=0.3, glossary=None, reuse=False, translation=True))
    log = logged(tmp_path)
    assert [(x["kind"], x.get("answered", True)) for x in log] == [("secondread", False), ("secondread", True), ("readback", False), ("readback", True),
                                                                   ("translation", False), ("translation", True)]
    assert ep.waits == [2.0, 2.0, 2.0]
