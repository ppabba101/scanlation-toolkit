#!/usr/bin/env python3
"""Self-test for `mt readback`'s judgment of reading order (no model call).

The boxes are the second reader's own, recorded from two finished pages: the STOMP
that an English reader met as OTS / M / P, and three effects that read correctly. Run it after
changing reading_orders or judge_reading in mtlib/read.py:

    python selftest_readback.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mtlib.read import judge_reading, _effects  # noqa: E402

L = lambda pairs: [{"ch": c, "box": b} for c, b in pairs]
STOMP = L([("S", [321, 67, 499, 254]), ("T", [196, 108, 365, 298]), ("O", [89, 177, 256, 342]), ("M", [54, 299, 260, 486]), ("P", [17, 454, 211, 622])])
SHOUT = L([("H", [64, 0, 131, 319]), ("R", [131, 56, 182, 365]), ("A", [169, 44, 205, 364]), ("A", [200, 59, 235, 350]), ("H", [232, 57, 266, 365]), ("!", [266, 62, 281, 314]), ("!", [280, 64, 295, 314])])
CRASH = L([("C", [71, 0, 296, 313]), ("R", [273, 0, 488, 357]), ("A", [455, 0, 693, 323]), ("S", [680, 0, 894, 302]), ("H", [813, 0, 1164, 451])])
CHEER = L([("C", [0, 42, 157, 289]), ("H", [80, 188, 176, 411]), ("E", [137, 340, 238, 516]), ("E", [190, 478, 285, 654]), ("R", [228, 617, 363, 1046])])
fails = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        fails.append(what)


r = judge_reading("STOMP", STOMP)
check(r["verdict"] == "OUT OF ORDER" and r["rows"] == ["OTS", "M", "P"], "the recorded STOMP is out of order, read OTS / M / P")
check(judge_reading("HRAAH!!", SHOUT)["verdict"] == "OK", "a level line with marks reads OK")
check(judge_reading("CRASH", CRASH)["verdict"] == "OK", "a wide line reads OK")
check(judge_reading("CHEER", CHEER)["verdict"] == "OK", "a staircase going down to the right reads OK")
col = L([(c, [10, 100 * i, 90, 100 * i + 90]) for i, c in enumerate("ROAR")])
check(judge_reading("ROAR", col)["verdict"] == "OK", "a stacked column reads OK")
stair_left = L([(c, [400 - 90 * i, 120 * i, 480 - 90 * i, 120 * i + 100]) for i, c in enumerate("THUD")])
check(judge_reading("THUD", stair_left)["verdict"] == "OK", "one letter per step going down to the LEFT reads OK (top to bottom)")
steep = L([(c, [60 * i, 600 - 150 * i, 60 * i + 80, 700 - 150 * i]) for i, c in enumerate("WHAM")])
check(judge_reading("WHAM", steep)["verdict"] == "OK", "a single line climbing steeply to the right reads OK")
rtl = L([(c, [400 - 100 * i, 10, 480 - 100 * i, 110]) for i, c in enumerate("BANG")])
check(judge_reading("BANG", rtl)["verdict"] == "OUT OF ORDER", "a level line set right to left is out of order")
two = L([(c, [100 * i, 0, 100 * i + 80, 100]) for i, c in enumerate("TAP")] + [(c, [100 * i, 150, 100 * i + 80, 250]) for i, c in enumerate("CLACK")])
check(judge_reading("TAP CLACK", two)["verdict"] == "OK", "two lines read top line first")
long = L([(c, [100 * i, 0, 100 * i + 80, 100]) for i, c in enumerate("WAAAAH")])
check(judge_reading("WAAAH", long)["verdict"] == "OK", "a drawn-out vowel counted one letter differently is not a flag")
twice = L([(c, [100 * i, 0, 100 * i + 80, 100]) for i, c in enumerate("TAP")] + [(c, [100 * i, 300, 100 * i + 80, 400]) for i, c in enumerate("TAP")])
check(judge_reading("TAP", twice)["verdict"] == "OK", "the word drawn twice reads OK")
check(judge_reading("CRASH", L([("C", [0, 0, 80, 100]), ("B", [100, 0, 180, 100]), ("A", [200, 0, 280, 100])]))["verdict"] == "LETTERS DIFFER", "other letters are reported as differing, not as out of order")
check(judge_reading("CRASH", [])["verdict"] == "NOT READ" and judge_reading("CRASH", [{"ch": "C"}, "x", {"ch": "R", "box": [1, 2]}])["verdict"] == "NOT READ", "an empty or malformed reply is NOT READ, never a crash")
nb = L([("P", [0, 132, 49, 207]), ("S", [106, 136, 246, 365]), ("T", [220, 135, 332, 315]), ("O", [277, 128, 400, 289]), ("M", [349, 130, 477, 270]), ("P", [426, 116, 536, 255])])
check(judge_reading("STOMP", nb)["verdict"] == "OK", "a neighbouring repeat's last letter in the crop (recorded: PSTOMP) is not a flag")
mur = L([("M", [71, 105, 167, 266]), ("U", [124, 139, 199, 268]), ("R", [162, 126, 241, 292]), ("M", [180, 215, 273, 371]), ("U", [237, 236, 309, 377]), ("R", [275, 238, 352, 386]), ("M", [376, 193, 442, 362])])
check(judge_reading("MURMUR", mur)["verdict"] == "OK", "a two-step word with a neighbour's letter after it (recorded: MURMURM) is not a flag")
check(judge_reading("STOMP", L([(c, [100 * i, 0, 100 * i + 80, 100]) for i, c in enumerate("STOMP?")]))["verdict"] == "OK", "an unreadable mark after the word is not a flag")
found = []
_effects({"page": 1, "sfx": [{"id": "s1", "text": "STOMP", "box": [1, 2, 3, 4]}, {"id": "s2", "ja": "x", "box": [1, 2, 3, 4]}, {"id": "s3", "en": "BAM", "box": [5, 6, 7, 8]}], "kept": [{"id": "k1", "box": [0, 0, 1, 1]}]}, found)
check([f[:2] for f in found] == [("s1", "STOMP"), ("s3", "BAM")], "effects are taken from the inventory with their English; kept items and effects without English are not")
# tails: the source's long stroke redrawn as the leg of the last letter
from mtlib.read import last_letter_tail  # noqa: E402
from mtlib.model import asks_for_tail  # noqa: E402
P193 = L([("C", [80, 137, 234, 333]), ("H", [116, 325, 223, 453]), ("E", [157, 444, 251, 557]), ("E", [189, 550, 274, 653]), ("R", [219, 648, 357, 1041])])
check(last_letter_tail(P193) > 1.6, "the shipped CHEER of ch. 265 with the stroke hanging from its R is a tail")
check(last_letter_tail(CHEER) > 1.6, "so is the recorded CHEER of 2026-12-09")
for n_, l_ in (("SHOUT", SHOUT), ("CRASH", CRASH), ("STOMP", STOMP)):
    check(last_letter_tail(l_) == 0, f"{n_} has no tail")
R = "It was a hook with a long thin tapering wedge below. Requirements:\n1. "
check(asks_for_tail(R + "the leg of the final R stretches into a long thin needle point where the wedge ended.") is not None, "the prompt that made it is caught")
check(asks_for_tail(R + "Letters of one length, C at the top and R at the bottom.") is None, "a source described with a wedge is not a request for one")
check(asks_for_tail(R + "No letter has a long tail or a stroke longer than the others.") is None, "forbidding a tail is not asking for one")
check(asks_for_tail(R + "Remove every stroke completely, the long tapering tail included.") is None, "removing the tail is not asking for one")
check(asks_for_tail(R + "Every stroke of every letter is a slender needle tapering to a point at both ends.") is None, "a needle-built hand is a style, not a tail")

from mtlib.read import lettering_boxes
_L = [{"id": "b1", "kind": "balloon", "box": [0, 0, 9, 9]}, {"id": "s1", "kind": "sfx", "box": [1, 1, 50, 50]}, {"id": "n1", "kind": "sign", "box": [5, 5, 20, 20]}]
for _name, _o in (("a plain list", _L), ("one section", {"items": _L}), ("nested", {"page": {"all": _L}})):
    _out = []; lettering_boxes(_o, _out)
    check([i for i, _ in _out] == ["s1", "n1"], f"an inventory written as {_name} gives its effect and sign boxes")

print("\n" + ("ALL PASSED" if not fails else f"{len(fails)} FAILED"))
sys.exit(1 if fails else 0)
