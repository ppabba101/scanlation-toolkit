#!/usr/bin/env python3
"""Consistency audit across every page lettered so far in a run: the same source string should be worded and set
the same way wherever it recurs, whoever lettered it. Reads the job.json and inventory.json each page agent leaves.

  audit.py [RUN_DIR]           summary, and RUN_DIR/consistency.json
  audit.py [RUN_DIR] --list    every disagreement, by source-string length and pages (the strings stay in the json)

Many agents work at once, each seeing only its own pages, so two of them can meet the same new sign or effect in
the same minute and choose differently; no rule given in advance closes that gap. This finds what slipped through,
so the outliers can be re-set to the glossary's treatment (re-lettering from a job file is free)."""
import collections, glob, json, os, re, sys
if any(a in ("-h", "--help") or (a.startswith("-") and a != "--list") for a in sys.argv[1:]):
    sys.exit(__doc__)
RUN = os.path.abspath(next((a for a in sys.argv[1:] if not a.startswith("-")), "."))
if not os.path.isdir(os.path.join(RUN, "groups")):
    sys.exit(f"{RUN} has no groups/ folder: give the run folder of rig/run.py")
ROOTS = [os.path.join(glob.escape(RUN), "groups", "*", "p[0-9]*")]
FAMILY = [("sign", ("sign", "plaque", "board", "banner")), ("shout", ("shout", "raised", "scream", "cry", "emphatic", "heavy", "call")), ("thought", ("thought",)),
          ("narration", ("narration", "caption", "location")), ("aside", ("aside", "hand")), ("speech", ("speech", "dialogue", "conversation", "ordinary"))]
def family(style):
    s = str(style or "").lower()
    for name, keys in FAMILY:
        if any(k in s for k in keys):
            return name
    return s or "unstyled"
def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)
text, effects, pages = collections.defaultdict(list), collections.defaultdict(list), 0
for pat in ROOTS:
    for d in sorted(glob.glob(pat)):
        page = "/".join(d.split("/")[-2:])
        try:
            j = json.load(open(d + "/job.json"))
        except Exception:
            continue
        pages += 1
        for r in j.get("regions", []) if isinstance(j, dict) else []:
            if not isinstance(r, dict) or r.get("skip") or r.get("drawn"):
                continue
            ja = re.sub(r"\s+", "", r.get("ja") or ""); tx = " ".join((r.get("text") or "").split())
            if len(ja) >= 2 and tx:
                rot = float(r.get("rotate") or 0)
                text[ja].append({"page": page, "en": tx, "family": family(r.get("style") or r.get("font")), "turned": abs(rot) > 45})
        try:
            inv = json.load(open(d + "/inventory.json"))
        except Exception:
            inv = None
        for e in walk(inv) if inv is not None else []:
            kind = str(e.get("kind") or e.get("type") or e.get("category") or "").lower()
            en = e.get("en") or e.get("english") or e.get("text")
            if isinstance(e.get("ja"), str) and isinstance(en, str) and en.strip() and ("effect" in kind or "sfx" in kind or "parts" in e):
                effects[re.sub(r"\s+", "", e["ja"])].append({"page": page, "en": " ".join(en.upper().split())})
out = {"pages": pages, "wording": [], "treatment": [], "effects": []}
for ja, v in text.items():
    if len(v) < 2:
        continue
    if len({i["en"].upper().rstrip("!?.… ") for i in v}) > 1 and len(ja) >= 4:
        out["wording"].append({"ja": ja, "uses": v})
    if len({(i["family"], i["turned"]) for i in v}) > 1:
        out["treatment"].append({"ja": ja, "uses": v})
for ja, v in effects.items():
    if len(v) >= 2 and len({i["en"].rstrip("!?.… ") for i in v}) > 1:
        out["effects"].append({"ja": ja, "uses": v})
json.dump(out, open(os.path.join(RUN, "consistency.json"), "w"), indent=1, ensure_ascii=False)
print(f"{pages} pages read; {sum(1 for v in text.values() if len(v) > 1)} source strings recur, {sum(1 for v in effects.values() if len(v) > 1)} sound effects recur")
print(f"disagreements: {len(out['wording'])} lines worded differently, {len(out['treatment'])} set differently (kind of lettering or turned/level), {len(out['effects'])} sound effects given different English")
if "--list" in sys.argv:
    for key in ("treatment", "wording", "effects"):
        for x in sorted(out[key], key=lambda x: -len(x["uses"]))[:25]:
            print(f"  {key:<9} {len(x['ja']):>2} chars x{len(x['uses'])}: " + ", ".join(sorted({(u.get('family', '') + ('/turned' if u.get('turned') else '')) if key == "treatment" else u['en'][:24] for u in x['uses']})) + "  | " + ", ".join(u["page"] for u in x["uses"][:6]))
