# Agent command lines for `[agent] command`

The runner starts the command in the group folder; `brief.txt` there is the whole task. Any agent that takes a
prompt, runs shell commands without asking, and can look at images will do. These four have done real pages.
Model names date quickly: use the strongest model you have, at high reasoning effort. Low effort was tried and
judged not good enough.

| Agent | Command |
|---|---|
| Codex CLI | `codex exec -m <model> --effort high --skip-git-repo-check -C "$PWD" "$(cat brief.txt)"` |
| Claude Code | `sh /path/to/rig/agents/claude-agent.sh`; for the readers `CLAUDE_EFFORT=low sh /path/to/rig/agents/claude-agent.sh` |
| Antigravity CLI (Gemini) | `AGY_MODEL=<model> sh /path/to/rig/agents/agy-agent.sh` |
| pi, on a metered API key | `PI_PROVIDER=openai PI_MODEL=<model> PI_THINKING=high sh /path/to/rig/agents/pi-agent.sh` |

In `run.toml` wrap a command that contains double quotes in `'''triple single quotes'''`.

`run.py cost` reads the tokens a group used from the structured output its tool left in the group folder
([docs/operations.md](../docs/operations.md)). The Claude Code line and both wrappers already leave it. The Codex
line above does not, so its groups' tokens are reported as unknown; adding `--json -o last-message.txt`
after `codex exec` makes it print its event stream into `agent.log` and keep its last words as text. Give it
that name or another of your own, not `report.txt`: the agents write a file of that name, and Codex then ends
with "output path was replaced" and an error, after all the work is done.

What each needs to know:

- **Codex CLI.** Give the effort on the command line; left out, it comes from the user's config file. (Releases before `--effort`
  take `-c model_reasoning_effort=high`.) Session
  logs with every page image the agent looked at pile up under `~/.codex/sessions` (hundreds of MB a group):
  clear them between runs.
- **Claude Code.** The wrapper runs `claude -p` with `--permission-mode auto`, so it does not stop to ask, without your own
  settings and servers, and works from inside a Claude Code session too. `CLAUDE_MODEL`, `CLAUDE_EFFORT` and
  `CLAUDE_MAX_USD` (a limit for one job) change it.
- **Antigravity CLI.** The subscription has a five-hour limit inside the weekly one. The wrapper waits for a
  refill and resumes the same conversation; set `max_minutes` with that wait in mind, or use the lane's
  `hold_until` ([docs/scheduling.md](../docs/scheduling.md)) so groups are not started into a spent window.
- **pi.** The wrapper exists for two failures met in practice: a rate-limit message that pi takes for an
  exhausted quota (it stops without retrying), and a single long run that fills the model's context window
  because pi compacts only between runs. It resumes the session in both cases. With several agents on one key
  expect token-per-minute limits; two agents was the practical ceiling on the account it was measured on.

What the agent sees. A large picture reaches a vision model reduced, and nothing tells the model so. The page
tools therefore fit every picture they write for looking at to a view budget (`MT_VIEW_MAX`, default
`1568,1.15mp`) and print the scale of each one; the brief tells the agent to read coordinates off the rulers,
not to judge detail from a view marked `REDUCED`, and to make its last look at a page with `mt tiles` (every
region on numbered sheets) before cropping closer. The default is a stated low choice, not a measurement of any
agent above: [docs/views.md](../docs/views.md) says when to raise or lower it. Set `MT_VIEW_MAX` in the
environment the runner is started from, or at the front of the command; it reaches `./mt` as long as the agent
passes its environment on to the commands it runs, which has not been checked here for each agent. With several
kinds of agent on one run, set it for the one with the smallest input.

Each agent's own provider sees the pages it looks at. Rate limits, not the runner, usually set how many agents
you can run; memory does too if art restoration runs on the same machine ([docs/compute.md](../docs/compute.md)).

The wrappers in `rig/agents/` were ported from a private rig that ran them for weeks. In this form the pi
wrapper's resume loop is covered by a test with a stand-in `pi`; the Antigravity wrapper has not been re-run.
