#!/usr/bin/env python3
"""Token ledger: what a group's agent used, read from the structured output its command-line tool left in the
group folder, and what that comes to at prices the operator supplies.

  ledger.py GROUP_DIR      print what is read from one group folder (the format found, tokens per model),
                           e.g. ledger.py runs/my-series/groups/ch-001-01

There is one small reader per known output format. A folder none of them recognises is "unknown": tokens are
never guessed. Counts are brought to one meaning whatever the tool calls them:

  input        input tokens that were not served from a cache
  cache_read   input tokens served from a cache
  cache_write  input tokens written to a cache (only some tools report it)
  output       output tokens, thinking included
  thinking     the part of `output` that was thinking, where the tool says

Money comes from the run folder's `prices.toml`, and where that names no price, from the agent's own tool if it says
what a job cost (Claude Code does, at list price). This file holds no price. Each table of prices.toml is one
model (the name the agent's log gives) or, for a log that names no model, the group's agent or lane name:

  ["some-model"]
  input = <money per million input tokens>
  output = <money per million output tokens>
  cache_read = <per million cached input tokens>     # optional; left out, cached input is charged as input
  cache_write = <per million tokens written to a cache>   # optional; left out, charged as input
"""
from __future__ import annotations

import json
import os
import sys
import tomllib

KEYS = ("input", "cache_read", "cache_write", "output", "thinking")
PRICE_KEYS = ("input", "output", "cache_read", "cache_write")
FIRST = ("agent.jsonl", "claude-result.json")                       # where the wrappers and the example lines write
OURS = ("gate", "eyes", "centring-", "names-", "chapter-script", "script")        # what the runner itself and the tools leave there
LAST = ("agent.log",)                                               # the agent's own output, when it printed JSON there
NOT_OUTPUT = {"glossary.json", "proposals.json", "styles.json", "image-calls.jsonl", "mt-repeat.json"}
MARKS = ('"usage"', '"stats"', '"modelUsage"')                      # a long line with none of these is not parsed
_CACHE: dict = {}


def _add(t, counts):
    """Counts added to a sum; money only where a tool reported some."""
    for k in KEYS:
        t[k] += _n(counts.get(k))
    if isinstance(counts.get("usd"), (int, float)):
        t["usd"] = round(t.get("usd", 0.0) + counts["usd"], 6)
    return t


def _n(x):
    try:
        return max(0, int(x or 0))
    except (TypeError, ValueError):
        return 0


def objects(path):
    """Every JSON object in a file, whether the file is JSON Lines, one document, or a log with an indented
    document inside it. Read a line at a time: an agent's event stream can be large."""
    def out(o):
        for x in o if isinstance(o, list) else [o]:
            if isinstance(x, dict):
                yield x

    with open(path, errors="replace") as f:
        doc, size = None, 0
        for line in f:
            if doc is not None:                                     # inside an indented document
                doc.append(line)
                size += len(line)
                if line[:1] in "}]":
                    try:
                        yield from out(json.loads("".join(doc)))
                    except ValueError:
                        pass
                    doc = None
                elif size > 32 << 20:
                    doc = None
                continue
            s = line.strip()
            if s in ("{", "["):
                doc, size = [line], len(line)
            elif s[:1] in "{[" and (len(s) < 4000 or any(m in s for m in MARKS)):
                try:
                    yield from out(json.loads(s))
                except ValueError:
                    pass


class _Reader:
    name = ""

    def __init__(self):
        self.rows = {}                                              # key -> (model, counts); a key seen again replaces

    def put(self, key, model, **counts):
        self.rows[key if key is not None else ("row", len(self.rows))] = (str(model or ""), counts)

    def result(self):
        by = {}
        for model, counts in self.rows.values():
            _add(by.setdefault(model, dict.fromkeys(KEYS, 0)), counts)
        return {m: t for m, t in by.items() if any(t.values())}


class Antigravity(_Reader):
    """`agy --output-format stream-json`: a line per step; a finished agent_response step carries that one model
    call's usage. `input_tokens` leaves the cached part out and `output_tokens` takes thinking in."""
    name = "antigravity"
    model = ""

    def feed(self, o):
        ev = o.get("event")
        if ev == "init" and isinstance(o.get("init"), dict):
            self.model = str(o["init"].get("model") or self.model)
        s = o.get("step_update") if ev == "step_update" else None
        if isinstance(s, dict) and s.get("step_type") == "agent_response" and isinstance(s.get("usage"), dict) and s.get("state", "DONE") == "DONE":
            u, i = s["usage"], s.get("step_index")
            self.put(None if i is None else (s.get("conversation_id"), i), self.model, input=u.get("input_tokens"), cache_read=u.get("cache_read_tokens"),
                     output=u.get("output_tokens"), thinking=u.get("thinking_tokens"))


