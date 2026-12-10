"""The idle watchdog, the heartbeat and the digest. Stand-in agents, a local stand-in monitor, and an injected
clock: nothing here waits for time to pass."""
import http.server
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run as rig  # noqa: E402
import watch  # noqa: E402
from test_runner import make_run, queue  # noqa: E402

SLEEPER = "sleep 60 & wait\n"                                       # an agent that is alive and writes nothing


def ticking(step=120.0):
    """A clock that starts now and moves on two minutes each time it is read, so quiet time builds up pass by pass
    as it does in a real run, with no waiting."""
    t = [time.time() - step]

    def now():
        t[0] += step
        return t[0]
    return now


def set_toml(root, old, new):
    cfg = (root / "run.toml").read_text()
    assert old in cfg, old
    (root / "run.toml").write_text(cfg.replace(old, new, 1))


def notes_to_file(root):
    set_toml(root, '[notify]\ncommand = ""', f"[notify]\ncommand = 'echo \"$RIG_MESSAGE\" >> {root}/notes.txt'")


def staged(tmp_path, **settings):
    """A run with one group staged as if its agent had just started, and no process."""
    root = make_run(tmp_path, chapters=(("ch1", 1),), **settings)
    notes_to_file(root)
    r = rig.Run(str(root))
    q = r.queue()
    r.stage(q[0])
    q[0].update(status="running", started=int(time.time()) - 5)
    return root, r, q


def age(folder, seconds_ago):
    """Make everything under a folder look last written that long ago."""
    t = time.time() - seconds_ago
    for d, _, files in os.walk(folder, topdown=False):
        for f in files:
            os.utime(os.path.join(d, f), (t, t))
        os.utime(d, (t, t))


def test_last_activity_is_the_newest_change_anywhere_under_the_folder(tmp_path):
    (tmp_path / "p001" / "work").mkdir(parents=True)
    (tmp_path / "agent.log").write_text("x")
    age(tmp_path, 5000)
    assert abs(watch.last_activity(str(tmp_path)) - (time.time() - 5000)) < 5
    (tmp_path / "p001" / "work" / "plate.png").write_text("x")       # a file deep in a page folder counts
    assert time.time() - watch.last_activity(str(tmp_path)) < 5
    assert watch.last_activity(str(tmp_path / "missing")) == 0.0


def test_a_quiet_group_is_reported_once_and_cleared_when_it_writes_again(tmp_path):
    root, r, q = staged(tmp_path, idle_minutes=30)
    g = q[0]
    assert r.idle(g) is None and "idle_minutes" not in g             # written seconds ago
    r.now = lambda: time.time() + 31 * 60
    assert r.idle(g) is None and g["idle_minutes"] == 31             # reported, not stopped
    r.now = lambda: time.time() + 40 * 60
    assert r.idle(g) is None and g["idle_minutes"] == 40
    log = (root / "run.log").read_text()
    assert log.count("IDLE:") == 1 and "wrote nothing for 31 min" in log
    assert (root / "notes.txt").read_text().count("may be stuck") == 1
    (root / "groups" / "ch1-01" / "agent.log").write_text("a new line\n")
    r.now = lambda: time.time() + 60
    assert r.idle(g) is None and "idle_minutes" not in g and "is writing again" in (root / "run.log").read_text()


def test_with_no_idle_minutes_nothing_is_watched(tmp_path):
    root, r, q = staged(tmp_path)
    r.now = lambda: time.time() + 99999
    assert r.idle(q[0]) is None and "idle_minutes" not in q[0] and not (root / "notes.txt").exists()


def test_time_the_runner_itself_was_not_running_is_not_held_against_the_agent(tmp_path):
    root, r, q = staged(tmp_path, idle_minutes=30)
    clock = [time.time()]
    r.now = lambda: clock[0]
    r.pulse(q, int(clock[0]))
    clock[0] += 3 * 3600                                             # the machine slept for three hours
    r.pulse(q, int(clock[0]))
    assert "made no pass for 180 min" in (root / "run.log").read_text()
    assert r.idle(q[0]) is None and "idle_minutes" not in q[0]
    clock[0] += 31 * 60                                              # and then the agent really is quiet
    r._pass_at = clock[0]
    assert r.idle(q[0]) is None and q[0]["idle_minutes"] == 31


