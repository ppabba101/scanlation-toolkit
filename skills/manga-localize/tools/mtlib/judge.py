"""A second model checks the translation itself.

Every other check in this toolkit looks at pixels or at lettering. None asks whether the English says what the
Japanese says: a line can be clean, well set and wrong. `secondread --translation` shows the page to the reader
model (the same OpenAI-compatible endpoint `secondread` and `readback` use) together with each line's Japanese as
the letterer read it and the English it wrote, and lets the model answer only with findings from a closed list:
a flipped negation or question, a wrong speaker or addressee, a wrong pronoun for a subject the Japanese leaves
out, content dropped, content added, a name not as the glossary has it, a changed figure.

Two things make that worth a paid call. The reader is a different model family from the agent that translated,
because a model is lenient with its own family's work. And it is given no room to talk about style: a finding
outside the list is dropped and counted, a finding about a line that is not in the inventory is dropped and
counted, and only four fields of a finding are kept (which line, which kind, why, and what in the panel or the
Japanese supports it), so English the model wrote for the page has no field to arrive in. A reply that is not
the JSON asked for is an error with the raw reply kept, never "no findings".

Findings are questions for a reviewer. This check has been tried against a stand-in endpoint on drawn test
pages only: it has not been run on a real page, and how often it raises a false alarm is not known.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.request

from .common import die, load_rgb, sha256_file, write_json
from .model import endpoint
from .view import ruler_view

CATEGORIES = {
    "polarity": "a negation or a question is flipped: a denial became an assertion, a question a statement, or the reverse",
    "speaker": "the line is attributed to, or addressed to, the wrong person",
    "pronoun": "the English gives the wrong person or gender (I, you, he, she, we, they) for a subject or object the Japanese leaves out",
    "dropped": "content in the Japanese is missing from the English",
    "added": "the English states content that is not in the Japanese",
    "name": "a name or term is not rendered as the glossary below gives it",
    "number": "a figure, quantity, date, time or amount is different",
}
KEPT = ("region", "category", "reason", "evidence")          # the only fields of a finding that survive the parser
WHO = ("speaker", "to", "subject")                           # per line, when the inventory records them
CAST = ("pronoun", "first_person", "speech", "address")      # per character, when the glossary records them. "voice" is
                                                             # how the English should sound: style, which is not asked about
CAVEAT = ("These are questions for a reviewer, not corrections. This check has not been run on a real page and its "
          "false-alarm rate is unknown: do not reword a line on its word alone.")
HELP = """--translation checks the English against the Japanese instead of listing lettering (one paid call a page):

  mt secondread source.png --translation --inventory inventory.json --out work/translation-check.json

The reader model is shown the page, each line's Japanese and English (from the inventory, and from job.json beside
it for what was typeset), who speaks to whom where the inventory says, and the glossary entries that occur on the
page. It may report only: """ + ", ".join(CATEGORIES) + """. It never writes English.
Set MT_READ_MODEL to a model from a DIFFERENT family than the agent that translated: a model goes easy on its own
family's work. Run it on every page or on a sample, as you choose: each call costs money. It has NOT been run on
a real page, so its false-alarm rate is unknown: findings are questions for a reviewer (`review.py index` files
them as proposed notes), not corrections. --reuse reads the saved reply again without a call."""

PROMPT = """You are checking the English translation of one page of a Japanese manga against the page itself. The page is shown with pixel rulers along the top and left edges (the numbers are page pixels); it reads right to left. After these instructions come the page's lines. Each has an id, where it is on the page (box x0,y0,x1,y1 in page pixels), the Japanese as the translator read it (that reading can itself be wrong: read the page), the English the translator wrote, and, where the translator recorded them, who speaks, to whom, and the subject of a sentence whose Japanese leaves it out.

Read the Japanese on the page yourself and look at each panel: whose balloon it is (the tail), who faces whom, what is happening. Then report ONLY errors of these seven kinds:
@@KINDS@@

Rules:
- Say nothing about style, tone, register, word choice, naturalness, punctuation, line breaks or lettering. A free but faithful translation is not an error. Sound effects are not listed and are not your concern.
- NEVER write replacement English, a corrected line or a suggestion. Say what is wrong, not what to write instead.
- Every finding names what supports it: something visible in the panel (a tail, who faces whom, an object) or words in the Japanese. If you cannot point to support, do not report it.
- Report only what you are confident is an error. Nothing to report is a normal answer.
- Use only the ids listed below, at most one finding per line and kind.

