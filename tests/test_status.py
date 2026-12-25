"""The status page: one JSON object and one static HTML file, rewritten by the runner on every pass."""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run as rig  # noqa: E402
import statuspage  # noqa: E402
from test_ledger import WITH_LOG  # noqa: E402
from test_runner import make_run, queue  # noqa: E402
from test_watch import ticking  # noqa: E402

# makes ch1's pages and leaves ch2's undone; both leave an event stream with their tokens
HALF = WITH_LOG + 'case "$PWD" in *ch2-*) rm -f p*/final.png;; esac\n'


def no_outside_assets(page):
    assert page.startswith("<!doctype html>") and "</html>" in page
    for mark in ("src=", "<link", "@import", "url(", "http://", "https://", "<img", "<iframe"):
        assert mark not in page, mark


def test_a_run_leaves_a_status_file_and_a_page_with_its_counts_and_its_last_failure(tmp_path):
    root = make_run(tmp_path, agent=HALF, chapters=(("ch1", 5), ("ch2", 2)), group_pages=3)
    rig.Run(str(root)).run()
    s = json.load(open(root / "status.json"))
    assert s["state"] == "ended" and s["not_starting"] == "queue empty"
    assert s["groups"] == {"done": 2, "running": 0, "failed": 1, "todo": 0} and s["pages"] == {"finished": 5, "total": 7}
    assert s["tokens"]["input"] == 3_000_000 and s["tokens_unknown_groups"] == 0 and "money" not in s
    assert s["last_failure"]["group"] == "ch2-01" and s["last_failure"]["why"] == "no final page for: 001, 002"
    assert s["flagged_pages"] == 5 and s["running"] == [] and [f["group"] for f in s["failed"]] == ["ch2-01"]
    page = (root / "status.html").read_text()
    no_outside_assets(page)
    assert "Run ended:" in page and "queue empty" in page and "ch2-01" in page and "no final page for: 001, 002" in page
    assert ">5</b><small>of 7 pages finished" in page and "No price was given" in page and "$" not in page
    assert not [f for f in os.listdir(root) if f.endswith(".tmp")]


def test_large_counts_are_rounded_to_fit_a_tile():
    assert [statuspage.short(x) for x in (0, 9999, 10000, 56400, 1584000, 224840000, 2250000000)] == ["0", "9,999", "10k", "56k", "1.6M", "224.8M", "2.25B"]


def test_money_is_on_the_page_only_when_the_operator_gave_prices(tmp_path, capsys):
    root = make_run(tmp_path, agent=WITH_LOG, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    (root / "prices.toml").write_text('["model-a"]\ninput = 3\noutput = 20\n')
    capsys.readouterr()
    rig.main(["status", str(root), "--json"])
    s = json.loads(capsys.readouterr().out)
    assert s["money"] == 5.0 and s["state"] == "not running"
    rig.main(["status", str(root), "--html"])
    assert capsys.readouterr().out.strip() == str(root / "status.html")
    page = (root / "status.html").read_text()
    no_outside_assets(page)
    assert "$5.00" in page and "no runner was working on this folder" in page and 'data-live="0"' in page


def test_a_group_with_no_readable_output_shows_as_unknown_not_as_zero(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    s = json.load(open(root / "status.json"))
    assert s["tokens"] is None and s["tokens_unknown_groups"] == 1
    assert "Agent tokens: unknown" in (root / "status.html").read_text()


def test_a_reason_is_escaped_whatever_a_stop_command_printed(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    cfg = (root / "run.toml").read_text().replace('[stop]\ncommand = ""', "[stop]\ncommand = '''echo '<script>alert(1)</script> & more'; exit 1'''")
    (root / "run.toml").write_text(cfg)
    rig.Run(str(root)).run()
    page = (root / "status.html").read_text()
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in page and "<script>alert" not in page
    assert len(re.findall(r"<script>", page)) == 1                   # only the page's own few lines, which fetch nothing


def test_while_groups_run_the_page_lists_them_with_their_minutes(tmp_path):
    root = make_run(tmp_path, agent="sleep 60 & wait\n", chapters=(("ch1", 2),), group_pages=1, workers=1, idle_minutes=3, max_paid_calls=40)
    r = rig.Run(str(root))
    r.now = ticking()                                                # the watchdog's clock: minutes pass with each pass, so the group counts as quiet
    r.run(max_passes=3)
    q = queue(root)
    try:
        s = json.load(open(root / "status.json"))
        assert s["state"] == "running" and s["groups"] == {"done": 0, "running": 1, "failed": 0, "todo": 1} and s["not_starting"] is None
        assert s["paid_cap"] == 40 and [x["group"] for x in s["running"]] == ["ch1-01"]
        assert s["running"][0]["idle_minutes"] >= 3 and s["running"][0]["tokens"] is None
        page = (root / "status.html").read_text()
        no_outside_assets(page)
        assert 'data-live="1"' in page and "nothing written for" in page and "of a cap of 40" in page
        # minutes come from the clock the snapshot is given
        later = statuspage.snapshot(r, q, live=True, now=q[0]["started"] + 600)
        assert later["running"][0]["minutes"] == 10 and later["running"][0]["max_minutes"] == 150
    finally:
        r.kill(q[0])


def test_a_status_page_that_cannot_be_written_does_not_stop_the_run(tmp_path):
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    os.mkdir(root / "status.html")                                   # something is in the way
    rig.Run(str(root)).run()
    assert queue(root)[0]["status"] == "done"
    assert (root / "run.log").read_text().count("the status page could not be written") == 1
