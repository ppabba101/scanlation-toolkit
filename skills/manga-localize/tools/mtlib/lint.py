"""Lint: faults in the English text that a rule can name without a model.

Every rule returns findings: a code, the region, the text it is about and one line saying why. Nothing here
changes a job file. A finding marked as a question may be right as it stands; the others break a lettering
convention. Where the corrected wording is not in doubt (three dots for an ellipsis) the finding carries it.

Sound effects and drawn text are not prose: only the leaked-markup rule reads them.
"""
from __future__ import annotations

import json
import os
import re
import statistics

from .common import die, write_json

RULES = {
    "ellipsis": "an ellipsis written other than as three dots",
    "dash": "a dash of the wrong length, or two ways of writing a dash on one page",
    "interrobang-order": "\"!?\" where a shouted question is written \"?!\"",
    "double-space": "two spaces together, or a space at the start or end of a line",
    "space-before-punct": "a space before a comma, full stop, question or exclamation mark, or a closing ellipsis",
    "repeated-word": "the same small word twice in a row (THE THE)",
    "unpaired": "a quotation mark or bracket with no partner",
    "lone-punct-line": "a forced line that holds nothing but punctuation",
    "name-split": "a forced line break inside a name the glossary lists",
    "markup-leak": "markup, an escape or a placeholder left in the English",
    "length-ratio": "English far longer or shorter for its Japanese than the page's other lines (a question)",
    "number-missing": "a figure in the Japanese with no figure in the English (a question)",
    "spelling": "a word that is in no word list (a question; needs the optional word list)",
}
LAYOUT_RULES = {
    "interiors-overlap": "two regions whose interior masks overlap by more than a tenth of the smaller (read from the masks; needs no --page)",
    "text-overlap": "two blocks of typeset lettering lie on each other",
    "crosses-outline": "lettering reaches or passes the outline of its own balloon",
    "squeezed": "lettering set narrower than 90% of its width",
    "tight-leading": "lines set so close that they run together",
    "size-spread": "dialogue sizes on the page that differ by more than half again, listed by region (a question)",
    "low-contrast": "lettering with no outline on a ground almost its own colour (a question)",
}
QUESTIONS = {"length-ratio", "number-missing", "spelling"}

# faces that set sound effects: a region set in one of these is lettering an effect, not prose
EFFECT_ROLES = {"sfx", "brush", "marker", "scrawl", "outline", "horror"}
NOT_PROSE_KINDS = ("effect", "sfx", "sound", "drawn", "leave", "logo")

# Small words nobody doubles on purpose. Doubled content words are left alone: HA HA, NO NO, VERY VERY and
# THAT THAT are all things people say.
NEVER_DOUBLED = {"the", "a", "an", "of", "to", "in", "on", "at", "and", "or", "but", "for", "with", "from", "by", "as",
                 "it", "its", "this", "these", "those", "my", "your", "his", "her", "our", "their", "i", "you", "she",
                 "we", "they", "are", "was", "were", "be", "been", "if", "not", "have", "has", "would", "could", "should"}

