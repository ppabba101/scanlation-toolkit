"""Pages that are not in Japanese: what the page reader is asked for, and what becomes of an answer in the wrong language."""
import json
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
from mtlib import read, way  # noqa: E402


def reply(field, text):
    return {"choices": [{"message": {"content": json.dumps([{"kind": "dialogue", "box": [0, 0, 9, 9], field: text}], ensure_ascii=False)}}]}


@pytest.fixture
def asked(monkeypatch):
    seen, answers = [], []
    monkeypatch.setattr(read.chat, "ask", lambda model, prompt, *a, **k: (seen.append(prompt), (answers.pop(0), 0))[1])
    return seen, answers


A = types.SimpleNamespace(model="m", timeout=5)


def test_a_korean_page_is_asked_for_as_it_stands_and_kept_under_the_tools_name(monkeypatch, asked):
    monkeypatch.setenv("MT_LANGUAGE", "Korean")
    seen, answers = asked
    answers.append(reply("original", "진짜야?"))
    got = read._ask_page(A, b"")
    assert len(seen) == 1 and '"ja"' not in seen[0] and "never translated" in seen[0] and '"original"' in seen[0]
    piece = json.loads(read.chat.text_of(got))[0]
    assert way.as_kept(piece) == {"kind": "dialogue", "box": [0, 0, 9, 9], "ja": "진짜야?"}


def test_an_answer_in_japanese_about_a_korean_page_is_asked_for_again(monkeypatch, asked):
    monkeypatch.setenv("MT_LANGUAGE", "Korean")
    seen, answers = asked
    answers += [reply("original", "でも、父がつけてくれた名前"), reply("original", "하지만 아버지가 지어주신 이름")]
    assert "아버지" in read.chat.text_of(read._ask_page(A, b""))
    assert len(seen) == 2 and "Japanese translation" in seen[1]


def test_japanese_pages_are_asked_as_before(monkeypatch, asked):
    monkeypatch.delenv("MT_LANGUAGE", raising=False)
    seen, answers = asked
    answers.append(reply("ja", "でも、父が"))
    read._ask_page(A, b"")
    assert seen == [read.PROMPT]


@pytest.mark.parametrize("texts,wrong", [(["金獨子", "진짜야"], False), (["おはよう", "진짜야? 이게 끝이라고? 정말로 끝이야?"], False), (["次の話へ"], True), ([], False)])
def test_a_few_japanese_signs_in_a_korean_comic_are_not_a_mistake(monkeypatch, texts, wrong):
    monkeypatch.setenv("MT_LANGUAGE", "Korean")
    assert way.translated(texts) is wrong
