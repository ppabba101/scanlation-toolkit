"""The agent wrappers' log readers and the pi wrapper's resume loop, with a stand-in `pi` (no model call)."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENTS = os.path.join(ROOT, "rig", "agents")
sys.path.insert(0, AGENTS)
import pi_log  # noqa: E402


def log(tmp_path, *replies):
    p = tmp_path / "agent.jsonl"
    p.write_text("".join(json.dumps({"type": "message_end", "message": {"role": "assistant", **r}}) + "\n" for r in replies))
    return str(p)


def test_only_the_last_reply_decides(tmp_path):
    assert pi_log.cutoff(log(tmp_path, {"stopReason": "stop"}, {"stopReason": "length"}))
    assert not pi_log.cutoff(log(tmp_path, {"stopReason": "length"}, {"stopReason": "stop"}))
    assert pi_log.passing(log(tmp_path, {"stopReason": "error", "errorMessage": "Rate limit reached for tokens per min"}))
    assert not pi_log.passing(log(tmp_path, {"stopReason": "error", "errorMessage": "insufficient_quota: rate limit reached"}))
    assert not pi_log.passing(str(tmp_path / "missing.jsonl"))


PI = r'''#!/bin/sh
# stand-in for pi: the first call ends cut off by a full context window, the resumed one finishes the page
case " $* " in
  *" --continue "*) touch p001/final.png; echo '{"type":"message_end","message":{"role":"assistant","stopReason":"stop"}}' ;;
  *) echo '{"type":"message_update","message":{}}'; echo '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}' ;;
esac
echo "$@" >> calls.txt
'''


def test_pi_wrapper_resumes_a_job_cut_off_by_a_full_context_window(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "pi").write_text(PI)
    os.chmod(tmp_path / "bin" / "pi", 0o755)
    g = tmp_path / "group"
    (g / "p001").mkdir(parents=True)
    (g / "brief.txt").write_text("do the page")
    env = dict(os.environ, PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}", PI_MODEL="some-model", RIG_PYTHON=sys.executable)
    r = subprocess.run(["sh", os.path.join(AGENTS, "pi-agent.sh")], cwd=g, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    calls = (g / "calls.txt").read_text().splitlines()
    assert len(calls) == 2 and "--continue" in calls[1] and "--model some-model" in calls[0]
    assert "page folders" in calls[1] and "repeat paid calls" in calls[1] and "skim" not in calls[1]
    assert (g / "p001" / "final.png").exists() and "context window full: resume 1" in r.stderr
    assert "message_update" not in (g / "agent.jsonl").read_text()


SKIM_PI = r'''#!/bin/sh
# stand-in for pi in a skim folder: it writes the carry-in, and its last reply is cut short every time it is run
echo "what has happened so far" > carry-in.md
echo '{"type":"message_end","message":{"role":"assistant","stopReason":"length"}}'
echo "$@" >> calls.txt
'''


def test_pi_wrapper_does_not_resume_a_skim_that_has_left_its_carry_in(tmp_path):
    """A skim folder has no page folders, so "every page has its final.png" was never true there and a skim whose
    last reply was cut short was resumed four times over, although its work was done."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "pi").write_text(SKIM_PI)
    os.chmod(tmp_path / "bin" / "pi", 0o755)
    d = tmp_path / "skim" / "ch1"
    (d / "pages").mkdir(parents=True)
    (d / "brief.txt").write_text("skim the chapter")
    env = dict(os.environ, PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}", PI_MODEL="some-model", RIG_PYTHON=sys.executable)
    r = subprocess.run(["sh", os.path.join(AGENTS, "pi-agent.sh")], cwd=d, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert len((d / "calls.txt").read_text().splitlines()) == 1 and "resume" not in r.stderr, r.stderr
    # one that was cut short before it wrote anything is still resumed, as a page job is
    os.remove(d / "carry-in.md")
    os.remove(d / "calls.txt")
    (tmp_path / "bin" / "pi").write_text(SKIM_PI.replace('echo "what has happened so far" > carry-in.md',
                                                         'case " $* " in *" --continue "*) echo "what has happened so far" > carry-in.md;; esac'))
    r = subprocess.run(["sh", os.path.join(AGENTS, "pi-agent.sh")], cwd=d, env=env, capture_output=True, text=True, timeout=60)
    calls = (d / "calls.txt").read_text().splitlines()
    assert len(calls) == 2 and "--continue" in calls[1] and "context window full: resume 1" in r.stderr, r.stderr
    # and it is told about the skim it is resuming: a skim folder has no page folders
    assert "page folders" not in calls[1] and "carry-in.md" in calls[1] and "carry on with the skim" in calls[1], calls[1]