_ELLIPSIS = re.compile(r"(?:[.…] ){2,}[.…]|[.…]{2,}|…")
_MARKS = re.compile(r"[!?]{2,}")
_SPACE_BEFORE = re.compile(r"[ \t]+(?=[,;:!?])|[ \t]+(?=\.(?!\.))|[ \t]+(?=\.{2,}(?![\w.]))")
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*")
_LONG_HYPHENS = re.compile(r"(?<!-)-{3,}(?!-)")
_DOUBLE_HYPHEN = re.compile(r"(?<!-)--(?!-)")
_EM = re.compile(r"[—―]+")
_EN = re.compile(r"(?<!\d)–|–(?!\d)")                       # 1990–1995 is a range, not a dash
_SPACED_HYPHEN = re.compile(r"(?<=[^\s\d-]) - (?=[^\s\d-])")
_LEAKS = [
    # only tags by name: foreign speech is lettered between < and >, and <HELLO THERE> is not a tag
    (re.compile(r"</?(?:br|i|b|em|strong|u|s|p|ruby|rt|rp|small|big|sup|sub|center|span|div|font)\s*/?>|<(?:span|font|div|a|p)\s[^<>]*=[^<>]*>", re.I),
     "an HTML tag"),
    (re.compile(r"&(?:[A-Za-z]{2,8}|#\d{1,6});"), "an HTML entity"),
    (re.compile(r"\\[ntr]|\\u[0-9A-Fa-f]{4}"), "a backslash escape written out"),
    (re.compile(r"\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`"), "Markdown markup"),
    (re.compile(r"\{\{.*?\}\}|\{[A-Za-z_][\w .]*\}|\$\{\w+\}|%\(\w+\)[sd]|%[sd](?![A-Za-z])"), "a template placeholder"),
    (re.compile(r"\[\s*(?:TODO|TBD|FIXME|TRANSLAT\w*|UNTRANSLATED|UNCLEAR|ILLEGIBLE|UNREADABLE|SFX|SOUND EFFECT|PLACEHOLDER|"
                r"ENGLISH|JAPANESE|\?+)\b[^\]]*\]", re.I), "a bracketed placeholder"),
    (re.compile(r"(?<![A-Za-z])(?:FIXME|LOREM IPSUM)(?![A-Za-z])", re.I), "a placeholder word"),      # not TODO: it is also a surname
    (re.compile(r"^\s*(?:EN|ENGLISH|TRANSLATION|TL|TEXT)\s*:", re.I), "a label in front of the line"),
    (re.compile(r"^\s*(?:null|undefined|NaN)\s*$"), "an empty value written out as a word"),
]
_CJK = re.compile("[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f぀-ヿ㐀-䶿一-鿿]")
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ALSO = {2: ["second", "twice", "both", "double", "pair", "couple"], 3: ["third", "thrice", "triple"], 4: ["fourth", "quarter"],
         5: ["fifth"], 6: ["sixth"], 7: ["seventh"], 8: ["eighth"], 9: ["ninth"], 10: ["tenth"], 11: ["eleventh"],
         12: ["twelfth", "dozen", "noon", "midnight"], 13: ["thirteenth"], 14: ["fourteenth"], 15: ["fifteenth", "quarter"],
         16: ["sixteenth"], 17: ["seventeenth"], 18: ["eighteenth"], 19: ["nineteenth"], 20: ["twentieth"],
         30: ["thirtieth", "half"], 60: ["hour", "minute"], 100: ["hundredth", "century"], 1000: ["thousandth"]}
_NUMBER_WORDS = set(_ONES) | set(_TENS[2:]) | {"hundred", "hundreds", "thousand", "thousands", "million", "millions", "billion",
                                               "dozen", "dozens", "half", "once", "twice", "both", "double", "first", "second", "third"}
# romanised words a translation may keep on purpose; a series that keeps others lists them in its glossary
_KEPT = {"senpai", "sempai", "sensei", "kouhai", "chan", "kun", "sama", "dono", "sans", "onii", "onee", "nii", "nee",
         "baka", "kawaii", "manga", "anime", "sushi", "ramen", "bento", "yen", "kimono", "katana", "ninja", "samurai",
         "yeah", "yep", "nope", "okay", "gonna", "wanna", "gotta", "kinda", "sorta", "dunno", "lemme", "gimme",
         "ain't", "y'all", "c'mon", "huh", "hmm", "hmph", "argh", "ugh", "whoa", "geez", "sheesh", "yikes", "phew",
         "oops", "ouch", "heh", "hehe", "haha", "ahem", "psst", "shh", "tsk", "uh", "um", "er", "erm", "mm", "ooh", "aah"}


def _load(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _walk(o, key=""):
    """Every object in a JSON file, with the name of the list it was found under."""
    if isinstance(o, dict):
        yield key, o
        for k, v in o.items():
            yield from _walk(v, str(k))
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, key)


def _is_effect(key: str, kind: str) -> bool:
    k = f"{key} {kind}".lower()
    return any(w in k for w in NOT_PROSE_KINDS)