class Codex(_Reader):
    """`codex exec --json`: each `turn.completed` line carries a usage object. `input_tokens` takes the cached part
    in, so it is taken off. The stream names no model."""
    name = "codex"

    def feed(self, o):
        u = o.get("usage")
        if o.get("type") == "turn.completed" and isinstance(u, dict):
            cached = _n(u.get("cached_input_tokens"))
            self.put(None, "", input=max(0, _n(u.get("input_tokens")) - cached), cache_read=cached, output=u.get("output_tokens"),
                     thinking=u.get("reasoning_output_tokens"))


class ClaudeCode(_Reader):
    """`claude -p --output-format json` (or the last line of stream-json): one result object. `modelUsage` has every
    model the run called, subagents included; `usage` is the main loop only and is used when there is nothing else.
    A resumed session reports its whole total again, so the last result of a session stands for that session."""
    name = "claude-code"

    def feed(self, o):
        if o.get("type") != "result":
            return
        mu, u, sid = o.get("modelUsage"), o.get("usage"), o.get("session_id")
        if isinstance(mu, dict) and any(isinstance(x, dict) for x in mu.values()):
            for k in [k for k in self.rows if k[0] == sid]:
                del self.rows[k]
            for model, x in mu.items():
                if isinstance(x, dict):
                    self.put((sid, model), model, input=x.get("inputTokens"), cache_read=x.get("cacheReadInputTokens"),
                             cache_write=x.get("cacheCreationInputTokens"), output=x.get("outputTokens"), thinking=x.get("thinkingTokens"),
                             **({"usd": x["costUSD"]} if isinstance(x.get("costUSD"), (int, float)) else {}))
        elif isinstance(u, dict) and "input_tokens" in u:
            self.put((sid, ""), "", input=u.get("input_tokens"), cache_read=u.get("cache_read_input_tokens"),
                     cache_write=u.get("cache_creation_input_tokens"), output=u.get("output_tokens"))


class GeminiCli(_Reader):
    """`gemini --output-format json`: one object whose stats.models.<model>.tokens has prompt (cached part included),
    cached, candidates (thinking left out), thoughts and tool. The stream form's result event gives each model
    input_tokens (cached included), cached, output_tokens and total_tokens, with no thinking figure: output is then
    taken as total less prompt, which takes thinking in."""
    name = "gemini-cli"

    def feed(self, o):
        st = o.get("stats")
        if not isinstance(st, dict):
            return
        models = st.get("models") if isinstance(st.get("models"), dict) and st.get("models") else {"": st}
        for model, m in models.items():
            t = m.get("tokens") if isinstance(m, dict) else None
            if isinstance(t, dict) and "prompt" in t:
                cached, th = _n(t.get("cached")), _n(t.get("thoughts"))
                self.put(None, model, input=max(0, _n(t.get("prompt")) - cached) + _n(t.get("tool")), cache_read=cached,
                         output=_n(t.get("candidates")) + th, thinking=th)
            elif isinstance(m, dict) and "input_tokens" in m and "output_tokens" in m:
                cached, prompt = _n(m.get("cached")), _n(m.get("input_tokens"))
                self.put(None, model, input=max(0, prompt - cached), cache_read=cached,
                         output=max(_n(m.get("output_tokens")), _n(m.get("total_tokens")) - prompt))


class Pi(_Reader):
    """`pi --mode json`: every finished assistant message (and every compaction) carries the usage of its one model
    call. `input` leaves the cached part out and `output` takes reasoning in. turn_end repeats the message's usage
    and is not counted."""
    name = "pi"
    model = ""

    def feed(self, o):
        t = o.get("type")
        m = o.get("message") if t == "message_end" else o.get("result") if t == "compaction_end" else None
        u = m.get("usage") if isinstance(m, dict) else None
        if not isinstance(u, dict) or "input" not in u or "output" not in u or (t == "message_end" and m.get("role") != "assistant"):
            return
        self.model = str(m.get("model") or self.model)
        self.put(m.get("responseId"), self.model, input=u.get("input"), cache_read=u.get("cacheRead"), cache_write=u.get("cacheWrite"),
                 output=u.get("output"), thinking=u.get("reasoning"))


READERS = (Antigravity, Codex, ClaudeCode, GeminiCli, Pi)


