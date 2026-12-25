"""The command that writes a page's English is asked once and must not leave a log behind each time."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools"))
from mtlib.script import command_words


def test_claude_is_told_to_keep_no_log():
    w = command_words("claude -p --model some-model --tools Read")
    assert w[:2] == ["claude", "--no-session-persistence"] and w.count("--no-session-persistence") == 1
    assert command_words("/opt/bin/claude --print --no-session-persistence").count("--no-session-persistence") == 1


def test_other_commands_stay_as_they_are():
    assert command_words("codex exec 'a b'") == ["codex", "exec", "a b"]
    assert command_words("claude --continue") == ["claude", "--continue"]
