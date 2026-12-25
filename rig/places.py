#!/usr/bin/env python3
"""places.py RUN N COMMAND...   waits for one of the run's N places, then becomes COMMAND. The place is free again when COMMAND ends.

[run] max_agents sets N. `workers` counts groups, but round each group come the writer of its chapter, readers and menders: with 3 workers
seven agents can be at work. This counts them all. A place is a locked file, so one that crashes leaves nothing behind."""
import fcntl
import os
import sys
import time


def take(run, n):
    d = os.path.join(run, "places")
    os.makedirs(d, exist_ok=True)
    while True:
        for i in range(n):
            f = open(os.path.join(d, str(i)), "w")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return f
            except OSError:
                f.close()
        time.sleep(0.5)


if __name__ == "__main__":
    held = take(sys.argv[1], int(sys.argv[2]))
    os.set_inheritable(held.fileno(), True)
    os.execvp(sys.argv[3], sys.argv[3:])
