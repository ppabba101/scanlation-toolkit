#!/bin/sh
# One page agent through pi (github.com/earendil-works/pi-coding-agent) on a metered API key. Run by the chapter
# runner inside a group folder:
#     [agent] command = 'PI_PROVIDER=openai PI_MODEL=<model id> PI_THINKING=high sh /path/to/rig/agents/pi-agent.sh'
# The API key comes from the environment (OPENAI_API_KEY and the like), as pi expects.
#
# Why a wrapper and not one pi line:
# - Some providers' rate-limit messages mention "billing"; pi takes that for an exhausted quota and stops without
#   retrying. So when the agent ends on a rate limit or another passing failure, this waits and resumes the same
#   session, up to 15 times.
# - pi compacts only after a run ends, so a long page job can fill the context window and end half done. The
#   session is compacted by then; this resumes it, at most 4 times, unless every page already has its final.png
#   (or, for a chapter skim, the carry-in is written).
# - pi's JSON stream repeats the whole partial message on every token (tens of MB a minute at high effort); those
#   events are dropped. Every finished message, with its usage, stays in agent.jsonl.
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${RIG_PYTHON:-python3}
PI="pi --approve --provider ${PI_PROVIDER:-openai} --model ${PI_MODEL:?set PI_MODEL} --thinking ${PI_THINKING:-high} --mode json --session-dir .pi-sessions"
mkdir -p .pi .pi-sessions
trap 'rm -rf .pi-sessions' EXIT INT TERM   # the whole transcript again, page images and all: gone however this ends
printf '%s' '{"retry": {"enabled": true, "maxRetries": 6, "baseDelayMs": 4000, "provider": {"maxRetries": 0, "maxRetryDelayMs": 120000}}}' > .pi/settings.json
quiet() { grep --line-buffered -v '^{"type": *"message_update"'; }
{ $PI -p "$(cat brief.txt)" </dev/null; echo "pi exit $?" >&2; } | quiet > agent.jsonl
# Is there work left? In a group folder: a page folder with no final.png. A skim folder (rig/context.py) has no page
# folders, and the pattern then stands for itself: there the work is done once carry-in.md has something in it.
unfinished() {
  for d in p[0-9]*/; do
    [ -d "$d" ] || { [ -s carry-in.md ] && return 1; return 0; }
    [ -f "$d/final.png" ] || return 0
  done
  return 1
}
# What a resumed agent is told to look at to see how far it got: the page folders of a group, or what a skim has
# written so far in its own folder.
if ls -d p[0-9]*/ >/dev/null 2>&1; then
  sofar="Look at the files in the page folders to see what is already done (do not redo finished steps or repeat paid calls whose results are on disk), then carry on with the job in brief.txt from where you stopped."
else
  sofar="Look at what you have already written in this folder (carry-in.md, proposals.json) to see how far the skim got, then carry on with the skim in brief.txt from where you stopped, without reading again pages you have already noted."
fi
lines() { wc -l < agent.jsonl | tr -d ' '; }
# A resume that adds nothing to the log (pi itself failed to start) must not be read as the same failure again.
resume() { n0=$(lines); { $PI --continue -p "$1" </dev/null; echo "pi exit $?" >&2; } | quiet >> agent.jsonl; [ "$(lines)" -gt "$n0" ]; }
i=0; c=0
while :; do
  if [ $i -lt 15 ] && "$PY" "$HERE/pi_log.py" passing agent.jsonl; then
    i=$((i + 1)); echo "rate limited or a passing failure: resume $i after $((20 * i)) s" >&2; sleep $((20 * i))
    resume "Your last request was cut off by an API rate limit or a network failure. Carry on with the job from where you stopped." || { echo "the resume produced nothing: giving up" >&2; break; }
  elif [ $c -lt 4 ] && unfinished && "$PY" "$HERE/pi_log.py" cutoff agent.jsonl; then
    c=$((c + 1)); echo "context window full: resume $c" >&2
    resume "Your last reply was cut off because this conversation had filled the model's context window. The earlier part has now been summarized for you. $sofar" || { echo "the resume produced nothing: giving up" >&2; break; }
  else
    break
  fi
done