Reply with only JSON, nothing before or after it:
{"findings": [{"region": "<id>", "category": "<one of: @@NAMES@@>", "reason": "<one sentence: what is wrong>", "evidence": "<what in the panel or the Japanese supports it>"}]}
With nothing to report: {"findings": []}
""".replace("@@KINDS@@", "\n".join(f'- "{k}": {v}.' for k, v in CATEGORIES.items())).replace("@@NAMES@@", ", ".join(CATEGORIES))


def _flat(s) -> str:
    return " ".join(str(s or "").split())


def _plain(v, limit: int = 200) -> str:
    """A glossary or inventory value as one short line of text, whatever shape it was written in."""
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    return _flat(v)[:limit] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _entries(o, effect: bool = False):
    """Every object in an inventory, with whether it is a sound effect: listed under a key naming effects, or of
    a kind that names one. Inventories are written by agents and differ in shape."""
    if isinstance(o, dict):
        kind = " ".join(str(o.get(k, "")) for k in ("kind", "type")).lower()
        effect = effect or any(s in kind for s in ("effect", "sfx", "sound"))
        yield o, effect
        for k, v in o.items():
            yield from _entries(v, effect or (isinstance(v, list) and ("effect" in k.lower() or "sfx" in k.lower())))
    elif isinstance(o, list):
        for v in o:
            yield from _entries(v, effect)


def page_lines(paths: list) -> tuple[dict, list]:
    """{id: line} for every line that has Japanese and English, in the order the files list them, and the job
    files whose typeset English was used. Sound effects and regions left as drawn are not lines. Where job.json
    sits beside an inventory, its `text` is the English: that is what was typeset, and what the review tool shows."""
    lines: dict = {}
    todo = [(p, False) for p in paths]
    for p in paths:
        job = os.path.join(os.path.dirname(os.path.abspath(p)), "job.json")
        if os.path.isfile(job) and not any(os.path.abspath(q) == job for q, _ in todo):
            todo.append((job, True))
    used = []
    for path, found in todo:
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            die(f"cannot read {path} ({e}); NO paid call was made. Pass the page's inventory.json")
        took = 0
        for e, effect in _entries(data):
            rid = e.get("id")
            if not isinstance(rid, str) or not rid.strip() or effect or e.get("drawn") or str(e.get("kind") or "").lower() == "leave":
                continue
            en = next((_flat(e[n]) for n in ("text", "en", "english") if isinstance(e.get(n), str) and e[n].strip()), "")
            line = lines.get(rid)
            if line is None:
                if found:                                   # a job file adds no line of its own: it has no place on the page for one
                    continue
                line = lines[rid] = {"id": rid, "kind": _plain(e.get("kind") or e.get("type"), 40), "ja": "", "en": ""}
            b = e.get("box")
            if isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b):
                line["box"] = [int(round(v)) for v in b]
            if isinstance(e.get("ja"), str) and e["ja"].strip() and not (found and line["ja"]):
                line["ja"] = _flat(e["ja"])
            if en:
                took += found and en != line["en"]
                line["en"] = en
            for k in WHO:
                if _plain(e.get(k)):
                    line[k] = _plain(e.get(k))
        if found and took:
            used.append((path, took))
    return {rid: ln for rid, ln in lines.items() if ln["ja"] and ln["en"]}, used


def glossary_for(path: str | None, lines: dict) -> tuple[list, list]:
    """The cast and term entries that occur on this page. Only those are sent: a model handed a whole glossary
    starts finding uses for it."""
    if not path:
        return [], []
    try:
        with open(path) as f:
            gl = json.load(f)
    except (OSError, ValueError) as e:
        die(f"cannot read the glossary {path} ({e}); NO paid call was made")
    if not isinstance(gl, dict):
        return [], []
    squeeze = lambda s: re.sub(r"\s+", "", str(s or ""))                                # noqa: E731
    words = lambda s: " " + " ".join(re.findall(r"[a-z0-9]+", str(s or "").lower())) + " "   # noqa: E731
    ja_all = squeeze("".join(ln["ja"] for ln in lines.values()))
    en_all = words(" ".join(ln["en"] for ln in lines.values()))
    who = " | ".join(ln[k] for ln in lines.values() for k in WHO if ln.get(k))    # a character named as speaker, addressee or subject
    ja_all, en_all = ja_all + "|" + squeeze(who), en_all + "|" + words(who)

    def rows(section):
        return [x for x in (gl.get(section) if isinstance(gl.get(section), list) else []) if isinstance(x, dict) and _plain(x.get("en"))]

    cast, terms = [], []
    for x in rows("characters"):
        ja, en = squeeze(x.get("ja")), words(x.get("en"))
        if (ja and ja in ja_all) or (en.strip() and en in en_all):
            cast.append({k: _plain(x.get(k)) for k in ("ja", "en") + CAST if _plain(x.get(k))})
    for x in rows("terms") + rows("signs"):
        if squeeze(x.get("ja")) and squeeze(x.get("ja")) in ja_all:
            terms.append({"ja": _plain(x.get("ja")), "en": _plain(x.get("en"))})
    return cast, terms


def build_prompt(lines: dict, cast: list, terms: list) -> str:
    out = [PROMPT]
    if cast or terms:
        out.append("GLOSSARY (the renderings this series uses; only the entries that occur on this page):")
        for x in cast:
            more = "; ".join(f"{k.replace('_', ' ')}: {x[k]}" for k in CAST if x.get(k))
            out.append(f"- character {x.get('ja', '?')} = {x['en']}" + (f" ({more})" if more else ""))
        for x in terms:
            out.append(f"- {x['ja']} = {x['en']}")
    else:
        out.append('GLOSSARY: none was given for this page, so do not report "name".')
    out.append("\nLINES:")
    for ln in lines.values():
        who = "; ".join(f"{k}: {ln[k]}" for k in WHO if ln.get(k))
        out.append(f"[{ln['id']}]" + (f" box {','.join(str(v) for v in ln['box'])}" if ln.get("box") else "") + (f" {ln['kind']}" if ln["kind"] else "")
                   + (f" | {who}" if who else "") + f"\n  JA: {ln['ja']}\n  EN: {ln['en']}")
    return "\n".join(out) + "\n"


def lines_hash(lines: dict) -> str:
    """What a saved reply is about: these ids with this Japanese and this English."""
    return hashlib.sha256(json.dumps([[ln["id"], ln["ja"], ln["en"]] + [ln.get(k, "") for k in WHO] for ln in lines.values()],
                                     ensure_ascii=False).encode()).hexdigest()


def _post(model: str, prompt: str, jpeg: bytes, timeout: int) -> tuple[dict, float]:
    """One paid call to the reader endpoint: the endpoint's whole answer and the seconds it took. Written to the
    usage log once, when an answer arrives."""
    base, key = endpoint()
    body = {"model": model, "max_tokens": 6000,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}]}]}
    why = ""
    for attempt in range(4):                                # max_tokens / max_completion_tokens by turns: see read.cmd_secondread
        b = dict(body)
        if attempt % 2:
            b["max_completion_tokens"] = b.pop("max_tokens")
        req = urllib.request.Request(base + "/chat/completions", data=json.dumps(b).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            seconds = round(time.time() - t0, 1)
            try:
                reply = json.loads(raw)
            except ValueError:
                reply = None
            if not isinstance(reply, dict):                 # the call was made and may have been charged: keep what came back
                reply = {"unreadable_body": raw.decode("utf-8", "replace")}
            try:                                            # one line per paid call, so a run's cost can be added up
                lp = os.environ.get("MT_USAGE_LOG") or os.path.join("work", "image-calls.jsonl")
                os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
                with open(lp, "a") as fh:
                    fh.write(json.dumps({"t": int(time.time()), "kind": "translation", "model": model, "seconds": seconds,
                                         "usage": reply.get("usage")}) + "\n")
            except Exception:  # noqa: BLE001
                pass
            return reply, seconds
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
            if e.code not in (400, 429, 500, 502, 503):
                break
            if e.code != 400 and attempt < 3:               # rate limit or a busy server: wait, do not hammer it
                time.sleep(5 * (attempt + 1))
        except Exception as e:  # noqa: BLE001
            why = f"{type(e).__name__}: {e}"
    die(f"the translation check call failed ({model}): {why}. Nothing was written; check the endpoint with `mt doctor` and run it again")
    return {}, 0.0


def reply_text(reply: dict) -> str:
    try:
        text = reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(text, list):
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    return text if isinstance(text, str) else ""


def parse_reply(text: str) -> list | None:
    """The reply's list of findings, or None when the reply is not the JSON that was asked for. Nothing is salvaged
    from a broken reply: half an answer would read as a page with fewer problems than the model reported."""
    t = re.sub(r"^```[A-Za-z]*\s*|\s*```$", "", text.strip())
    tries = [t]
    for a, b in (("{", "}"), ("[", "]")):
        if a in t and b in t and t.index(a) < t.rindex(b):
            tries.append(t[t.index(a):t.rindex(b) + 1])
    for cand in tries:
        try:
            obj = json.loads(cand)
        except ValueError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("findings"), list):
            return obj["findings"]
        if isinstance(obj, list):
            return obj
    return None


def sift(raw: list, lines: dict, glossary: bool = True) -> tuple[list, dict, list]:
    """Findings that may reach a reviewer, how many were dropped and why, and the names of the fields discarded.
    A finding keeps four fields; whatever else the model attached (a rewrite, a suggestion, a score) is not copied
    anywhere but the raw reply. With no glossary entry sent, "name" has nothing to be measured against and is not
    in the list."""
    kept, seen, extra = [], set(), []
    allowed = set(CATEGORIES) - (set() if glossary else {"name"})
    dropped = {"outside_list": 0, "unknown_region": 0, "incomplete": 0, "duplicate": 0}
    for f in raw:
        if not isinstance(f, dict):
            dropped["incomplete"] += 1
            continue
        extra += [str(k) for k in f if k not in KEPT]
        rid = f.get("region").strip().strip("[]") if isinstance(f.get("region"), str) else None
        cat = _flat(f.get("category")).lower() if isinstance(f.get("category"), str) else ""
        reason, evidence = (_flat(f.get(k))[:400] if isinstance(f.get(k), str) else "" for k in ("reason", "evidence"))
        if rid not in lines:
            dropped["unknown_region"] += 1
        elif cat not in allowed:
            dropped["outside_list"] += 1
        elif not reason or not evidence:                    # a finding that cannot say what supports it is not reported
            dropped["incomplete"] += 1
        elif (rid, cat) in seen:
            dropped["duplicate"] += 1
        else:
            seen.add((rid, cat))
            kept.append({"region": rid, "category": cat, "reason": reason, "evidence": evidence, "en": lines[rid]["en"]})
    return kept, dropped, extra


def review_flags(path: str, regions: dict) -> list:
    """What `review.py index` files as proposed notes from a page's work/translation-check.json. Each is a question
    carrying the category and the reason, never wording: there is nothing in it to apply. A finding about a line
    that has been reworded since it was judged is about English no longer on the page, and is left out."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    if data.get("error"):
        return [{"kind": "other", "by": "translation",
                 "say": "the translation check was run on this page and gave no usable answer, so the page has NOT been checked: " + _flat(data["error"])[:200]}]
    flags = []
    for f in data.get("findings") if isinstance(data.get("findings"), list) else []:
        if not isinstance(f, dict) or f.get("category") not in CATEGORIES or not isinstance(f.get("region"), str):
            continue
        reg = regions.get(f["region"])
        if reg is not None and _flat(reg.get("en")) != _flat(f.get("en")):
            continue
        flags.append({"kind": "term" if f["category"] == "name" else "wording", "by": "translation", "region": f["region"],
                      "say": f"{f['category']}: {_flat(f.get('reason'))} Seen: {_flat(f.get('evidence'))}"})
    return flags


