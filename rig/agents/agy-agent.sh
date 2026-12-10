#!/bin/sh
# One page agent on a Gemini subscription through the Antigravity CLI (agy). Run by the chapter runner inside a
# group folder:
#     [agent] command = 'AGY_MODEL=<model id, effort included> sh /path/to/rig/agents/agy-agent.sh'
# The subscription has a five-hour limit as well as the weekly one. An agent stopped by the five-hour limit waits
# for it to refill and resumes the same conversation; one stopped by the weekly limit ends. Set the runner's
# max_minutes with that wait in mind.
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${RIG_PYTHON:-python3}
MODEL=${AGY_MODEL:?set AGY_MODEL}
# The event stream repeats the agent's prose a few characters at a time; those lines are dropped (the finished
# message is in the result event). Every finished step, with its token usage and tool timing, stays.
turn() {
  { agy "$@" --model "$MODEL" --dangerously-skip-permissions --output-format stream-json </dev/null; echo "agy exit $?" >&2; } \
    | grep --line-buffered -v -E '"state": ?"ACTIVE", ?"step_type": ?"agent_response"' >> agent.jsonl
}
: > agent.jsonl
turn -p "$(cat brief.txt)"
i=0; e=0
while [ $i -lt 12 ]; do
  st=$("$PY" "$HERE/agy_usage.py" ended agent.jsonl)
  case "$st" in
    ok) break ;;
    weekly) echo "stopped: the weekly limit is spent" >&2; break ;;
    wait5h*) s=${st#wait5h }; echo "five-hour limit: waiting $s s, then resuming" >&2; sleep "$s" ;;
    *) e=$((e + 1)); [ $e -gt 2 ] && { echo "stopped: the agent ended in an error three times" >&2; break; }
       echo "ended in an error: resume $e after 60 s" >&2; sleep 60 ;;
  esac
  i=$((i + 1))
  cid=$("$PY" "$HERE/agy_usage.py" conversation agent.jsonl)
  if [ -n "$cid" ]; then
    turn --conversation "$cid" -p "Your last turn was cut off before the job was finished. Carry on with the job from where you stopped; do not redo pages that already have a final.png."
  else
    turn -p "$(cat brief.txt)"
  fi
done
