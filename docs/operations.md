# Leaving a run unattended

What the runner can tell you about a long run, and what it can stop by itself. Everything here is optional:
with none of it set, `run.py run` behaves as described in the [quickstart](quickstart.md).

## What the agents used: `run.py cost`

```bash
python rig/run.py cost runs/my-series
```

prints the tokens each group's agent used, then the same by chapter and by agent or lane, then a total. The
figures come from the structured output the agent's own command-line tool left in the group folder. Nothing is
estimated: a group whose folder holds no output the runner can read is listed as `unknown` and is in no total.

| Agent tool | What makes it leave token usage | Where the runner reads it | How the reader was checked |
|---|---|---|---|
| Antigravity CLI | `--output-format stream-json` (the wrapper `rig/agents/agy-agent.sh` sets it) | `agent.jsonl` | against the logs of real runs: the reader's totals equal a count made by hand |
| pi | `--mode json` (the wrapper `rig/agents/pi-agent.sh` sets it) | `agent.jsonl` | against the logs of real runs, the same way |
| Claude Code | `--output-format json > claude-result.json` | `claude-result.json` | written to the documented shape of the result object; not yet run against a real log |
| Codex CLI | `--json` | `agent.log` | written to the documented `turn.completed` line; not yet run against a real log |
| Gemini CLI | `--output-format json` or `stream-json` | `agent.log` | written to the field names in the tool's own source; not yet run against a real log |

The first file that holds usage is the answer, looked for in this order: `agent.jsonl`, `claude-result.json`,
any other `.json` or `.jsonl` file directly in the group folder, then `agent.log`. So a tool not in the table
works if it writes one of these shapes to any such file, and is `unknown` otherwise. `python rig/ledger.py
GROUP_FOLDER` prints what is read from one folder.

Counts are brought to one meaning whatever the tool calls them: **input** is input that was not served from a
cache, **cached input** is input that was, **cache write** is input written to a cache (not every tool reports
it), and **output** includes thinking. Where a tool counts cached tokens inside its input figure (Codex, Gemini
CLI) they are taken out, so the columns never count a token twice.

Each group's figures are also kept in `queue.json` under `usage` when the group is filed, and the end-of-run
summary (`last-run.txt`) gets one line of totals. A group put back with `requeue` keeps its earlier attempt's
log under `groups/.old/`; `cost` counts those attempts too, since their tokens were used.

What to know:

- Codex without `--json` prints no usage the runner can read, and its stream names no model. With `--json` the
  event stream replaces the readable output in `agent.log`; add `-o report.txt` to keep the agent's final report
  as text.
- For Codex the runner adds up every `turn.completed` line in the file. One `codex exec` makes one such line. A
  wrapper that resumes a thread has not been tried: whether a resumed thread reports only its new turn is not
  known.
- For Claude Code the per-model table (`modelUsage`) is used, which includes subagents. A session that is resumed
  reports its whole total again, so only the last result of each session is counted.
- The image-model and reader calls that the page tools make are not agent tokens and are not in these figures.
  They are counted as calls (`max_paid_calls`, and `paid calls` in `run.py status`).

### Money, only from your own prices

The toolkit ships no price. To see money, write `prices.toml` in the run folder: one table per model, in money
per million tokens.

```toml
["the-model-name"]             # as the `model` column of `run.py cost` prints it
input = <per million input tokens>
output = <per million output tokens>
cache_read = <per million cached input tokens>     # optional
cache_write = <per million tokens written to a cache>   # optional

[codex]                        # or the agent or lane name, for a log that names no model
input = <...>
output = <...>
```

A model is looked up by the name its log gives, then by the group's agent or lane name (`[agent] name`, or the
`[lanes.NAME]` it ran under). A missing `cache_read` or `cache_write` price is charged at the input price, which
overstates the cost: in the logs this was checked against, nine tokens in ten were cached input, so give that
price. A model with no table is named at the end of the report and is in no money figure.

With no `prices.toml`, `cost` prints tokens and says that no price was given. The money figure is your prices
times the tokens the tool reported. It is not a bill, and agents on a subscription cost what the subscription
costs whatever this says.

### A cap in money: `[run] max_usd`

```toml
[run]
max_usd = 40
```

Once the agents of this run (the groups started since `run.py run` began) have used that much by your prices, no
new group is started; the running ones finish. It is enforced only when `prices.toml` exists:

- no price file: the cap is not applied, and `run.log` says so once;
- a price file that cannot be read: no group is started and the reason names the fault, so a typing mistake
  cannot turn a capped run into an uncapped one;
- a group whose tokens are unknown, or whose model has no price, adds nothing to the figure. Run
  `run.py cost` after the first group to see that yours are being counted before relying on the cap.

It caps agent tokens only. Use `max_paid_calls` for the image-model and reader calls.
