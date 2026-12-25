"""The look at a group's pages before they count as done. The runner starts it when the group's agent has ended (`[owner] on = true`).

  python rig/gate.py RUN_DIR GROUP_ID          what the runner calls
  python rig/gate.py RUN_DIR GROUP_ID --dry    what would be sent back for the pages as they lie there; no reader, no agent

A rule in a brief can be skipped, and an agent that knows how hard a spot was files it as "a compromise". This cannot be skipped:
  1. every page whose last check is older than the page is checked again, and a reader who did not make the pages looks at them (eyes.py);
  2. what they name goes to an agent that mends it, with the places and the reasons. It is a new agent: the one that made the pages
     carries its whole history through every small step, which costs more, and it defends its own work;
  3. the pages are looked at again, only where they changed and where something was named; up to `rounds` times.
A place that was sent TWICE and is still named is not sent again: the group is filed with it marked for a person, never passed as clean.
A mending that does not end properly is undone, unless it ended by itself with every place answered and every page whole. Everything is written to gate.json in the group's folder."""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import context
import ledger
import owner

TWICE = 3
OPENS = ("stops", "noticeable")                 # the sizes a page is opened for; "letterer" and "late" are sent along when it is open anyway
ADMITS = re.compile(r"not ideal|still not right|not quite right|compromis|weak(est)? spot|small flaw|barely|hard to read|smaller than|is small\b|"
                    r"are small\b|smallest type|tamer|a little (tight|low|high|off)|had to be either", re.I)
FINE = re.compile(r"nothing (i|that i) would (change|mend)|^\W*(\*\*)?(overruled|changed|wording|drawn by hand)", re.I)


def settings(run):
    o = run.cfg["owner"]
    return {"root": run.root, "skill": run.skill, "mode": run.cfg["series"]["mode"], "rounds": int(o["rounds"]), "reader_pages": max(1, int(o["reader_pages"])),
            "reader": owner.command(run.cfg, "reader_command"), "mender": owner.command(run.cfg, "mend_command"), "direction": o["direction"], "language": o["language"],
            "minutes": float(run.cfg["run"]["max_minutes"]), "own": context.decisions(run)}