def rows(job: dict, inventory=None) -> list[dict]:
    """The page's English, one row a region: {id, lines, short, ja, prose, typeset}. `lines` is the text as it is
    broken by hand (one line when nobody forced a break)."""
    inv = {}
    for key, e in _walk(inventory or {}):
        if isinstance(e.get("id"), str) and e["id"] not in inv:
            inv[e["id"]] = {"key": key, "kind": str(e.get("kind") or e.get("type") or ""), "ja": e.get("ja") or "",
                            "text": e.get("text") or e.get("en") or e.get("english") or ""}
    out, seen = [], set()
    for r in job.get("regions") or []:
        if not isinstance(r, dict) or "id" not in r:
            continue
        seen.add(r["id"])
        text = str(r.get("text") or "")
        if r.get("skip") or not text.strip():
            continue
        i = inv.get(r["id"], {})
        role = str(r.get("font") or "")
        prose = not (r.get("drawn") or r.get("mode") == "place" or ("size" in r and "shape" not in r and "quad" not in r)
                     or role in EFFECT_ROLES or _is_effect(i.get("key", ""), f"{r.get('kind') or ''} {i.get('kind', '')}"))
        forced = [str(x) for x in r["lines"]] if isinstance(r.get("lines"), list) and r["lines"] else None
        out.append({"id": r["id"], "lines": forced or text.split("\n"), "forced": bool(forced) or "\n" in text,
                    "short": str(r.get("text_short") or ""), "ja": str(r.get("ja") or i.get("ja") or ""),
                    "prose": prose, "typeset": True, "en": text})
    for key in ("sfx", "effects"):
        for e in job.get(key) or []:
            if isinstance(e, dict) and "id" in e and e["id"] not in seen and str(e.get("text") or e.get("en") or "").strip():
                seen.add(e["id"])
                out.append({"id": e["id"], "lines": str(e.get("text") or e.get("en")).split("\n"), "forced": False, "short": "",
                            "ja": str(e.get("ja") or ""), "prose": False, "typeset": False, "en": str(e.get("text") or e.get("en"))})
    for rid, i in inv.items():
        if rid not in seen and str(i["text"]).strip():
            out.append({"id": rid, "lines": str(i["text"]).split("\n"), "forced": "\n" in str(i["text"]), "short": "",
                        "ja": str(i["ja"]), "prose": not _is_effect(i["key"], i["kind"]), "typeset": False, "en": str(i["text"])})
    return out


def glossary_names(glossary) -> tuple[list[str], set[str]]:
    """(the people's names the glossary lists, every word of every English rendering in it)."""
    names, words = [], set()
    for sec, v in (glossary or {}).items() if isinstance(glossary, dict) else []:
        for x in v if isinstance(v, list) else []:
            if not isinstance(x, dict):
                continue
            forms = [x.get("en")] + [w for w in x.get("variants") or []]
            for f in forms:
                if isinstance(f, str) and f.strip():
                    words.update(w.lower() for w in _WORD.findall(f))
                    if sec == "characters":
                        names.append(f.strip())
    return names, words


# ---------------------------------------------------------------------------------------------------- the fixes
# Each takes one line and returns it corrected. A finding's replacement is the line after ALL of them, so that
# confirming any one finding on a line does not put back what another would have corrected.

def fix_ellipsis(s: str) -> str:
    return _ELLIPSIS.sub("...", s)


def fix_marks(s: str) -> str:
    return _MARKS.sub(lambda m: "?" * m.group().count("?") + "!" * m.group().count("!") if m.group()[0] == "!" and "?" in m.group() else m.group(), s)


def fix_spaces(s: str) -> str:
    return re.sub(r"[ \t]{2,}", " ", _SPACE_BEFORE.sub("", s)).strip()


def fix_repeats(s: str) -> str:
    return re.sub(r"\b([A-Za-z]+)(\s+)(\1)\b", lambda m: m.group(1) + ("\n" if "\n" in m.group(2) else "") if m.group(1).lower() in NEVER_DOUBLED else m.group(),
                  s, flags=re.I)


def dash_forms(s: str) -> dict:
    """Which ways of writing a dash a line uses: {form: how it is written there}."""
    out = {}
    if _DOUBLE_HYPHEN.search(s):
        out["double"] = "--"
    m = _EM.search(s) or _EN.search(s)
    if m:
        out["em"] = m.group()
    return out


def fix_dashes(s: str, to: str | None, long_to: str = "double") -> str:
    """Three or more hyphens become a dash (`long_to`); when the page or the series has ONE way of writing a dash
    (`to`), every dash becomes that."""
    mark = {"em": "\u2014", "double": "--"}
    s = _LONG_HYPHENS.sub(mark[to or long_to], s)
    if to == "em":
        s = _DOUBLE_HYPHEN.sub(mark["em"], s)
    elif to == "double":
        s = _EN.sub("--", _EM.sub("--", s))
    return s


def fixed(lines: list[str], dash_to: str | None, long_to: str = "double") -> list[str]:
    """The lines with every correction that is not in doubt made."""
    out = [fix_spaces(fix_marks(fix_dashes(fix_ellipsis(ln), dash_to, long_to))) for ln in lines]
    out = fix_repeats("\n".join(out)).split("\n")
    if not any(c.isalnum() for ln in out for c in ln):
        return out
    merged: list[str] = []
    for ln in out:
        if merged and ln.strip() and not any(c.isalnum() for c in ln):       # punctuation alone joins the line above
            merged[-1] = merged[-1].rstrip() + ln.strip()
        elif ln.strip():
            merged.append(ln)
    return [fix_spaces(ln) for ln in merged]


