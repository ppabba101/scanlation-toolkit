"""The token ledger: one reader per agent output format, "unknown" when none fits, money only from the operator's
own prices. Every log here is written by the test to the shape the reader expects; no agent and no model is run."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import ledger  # noqa: E402
import run as rig  # noqa: E402
from test_runner import AGENT, make_run, queue  # noqa: E402


def lines(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


def counts(**kw):
    return {**dict.fromkeys(ledger.KEYS, 0), **kw}


def agy_step(i, state="DONE", **usage):
    return {"event": "step_update", "step_update": {"conversation_id": "c1", "state": state, "step_index": i, "step_type": "agent_response",
                                                    "usage": usage}}


AGY = lines({"event": "init", "conversation_id": "c1", "init": {"model": "model-a"}},
            {"event": "step_update", "step_update": {"conversation_id": "c1", "state": "DONE", "step_index": 0, "step_type": "tool"}},
            agy_step(1, input_tokens=1000, output_tokens=200, thinking_tokens=50, cache_read_tokens=0, total_tokens=1200),
            agy_step(3, "ACTIVE", input_tokens=5, output_tokens=5, thinking_tokens=0, cache_read_tokens=0),
            agy_step(3, input_tokens=300, output_tokens=100, thinking_tokens=20, cache_read_tokens=900, total_tokens=400),
            agy_step(3, input_tokens=300, output_tokens=100, thinking_tokens=20, cache_read_tokens=900, total_tokens=400))


def test_antigravity_steps_are_summed_once_each(tmp_path):
    (tmp_path / "agent.jsonl").write_text(AGY)
    assert ledger.read_group(str(tmp_path)) == {"format": "antigravity", "source": "agent.jsonl", "models": {
        "model-a": counts(input=1300, cache_read=900, output=300, thinking=70)}}


def test_codex_turns_in_the_agents_own_log_with_the_cached_part_taken_off_the_input(tmp_path):
    (tmp_path / "agent.log").write_text("some banner\n" + lines(
        {"type": "thread.started", "thread_id": "t1"},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "x" * 9000}},
        {"type": "turn.completed", "usage": {"input_tokens": 24763, "cached_input_tokens": 24448, "output_tokens": 122, "reasoning_output_tokens": 40}},
    ) + "exit 0\n")
    assert ledger.read_group(str(tmp_path)) == {"format": "codex", "source": "agent.log", "models": {
        "": counts(input=315, cache_read=24448, output=122, thinking=40)}}


def test_claude_code_counts_every_model_and_a_resumed_session_once(tmp_path):
    def result(session, **models):
        return {"type": "result", "subtype": "success", "session_id": session, "total_cost_usd": 9.99,
                "usage": {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 1, "cache_creation_input_tokens": 1},
                "modelUsage": {m: {"inputTokens": i, "outputTokens": o, "cacheReadInputTokens": r, "cacheCreationInputTokens": w, "costUSD": 1.0}
                               for m, (i, o, r, w) in models.items()}}
    (tmp_path / "claude-result.json").write_text(json.dumps(result("s1", big=(10, 20, 30, 40), small=(1, 2, 3, 4))))
    assert ledger.read_group(str(tmp_path))["models"] == {"big": {**counts(input=10, output=20, cache_read=30, cache_write=40), "usd": 1.0},
                                                          "small": {**counts(input=1, output=2, cache_read=3, cache_write=4), "usd": 1.0}}
    # the same session resumed reports its whole total again; another session is added
    (tmp_path / "claude-result.json").write_text(lines(result("s1", big=(10, 20, 30, 40)), result("s1", big=(15, 25, 35, 45)), result("s2", big=(1, 1, 1, 1))))
    assert ledger.read_group(str(tmp_path))["models"] == {"big": {**counts(input=16, output=26, cache_read=36, cache_write=46), "usd": 2.0}}
    # with no per-model table, the main loop's own usage is all there is
    (tmp_path / "claude-result.json").write_text(json.dumps({"type": "result", "session_id": "s3", "usage": {
        "input_tokens": 7, "output_tokens": 8, "cache_read_input_tokens": 9, "cache_creation_input_tokens": 10}}))
    assert ledger.read_group(str(tmp_path)) == {"format": "claude-code", "source": "claude-result.json", "models": {
        "": counts(input=7, output=8, cache_read=9, cache_write=10)}}


def test_gemini_cli_in_both_its_forms(tmp_path):
    one = {"response": "done", "stats": {"models": {"model-g": {"api": {"totalRequests": 3}, "tokens": {
        "input": 400, "prompt": 1000, "candidates": 50, "total": 1090, "cached": 600, "thoughts": 30, "tool": 10}}}, "tools": {"totalCalls": 2}}}
    (tmp_path / "agent.log").write_text("starting\n" + json.dumps(one, indent=2) + "\nexit 0\n")   # an indented document inside a log
    assert ledger.read_group(str(tmp_path)) == {"format": "gemini-cli", "source": "agent.log", "models": {
        "model-g": counts(input=410, cache_read=600, output=80, thinking=30)}}
    stream = {"type": "result", "status": "success", "stats": {"total_tokens": 1090, "input_tokens": 1000, "output_tokens": 50, "cached": 600, "input": 400,
                                                               "models": {"model-g": {"total_tokens": 1090, "input_tokens": 1000, "output_tokens": 50,
                                                                                      "cached": 600, "input": 400}}}}
    (tmp_path / "agent.log").write_text(lines({"type": "init", "model": "model-g"}, stream))
    assert ledger.read_group(str(tmp_path))["models"] == {"model-g": counts(input=400, cache_read=600, output=90)}


def test_pi_counts_each_reply_once_and_a_compaction_too(tmp_path):
    def reply(rid, **usage):
        return {"role": "assistant", "model": "model-p", "responseId": rid, "usage": {**usage, "cost": {"total": 1.0}}}
    a = reply("r1", input=3, output=60, cacheRead=0, cacheWrite=500, reasoning=10, totalTokens=563)
    b = reply("r2", input=4, output=40, cacheRead=500, cacheWrite=20, totalTokens=564)
    (tmp_path / "agent.jsonl").write_text(lines(
        {"type": "session", "id": "x"}, {"type": "message_end", "message": {"role": "user", "content": []}},
        {"type": "message_end", "message": a}, {"type": "turn_end", "message": a}, {"type": "message_end", "message": b}, {"type": "turn_end", "message": b},
        {"type": "compaction_end", "result": {"summary": "s", "usage": {"input": 1, "output": 2, "cacheRead": 3, "cacheWrite": 4}}}))
    assert ledger.read_group(str(tmp_path)) == {"format": "pi", "source": "agent.jsonl", "models": {
        "model-p": counts(input=8, output=102, cache_read=503, cache_write=524, thinking=10)}}


def test_output_no_reader_knows_is_unknown_never_a_guess(tmp_path):
    (tmp_path / "agent.log").write_text('tokens used: 12345\n{"usage": {"prompt_tokens": 5}}\n{"event": "step_update", "step_update": {}}\nexit 0\n')
    (tmp_path / "glossary.json").write_text(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "output_tokens": 5}}))   # not agent output
    assert ledger.read_group(str(tmp_path)) == {"format": "unknown"}
    assert ledger.read_group(str(tmp_path / "missing")) == {"format": "unknown"}
    assert ledger.total([{"format": "unknown"}, None]) is None


def test_prices_come_only_from_the_operators_file(tmp_path):
    assert ledger.load_prices(str(tmp_path)) is None
    (tmp_path / "prices.toml").write_text('["model-a"]\ninput = 2\noutput = 10\ncache_read = 0.5\n\n[lane-b]\ninput = 1\noutput = 1\n')
    prices = ledger.load_prices(str(tmp_path))
    usage = {"format": "x", "models": {"model-a": counts(input=1_000_000, cache_read=2_000_000, cache_write=1_000_000, output=500_000)}}
    assert ledger.money(usage, prices) == (pytest.approx(2 + 1 + 2 + 5), [])      # no cache_write price: charged as input
    assert ledger.money({"models": {"": counts(input=3_000_000)}}, prices, "lane-b") == (pytest.approx(3.0), [])   # a log with no model: by lane name
    assert ledger.money({"models": {"model-z": counts(input=5)}}, prices, "lane-q") == (None, ["model-z"])
    for bad in ('["model-a"]\ninput = 2\n', '["model-a"]\ninput = "cheap"\noutput = 1\n', '["model-a"]\ninput = 1\noutput = 1\nper_image = 3\n', "[oops\n"):
        (tmp_path / "prices.toml").write_text(bad)
        with pytest.raises(ValueError, match="prices.toml"):
            ledger.load_prices(str(tmp_path))


# ---- in a run, with a stand-in agent that leaves an event stream behind
STEP = ('{"event": "step_update", "step_update": {"conversation_id": "c", "state": "DONE", "step_index": 1, "step_type": "agent_response", '
        '"usage": {"input_tokens": 1000000, "output_tokens": 100000, "thinking_tokens": 0, "cache_read_tokens": 0}}}')
WITH_LOG = AGENT + """echo '{"event": "init", "init": {"model": "model-a"}}' > agent.jsonl\necho '""" + STEP + """' >> agent.jsonl\n"""


def test_a_run_files_each_groups_tokens_and_cost_prints_money_only_with_prices(tmp_path, capsys):
    root = make_run(tmp_path, agent=WITH_LOG, chapters=(("ch1", 1), ("ch2", 1)))
    rig.Run(str(root)).run()
    q = queue(root)
    assert [g["usage"]["format"] for g in q] == ["antigravity", "antigravity"]
    assert q[0]["usage"]["models"]["model-a"]["input"] == 1_000_000
    assert "agent tokens: input 2,000,000" in (root / "last-run.txt").read_text() and "$" not in (root / "last-run.txt").read_text()
    capsys.readouterr()
    rig.main(["cost", str(root)])
    out = capsys.readouterr().out
    assert "ch1-01" in out and "by chapter" in out and "by agent or lane" in out and "total: input 2,000,000" in out
    assert "no price was given" in out and "$" not in out
    (root / "prices.toml").write_text('["model-a"]\ninput = 3\noutput = 20\n')
    rig.main(["cost", str(root)])
    out = capsys.readouterr().out
    assert "money: $10.00 by prices.toml" in out and "no price was given" not in out       # 2 x (1M x 3 + 0.1M x 20)
    (root / "prices.toml").write_text('["model-a"]\ninput = 3\n')
    with pytest.raises(SystemExit, match="needs input and output"):
        rig.main(["cost", str(root)])


def test_a_group_with_no_structured_output_is_listed_as_unknown(tmp_path, capsys):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    assert queue(root)[0]["usage"] == {"format": "unknown"}
    assert "agent tokens" not in (root / "last-run.txt").read_text()
    rig.main(["cost", str(root)])
    assert "tokens: unknown for all 1 group(s)" in capsys.readouterr().out


def test_max_usd_stops_new_groups_only_when_there_are_prices(tmp_path):
    root = make_run(tmp_path, agent=WITH_LOG, chapters=(("ch1", 3),), group_pages=1, workers=1, max_usd=9)
    (root / "prices.toml").write_text('["model-a"]\ninput = 3\noutput = 20\n')        # 5.00 a group
    rig.Run(str(root)).run()
    assert [g["status"] for g in queue(root)] == ["done", "done", "todo"]
    assert "max_usd reached ($10.00" in (root / "last-run.txt").read_text()
    os.remove(root / "prices.toml")                                  # no prices: the cap cannot be applied, and the log says so
    rig.Run(str(root)).run()
    assert [g["status"] for g in queue(root)] == ["done", "done", "done"]
    assert "max_usd is set but the run folder has no prices.toml" in (root / "run.log").read_text()


CLAUDE_LOG = """printf '{"type": "result", "session_id": "s", "modelUsage": {"m": {"inputTokens": 5, "outputTokens": 5, "costUSD": 5.0}}}' > claude-result.json; """


def test_max_usd_works_without_prices_when_the_agents_tool_says_what_it_cost(tmp_path, capsys):
    root = make_run(tmp_path, agent=CLAUDE_LOG + AGENT, chapters=(("ch1", 3),), group_pages=1, workers=1, max_usd=9)
    rig.Run(str(root)).run()
    assert [g["status"] for g in queue(root)] == ["done", "done", "todo"]
    assert "max_usd reached ($10.00 used by the agents this run, as the agents reported it)" in (root / "last-run.txt").read_text()
    capsys.readouterr()
    rig.main(["cost", str(root)])
    out = capsys.readouterr().out
    assert "money: $10.00 by the agents' own tool" in out and "no price was given" not in out
    (root / "prices.toml").write_text('["m"]\ninput = 0\noutput = 0\n')                # prices of your own go first
    rig.main(["cost", str(root)])
    assert "money: $0.00 by prices.toml" in capsys.readouterr().out


CHECK_LOG = """printf '{"kind": "proofread", "model": "m", "usage": {"prompt_tokens": 7, "completion_tokens": 1, "usd": 5.0}}\\n{"kind": "edit", "model": "other", "usage": {"input_tokens": 9}}\\nnot json\\n' > image-calls.jsonl; """


def test_page_checks_that_name_their_cost_count_toward_the_money(tmp_path, capsys):
    root = make_run(tmp_path, agent=CLAUDE_LOG + CHECK_LOG + AGENT, chapters=(("ch1", 3),), group_pages=1, workers=1, max_usd=9)
    rig.Run(str(root)).run()                                         # 5.00 for the agent and 5.00 for its page check: one group is enough
    assert [g["status"] for g in queue(root)] == ["done", "todo", "todo"]
    assert "max_usd reached ($10.00" in (root / "last-run.txt").read_text()
    capsys.readouterr()
    rig.main(["cost", str(root)])
    assert "money: $10.00" in capsys.readouterr().out                # a call that names no cost adds nothing


def test_a_broken_price_file_holds_a_capped_run_instead_of_running_uncapped(tmp_path):
    root = make_run(tmp_path, agent=WITH_LOG, chapters=(("ch1", 1),), max_usd=9)
    (root / "prices.toml").write_text('["model-a"]\ninput = "three"\noutput = 20\n')
    rig.Run(str(root)).run()
    assert queue(root)[0]["status"] == "todo" and "max_usd cannot be checked" in (root / "last-run.txt").read_text()


def test_an_attempt_set_aside_by_requeue_is_still_counted(tmp_path, capsys):
    root = make_run(tmp_path, agent=WITH_LOG, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    rig.Run(str(root)).requeue(["ch1-01"])
    rig.Run(str(root)).run()
    capsys.readouterr()
    rig.main(["cost", str(root)])
    out = capsys.readouterr().out
    assert "ch1-01 (earlier attempt)" in out and "total: input 2,000,000" in out