def load(p, d=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def dump(x, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(x, f, ensure_ascii=False, indent=1)


def png_size(p):
    try:
        with open(p, "rb") as f:
            b = f.read(24)
        return int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
    except OSError:
        return 0, 0


def near(a, b, px=90):
    return abs(a[0] - b[0]) < px and abs(a[1] - b[1]) < px


class Gate:
    def __init__(self, S, gd):
        self.S, self.gd, self.held, self.waiting, self.used = S, gd, {}, {}, []
        self.check_name = "glosscheck" if S["mode"] == "notes" else "readback" if S["mode"] == "full" else None

    # ---- the pages and what is known about them
    def pages(self):
        return [d for d in sorted(glob.glob(self.gd + "/p*")) if os.path.exists(d + "/final.png") and os.path.exists(d + "/source.png")]

    @staticmethod
    def newest(d, name):
        found = sorted(glob.glob(f"{d}/work/*{name}*.json"), key=os.path.getmtime)
        return found[-1] if found else None

    @staticmethod
    def settled(d):
        """Was this spot answered already? Asked by place and not by the exact key: a fresh reading boxes the same spot a few pixels off."""
        a = load(d + "/work/answers.json", {}) or {}
        a = a if isinstance(a, dict) else {}
        at = [(m[1], (int(m[2]), int(m[3]))) for k, v in a.items() if str(v or "").strip() and (m := re.fullmatch(r"(.*)@(-?\d+),(-?\d+)", k))]
        return lambda what, xy=None: bool(str(a.get(what) or "").strip()) if xy is None else any(w == what and near(xy, p) for w, p in at)

    def findings(self, d, passing=False):
        """What the tools name on a page. `passing`: instead the small things worth mending only while the page is open anyway."""
        done, L = self.settled(d), []
        from mtlib import ruler
        try:
            for e in ruler.measured(d):
                if (e.get("weight", 2) < 2) == passing and not done("ruler", e["box"][:2]):
                    L.append((f"ruler@{e['box'][0]},{e['box'][1]}", f"measured, {e['kind']} at {e['box']} \"{e['text']}\": {e['what']}"))
        except Exception as x:  # noqa: BLE001      a page the ruler cannot take is still read by the reader
            print("ruler:", repr(x)[:200])
        if passing or not self.check_name:
            return L
        j = load(self.newest(d, self.check_name) or "", {}) or {}
        if self.check_name == "glosscheck":
            from mtlib.glosscheck import faults
            effects = [e for e in j.get("effects") or [] if e.get("box")]
            for e in effects:
                bad = faults(e)
                if not bad or done(str(e.get("ja")), e["box"][:2]):
                    continue
                if not e.get("english") and any(o is not e and o.get("english") and meets(o["box"], e["box"]) for o in effects):
                    continue                                         # one effect listed twice, once with its word and once without
                L.append((f"{e.get('ja')}@{e['box'][0]},{e['box'][1]}", f"{e.get('ja')} at {e['box']} \"{e.get('english') or ''}\": {'; '.join(bad)}"
                          + (f"; empty spot near {e['free']}" if e.get("free") else "")))
        else:
            L += [(str(e.get("id")), f"{e.get('id')} box {e.get('box')}: {e.get('what')}; {e.get('where')} ({e.get('why')})")
                  for e in j.get("leftovers") or [] if e.get("size") == "clear" and not done(str(e.get("id")))]
        return L

    # ---- the reader
    def touched(self, d, box):
        """Has this place changed since the reader last saw the page?"""
        import cv2
        a, b = cv2.imread(d + "/work/as-read.png", 0), cv2.imread(d + "/final.png", 0)
        if a is None or b is None or a.shape != b.shape:
            return True
        x0, y0, x1, y1 = max(0, box[0] - 12), max(0, box[1] - 12), box[2] + 12, box[3] + 12
        return bool((cv2.absdiff(a, b)[y0:y1, x0:x1] > 60).mean() > 0.01)

    def eyes(self):
        """The reader looks at every page that changed since it was last looked at. eyes.json: {page: {"at", "faults", "named"}}. It is told what was named
        there before and what was answered, so that a good reason ends the matter and a bad one does not."""
        import eyes
        J = load(self.gd + "/eyes.json", {}) or {}
        todo = [d for d in self.pages() if os.path.getmtime(d + "/final.png") > (J.get(os.path.basename(d)) or {}).get("at", 0)]
        if not todo:
            return J
        before, whole, some = [], [], []
        for d in todo:
            p, a = os.path.basename(d), load(d + "/work/answers.json", {}) or {}
            named = (J.get(p) or {}).get("named") or []
            for e in named:
                answer = a.get(f"eyes@{e['box'][0]},{e['box'][1]}") if isinstance(a, dict) else None
                before.append(f"{p} {e['box']}: {e['what']}" + (f" (the letterer's answer: {answer})" if answer else ""))
            changed = eyes.places(self.gd, p, named) if J.get(p) else None
            if changed is None:
                whole.append(p)
            else:
                some += [(p, b) for b in changed]
        extra = owner.fill(eyes.notes(self.S["skill"])["before"], places="\n".join(before)) if before else ""
        at = time.time()
        with ThreadPoolExecutor(2) as ex:
            jobs = ([ex.submit(eyes.read, self.S, self.gd, whole, extra)] if whole else []) + ([ex.submit(eyes.reread, self.S, self.gd, some, extra)] if some else [])
            R = eyes.together([j.result() for j in jobs])
        J["_readings"] = (J.get("_readings") or 0) + 1
        J["_error"] = R.get("_error")
        if not R.get("_error"):
            self.take_in(J, R, todo, at)
        dump(J, self.gd + "/eyes.json")
        return J

    def take_in(self, J, R, todo, at):
        late_used, saw = J.get("_late"), False
        for d in todo:
            p = os.path.basename(d)
            L, was = R.get(p) or [], J.get(p)
            for e in L if was else ():                               # a place that was read before, passed, and has not been touched. Without this every
                if e.get("size") == "noticeable" and not any(near(e["box"], x["box"]) for x in was["named"]) and not self.touched(d, e["box"]):
                    saw = True                                       # reading found five new small things and no group ever ended: seen late is still seen,
                    if late_used:                                    # but it opens one more round, once for the group; after that it is only sent along
                        e["size"] = "late"
            old = [e for e in (was or {}).get("named") or [] if not any(near(e["box"], x["box"], 60) for x in L)]
            shutil.copy2(d + "/final.png", d + "/work/as-read.png")
            J[p] = {"at": at, "faults": L, "named": old + [e for e in L if e.get("size") in OPENS]}
        if saw:
            J["_late"] = 1

    def times_sent(self, p, box):
        """In how many earlier rounds was this place sent back?"""
        n = 0
        for f in glob.glob(self.gd + "/gate-[0-9]*.json"):
            keys = [re.fullmatch(r"eyes@(\d+),(\d+)", k) for k, _ in ((load(f, {}) or {}).get("sent") or {}).get(p) or []]
            n += any(m and near((int(m[1]), int(m[2])), box) for m in keys)
        return n

    # ---- the middle of the balloon
    def centred(self):
        """Lines that may sit badly in their balloon, each sent once, and once more if it was changed since and is still named; with a sheet of better places."""
        from mtlib import centring
        seen, L, out = load(self.gd + "/centring-asked.json", {}) or {}, [], {}
        self.waiting = {}
        try:
            for d in self.pages():
                P = centring.load(d)
                for e in centring.look(P) if P else []:
                    was = seen.get(f"{os.path.basename(d)} {e['id']}")
                    if not was or (was[0] < 2 and max(abs(a - b) for a, b in zip(was[1], e["box"])) > 2):
                        L.append((P, e))
            if not L:
                return {}
            pic = f"centring{len(glob.glob(self.gd + '/centring[0-9]*.png')) + 1}.png"
            centring.sheet(L, f"{self.gd}/{pic}")
        except Exception as x:  # noqa: BLE001
            print("centring not measured:", repr(x)[:200])
            return {}
        for i, (P, e) in enumerate(L, 1):
            p = os.path.basename(P["d"])
            again = f"{p} {e['id']}" in seen
            self.waiting[f"{p} {e['id']}"] = [(seen.get(f"{p} {e['id']}") or [0])[0] + 1, e["box"]]
            out.setdefault(p, []).append((f"centre@{e['id']}", f"{e['id']} \"{e['text'][:50]}\" "
                                          f"{'was changed after it was named before and still may sit badly' if again else 'may sit badly in its balloon'} ({e['why']}): number {i} on "
                                          f"{pic}, original | now | a place worked out for it (\"center\": {e['center']}" + (f", size x{e['scale']}" if e["scale"] != 1 else "")
                                          + "). Take that place, or a better one of your own, or leave it where it is if it looks right to you"))
        return out

    # ---- one look
    def look(self):
        """Fresh answers for every page: {page: [(key, words)]}."""
        pages = self.pages()

        def fresh(d):
            n = self.newest(d, self.check_name)
            if n and os.path.getmtime(n) >= os.path.getmtime(d + "/final.png") and not (load(n, {}) or {}).get("error"):
                return
            cmd = ["./mt", self.check_name, "final.png", "--out", f"work/{self.check_name}-gate.json"] + (["--inventory", "inventory.json"] if self.check_name == "readback" else [])
            try:
                subprocess.run(cmd, cwd=d, capture_output=True, timeout=900)
            except (OSError, subprocess.TimeoutExpired) as x:
                print(os.path.basename(d), self.check_name, repr(x)[:160])
        with ThreadPoolExecutor(5) as ex:
            reading = ex.submit(self.eyes)
            if self.check_name:
                list(ex.map(fresh, pages))
            J = reading.result()
        out, self.held = {}, {}
        for d in pages:
            p = os.path.basename(d)
            L = self.findings(d)
            for e in (J.get(p) or {}).get("faults") or []:
                if e.get("size") not in OPENS:
                    continue
                if self.times_sent(p, e["box"]) >= TWICE:
                    self.held[f"{p} {e['box'][:2]}"] = e["what"]
                    continue
                L.append((f"eyes@{e['box'][0]},{e['box'][1]}", f"a reader who had not seen these pages, at {e['box']}: {e['what']} (perhaps: {e.get('better')})"))
            if L:
                out[p] = L
        for p, L in self.centred().items():
            out.setdefault(p, []).extend(L)
        from mtlib import inkcolour, motion, signcheck
        for d in pages:
            asked = self.settled(d)
            for name, box, words, cmd in motion.left_sharp(d):
                if not asked("blur", box[:2]):
                    out.setdefault(os.path.basename(d), []).append((f"blur@{box[0]},{box[1]}", f"effect {name} at {box}: the original is {words}; the English stands sharp or evenly soft. "
                                                                    f"Try {cmd} (keep a copy), look at both beside the source at 2x, and keep the one that is nearer"))
            for name, box, words, cmd in inkcolour.left_off(d):
                if not asked("colour", box[:2]):
                    out.setdefault(os.path.basename(d), []).append((f"colour@{box[0]},{box[1]}", f"effect {name} at {box}: {words}. "
                                                                    f"Try {cmd} (keep a copy), look at both beside the source at 2x, and keep the one that is nearer"))
            for name, box, words in signcheck.left(d):
                if not asked("sign", box[:2]):
                    out.setdefault(os.path.basename(d), []).append((f"sign@{box[0]},{box[1]}", f"sign {name} at {box}: {words}. Look at it at 2x beside the source; if it is right as it stands, say why"))
        from mtlib import lostnames
        for p, L in lostnames.asked_once(self.gd, pages).items():
            out.setdefault(p, []).extend(L)
        if pages and owner.is_strip([png_size(d + "/source.png") for d in pages]):   # a page of a book is evened by itself; a piece of a scroll has two balloons
            from mtlib import samesize
            for p, L in samesize.asked_once(self.gd, pages).items():
                out.setdefault(p, []).extend(L)
        from mtlib import samesize
        for p, L in samesize.against(self.gd, pages, self.before_us()).items():
            out.setdefault(p, []).extend(L)
        self.unread = J.get("_error")
        return out

    def before_us(self):
        """Page folders of the groups of this run that came to this check before this one, the latest dozen: what this group's sizes are held against."""
        ours = self.gd + "/gate-1.json"
        now = os.path.getmtime(ours) if os.path.exists(ours) else time.time()
        got = [(os.path.getmtime(f), os.path.dirname(f)) for f in glob.glob(os.path.join(os.path.dirname(self.gd), "*", "gate-1.json")) if os.path.dirname(f) != self.gd]
        return [d for t, g in sorted(got)[-12:] if t < now for d in sorted(glob.glob(g + "/p[0-9]*")) if os.path.exists(d + "/final.png.letter.json")]

    def own_words(self):
        """Faults the agent names itself in its closing lines. The brief asks to mend such a spot; that alone was not enough."""
        try:
            with open(self.gd + "/report.txt", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return []
        out, under = [], False
        for x in (x.strip() for x in text.splitlines()):
            if re.fullmatch(r"[#*\s]*[^.:\[(]{3,40}:?[*\s]*", x) and not x.startswith(("- ", "* ")):      # a heading: what follows belongs to it
                under = bool(ADMITS.search(x))
            elif x and (under or ADMITS.search(x)) and not FINE.search(x):
                out.append(x)
        return out

    def missing(self):
        return [os.path.basename(d) for d in sorted(glob.glob(self.gd + "/p[0-9]*")) if os.path.isdir(d) and not os.path.exists(d + "/final.png")]

    # ---- sending it back
    def mend(self, spots, own, n):
        J = load(self.gd + "/eyes.json", {}) or {}
        small = [f"{p}: {t}" for p in spots for _, t in self.findings(f"{self.gd}/{p}", True)]
        small += [f"{p}: {e['box']}: {e['what']} (perhaps: {e.get('better')})" for p in spots for e in (J.get(p) or {}).get("faults") or [] if e.get("size") not in OPENS]
        said = ("Whoever made them named these as not right in the closing lines:\n" + "\n".join(own) + "\nA reader sees them too. For each that is about how the page looks or reads, make "
                "one version that is really different: other words, another place, another shape or break, the size the original had. Put it beside the one there is and the source on one "
                "sheet, and keep the better; it is fine if that is the one there is. What is only a doubt about the meaning needs nothing.\n\n") if own else ""
        brief = owner.fill(owner.prompt(self.S["skill"], "agent-brief-mend.md"), own=said,
                           spots="\n".join(f"{p}: {t}  [key {k}]" for p, L in spots.items() for k, t in L) or "(none beside those)",
                           small="\nSmaller things on the same pages. They are no reason to open a page, but yours is open: mend what takes a moment, leave the rest, no answer needed. A drawn effect is not redrawn for one of these.\n"
                                 + "\n".join(small) + "\n" if small else "")
        save = {}
        for d in self.pages():
            save[d] = d + "/work/final-before-gate.png"
            shutil.copy2(d + "/final.png", save[d])
            shutil.copy2(d + "/final.png", f"{d}/work/before-mend-{n}.png")          # every round's: where the next reader finds the old place better, it is put back from here
        if not os.path.exists(self.gd + "/owner-brief.txt"):
            shutil.copy2(self.gd + "/brief.txt", self.gd + "/owner-brief.txt")
        with open(self.gd + "/brief.txt", "w", encoding="utf-8") as f:      # the agent command starts whatever brief.txt says
            f.write(brief)
        dump({**(load(self.gd + "/centring-asked.json", {}) or {}), **self.waiting}, self.gd + "/centring-asked.json")
        self.used.append(ledger.read_step(self.gd, f"agent-mend-{n - 1}.log" if n > 1 else "agent.log"))
        for name in ledger.FIRST:                                    # the next agent writes its own there
            if os.path.exists(os.path.join(self.gd, name)):
                os.replace(os.path.join(self.gd, name), os.path.join(self.gd, f"{name}.{n - 1}"))
        began = time.time() - 2
        try:
            ok, seconds = owner.agent(self.S["mender"], self.gd, f"agent-mend-{n}.log", minutes=self.S["minutes"])
        finally:
            shutil.copy2(self.gd + "/owner-brief.txt", self.gd + "/brief.txt")
        if not ok and self.finished(spots, save, f"agent-mend-{n}.log", began):
            ok = True
        if not ok:
            for d, s in save.items():
                shutil.copy2(s, d + "/final.png")
        return ok, seconds

    def finished(self, spots, save, log, began):
        """The agent's program ended with an error: was the work done all the same? Yes, if it ended by itself, answered every place it was sent, in this
        round, and left whole pages. (A tool that could not write its own last message at the very end threw away nine mended places. What was done is
        looked at again in any case.)"""
        import cv2
        with open(os.path.join(self.gd, log), encoding="utf-8", errors="replace") as f:
            code = re.search(r"\nexit (\d+)\s*$", f.read())
        if not code or int(code[1]) >= 126:                          # stopped by the clock or by a signal, or never started
            return False
        for p, L in spots.items():
            f = f"{self.gd}/{p}/work/answers.json"
            said = load(f, {}) or {}
            if not isinstance(said, dict) or not os.path.exists(f) or os.path.getmtime(f) < began or not all(said.get(k) for k, _ in L):
                return False
        for d, s in save.items():
            a, b = cv2.imread(s), cv2.imread(d + "/final.png")
            if a is None or b is None or a.shape != b.shape:
                return False
        return bool(spots)

    def keep_settled(self, sent, first):
        """Which of the lines sent back were changed, and why: settled-lines.json, for the readers that look at the pages after this. Without it a reader who sees
        one page asked for the old wording again, and got it: two lines of one chapter were set for the story at 03:20 and set back at 03:22."""
        J = load(self.gd + "/settled-lines.json", {}) or {}
        for p, K in sent.items():
            said = load(f"{self.gd}/{p}/work/answers.json", {}) or {}
            for k, words in first.get(p) or []:
                if k in K and k.startswith("story@") and str(said.get(k) or "").lower().startswith("fixed"):
                    J.setdefault(p, {})[k] = words
        if J:
            dump(J, self.gd + "/settled-lines.json")

    def later(self, spots):
        """A group that is done already gets some lines back, {page: [(key, words)]}, from somebody who read the finished chapter (book.py). Only its named pages
        are looked at again, and the numbering of the rounds goes on. Returns {"left", "undone"?, "answers": {page: {key: answer}}, "usage"}."""
        base, sent, G = len(glob.glob(self.gd + "/gate-[0-9]*.json")), {p: {k for k, _ in L} for p, L in spots.items()}, {"left": {}}
        read = set(glob.glob(os.path.join(self.S["root"], "eyes", os.path.basename(self.gd) + "-*")))
        n, first = base, spots
        for n in range(base + 1, base + 1 + max(1, self.S["rounds"])):
            dump({"sent": spots, "own": [], "held": self.held}, f"{self.gd}/gate-{n}.json")
            ok, _ = self.mend(spots, [], n)
            if not ok:
                G["undone"] = f"the mending agent did not end properly, the pages are as they were: read agent-mend-{n}.log"
                break
            self.keep_settled(sent, first)
            spots = {p: L for p, L in self.look().items() if p in sent}
            if not spots:
                break
        G["left"] = spots if not G.get("undone") else {}
        G["answers"] = {p: {k: v for k, v in (load(f"{self.gd}/{p}/work/answers.json", {}) or {}).items() if k in K} for p, K in sent.items()}
        G["usage"] = ledger.merged([*self.used[1:], ledger.read_step(self.gd, f"agent-mend-{n}.log"),        # (the first entry is the agent before these, counted long ago)
                                    *(ledger.read_group(d) for d in set(glob.glob(os.path.join(self.S["root"], "eyes", os.path.basename(self.gd) + "-*"))) - read)])
        was = load(self.gd + "/gate.json", {}) or {}
        left = {**{p: L for p, L in (was.get("left") or {}).items() if p not in sent}, **G["left"]}
        was.update(left=left, held={**(was.get("held") or {}), **self.held})
        was["clean"] = clean(was)
        dump(was, self.gd + "/gate.json")
        return G

    def main(self):
        G = {"at": int(time.time()), "rounds": 0}
        if not self.pages():
            return {**G, "skipped": "no finished page"}
        own = self.own_words()
        for n in range(self.S["rounds"] + 1):
            spots = self.look()
            dump({"sent": spots, "own": own, "held": self.held}, f"{self.gd}/gate-{n + 1}.json")
            G["left"] = spots
            if not spots and not own or n == self.S["rounds"]:
                break
            ok, seconds = self.mend(spots, own, n + 1)
            own = []                                                 # asked once, not in every round
            G["rounds"] = n + 1
            G.setdefault("mending", []).append({"ok": ok, "seconds": seconds, "spots": sum(map(len, spots.values()))})
            if not ok:
                G["undone"] = f"the mending agent did not end properly: read agent-mend-{n + 1}.log"
                break
        last = len(G.get("mending", []))
        G["usage"] = ledger.merged([*self.used, ledger.read_step(self.gd, f"agent-mend-{last}.log" if last else "agent.log"),
                                    *(ledger.read_group(d) for d in glob.glob(os.path.join(self.S["root"], "eyes", os.path.basename(self.gd) + "-*")))])
        if self.held:
            G["held"] = self.held
        if self.unread:
            G["unread"] = self.unread
        return G


def meets(a, b, part=0.5):
    """Do two boxes share at least `part` of the smaller one?"""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return w > 0 and h > 0 and w * h >= part * max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def clean(G):
    """Looked at to the end and nothing found. A check that broke, or a reader that gave no answer, has found nothing either, and is not that."""
    return not any(G.get(k) for k in ("error", "skipped", "undone", "held", "unread", "left"))


def flags(gd, page):
    """What a person should look at on this page, for the runner's list."""
    G = load(gd + "/gate.json", None)
    if not isinstance(G, dict):
        return []
    out = [{"kind": "placement", "by": "gate", "say": t[:300]} for _, t in (G.get("left") or {}).get(page) or []]
    out += [{"kind": "placement", "by": "gate", "say": f"still not right after {TWICE} tries: {t}"[:300]} for k, t in (G.get("held") or {}).items() if k.split(" ")[0] == page]
    if any(G.get(k) for k in ("error", "undone", "unread")):
        out.append({"kind": "placement", "by": "gate", "say": "not looked at to the end: " + str(G.get("error") or G.get("undone") or G.get("unread"))[:240]})
    return out


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    import run as rig
    r = rig.Run(argv[0])
    S, gd = settings(r), os.path.join(r.root, "groups", argv[1])
    sys.path.append(os.path.join(r.skill, "tools"))
    os.environ["MT_DIRECTION"], os.environ["MT_LANGUAGE"] = S["direction"], S["language"]
    signal.signal(signal.SIGTERM, owner.end_all)                      # the runner stops a group by its process group; agents started here have their own
    g = Gate(S, gd)
    if "--dry" in argv:
        J = load(gd + "/eyes.json", {}) or {}
        for d in g.pages():
            p = os.path.basename(d)
            for k, t in g.findings(d) + [(f"eyes@{e['box'][0]},{e['box'][1]}", e["what"]) for e in (J.get(p) or {}).get("faults") or [] if e.get("size") in OPENS]:
                print("SEND", p, k, t[:200])
        return
    try:
        G = g.main()
    except Exception as e:  # noqa: BLE001      a fault here must never keep a group from being filed
        G = {"error": repr(e)[:300]}
    G["clean"] = clean(G)
    dump(G, gd + "/gate.json")
    print(json.dumps({k: v for k, v in G.items() if k not in ("left", "usage")}, ensure_ascii=False), "left:", sum(map(len, (G.get("left") or {}).values())))


if __name__ == "__main__":
    main(sys.argv[1:])
