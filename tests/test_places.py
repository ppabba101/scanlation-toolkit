"""One limit over every agent of a run, and the Claude Code wrapper, with stand-ins. No model."""
import json
import os
import subprocess
import sys

from test_runner import AGENT, ROOT, make_run, queue, rig

STAMP = 'python3 -c "import time; print(time.time())" >> "$RIG_RUN/%s"\n'


def test_max_agents_counts_the_readers_and_menders_too(tmp_path):
    job = STAMP % "begin" + "sleep 0.4\n" + STAMP % "end"
    root = make_run(tmp_path, agent=job.replace("sleep 0.4\n", AGENT + "\nsleep 0.4\n"), chapters=(("ch1", 12),), owner=True, chapter_script="false",
                    max_agents="1", reader_command=repr(f"sh {tmp_path}/reader.sh"), rounds="1")
    (tmp_path / "reader.sh").write_text(job + "echo '[]' > places.json\n")
    rig.Run(str(root)).run()
    assert all(g["status"] == "done" for g in queue(root))
    begin, end = ([float(x) for x in (root / n).read_text().split()] for n in ("begin", "end"))
    assert len(begin) > 3, "readers ran as well"
    assert all(b >= e for b, e in zip(sorted(begin)[1:], sorted(end))), "never two at a time"


def test_a_place_is_free_again_after_a_crash(tmp_path):
    places = [sys.executable, os.path.join(ROOT, "rig", "places.py"), str(tmp_path), "1"]
    assert subprocess.run([*places, "sh", "-c", "kill -9 $$"], timeout=20).returncode != 0
    assert subprocess.run([*places, "echo", "next"], capture_output=True, text=True, timeout=20).stdout == "next\n"


def test_the_claude_wrapper_hands_over_the_brief_and_drops_the_calling_sessions_variables(tmp_path):
    (tmp_path / "claude").write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                                     "print(json.dumps({'args': sys.argv[1:], 'env': [k for k in os.environ if k.startswith('CLAUDE')]}))\n")
    (tmp_path / "claude").chmod(0o755)
    (tmp_path / "brief.txt").write_text('These pages are yours: "one" & $two')
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CLAUDECODE": "1", "CLAUDE_CODE_SESSION": "x", "CLAUDE_CODE_OAUTH_TOKEN": "t",
           "CLAUDE_EFFORT": "low", "CLAUDE_MAX_USD": "3"}
    subprocess.run(["sh", os.path.join(ROOT, "rig", "agents", "claude-agent.sh")], cwd=tmp_path, env=env, check=True, timeout=20)
    got = json.loads((tmp_path / "claude-result.json").read_text())
    assert got["args"][1] == 'These pages are yours: "one" & $two'
    assert got["args"][got["args"].index("--effort") + 1] == "low" and got["args"][got["args"].index("--max-budget-usd") + 1] == "3"
    assert "CLAUDECODE" not in got["env"] and "CLAUDE_CODE_SESSION" not in got["env"] and "CLAUDE_CODE_OAUTH_TOKEN" in got["env"]