def cmd_translation(a) -> None:
    if not a.inventory:
        die("--translation needs --inventory inventory.json: the lines to check are read from it. NO paid call was made")
    if not a.out.endswith(".json"):
        die("--out must end in .json (the reply and the receipt are saved beside it)")
    stem = a.out[:-len(".json")]
    reply_path, receipt_path = stem + ".reply.json", stem + ".receipt.json"
    img = load_rgb(a.image)
    lines, typeset = page_lines(a.inventory)
    for path, n in typeset:
        print(f"{n} line(s) read differently in {path} than in the inventory: the English checked is that file's, which is what was typeset")
    if not lines:
        write_json({"check": "translation", "model": a.model, "lines": 0, "findings": []}, a.out)
        print(f"translation check: no line in {', '.join(a.inventory)} has an id, Japanese (`ja`) and English (`text`); "
              f"nothing to check and NO paid call was made -> {a.out}")
        return
    gpath = a.glossary
    if not gpath:
        here = os.path.dirname(os.path.abspath(a.inventory[0]))
        gpath = next((p for p in (os.path.join(here, "glossary.json"), os.path.join(os.path.dirname(here), "glossary.json")) if os.path.isfile(p)), None)
    cast, terms = glossary_for(gpath, lines)
    prompt = build_prompt(lines, cast, terms)
    made_for = {"image_sha256": sha256_file(a.image), "lines_sha256": lines_hash(lines)}
    if a.reuse:
        try:
            with open(receipt_path) as f:
                receipt = json.load(f)
            with open(reply_path) as f:
                reply = json.load(f)
            if not isinstance(receipt, dict):
                raise ValueError(receipt_path)
        except (OSError, ValueError):
            die(f"--reuse: there is no saved reply and receipt at {reply_path}, so nothing can be reused and NO paid call was made. "
                "Check --out, or drop --reuse to ask the model (a paid call).")
        diff = [k for k, v in made_for.items() if receipt.get(k) != v]
        if diff:
            die("--reuse: the saved reply was made for " + ("another page image" if "image_sha256" in diff else "other lines (the Japanese or the "
                "English has changed since)") + ", so its findings are not about this page as it is. NO paid call was made. "
                "Drop --reuse to ask the model again (a paid call).")
        model, source = receipt.get("model") or a.model, "reused"
    else:
        buf = io.BytesIO()
        ruler_view(img, 0, 0, a.scale, 100, False).convert("RGB").save(buf, "JPEG", quality=90)
        reply, seconds = _post(a.model, prompt, buf.getvalue(), a.timeout)
        model, source = a.model, "model"
        write_json(reply, reply_path)                       # before anything is made of it: the answer was paid for
        receipt = {"kind": "translation", "t": int(time.time()), "model": a.model, "model_reported": reply.get("model"), "image": a.image,
                   **made_for, "sent_image_sha256": hashlib.sha256(buf.getvalue()).hexdigest(),
                   "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "lines": list(lines), "glossary": gpath,
                   "glossary_entries": len(cast) + len(terms), "scale": a.scale, "seconds": seconds, "usage": reply.get("usage"),
                   "reply": reply_path, "reply_sha256": sha256_file(reply_path), "out": a.out}
        write_json(receipt, receipt_path)
    head = {"check": "translation", "model": model, "source": source, "image": a.image, "lines": len(lines), "reply": reply_path, "receipt": receipt_path}
    text = reply_text(reply) if isinstance(reply, dict) else ""
    raw = parse_reply(text)
    if raw is None:
        try:
            cut = reply["choices"][0].get("finish_reason") == "length"
        except (KeyError, IndexError, TypeError, AttributeError):
            cut = False
        why = "the reader's reply was cut off before its JSON ended" if cut else "the reader's reply is not the JSON that was asked for"
        write_json({**head, "error": why}, a.out)
        die(f"{why} ({model}). This is NOT a page with no findings: the page has not been checked. The raw reply is kept at {reply_path}"
            + (". Read it, or ask again without --reuse (a paid call)" if a.reuse else " and the call was logged. Read it, or run the command "
               "again (another paid call)") + f". It begins:\n{text[:300]}")
    findings, dropped, extra = sift(raw, lines, bool(cast or terms))
    names = sorted(set(extra))
    write_json({**head, "findings": findings, "dropped": dropped, "discarded_fields": {"count": len(extra), "names": names},
                "note": "questions for a reviewer; not run on a real page, false-alarm rate unknown"}, a.out)
    said = {"outside_list": "outside the closed list", "unknown_region": "naming a line that is not in the inventory",
            "incomplete": "without a reason or without support", "duplicate": "repeated"}
    print(f"translation check ({model}{', saved reply, no call' if a.reuse else ''}): {len(lines)} line(s) sent with {len(cast)} cast and "
          f"{len(terms)} term entr{'y' if len(terms) == 1 else 'ies'}" + (f" from {gpath}" if gpath else " (no glossary found: names are not checked)"))
    print(f"  {len(findings)} finding(s) kept, {sum(dropped.values())} dropped"
          + ("".join(f"; {n} {said[k]}" for k, n in dropped.items() if n))
          + (f"; {len(extra)} field(s) the reply added were discarded ({', '.join(names)})" if extra else ""))
    for f in findings:
        print(f"  {f['region']} {f['category']}: {f['reason']} Seen: {f['evidence']}")
    print(f"  -> {a.out}  (reply {reply_path}, receipt {receipt_path})")
    print("  " + CAVEAT)
