"""Acceptance sampling for review: which finished pages a person reads in full, and what they found there.

One person cannot read every page of a long run. A sample is one page in N of every chapter. Which pages is settled
by a hash of the seed and each page's id, so the same seed and rate over the same pages always give the same sample,
nobody chooses the pages, and what the automatic checks said about a page plays no part. The seed and rate are one
line in the review log (`{"ev": "sample", ...}`); everything else is worked out from the log and the page list each
time it is asked for, like the rest of the review state.

A sampled page counts as
  passed     a person approved it (the image as it is now) and no problem was confirmed on it;
  defect     a person confirmed at least one problem on it: a note they wrote, or a check's finding they confirmed,
             that was not withdrawn. It stays a defect after it is fixed: the count is of what the agents delivered;
  unchecked  neither yet.

Standard library only: the chapter runner reads the same state to decide whether a chapter may be packed.
"""
import hashlib
import json
import math
import os
import re

NOT_A_DEFECT = ("proposed", "dismissed", "wontfix")     # a finding nobody confirmed, or a note that was withdrawn


def nat(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def _load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def events(root):
    try:
        with open(os.path.join(root, "review", "notes.jsonl")) as f:
            return [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []


def setting(evs):
    """The sample in force: the last one set. -> {"rate", "seed", "at"} or None."""
    for e in reversed(evs):
        if e.get("ev") == "sample" and int(e.get("rate") or 0) >= 1:
            return {"rate": int(e["rate"]), "seed": str(e.get("seed")), "at": e.get("at")}
    return None


def rank(seed, pid):
    return hashlib.sha256(f"{seed}|{pid}".encode()).hexdigest()


def draw(pages, rate, seed):
    """{chapter: [page ids]}: of each chapter's n pages, the ceil(n / rate) whose hash with the seed ranks lowest.
    At least one page a chapter, so no chapter goes unseen."""
    by = {}
    for p in pages:
        by.setdefault(p["chapter"], []).append(p["id"])
    return {ch: sorted(sorted(ids, key=lambda i: rank(seed, i))[:math.ceil(len(ids) / rate)], key=nat) for ch, ids in by.items()}


def _tail(pop, bad, n, lo, hi):
    """P(lo <= X <= hi) for X defective pages among n drawn without replacement from pop pages of which bad are defective."""
    return sum(math.comb(bad, x) * math.comb(pop - bad, n - x) for x in range(max(lo, n - (pop - bad)), min(hi, bad) + 1)) / math.comb(pop, n)


def bounds(pop, checked, defects, risk=0.05):
    """(fewest, most) defective pages among `pop` that a random `checked` of them showing `defects` does not rule out,
    each side at half of `risk`. Exact for a sample drawn without replacement; wide when `checked` is small."""
    if not 0 < checked <= pop or not 0 <= defects <= checked:
        return None
    def first(a, b, ok):                                # the smallest k in a..b for which ok(k), ok being false then true
        while a < b:
            m = (a + b) // 2
            a, b = (a, m) if ok(m) else (m + 1, b)
        return a
    top = pop - (checked - defects)                     # the pages seen to be clean cannot be defective
    lo = first(defects, top, lambda k: _tail(pop, k, checked, defects, checked) > risk / 2)
    hi = first(defects, top, lambda k: k == top or _tail(pop, k + 1, checked, 0, defects) <= risk / 2)
    return lo, hi


def state(root, ranges=False):
    """Everything about the sample, folded from the review log, the page list and the runner's queue.
    -> {"sample": setting or None, "pages": {id: {...}}, "chapters": {name: row}, "lanes": {name: row}}
    row = {"pages", "approved", "sampled", "passed", "defect", "unchecked", "open": [sampled ids not approved now]},
    and with `ranges` a "range": (fewest, most) pages of the row that may have a defect, or None with nothing checked."""
    evs = events(root)
    pages = _load(os.path.join(root, "review", "pages.json"), []) or []
    agent = {g.get("id"): g.get("agent") for g in _load(os.path.join(root, "queue.json"), []) or [] if isinstance(g, dict)}
    s = setting(evs)
    drawn = {i for ids in draw(pages, s["rate"], s["seed"]).values() for i in ids} if s else set()
    verdict, notes = {}, {}
    for e in evs:
        if e.get("ev") == "verdict":
            verdict[e.get("page")] = e
        elif e.get("ev") == "note":
            notes[e.get("id")] = {"page": e.get("page"), "kind": e.get("kind"), "status": e.get("status") or "open"}
        elif e.get("ev") == "status" and e.get("id") in notes:
            notes[e["id"]]["status"] = e.get("to")
    confirmed = {}
    for nid, n in notes.items():
        if n["status"] not in NOT_A_DEFECT:
            confirmed.setdefault(n["page"], []).append(f"{nid} {n['kind']}")
    out = {"sample": s, "pages": {}, "chapters": {}, "lanes": {}}
    for p in pages:
        v = verdict.get(p["id"]) or {}
        ok = v.get("verdict") == "approved" and v.get("sha256") == p.get("sha256")
        found = confirmed.get(p["id"], [])
        lane = agent.get(p.get("group")) or "(no runner)"
        st = None if p["id"] not in drawn else "defect" if found else "passed" if ok else "unchecked"
        out["pages"][p["id"]] = {"chapter": p["chapter"], "lane": lane, "approved": ok, "sampled": st is not None, "state": st, "defects": found}
        for table, key in ((out["chapters"], p["chapter"]), (out["lanes"], lane)):
            row = table.setdefault(key, {"pages": 0, "approved": 0, "sampled": 0, "passed": 0, "defect": 0, "unchecked": 0, "open": []})
            row["pages"] += 1
            row["approved"] += ok
            if st:
                row["sampled"] += 1
                row[st] += 1
                if not ok:
                    row["open"].append(p["id"])
    for table in (out["chapters"], out["lanes"]) if ranges else ():
        for row in table.values():
            row["range"] = bounds(row["pages"], row["passed"] + row["defect"], row["defect"])
    return out


def view(root):
    """What the viewer needs to mark the sample: {"rate", "seed", "pages": [ids]} or None when none is set."""
    st = state(root)
    return {**st["sample"], "pages": [i for i, p in st["pages"].items() if p["sampled"]]} if st["sample"] else None


def report(st):
    """The sample as lines of text: counts for every chapter and every agent lane, never a percentage."""
    s = st["sample"]
    if not s:
        return ["no sample has been drawn"]
    n, k = len(st["pages"]), sum(p["sampled"] for p in st["pages"].values())
    out = [f"sample: 1 page in {s['rate']} of every chapter, seed {s['seed']}" + (f", set {s['at']}" if s.get("at") else "")
           + f": {k} of {n} finished pages"]
    width = max([len(x) for t in ("chapters", "lanes") for x in st[t]] + [7])
    for title, table in (("chapter", st["chapters"]), ("lane", st["lanes"])):
        out += ["", f"{title:<{width}}  pages  sampled  passed  defect  not checked   could have a defect"]
        for name in sorted(table, key=nat):
            r = table[name]
            rng = f"{r['range'][0]} to {r['range'][1]} of {r['pages']} pages" if r.get("range") else "nothing checked yet"
            out.append(f"{name:<{width}}  {r['pages']:>5}  {r['sampled']:>7}  {r['passed']:>6}  {r['defect']:>6}  {r['unchecked']:>11}   {rng}")
    out += ["", "passed: a person approved the page and confirmed no problem on it. defect: a person confirmed at least one",
            "problem (it counts even once fixed). could have a defect: how many of that chapter's or lane's pages may have",
            "one, given only the sampled pages checked so far (95 samples in 100 land inside such a range; for a lane it",
            "is rougher, since the sample is drawn by chapter). Few pages checked means a wide range."]
    bad = [f"{i} ({', '.join(p['defects'])})" for i, p in st["pages"].items() if p["state"] == "defect"]
    todo = [i for r in st["chapters"].values() for i in r["open"]]
    if bad:
        out += ["", "sampled pages with a confirmed defect: " + "; ".join(bad)]
    out += ["", ("sampled pages still to approve: " + " ".join(sorted(todo, key=nat))) if todo else "every sampled page is approved"]
    return out


def command(root, add, rate=None, seed=None, as_json=False):
    """`review.py sample`: with a rate, set the sample (one line in the review log, written through `add`); then, or
    with no rate, report it. -> lines to print. Exits with what to do when there is nothing to sample or report."""
    was = state(root)
    if not was["pages"]:
        raise SystemExit(f"no finished pages are listed in {os.path.join(root, 'review', 'pages.json')}: run the chapter runner, "
                         "or `review.py index RUN PAGE_DIR...`, first")
    lines = []
    if rate is None:
        if seed is not None:
            raise SystemExit("--seed chooses the pages of a new sample: give --rate N with it")
        if not was["sample"]:
            raise SystemExit("no sample has been drawn: `review.py sample RUN --rate 10` marks one page in ten of every chapter")
    else:
        if rate < 1:
            raise SystemExit("--rate N means one page in N: N must be 1 or more (1 is every page)")
        seed = str(seed) if seed is not None else str(int.from_bytes(os.urandom(4), "big"))
        old = was["sample"]
        if old and (old["rate"], old["seed"]) == (rate, seed):
            lines.append("that is the sample already in force: nothing changed")
        else:
            add({"ev": "sample", "rate": rate, "seed": seed, "by": "reviewer"})
            if old:
                judged = [i for i, p in was["pages"].items() if p["state"] in ("passed", "defect")]
                now = state(root)["pages"]
                lines.append(f"this replaces the sample set {old.get('at') or 'earlier'} (1 in {old['rate']}, seed {old['seed']}), of which a person "
                             f"had judged {len(judged)} page(s); {sum(now[i]['sampled'] for i in judged)} of those are in the new sample. "
                             "The log keeps both lines. Drawing again until a sample looks good defeats it.")
            lines.append("the viewer marks these pages; read each in full, whatever the checks found, and approve it or note what is wrong")
    st = state(root, ranges=True)
    return [json.dumps(st, ensure_ascii=False)] if as_json else lines + report(st)