def read_file(path):
    """(format name, {model: counts}) from one file, or None when no reader finds usage in it."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    sig = (st.st_size, st.st_mtime_ns)
    if _CACHE.get(path, (None,))[0] == sig:
        return _CACHE[path][1]
    readers, got = [r() for r in READERS], None
    try:
        for o in objects(path):
            for r in readers:
                r.feed(o)
    except OSError:
        return None
    for r in readers:
        by = r.result()
        if by:
            got = (r.name, by)
            break
    _CACHE[path] = (sig, got)
    return got


def read_group(gd):
    """{"format", "source", "models": {model: counts}} for a group folder, or {"format": "unknown"}. The first file
    that holds usage is the answer (a wrapper may write the same stream to two places): the wrappers' own files,
    then any other .json or .jsonl directly in the folder, then agent.log."""
    try:
        names = sorted(n for n in os.listdir(gd) if n.endswith((".json", ".jsonl")) and n not in NOT_OUTPUT and n not in FIRST
                       and not n.startswith(OURS))
    except OSError:
        return {"format": "unknown"}
    for name in (*FIRST, *names, *LAST):
        p = os.path.join(gd, name)
        got = read_file(p) if os.path.isfile(p) else None
        if got:
            return {"format": got[0], "source": name, "models": got[1]}
    return {"format": "unknown"}


def read_step(d, log):
    """The same for one of several agents that ran in one folder, one after the other, whose own output is `log`."""
    for name in (*FIRST, log):
        p = os.path.join(d, name)
        got = read_file(p) if os.path.isfile(p) else None
        if got:
            return {"format": got[0], "source": name, "models": got[1]}
    return {"format": "unknown"}


def merged(usages):
    """Several agents' usage as one record."""
    models, formats = {}, []
    for u in usages:
        if (u or {}).get("models"):
            formats.append(u["format"])
            for m, counts in u["models"].items():
                _add(models.setdefault(m, dict.fromkeys(KEYS, 0)), counts)
    return {"format": formats[0], "source": f"{len(formats)} agents", "models": models} if formats else {"format": "unknown"}


