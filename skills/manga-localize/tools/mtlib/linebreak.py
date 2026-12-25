"""Line breaks a letterer would leave: no small word alone on a line in the middle of a balloon.

The fit looks for the largest type and takes the first break that holds it, so a quarter of the longer balloons had an "A",
"IN" or "THE" on a line of its own ("SORRY, / I / COULDN'T": the look over pages of 2026-12-22, 194 of 790). Here a finished
fit with such lines is broken again for the same balloon, over all breaks at once, giving up at most GIVE of the size for it."""
from __future__ import annotations

import re

GIVE = 0.10              # share of the size smooth lines may cost
HANGS = 0.5              # the first word of a sentence left at the end of a line, OH... THE / DOORS: one line in ten had it
SENT = re.compile(r"[.!?\u2026][\"'\u201d\u2019)]*$")
END = ("!", "?", ".", "\u2026", "-", "\u2014", "\u201d", '"')


def alone(line: str, i: int, n: int) -> float:
    """How bad this line is as number i of n: 1 for a small word stranded between others, less at the ends."""
    bare = re.sub(r"[^\w']", "", line)
    if n >= 2 and not bare and line.strip():
        return 0.6                                          # "!!" or "..." with a line to itself
    if n < 3 or " " in line.strip():
        return 0.0
    if len(bare) > 3 or not bare:
        return 0.0
    if i == n - 1:
        return 0.6                                          # a small word left over at the foot
    if line.rstrip().endswith(END) or (i == 0 and line.rstrip().endswith(",")):
        return 0.15                                         # NO! and HEY, may stand alone
    return 0.5 if i == 0 else 1.0


def hangs(before: str, last: str) -> bool:
    """Does a line that ends "... before last" leave the first word of a new sentence behind?"""
    if before.strip("\"'(").upper() in ("MR.", "MRS.", "MS.", "DR.", "ST.", "PROF.", "NO.", "VS.", "JR.", "SR."):
        return False                                        # MR. SMITH belongs together
    return bool(SENT.search(before)) and bool(re.search(r"\w", before)) and not SENT.search(last)


def rough(lines: list) -> float:
    ends = [x.split()[-2:] for x in lines[:-1]]
    return sum(alone(x, i, len(lines)) for i, x in enumerate(lines)) + HANGS * sum(len(e) == 2 and hangs(*e) for e in ends)


def best_break(words: list, units: list, gaps: list, rooms: list, k: float):
    """The words over len(rooms) lines, line i at most rooms[i] wide: (cost, lines, widths) or None. Lines that fill their room
    about equally cost least; a stranded small word costs as much as a line left almost empty."""
    n, L = len(words), len(rooms)
    if n < L:
        return None
    INF = 1e9
    cost = [[INF] * (n + 1) for _ in range(L + 1)]
    back = [[0] * (n + 1) for _ in range(L + 1)]
    cost[0][0] = 0.0
    for i in range(L):
        for a in range(i, n):
            if cost[i][a] >= INF:
                continue
            w = 0.0
            for b in range(a, n - (L - i - 1)):
                w += (units[b] + (gaps[b] if b > a else 0.0)) * k
                if w > rooms[i]:
                    break
                c = cost[i][a] + ((rooms[i] - w) / rooms[i]) ** 2 + (alone(words[a], i, L) if a == b else 0.0)
                if b > a and b < n - 1 and hangs(words[b - 1], words[b]):
                    c += HANGS
                if c < cost[i + 1][b + 1]:
                    cost[i + 1][b + 1], back[i + 1][b + 1] = c, a
    if cost[L][n] >= INF:
        return None
    cuts, j = [], n
    for i in range(L, 0, -1):
        cuts.append((back[i][j], j))
        j = back[i][j]
    cuts.reverse()
    return (cost[L][n], [" ".join(words[a:b]) for a, b in cuts],
            [sum((units[x] + (gaps[x] if x > a else 0.0)) * k for x in range(a, b)) for a, b in cuts])