def test_a_runner_that_has_just_started_does_not_judge_silence_it_did_not_see(tmp_path):
    root, r, q = staged(tmp_path, idle_minutes=30, idle_stop="true")
    age(root / "groups" / "ch1-01", 3 * 3600)                        # an agent left running by an earlier runner: its folder is hours old
    q[0]["started"] = int(time.time()) - 4 * 3600
    clock = [time.time()]
    r.now = lambda: clock[0]
    r.pulse(q, int(clock[0]))                                        # this runner's first pass
    assert r.idle(q[0]) is None
    clock[0] += 29 * 60
    r._pass_at = clock[0]
    assert r.idle(q[0]) is None
    clock[0] += 2 * 60                                               # half an hour of silence that this runner did see
    assert r.idle(q[0]).startswith("stopped: its agent wrote nothing for 31 min")


def test_idle_stop_ends_the_group_and_files_the_reason(tmp_path):
    root = make_run(tmp_path, agent=SLEEPER, chapters=(("ch1", 1),), idle_minutes=3, idle_stop="true")
    r = rig.Run(str(root))
    r.now = ticking()                                                # two passes on, the agent has been silent four minutes
    t = time.time()
    r.run()
    g = queue(root)[0]
    assert g["status"] == "failed" and "wrote nothing for" in g["why"] and "idle_minutes = 3" in g["why"]
    assert not r.alive(g) and time.time() - t < 20


def test_without_idle_stop_a_quiet_group_is_left_running(tmp_path, capsys):
    root = make_run(tmp_path, agent=SLEEPER, chapters=(("ch1", 1),), idle_minutes=3)
    r = rig.Run(str(root))
    r.now = ticking()
    r.run(max_passes=3)
    g = queue(root)[0]
    try:
        assert g["status"] == "running" and g["idle_minutes"] >= 3 and r.alive(g)
        assert (root / "run.log").read_text().count("IDLE:") == 1
        r.status()
        assert "running but written nothing lately: ch1-01 (" in capsys.readouterr().out
    finally:
        r.kill(g)


class Monitor:
    """A stand-in for a monitoring service: records each request it is sent."""

    def __init__(self, status=200):
        seen = self.seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.command, self.path, self.headers.get("Content-Length"), self.headers.get("User-Agent")))
                self.send_response(status)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_a_heartbeat_url_is_fetched_every_pass_and_carries_nothing_about_the_run(tmp_path):
    m = Monitor()
    try:
        root = make_run(tmp_path, chapters=(("ch1", 2),), group_pages=1, workers=1)
        set_toml(root, 'heartbeat = ""', f'heartbeat = "{m.url}/ping/abc"')
        rig.Run(str(root)).run()
        assert all(g["status"] == "done" for g in queue(root))
        assert len(m.seen) >= 2 and set(m.seen) == {("GET", "/ping/abc", None, "heartbeat")}
        assert "heartbeat failing" not in (root / "run.log").read_text()
    finally:
        m.close()


def test_a_heartbeat_that_fails_never_stops_the_run(tmp_path):
    dead = Monitor()
    dead.close()                                                     # nothing listens there any more
    broken = Monitor(status=500)
    try:
        for i, target in enumerate((dead.url, broken.url, "exit 3")):
            root = make_run(tmp_path / str(i), chapters=(("ch1", 2),), group_pages=1, workers=1)
            set_toml(root, 'heartbeat = ""', f'heartbeat = "{target}"')
            rig.Run(str(root)).run()
            assert all(g["status"] == "done" for g in queue(root)), target
            assert (root / "run.log").read_text().count("heartbeat failing") == 1, target   # said once, not every pass
    finally:
        broken.close()


def test_a_heartbeat_command_is_run_every_pass(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    set_toml(root, 'heartbeat = ""', f"heartbeat = 'echo beat >> {root}/beats.txt'")
    rig.Run(str(root)).run()
    assert (root / "beats.txt").read_text().count("beat") >= 2


def test_a_digest_goes_through_the_notify_command_when_its_hours_are_up(tmp_path):
    root, r, q = staged(tmp_path)
    set_toml(root, "digest_hours = 0", "digest_hours = 2")
    r = rig.Run(str(root))
    clock = [time.time()]
    r.now = lambda: clock[0]
    t0 = int(clock[0])
    r.pulse(q, t0)
    clock[0] += 3600
    r._pass_at = clock[0]
    r.pulse(q, t0)
    assert not (root / "notes.txt").exists()                         # not due yet
    clock[0] += 3700
    r._pass_at = clock[0]
    r.pulse(q, t0)
    r.pulse(q, t0)                                                   # and not again until another two hours have passed
    notes = (root / "notes.txt").read_text()
    assert notes.count("Run digest after 2.0 h") == 1 and "1 groups running, 0 to do; 0 paid calls" in notes