def with_checks(usage, d):
    """`usage` and the page checks made in the folder `d`, where the command that answered them says what each cost (Claude Code does).
    Calls to a model endpoint name no cost and stay what they were: counted as calls."""
    if not (usage or {}).get("models"):
        return usage
    models = {m: dict(c) for m, c in usage["models"].items()}
    try:
        with open(os.path.join(d, "image-calls.jsonl"), encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return usage
    for line in lines:
        try:
            r = json.loads(line)
            u = r["usage"]
            if isinstance(u["usd"], (int, float)):
                _add(models.setdefault(r.get("model") or "page checks", dict.fromkeys(KEYS, 0)),
                     {"input": u.get("prompt_tokens"), "output": u.get("completion_tokens"), "usd": u["usd"]})
        except (ValueError, KeyError, TypeError):
            continue
    return {**usage, "models": models}


def read_all(gd):
    """A group with everybody who worked on it: the look at its pages (rig/gate.py) leaves the sum of all of them in gate.json.
    The page checks are added where their cost is known."""
    return with_checks(_agents(gd), gd)


def _agents(gd):
    try:
        with open(os.path.join(gd, "gate.json"), encoding="utf-8") as f:
            u = json.load(f).get("usage")
        if isinstance(u, dict) and u.get("models"):
            return u
    except (OSError, ValueError, AttributeError):
        pass
    return read_group(gd)


def total(usages):
    """The sum of several groups' counts, or None when none of them is known."""
    t, known = dict.fromkeys(KEYS, 0), False
    for u in usages:
        for counts in ((u or {}).get("models") or {}).values():
            known = True
            for k in KEYS:
                t[k] += _n(counts.get(k))
    return t if known else None


# ---- money: only from the operator's own prices
def load_prices(root):
    """{name: {"input", "output", "cache_read"?, "cache_write"?}} from RUN/prices.toml, money per million tokens.
    None when there is no file or it names no model. ValueError, with what to fix, when the file is wrong."""
    path = os.path.join(root, "prices.toml")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ValueError(f"prices.toml cannot be read ({e}): correct it or remove it") from None
    for name, p in raw.items():
        ok = isinstance(p, dict) and all(k in PRICE_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 for k, v in p.items())
        if not ok or "input" not in p or "output" not in p:
            raise ValueError(f'prices.toml: ["{name}"] needs input and output as numbers per million tokens (cache_read and cache_write are optional)')
    return raw or None


def money(usage, prices, agent=""):
    """(money for one group, [model names with no price]). A model is looked up by the name its log gives, then by
    the group's agent or lane name; a price of yours goes before what the tool itself reported. None when neither says anything."""
    got, missing = None, []
    for model, c in ((usage or {}).get("models") or {}).items():
        p = (prices or {}).get(model) or (prices or {}).get(agent)
        if not p:
            if isinstance(c.get("usd"), (int, float)):
                got = (got or 0.0) + c["usd"]
            else:
                missing.append(model or agent or "?")
            continue
        got = (got or 0.0) + (_n(c.get("input")) * p["input"] + _n(c.get("output")) * p["output"]
                              + _n(c.get("cache_read")) * p.get("cache_read", p["input"])
                              + _n(c.get("cache_write")) * p.get("cache_write", p["input"])) / 1e6
    return got, missing


def report(rows, prices):
    """The text of `run.py cost`. rows: [{"id", "chapter", "agent", "status", "usage"}], one per group attempt."""
    f = lambda n: f"{n:,}"  # noqa: E731
    cols = ("input", "cache_read", "cache_write", "output")
    own = bool(prices)
    shown = own or any("usd" in c for r in rows for c in ((r["usage"] or {}).get("models") or {}).values())      # your prices, or what the agents' tool said
    head = ["", "status", "read as", "model", "input", "cached input", "cache write", "output"] + (["money"] if shown else [])
    table, unknown, unpriced = [], [], set()

    def line(label, status, fmt, model, counts, usd):
        return [label, status, fmt, model or "-"] + [f(counts[k]) for k in cols] + ([("-" if usd is None else f"${usd:,.2f}")] if shown else [])

    def group_by(key, title):
        table.append([title] + [""] * (len(head) - 1))
        seen = []
        for r in rows:
            if key(r) not in seen:
                seen.append(key(r))
        for name in seen:
            mine = [r for r in rows if key(r) == name]
            lost = sum(1 for r in mine if not (r["usage"] or {}).get("models"))
            many = f"{len(mine)} group{'s' if len(mine) != 1 else ''}" + (f", {lost} unknown" if lost else "")
            t = total(r["usage"] for r in mine)
            if t is None:
                table.append(["  " + str(name), many, "", "-"] + ["-"] * (len(head) - 4))
                continue
            usd = [money(r["usage"], prices, r.get("agent") or "")[0] for r in mine] if shown else []
            usd = [x for x in usd if x is not None]
            table.append(line("  " + str(name), many, "", "", t, sum(usd) if usd else None))

    table.append(["by group"] + [""] * (len(head) - 1))
    for r in rows:
        models = (r["usage"] or {}).get("models") or {}
        if not models:
            unknown.append(r["id"])
            table.append(["  " + r["id"], r["status"], "unknown", "-"] + ["-"] * (len(head) - 4))
        for model, counts in models.items():
            usd, missing = money({"models": {model: counts}}, prices, r.get("agent") or "") if shown else (None, [])
            unpriced.update(missing)
            table.append(line("  " + r["id"], r["status"], r["usage"]["format"], model, counts, usd))
    group_by(lambda r: r["chapter"], "by chapter")
    group_by(lambda r: r.get("agent") or "?", "by agent or lane")
    t = total(r["usage"] for r in rows)
    if t is None:
        out = [f"tokens: unknown for all {len(rows)} group(s). No agent output with token usage was found in the group folders."]
    else:
        widths = [max(len(str(x[i])) for x in [head] + table) for i in range(len(head))]
        out = ["  ".join(str(c).ljust(w) if i < 4 else str(c).rjust(w) for i, (c, w) in enumerate(zip(row, widths))).rstrip() for row in [head] + table]
        out.append(f"total: input {f(t['input'])}, cached input {f(t['cache_read'])}, cache write {f(t['cache_write'])}, output {f(t['output'])}"
                   f" (of it thinking {f(t['thinking'])}, where the agent's tool reports it)")
    if unknown and t is not None:
        out.append(f"tokens unknown for {len(unknown)} group(s), which are in no total: {', '.join(unknown[:12])}{' ...' if len(unknown) > 12 else ''}")
    if not shown:
        out.append("no price was given: tokens only. For money, write prices.toml in the run folder (docs/operations.md).")
    elif t is not None:
        usd = [money(r["usage"], prices, r.get("agent") or "")[0] for r in rows]
        usd = [x for x in usd if x is not None]
        out.append(f"money: ${sum(usd):,.2f} " + ("by prices.toml. An estimate from your own prices" if own else "by the agents' own tool, at list price. An estimate")
                   + ", not a bill: agents on a subscription cost what the subscription costs.")
        if unpriced:
            out.append(f"no price for: {', '.join(sorted(unpriced))}. Their tokens are in no money figure: add a table for each to prices.toml.")
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    print(json.dumps(read_group(sys.argv[1]), indent=1))