# ---------------------------------------------------------------------------------------------------- numbers

def spell_number(n: int) -> list[str]:
    """The words of a number up to 9,999, as a translator would write it out."""
    if n < 20:
        return [_ONES[n]]
    if n < 100:
        return [_TENS[n // 10]] + ([_ONES[n % 10]] if n % 10 else [])
    if n < 1000:
        return [_ONES[n // 100], "hundred"] + (spell_number(n % 100) if n % 100 else [])
    if n < 10000:
        return spell_number(n // 1000) + ["thousand"] + (spell_number(n % 1000) if n % 1000 else [])
    return []


def missing_numbers(ja: str, en: str) -> list[str]:
    """Figures written as digits in the Japanese that the English carries neither as digits nor as words. Lenient
    on purpose: a figure counts as carried if its digits appear anywhere in an English figure, and a large or
    scaled one (3万, 1,500, 3.5) if the English has any figure at all."""
    ja = ja.translate({0xFF10 + i: 0x30 + i for i in range(10)})
    runs = re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", en))
    words = {w.lower() for w in re.findall(r"[A-Za-z]+", en)}
    any_number = bool(runs) or bool(words & _NUMBER_WORDS)
    out = []
    for m in re.finditer(r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?", ja):
        raw = m.group().replace(",", "")
        if "." in raw or ja[m.end():m.end() + 1] in tuple("十百千万億兆") or int(raw) >= 100:
            if not any_number:
                out.append(m.group())
            continue
        n = int(raw)
        if n <= 1 and len(raw) == 1:                        # one of something is "a", "alone", "once", "the best": not checked
            continue
        if any(raw in r_ for r_ in runs) or all(w in words for w in spell_number(n)):
            continue
        if any(w in words for w in _ALSO.get(n, [])) or (n < 20 and (_ONES[n] + "s") in words):
            continue
        out.append(m.group())
    return out


# ---------------------------------------------------------------------------------------------------- spelling

def word_list(paths, use_package=True):
    """(a function that says whether a word is known, a function that suggests a spelling or None, where the
    list came from), or (None, None, why there is none)."""
    if paths:
        known = set()
        for p in paths:
            try:
                with open(p, errors="replace") as f:
                    known.update(w.strip().lower() for w in f if w.strip())
            except OSError as e:
                die(f"cannot read the word list {p}: {e}")
        return (lambda w: w in known), (lambda w: None), f"{len(known)} words from {', '.join(paths)}"
    if use_package:
        try:
            from spellchecker import SpellChecker           # pyspellchecker, MIT: the optional "spell" extra
        except ImportError:
            return None, None, "no word list is installed: `pip install pyspellchecker` (the \"spell\" extra), or give one with --words FILE"
        sp = SpellChecker()

        def suggest(w):
            try:
                c = sp.correction(w)
            except Exception:  # noqa: BLE001
                c = None
            return c if c and c != w else None
        return (lambda w: not sp.unknown([w])), suggest, "pyspellchecker"
    return None, None, "turned off with --no-spell"


def misspelled(text: str, known, allowed: set[str]) -> list[str]:
    out = []
    for m in _WORD.finditer(text):
        w = m.group().lower()
        before, after = text[max(0, m.start() - 1):m.start()], text[m.end():m.end() + 1]
        if w.endswith("'s"):
            w = w[:-2]
        if (len(w) < 4 or w in allowed or w in _KEPT or re.search(r"(.)\1\1", w)        # short cries; NOOOO, AAAH
                or before in ("'", "’", "-") or after in ("'", "’", "-")):     # 'CAUSE, GOIN', W-WHAT, NATORI-SAN
            continue
        ok = known(w)
        if not ok and "'" in w:                             # a plain word list has DID and not DIDN'T
            head, tail = w.split("'", 1)
            ok = known(head[:-1]) if tail == "t" and head.endswith("n") else tail in ("s", "re", "ve", "ll", "d", "m") and known(head)
        if not ok and m.group() not in out:
            out.append(m.group())
    return out


# ---------------------------------------------------------------------------------------------------- the rules

def _quote(s: str, n: int = 70) -> str:
    s = s.replace("\n", " / ")
    return s if len(s) <= n else s[:n - 3] + "..."


def broken_once(lines: list[str], name: str) -> bool:
    """Are these lines one word of the name, alone, broken once with a hyphen (HOSHI- / GAKI!)? That is what the
    name rule prescribes where the name on one line would be undersized, so it is asked about, not refused."""
    full = [ln for ln in lines if ln.strip()]
    words = [w for w in (re.sub(r"[^A-Za-z0-9]", "", w).upper() for ln in full for w in ln.split()) if w]
    parts = [w for w in (re.sub(r"[^A-Za-z0-9]", "", w).upper() for w in re.split(r"[\s-]+", name)) if w]
    return len(full) == 2 and full[0].rstrip().endswith("-") and len(words) == 2 and words[0] + words[1] in parts


def _hyphen_runs(lines: list[str], name: str) -> list[int]:
    """For each word of the name that the lines carry over hyphenated breaks, how many breaks it is cut by:
    HOSHI- / GAKI is one, HO- / SHI- / GAKI two. A line between two pieces holds that piece alone."""
    toks = [[t for t in (re.sub(r"[^A-Za-z0-9]", "", w).upper() for w in ln.split()) if t] for ln in lines]
    nw = [w for w in (re.sub(r"[^A-Za-z0-9]", "", w).upper() for w in re.split(r"[\s-]+", name)) if w]
    runs = []
    for i in range(len(lines) - 1):
        if not toks[i] or not lines[i].rstrip().endswith("-") or toks[i][-1] in nw:
            continue
        word, j = toks[i][-1], i + 1
        while j < len(lines) and toks[j]:
            word += toks[j][0]
            if len(word) >= 4 and word in nw:
                runs.append(j - i)
                break
            if len(toks[j]) != 1 or not lines[j].rstrip().endswith("-"):
                break
            j += 1
    return runs


def name_breaks(lines: list[str], name: str) -> int:
    """The most hyphenated breaks inside one word of the name (0 when it is not broken with a hyphen)."""
    return max(_hyphen_runs(lines, name), default=0)


BEFORE = {"OF", "THE", "AND", "IN", "ON", "FROM", "FOR", "TO", "WITH", "DE", "VON", "VAN", "NO"}        # a long title breaks naturally in front of these


def _split_name(lines: list[str], names: list[str]) -> list[tuple[str, bool]]:
    """Names broken by a line break: [(name, True when it was broken with a hyphen)]."""
    out = []
    toks = [[re.sub(r"[^A-Za-z0-9]", "", w).upper() for w in ln.split()] for ln in lines]
    for i in range(len(lines) - 1):
        a, b = [t for t in toks[i] if t], [t for t in toks[i + 1] if t]
        if not a or not b:
            continue
        for name in names:
            nw = [re.sub(r"[^A-Za-z0-9]", "", w).upper() for w in re.split(r"[\s-]+", name)]
            nw = [w for w in nw if w]
            for k in range(1, len(nw)):
                if a[-k:] == nw[:k] and b[:len(nw) - k] == nw[k:] and not (len(nw) > 2 and nw[k] in BEFORE):
                    out.append((name, False))
    out += [(name, True) for name in names if _hyphen_runs(lines, name)]      # last: a hyphen inside the name is what is said
    return out


def text_findings(job: dict, inventory=None, glossary=None, dash: str | None = None, known=None, suggest=None) -> list[dict]:
    """Every finding in the page's English. `dash` is the house convention ("double" or "em") when there is one;
    without it only a wrong length and a page that writes dashes two ways are reported."""
    regs = rows(job, inventory)
    names, gl_words = glossary_names(glossary)
    out: list[dict] = []

    def add(r, code, text, reason, fix=False, level=None):
        out.append({"code": code, "level": level or ("question" if code in QUESTIONS else "error"), "region": r["id"], "text": _quote(text),
                    "reason": reason, "_fix": fix, "_row": r})

    prose = [r for r in regs if r["prose"]]
    # which way does this page write a dash? (only asked when the job has no stated convention)
    forms: dict[str, list] = {}
    for r in prose:
        for form in dash_forms("\n".join(r["lines"])):
            forms.setdefault(form, []).append(r["id"])
    page_dash = dash or (max(forms, key=lambda k: (len(forms[k]), k == "double")) if len(forms) > 1 else None)
    long_to = page_dash or next(iter(forms), "double")      # what three hyphens become: the page's own dash

    for r in regs:
        whole = "\n".join(r["lines"])
        for which, text in (("", whole), (" (text_short)", r["short"])):
            if not text.strip():
                continue
            for pat, what in _LEAKS:
                m = pat.search(text)
                if m:
                    add(r, "markup-leak", text, f"{what} is in the English{which}: {m.group()!r} would be lettered as written")
                    break
        if not r["prose"]:
            continue
        for which, lines in (("", r["lines"]), (" (text_short)", [r["short"]] if r["short"].strip() else [])):
            fix = not which
            text = "\n".join(lines)
            for ln in lines:
                for m in _ELLIPSIS.finditer(ln):
                    s = m.group()
                    if s != "...":
                        why = ("the single ellipsis character" if "…" in s and "." not in s else
                               "dots with spaces between them" if " " in s else f"{len(s)} dots")
                        add(r, "ellipsis", text, f"{why}{which}: an ellipsis is three dots, \"...\"", fix)
                        break
                if _LONG_HYPHENS.search(ln):
                    add(r, "dash", text, f"{len(_LONG_HYPHENS.search(ln).group())} hyphens{which}: a dash is two, \"--\", or one dash character", fix)
                elif _SPACED_HYPHEN.search(ln):
                    add(r, "dash", text, f"a single hyphen with a space each side stands for a dash{which}: write the dash this page uses, with no spaces")
                for m in _MARKS.finditer(ln):
                    if m.group()[0] == "!" and "?" in m.group():
                        add(r, "interrobang-order", text, f"\"{m.group()}\"{which}: a shouted question puts the question mark first, \"{fix_marks(m.group())}\"", fix)
                        break
                if re.search(r"[ \t]{2,}", ln.strip()) or ln != ln.strip():
                    add(r, "double-space", text, ("two spaces together" if re.search(r"[ \t]{2,}", ln.strip()) else "a space at the start or end of a line") + which, fix)
                tidy = fix_ellipsis(ln).strip()                   # dots with spaces between them are one fault, reported above
                m = _SPACE_BEFORE.search(tidy)
                if m:
                    add(r, "space-before-punct", text, f"a space before \"{re.match(r'[,.;:!?]+', tidy[m.end():]).group()}\"{which}", fix)
            for form, how in dash_forms(text).items():
                if page_dash and form != page_dash:
                    want = "--" if page_dash == "double" else "the dash character"
                    where = "" if dash else f" ({', '.join(forms.get(page_dash, [])[:4])})"
                    add(r, "dash", text, (f"\"{how}\"{which}: this series writes a dash as {want}" if dash else
                                          f"\"{how}\"{which}: this page writes a dash two ways; most of its lines use {want}{where}"), fix)
            for m in re.finditer(r"\b([A-Za-z]+)\s+\1\b", text, flags=re.I):
                if m.group(1).lower() in NEVER_DOUBLED:
                    add(r, "repeated-word", text, f"\"{m.group(1)}\" twice in a row{which}" + (" (across a line break)" if "\n" in m.group() else ""), fix)
                    break
            # quotes: a caption that only OPENS a quotation is the convention for speech carried over several captions
            straight = text.count('"')
            if (straight % 2 and not (straight == 1 and text.lstrip().startswith('"'))) or text.count("“") < text.count("”") \
                    or (text.count("“") > text.count("”") and not text.lstrip().startswith("“")):
                add(r, "unpaired", text, f"a quotation mark with no partner{which}")
            stack, bad = [], None
            for ch in text:
                if ch in "([{":
                    stack.append(ch)
                elif ch in ")]}":
                    if not stack or "([{".index(stack.pop()) != ")]}".index(ch):
                        bad = ch
                        break
            if bad or stack:
                add(r, "unpaired", text, f"\"{bad or stack[-1]}\" has no partner{which}")
        lines = r["lines"]
        if len(lines) > 1 and any(c.isalnum() for ln in lines for c in ln):
            for i, ln in enumerate(lines):
                if ln.strip() and not any(c.isalnum() for c in ln) and not (i == 0 and not ln.strip().strip(".… ")):
                    add(r, "lone-punct-line", "\n".join(lines), f"the forced line \"{ln.strip()}\" is punctuation alone: it belongs on the line "
                        + ("above" if i else "below"), bool(i))
                    break
            for name, hyphen in dict(_split_name(lines, names)).items():
                if hyphen and name_breaks(lines, name) > 1:
                    add(r, "name-split", "\n".join(lines), f"the name {name} is broken {name_breaks(lines, name)} times: break a name ONCE, at a syllable "
                        f"(two lines, as \"lines\": [\"HOSHI-\", \"GAKI\"]), and only where one line would be undersized; else keep it whole")
                elif hyphen and broken_once(lines, name):
                    # the remedy the name rule gives for a name that would be undersized on one line: a question
                    add(r, "name-split", "\n".join(lines), f"the name {name} is broken once with a hyphen: right where on one line it would be "
                        f"undersized (the typesetter prints UNDERSIZED for the one-line setting); where one line sets at a readable size, keep it on one",
                        level="question")
                else:
                    add(r, "name-split", "\n".join(lines), (f"the forced breaks hyphenate the name {name} inside a longer line: a name is broken only when it "
                                                            f"stands alone and one line would be undersized, and then once; re-break so the name is whole" if hyphen else
                                                            f"a forced break falls between the words of the name {name}. On one line it reads better, if that costs neither size nor room at the sides; "
                                                            f"smaller, narrowed or close to the outline it is the worse of the two, and then the break stays"),
                        level="error" if hyphen else "question")
        if known:
            bad_words = misspelled("\n".join(lines), known, gl_words)
            for w in bad_words[:4]:
                s = suggest(w.lower()) if suggest else None
                add(r, "spelling", "\n".join(lines), f"\"{w}\" is not in the word list" + (f": {s.upper() if w.isupper() else s}?" if s else "")
                    + " (a name or a kept word belongs in the glossary)")
        if r["ja"].strip():
            gone = missing_numbers(r["ja"], "\n".join(lines) + " " + r["short"])
            if gone:
                add(r, "number-missing", "\n".join(lines), f"the Japanese has {', '.join(gone)} and the English has no such figure, in digits or in words")

    # length against the Japanese, judged against this page's own other lines
    meas = []
    for r in prose:
        ja_n = len(_CJK.findall(r["ja"]))
        en_n = sum(c.isalnum() for ln in r["lines"] for c in ln)
        if ja_n >= 2 and en_n >= 1:
            meas.append((r, ja_n, en_n, en_n / ja_n))
    for r, ja_n, en_n, ratio in meas:
        others = [m[3] for m in meas if m[0] is not r]
        if len(others) < 4 or (ja_n < 6 and en_n < 24):      # too few lines to say what is usual; short replies vary freely
            continue
        usual = statistics.median(others)
        if ratio > 2.5 * usual or ratio < usual / 2.5:
            add(r, "length-ratio", "\n".join(r["lines"]),
                f"{en_n} English letters for {ja_n} Japanese characters ({ratio:.1f} a character; this page's other lines run about {usual:.1f}): "
                + ("has something been added?" if ratio > usual else "has a clause been dropped?"))

    for f in out:
        r = f.pop("_row")
        if f.pop("_fix") and r["typeset"]:
            new = fixed(r["lines"], page_dash, long_to)
            if new != r["lines"] and any(ln.strip() for ln in new):
                f["replace"] = "\n".join(new) if r["forced"] and len(new) > 1 else " ".join(new)
    return out


# ---------------------------------------------------------------------------------------------------- for the reviewer

# what the review tool calls each kind of problem (review.py KINDS); anything not listed is "wording"
REVIEW_KIND = {"interiors-overlap": "placement", "lone-punct-line": "placement", "name-split": "placement", "text-overlap": "placement", "crosses-outline": "placement",
               "tight-leading": "placement", "squeezed": "size", "size-spread": "size", "low-contrast": "style"}


def review_flags(findings: list[dict], regs: list[dict]) -> list[dict]:
    """The findings as the review tool takes a page's check findings: {kind, by, region, say, replace?}, to become
    proposed notes that a person confirms or dismisses. The certain corrections on one line are ONE flag carrying the
    corrected line, which the viewer re-sets for free on confirm. `en` is the line the finding was made on, so the
    review tool can tell a finding that a later rewording has overtaken."""
    by = {r["id"]: r for r in regs}
    out: list[dict] = []
    merged: dict = {}
    for f in findings:
        r = by.get(f.get("region"), {})
        say = ("question, " if f["level"] == "question" else "") + f"{f['code']}: {f['reason']}"
        known = {"en": r["en"]} if "en" in r else {}
        if f.get("replace"):
            if f["region"] in merged:
                merged[f["region"]]["say"] += "; " + say
            else:
                merged[f["region"]] = {"kind": "wording", "by": "lint", "region": f["region"], "say": say, "replace": f["replace"], **known}
                out.append(merged[f["region"]])
        else:
            out.append({"kind": REVIEW_KIND.get(f["code"], "wording") if r.get("typeset", True) else "effect", "by": "lint",
                        "region": f.get("region"), "say": say, **known})
    # a doubled space in a line the typesetter breaks itself changes nothing on the page: not worth a person's look
    squeeze = lambda s: " ".join(str(s).split())            # noqa: E731
    return [x for x in out if not (x.get("replace") and not by[x["region"]]["forced"] and squeeze(x["replace"]) == squeeze(x.get("en", "")))]


# ---------------------------------------------------------------------------------------------------- the command

def print_findings(findings: list[dict]) -> None:
    for f in findings:
        line = f"  {'?' if f['level'] == 'question' else '!'} {str(f.get('region') or 'page'):<8} {f['code']:<19} {f['reason']}"
        if f.get("text"):
            line += f"\n      in: {f['text']}"
        if f.get("replace"):
            line += f"\n      write: {_quote(f['replace'])}"
        print(line)


def cmd_lint(a) -> None:
    job = _load(a.job)
    if not isinstance(job, dict):
        die(f"{a.job} is not a job file (a JSON object with \"regions\"): give the page's job.json")
    base = os.path.dirname(os.path.abspath(a.job))
    inv_path = a.inventory or (os.path.join(base, "inventory.json") if os.path.exists(os.path.join(base, "inventory.json")) else None)
    inventory = _load(inv_path) if inv_path else None
    if a.inventory and inventory is None:
        die(f"cannot read the inventory {a.inventory}")
    gl_path = a.glossary or next((p for p in (os.path.join(base, "glossary.json"), os.path.join(os.path.dirname(base), "glossary.json"))
                                  if os.path.exists(p)), None)
    glossary = _load(gl_path) if gl_path else None
    if a.glossary and glossary is None:
        die(f"cannot read the glossary {a.glossary}")
    skipped = {}
    known, suggest, source = word_list(a.words, use_package=not a.no_spell)
    if known is None:
        skipped["spelling"] = source
    if not gl_path:
        skipped["name-split"] = "no glossary: give the series glossary with --glossary"
    findings = text_findings(job, inventory, glossary, a.dash, known, suggest)
    regs = rows(job, inventory)
    n_lines = len(regs)
    from . import lintlayout                                    # the masks alone say this, before any lettering
    findings += lintlayout.shared_interiors(job, base, {r["id"] for r in regs if r["typeset"] and r["prose"]}, a.masks)
    measured = ""
    if a.page:
        # the finished lettering: where the set blocks ended up, from the typesetter's report and the page
        from .common import load_rgb
        lt_path = a.letter or a.page + ".letter.json"
        report = _load(lt_path)
        if not isinstance(report, dict) or not isinstance(report.get("regions"), list):
            die(f"{lt_path} is not the typesetter's report: `letter --out PAGE` writes PAGE.letter.json beside the page; give it with --letter")
        page = load_rgb(a.page)
        layer = a.layer or os.path.join(base, "work", "letters.png")
        under = report.get("image")
        if under and not os.path.exists(under):                 # the folder was moved since the page was lettered
            under = os.path.join(base, os.path.basename(under))
        ink, source = lintlayout.lettering_mask(page, layer, under)
        if ink is None:
            skipped["lettering pixels"] = source + "; blocks are placed from the report alone, which is less exact"
        unmeasured: dict = {}
        findings += lintlayout.layout_findings(report, job, base, page, ink, inventory, glossary_names(glossary)[0], a.masks, unmeasured)
        if unmeasured:
            skipped["blocks of " + ", ".join(sorted(unmeasured))] = sorted(set(unmeasured.values()))[0] + ": only `squeezed` and `size-spread` were checked for them"
        n_set = sum(isinstance(r, dict) and r.get("status") == "set" for r in report["regions"])
        measured = f"; {n_set} set block(s) measured" + (f" on {source}" if ink is not None else "")
    print_findings(findings)
    errors = sum(f["level"] == "error" for f in findings)
    questions = len(findings) - errors
    for rule, why in skipped.items():
        print(f"  not run: {rule} ({why})")
    print(f"lint: {n_lines} line(s) of English read{measured}; {errors} finding(s) to correct, {questions} question(s) to look at"
          + (f"; spelling against {source}" if known else "")
          + ("" if errors or questions else " -> clean")
          + (". Correct each line marked ! in job.json and re-run `letter`; a ? may be right as it stands, so look at it "
             "(a line beside its Japanese, a block at 3x) before changing anything." if errors or questions else "")
          + ("" if a.page else "\n      the finished lettering was not measured: add --page final.png"))
    if a.json:
        write_json({"job": os.path.abspath(a.job), "page": os.path.abspath(a.page) if a.page else None, "lines": n_lines, "errors": errors, "questions": questions, "skipped": skipped,
                    "findings": findings, "flags": review_flags(findings, regs)}, a.json)
    if errors:
        raise SystemExit(1)
