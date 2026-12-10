# Running on subscription allowances that would otherwise lapse

Optional. A subscription's weekly allowance that you do not use is lost at the reset. `rig/schedule.py` starts a
chapter run by itself when a week is about to end with allowance unspent, and the runner stops in time not to
eat into the next one. No model takes part in the decision, and nothing here is needed for an ordinary
`run.py run`.

## Set it up

1. A working run folder: `run.py init`, `run.toml`, and one chapter done by hand so you know the pages come out
   right ([quickstart.md](quickstart.md)).
2. One **lane** per subscription, in `run.toml`. Lanes are tried in the order written.

   ```toml
   [schedule]
   stop_at = 95                  # percent of the allowance at which a run stops starting groups
   end_before_reset_minutes = 45 # and this long before the reset, so it cannot roll into the next period

   [lanes.codex]
   agent = '''codex exec -m <model> -c model_reasoning_effort=high --skip-git-repo-check -C "$PWD" "$(cat brief.txt)"'''
   usage = "python3 /path/to/rig/extras/codex_allowance.py json --probe <model>"
   rate = 8.8                    # points of the weekly allowance a run spends an hour at this lane's workers
   workers = 8

   [lanes.gemini]
   agent = 'AGY_MODEL=<model> sh /path/to/rig/agents/agy-agent.sh'
   usage = "python3 /path/to/rig/agents/agy_usage.py json --hold-at 90"
   rate = 5
   workers = 4
   ```

   - `usage` is any command that prints one JSON object, `{"used_pct": 41.0, "resets_at": 1765500000}`
     (percent of the allowance used; the reset as epoch seconds). An optional `"hold_until": <epoch>` makes the
     runner start no group until then without ending the run (a short-term limit inside the weekly one).
     Two readers are included; for any other subscription or budget, write a few lines that print the same thing.
   - `rate` decides how early the window opens. Guess low the first time (the window opens earlier), then read
     the real figure off `last-run.txt`: points used divided by hours run.
3. See what it would do, then install the timer:

   ```bash
   python rig/schedule.py runs/my-series --dry-run
   python rig/schedule.py install runs/my-series            # macOS: a launchd agent every 15 minutes
   ```

   On Linux `install` prints the cron line to add. `schedule.py uninstall` removes the timer;
   `touch runs/my-series/PAUSE-SCHEDULE` holds it without removing it.

## How it decides

- **The window is as long as the remaining allowance needs.** `(stop_at - used) / rate` hours, a quarter more
  for slow stretches, at most `max_window_hours` (16). An untouched week at 8.8 points an hour opens about 14
  hours before the reset; a half-used one about 7. A week you used up yourself never opens.
- **Late is fine.** Each pass asks only whether a window is open now, so a machine that was asleep starts on its
  first pass after waking, unless under 45 minutes remain.
- **One run at a time.** A pass that finds a runner or its agents still working starts nothing.
- **Readings are rationed.** A lane is read when it has never been read, when its period has turned over, once a
  day, and hourly in the last 20 hours. A spent allowance is not read again before its reset, because for some
  subscriptions the reading itself costs a call (`--probe` makes one minimal Codex call when no session log
  carries a recent figure).
- **No reading is never permission.** A lane run that cannot get a reading starts no group. The last good
  reading is used for a pass that has none, but only for half an hour: after that the run stops starting groups
  and says the usage command is failing.

## With the gateway

The page agents spend the lane's subscription through their own CLI. The page tools' image and reader calls go
to the endpoint in `.env`, which can be a gateway on the same subscription ([gateway.md](gateway.md)). Both then
draw on one allowance, and `rate` measured from a real run already includes both.

## What to know before leaving it unattended

- macOS may refuse a background program access to Desktop, Documents, Downloads and cloud-drive folders. Keep the
  pages and the run folder elsewhere, and run one pass from the timer (not from your terminal) before trusting it.
- A laptop on battery with the lid closed sleeps whatever the scheduler wants. `[notify] heartbeat` lets a
  monitor on another machine tell you when that, or anything else, has stopped the runner
  ([operations.md](operations.md)).
- The scheduler has been unit-tested and run end to end with a stand-in agent. The window arithmetic and the stop
  rules are the ones a long real run used for weeks; this generic form of them has not yet driven a real
  subscription run. Do a `--dry-run` each day of your first week and compare it with what you expect.
