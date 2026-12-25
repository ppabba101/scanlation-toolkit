#!/usr/bin/env python3
"""The run's status as one JSON object and one static HTML page, rewritten by the runner on every pass.

  run.py status RUN --json     print the status as JSON
  run.py status RUN --html     write RUN/status.html and print its path; open it in a browser

The page is a single file with its styles inline: no server, no script or image fetched from anywhere. It reloads
itself each minute, and says so itself when it has not been rewritten for a while, which means the runner has
stopped. Group and chapter names are in it; nothing of the pages is.
"""
from __future__ import annotations

import html as _html
import json
import os
import time

import ledger


def _lines(path):
    try:
        with open(path) as f:
            return sum(1 for x in f if x.strip())
    except OSError:
        return 0


def snapshot(run, q, why=None, hold=None, live=False, now=None):
    """Everything the page shows, as plain data. `live` says a runner is working on the folder; `why` and `hold`
    are its reasons for starting no group, known only to the runner itself."""
    now = time.time() if now is None else now
    by = {s: [g for g in q if g["status"] == s] for s in ("done", "running", "failed", "todo")}
    filed = by["done"] + by["failed"]
    usages = {g["id"]: run.tokens_of(g) for g in filed + by["running"]}
    snap = {
        "written_at": int(now),
        "run": os.path.basename(run.root),
        "state": ("ended" if why and not by["running"] else "running") if live else "not running",
        "lane": run.lane,
        "not_starting": why,
        "holding": hold,
        "groups": {s: len(v) for s, v in by.items()},
        "pages": {"finished": sum(len(g["pages"]) - len(g.get("missing", [])) for g in filed), "total": sum(len(g["pages"]) for g in q)},
        "flagged_pages": sum(len(g.get("flags") or {}) for g in q),
        "paid_calls": run.paid_calls(q, 0),                         # every call made, as `run.py status` and the cap count them
        "paid_cap": int(run.cfg["run"]["max_paid_calls"]),
        "tokens": ledger.total(usages.values()),
        "tokens_unknown_groups": sum(1 for u in usages.values() if not (u or {}).get("models")),
        "poll_seconds": float(run.cfg["run"]["poll_seconds"]),
    }
    try:
        prices = ledger.load_prices(run.root)
    except ValueError as e:
        prices, snap["prices_error"] = None, str(e)
    usd = [ledger.money(usages[g["id"]], prices, g.get("agent") or "")[0] for g in filed + by["running"]] if not snap.get("prices_error") else []
    if usd:                                                         # and the chapters' scripts and last reads, as the cap counts them
        usd += [ledger.money(u, prices)[0] for _, u, _ in run.scripts()]
    if prices or any(x is not None for x in usd):                   # from the operator's own prices, or what the agent's tool reported
        snap["money"] = round(sum(x for x in usd if x is not None), 2)
    mins = sorted((g["ended"] - g["started"]) / 60 for g in by["done"] if "ended" in g and "started" in g)
    snap["median_group_minutes"] = round(mins[len(mins) // 2]) if mins else None
    snap["running"] = [{
        "group": g["id"], "chapter": g["chapter"], "pages": len(g["pages"]), "agent": g.get("agent"),
        "minutes": round((now - g.get("started", now)) / 60), "max_minutes": float(run.cfg["run"]["max_minutes"]),
        "idle_minutes": g.get("idle_minutes"),
        "paid_calls": _lines(os.path.join(run.gdir(g), "image-calls.jsonl")),
        "repeat_warnings": (ledger_load(os.path.join(run.gdir(g), "mt-repeat.json")) or {}).get("warnings", 0),
        "tokens": ledger.total([usages[g["id"]]]),
    } for g in by["running"]]
    failed = sorted(by["failed"], key=lambda g: g.get("ended", 0), reverse=True)
    snap["failed"] = [{"group": g["id"], "why": g.get("why") or "no final page for: " + ", ".join(g.get("missing", [])), "ended": g.get("ended")}
                      for g in failed]
    snap["last_failure"] = snap["failed"][0] if failed else None
    return snap


def ledger_load(path):
    try:
        with open(path) as f:
            o = json.load(f)
        return o if isinstance(o, dict) else None
    except (OSError, ValueError):
        return None


def short(x):
    """A count in at most six characters: 1,234 / 56k / 1.6M / 2.25B."""
    for least, size, unit, digits in ((1e9, 1e9, "B", 2), (1e6, 1e6, "M", 1), (1e4, 1e3, "k", 0)):
        if x >= least:
            return f"{x / size:.{digits}f}{unit}"
    return f"{x:,}"


CSS = """
:root{--bg:#fbfaf7;--fg:#1d1c1a;--dim:#6b6860;--line:#dcd8cf;--card:#fff;--bad:#a4281b;--warn:#8a5a00;--good:#2c6e3f;--bar:#3d6a9e}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--fg:#eceae4;--dim:#9c988e;--line:#35332e;--card:#1f1e1b;--bad:#f08a7c;--warn:#e2b25a;--good:#7fc993;--bar:#7aa7dc}}
*{box-sizing:border-box}body{margin:0;padding:24px 16px 48px;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:960px;margin:0 auto}h1{font-size:22px;margin:0 0 4px}h1 span{color:var(--dim);font-weight:400}
h2{font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin:28px 0 8px}
p{margin:6px 0}.dim{color:var(--dim)}.note{border-left:3px solid var(--warn);padding:6px 12px;background:var(--card);margin:12px 0}
.note.bad{border-color:var(--bad)}.note.done{border-color:var(--good)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:10px 12px}
.tile b{display:block;font-size:24px;line-height:1.2;font-variant-numeric:tabular-nums}.tile small{color:var(--dim)}
.bar{height:6px;background:var(--line);border-radius:3px;margin-top:8px;overflow:hidden}.bar i{display:block;height:100%;background:var(--bar)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:5px 12px 5px 0;border-bottom:1px solid var(--line);vertical-align:top}th{font-weight:600;color:var(--dim);font-size:13px}
td.n,th.n{text-align:right}.bad{color:var(--bad)}.warn{color:var(--warn)}
"""

SCRIPT = """(function(){var p=document.getElementById("age");if(!p||p.dataset.live!=="1")return;
var old=Date.now()/1000-Number(p.dataset.at);if(old>Number(p.dataset.stale)){p.className="note bad";
p.textContent="This page was last written "+Math.round(old/60)+" minutes ago. The runner rewrites it on every pass, so the runner is not running: it was stopped, or this machine slept.";}})();"""


def render(snap):
    """The page for a snapshot. Every value is escaped: a reason can hold whatever a stop command printed."""
    e = lambda x: _html.escape(str(x), quote=True)  # noqa: E731
    n = lambda x: f"{x:,}"  # noqa: E731
    stamp = lambda t: time.strftime("%a %b %d %H:%M:%S", time.localtime(t)) if t else "?"  # noqa: E731
    g, pg, live = snap["groups"], snap["pages"], snap["state"] == "running"
    out = ["<!doctype html>", '<html lang="en"><head><meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
           '<meta http-equiv="refresh" content="60">', "<title>Run status</title>", f"<style>{CSS}</style></head><body><main>",
           f"<h1>Run status <span>{e(snap['run'])}{' &middot; lane ' + e(snap['lane']) if snap.get('lane') else ''}</span></h1>"]
    stale = max(300.0, 10 * float(snap.get("poll_seconds") or 30))
    said = {"running": "The runner rewrites this page on every pass, and the page reloads itself each minute.",
            "ended": "The run has ended; this is its last pass.",
            "not running": "Written by hand with `run.py status --html`: no runner was working on this folder."}[snap["state"]]
    out.append(f'<p id="age" class="dim" data-at="{int(snap["written_at"])}" data-stale="{stale:g}" data-live="{1 if live else 0}">'
               f"Written {e(stamp(snap['written_at']))}. {e(said)}</p>")
    if snap["state"] == "ended":
        out.append(f'<p class="note done"><b>Run ended:</b> {e(snap.get("not_starting") or "")}</p>')
    elif snap.get("not_starting"):
        out.append(f'<p class="note"><b>No new groups are being started:</b> {e(snap["not_starting"])}. The running ones finish.</p>')
    if snap.get("holding"):
        out.append(f'<p class="note"><b>Holding:</b> {e(snap["holding"])}</p>')
    if snap.get("prices_error"):
        out.append(f'<p class="note bad">{e(snap["prices_error"])}</p>')
    share = 100.0 * pg["finished"] / pg["total"] if pg["total"] else 0.0
    tiles = [(f"{n(pg['finished'])}", f"of {n(pg['total'])} pages finished", f'<div class="bar"><i style="width:{share:.1f}%"></i></div>'),
             (n(g["running"]), "groups running", ""), (n(g["done"]), "groups done", ""),
             (f'<span class="{"bad" if g["failed"] else ""}">{n(g["failed"])}</span>', "groups failed", ""), (n(g["todo"]), "groups to do", ""),
             (n(snap["paid_calls"]), "paid calls" + (f" of a cap of {n(snap['paid_cap'])}" if snap["paid_cap"] else ""), "")]
    t = snap.get("tokens")
    if t:                                                           # rounded here; the exact figures are in status.json and `run.py cost`
        fed = t["input"] + t["cache_read"] + t["cache_write"]
        tiles.append((f'<span title="{n(t["output"])}">{short(t["output"])}</span>', "output tokens", ""))
        tiles.append((f'<span title="{n(fed)}">{short(fed)}</span>', f"input tokens, {100 * t['cache_read'] // max(1, fed)}% of them cached", ""))
    if "money" in snap:
        tiles.append((f"${snap['money']:,.2f}", "agent tokens, an estimate", ""))
    out.append('<div class="tiles">' + "".join(f'<div class="tile"><b>{b}</b><small>{e(s)}</small>{extra}</div>' for b, s, extra in tiles) + "</div>")
    notes = []
    if not t:
        notes.append("Agent tokens: unknown. No group has left output the runner can read them from.")
    elif snap.get("tokens_unknown_groups"):
        notes.append(f"Agent tokens are unknown for {snap['tokens_unknown_groups']} group(s), which are in no total above.")
    if t and "money" not in snap and not snap.get("prices_error"):
        notes.append("No price was given, so no money is shown.")
    if snap.get("median_group_minutes") is not None:
        notes.append(f"A finished group took {snap['median_group_minutes']} minutes (median).")
    if snap.get("flagged_pages"):
        notes.append(f"{snap['flagged_pages']} finished page(s) have something for the reviewer to look at.")
    out += [f'<p class="dim">{e(x)}</p>' for x in notes]
    last = snap.get("last_failure")
    out.append("<h2>Last failure</h2>")
    out.append(f'<p><b>{e(last["group"])}</b>, {e(stamp(last.get("ended")))}: <span class="bad">{e(last["why"])}</span></p>' if last
               else '<p class="dim">No group has failed.</p>')
    out.append("<h2>Running</h2>")
    if snap["running"]:
        rows = []
        for r in snap["running"]:
            quiet = f'<span class="warn">nothing written for {e(r["idle_minutes"])} min</span>' if r.get("idle_minutes") else ""
            again = f'<span class="warn">{e(r["repeat_warnings"])} repeated command warning(s)</span>' if r.get("repeat_warnings") else ""
            tk = r.get("tokens")
            rows.append(f'<tr><td>{e(r["group"])}</td><td class="n">{e(r["pages"])}</td><td class="n">{e(r["minutes"])} of {r["max_minutes"]:g}</td>'
                        f'<td class="n">{n(r["paid_calls"])}</td><td class="n">{n(tk["output"]) if tk else "unknown"}</td>'
                        f'<td>{" &middot; ".join(x for x in (quiet, again) if x)}</td></tr>')
        out.append('<div class="scroll"><table><tr><th>Group</th><th class="n">Pages</th><th class="n">Minutes</th><th class="n">Paid calls</th>'
                   '<th class="n">Output tokens</th><th>To look at</th></tr>' + "".join(rows) + "</table></div>")
    else:
        out.append('<p class="dim">No group is running.</p>')
    if snap["failed"]:
        out.append(f"<h2>Failed ({len(snap['failed'])})</h2>")
        rows = [f'<tr><td>{e(f["group"])}</td><td>{e(stamp(f.get("ended")))}</td><td>{e(f["why"])}</td></tr>' for f in snap["failed"][:100]]
        out.append('<div class="scroll"><table><tr><th>Group</th><th>Ended</th><th>Why</th></tr>' + "".join(rows) + "</table></div>")
        out.append('<p class="dim">A failed group is not retried by itself: `run.py requeue GROUP` puts it back.</p>')
    out.append(f"</main><script>{SCRIPT}</script></body></html>")
    return "\n".join(out) + "\n"


def _write(path, text):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)                                           # a browser reloading mid-write never sees half a page


def write(root, snap, also_json=True):
    """Write RUN/status.html (and status.json) whole. Returns the page's path."""
    if also_json:
        _write(os.path.join(root, "status.json"), json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
    path = os.path.join(root, "status.html")
    _write(path, render(snap))
    return path
