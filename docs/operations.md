# Leaving a run unattended

What the runner can tell you about a long run, and what it can stop by itself.

Every setting here is off until you set it. Three things happen in every run without a setting, and none of
them changes what the run does: each group's token usage is recorded when its agent's tool reports it, the run
folder gets a `status.json` and a `status.html`, and the agents see the time and budget after each `mt` command.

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
  event stream replaces the readable output in `agent.log`; add `-o last-message.txt` to keep the agent's last words
  as text. (Not `report.txt`: the agent writes that file itself, and Codex then ends with an error.)
- For Codex the runner adds up every `turn.completed` line in the file. One `codex exec` makes one such line. A
  wrapper that resumes a thread has not been tried: whether a resumed thread reports only its new turn is not
  known.
- For Claude Code the per-model table (`modelUsage`) is used, which includes subagents. A session that is resumed
  reports its whole total again, so only the last result of each session is counted.
- Page checks answered by Claude Code are in these figures too, because it says what each one cost. On 18 pages they were
  a fifth of the whole. Calls to an image model or to a model endpoint name no cost and are not in them.
  Every call is counted as a call (`max_paid_calls`, and `paid calls` in `run.py status`). A group put back with
  `requeue`, or run again after its runner died, keeps the count of the attempt it replaces: those calls were
  made, so they still count toward the cap of the run they were made in and still show in `status`.

With `[owner] on = true` a group's figures are the sum of everybody who worked on it: owner, readers and menders. The
agents that wrote a chapter's script and those that read it at the end have lines of their own. All of them count toward `max_usd`.

### Money

The toolkit ships no price. Claude Code says itself what each job cost, at list price, and that figure is used as it
stands. For any other agent, or to count at prices of your own, write `prices.toml` in the run folder: one table per model, in money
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

With no `prices.toml` and an agent whose tool names no cost, `cost` prints tokens and says that no price was given.
The money figure is an estimate and not a bill, and agents on a subscription cost what the subscription
costs whatever this says.

### A cap in money: `[run] max_usd`

```toml
[run]
max_usd = 40
```

Once the agents of this run (the groups started since `run.py run` began) have used that much, no new group is
started; the running ones finish, and what a job cost is known only when it ends. So leave room for the groups that
are under way: with three at work, about three groups' worth. For a limit on a single job, set `CLAUDE_MAX_USD` for
`rig/agents/claude-agent.sh`.

- no price file, and an agent whose tool names no cost: the cap is not applied, and `run.log` says so once;
- a price file that cannot be read: no group is started and the reason names the fault, so a typing mistake
  cannot turn a capped run into an uncapped one;
- a group whose tokens are unknown, or whose model has no price, adds nothing to the figure. Run
  `run.py cost` after the first group to see that yours are being counted before relying on the cap.

It caps what the agents used, and page checks where Claude Code answers them. Use `max_paid_calls` for calls to an image model or a model endpoint.

## A stuck agent: `[run] idle_minutes`

An agent can hang without ending: a login that expired mid-run, a network call that never returns, a tool
waiting for input. Until now only `max_minutes` caught it, hours later.

```toml
[run]
idle_minutes = 30      # 0 = off
idle_stop = false
```

A group counts as quiet when nothing under its folder has changed for that long: no line added to `agent.log`
or the agent's event stream, no file written, made or removed in any page folder. A quiet group is reported
once: a line `IDLE:` in `run.log`, a message through the notify command, and a mark in `run.py status`. If it
writes again the mark is cleared. With `idle_stop = true` it is stopped instead and filed as failed with the
reason, like a group that ran past `max_minutes`; `run.py requeue` puts it back.

Choosing the figure:

- An agent is legitimately silent while the model thinks, while an image edit is in flight (up to ten minutes by
  the tools' own timeout) and while art is restored on a slow machine. Thirty minutes is a starting guess, not a
  measured figure. Run with `idle_stop = false` first and see what gets reported.
- A wrapper that waits out a short-term limit writes nothing while it waits. `rig/agents/agy-agent.sh` sleeps
  until the five-hour limit refills, which can be hours: with it, leave `idle_stop` off, or keep groups from
  starting into a spent window with the lane's `hold_until` ([scheduling.md](scheduling.md)).
- Time during which the runner itself made no pass (the machine slept, or a pass was held up for more than five
  minutes) is not counted against the agents; `run.log` says when that happened. For the same reason a runner
  that has just been started counts quiet time from its own start: an agent left running by an earlier runner is
  not stopped for silence this one did not see.

This catches an agent that has stopped writing. It does not catch one that is busy doing the same thing over
and over. Both rules were exercised with stand-in agents and an injected clock, not yet on a real run.

## A dead runner: `[notify] heartbeat`

`[notify] command` tells you when a run ends or pauses itself. It cannot tell you that the runner was killed,
that the machine went to sleep or that the disk filled, because then nothing is left to send the message. A
heartbeat turns that around: the runner signals on every pass, and something outside the machine raises the
alarm when the signals stop.

```toml
[notify]
heartbeat = "https://your-monitor.example/ping/<your check's id>"
# or a command:  heartbeat = "touch /some/shared/folder/runner-alive"
```

- A value that starts with `http://` or `https://` is fetched with a plain GET, exactly as written. No query,
  body or header about the run is added: the monitor learns only that the request arrived.
- Anything else is run as a shell command in the run folder.
- It is sent once per pass of the runner, so every `poll_seconds` (30 by default) unless a pass takes longer.
  Packing a chapter can hold a pass up for some minutes: give the monitor a grace period of ten minutes or more.
- A heartbeat that fails never stops or slows the run beyond its ten-second timeout. `run.log` says once that it
  is failing, and once when it answers again.

Any service that alerts when a URL has not been called for a while will do; the open-source Healthchecks
(self-hosted or hosted) works this way, and so does a cron job on another machine that checks the age of a file
the command touches. The heartbeat also stops when the run ends normally. The notify command tells the two
apart: a "Run finished" message means it ended, silence with no message means it died. Tried against a local
stand-in server only, not against a real monitoring service.

## A progress line every few hours: `[notify] digest_hours`

```toml
[notify]
command = '''your-notifier "$RIG_MESSAGE"'''
digest_hours = 6
```

Every that many hours the notify command gets one line: pages lettered and groups finished and failed since the
run began, groups running and waiting, paid calls, any group that has written nothing lately, and the agents'
tokens when they are known. The same line goes to `run.log`.

## What the agent is told: time and budget

An agent has no clock. Left alone it will spend its last twenty minutes starting a page it cannot finish, and it
does not know that `max_minutes` exists. So in a chapter run every `./mt` command ends with one line, written
after the command's own output:

```
[run] 112 of 150 min used (38 left) | paid calls: 9 in this group, 96+ of 200 in the run | 4 pages in this group
```

- Minutes are counted from when the group's agent was started, against `[run] max_minutes`. Near the end the
  line says that the job is stopped at the limit.
- Paid calls are the image-model and reader calls this group has made, and, when `max_paid_calls` is set, the
  run's count against that cap. The run's figure is the count when the group started plus this group's own, so
  with several agents at work it is a floor (hence the `+`).
- The brief tells the agent what the line is. Nothing else in the brief changes.

The runner writes these figures into the `mt` launcher of each page folder as environment variables
(`MT_RIG_STARTED`, `MT_RIG_MAX_MINUTES`, `MT_RIG_PAID_CAP`, `MT_RIG_PAID_BEFORE`, `MT_RIG_PAGES`). With none of
them set, which is how `mt` runs by hand and in the review tool's fix jobs, it prints nothing extra. The line
goes to standard error, so a command whose output is piped or parsed is not disturbed.

**A command repeated unchanged.** In a run, `mt` also notices when the same command line is run three times in
a row in one folder and none of the files it reads has changed in between, and says so above the time line.
That is the usual sign of an agent going round in a circle, and three identical image edits are three paid
calls. Re-running a command after editing what it reads (the job file, a mask) is not a repeat. The file a
command writes with `--out` is left out of the comparison. The count is kept in `mt-repeat.json` in the group
folder and starts again with each attempt of the group.

Both were tested by running `mt` itself with those variables set, and through a launcher the runner wrote. No
real agent has yet been run with them, so whether agents act on the line is not known.

## A status page: `run.py status --json` and `--html`

```bash
python rig/run.py status runs/my-series            # text, as before
python rig/run.py status runs/my-series --json     # the same facts as one JSON object
python rig/run.py status runs/my-series --html     # writes runs/my-series/status.html and prints its path
```

A working runner also rewrites `status.json` and `status.html` in the run folder on every pass, so the page is
there without asking: open `status.html` in a browser and leave it open. It shows groups running, done, failed
and to do; pages finished of the total; paid calls and their cap; the agents' tokens when they are known, and
money only when you gave prices; why no new group is being started, if none is; the last group that failed and
why; each running group with its minutes, paid calls and tokens, marked if it has written nothing for
`idle_minutes` or was warned about a repeated command; and every failed group with its reason.

- It is one static file with its styles inline. There is no server, and it fetches no script, font or image
  from anywhere. To look from another machine, serve or sync the run folder yourself; the page contains group
  and chapter names and nothing of the pages.
- It reloads itself each minute. If it has not been rewritten for five minutes (longer with a long
  `poll_seconds`) it says, in place of its first line, that the runner is not running. That check is a few lines
  of script inside the page comparing the time it was written with your clock.
- `status.json` holds the exact figures the page rounds, for a script or a monitor of your own: `groups`,
  `pages`, `paid_calls`, `tokens`, `money` (present only with prices), `not_starting`, `last_failure`,
  `running`, `failed`.
- A page that cannot be written (a full disk) never stops the run; `run.log` says so once.

Looked at in a browser with made-up figures at desktop and phone width, and generated by runs with stand-in
agents. No real run has written one yet.
