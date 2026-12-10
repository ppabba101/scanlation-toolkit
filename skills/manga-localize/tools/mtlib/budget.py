"""The view budget: how large a picture written for looking at may be.

A vision model does not receive a large picture as it was written. Somewhere between the file and
the model it is reduced, and nothing says so: a page written at full size can arrive at half size,
with ruler numbers too small to read and the agent judging lettering at a scale it believes is 1x.
So every view the tools write is fitted to a stated budget BEFORE rulers, labels and numbers are
drawn on it, and each command prints the size and scale of what it wrote.

The budget is one setting: `MT_VIEW_MAX` in the environment, or `--view-max` on a command.

    1568            longest edge, in pixels
    1.15mp          pixel count, in megapixels
    1568,1.15mp     both (the default)
    none            no budget: views are written at the scale asked for

The default is a stated, conservative choice, not a fact about any model: it sits at or under the
smallest standard image limits that vision-model vendors publish. What an agent's own program does
to a picture before the model receives it has not been measured here. Raise it if your model takes
more; lower it if ruler numbers still come out too small to read.

Only views are fitted. Plates, masks, lettering layers and finished pages are never resized.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass

from .common import die

ENV = "MT_VIEW_MAX"
DEFAULT = "1568,1.15mp"
FRAME = (42, 20)            # what the ruler frame adds to a picture: 40 px left + 2, 18 px top + 2
MIN_EDGE, MIN_PIXELS = 200, 40_000
FORMS = 'a longest edge in pixels ("1568"), a pixel count in megapixels ("1.15mp"), both ("1568,1.15mp"), or "none"'


@dataclass(frozen=True)
class Budget:
    edge: int | None            # longest edge a view may have, px
    pixels: int | None          # pixel count a view may have
    origin: str                 # where the setting came from, for the printed line

    @property
    def unlimited(self) -> bool:
        return self.edge is None and self.pixels is None

    @property
    def text(self) -> str:
        parts = ([str(self.edge)] if self.edge else []) + ([f"{self.pixels / 1e6:g}mp"] if self.pixels else [])
        return ",".join(parts) or "none"

    def allows(self, w: int, h: int) -> bool:
        return (self.edge is None or max(w, h) <= self.edge) and (self.pixels is None or w * h <= self.pixels)

    def fit(self, w: float, h: float, want: float, frame: tuple[int, int] = FRAME, across: int = 1, gap: int = 0) -> float:
        """The largest scale, no more than `want`, at which `across` panels of a w x h page region, each with
        `frame` added and `gap` px between them, are one picture inside the budget."""
        def size(s: float) -> tuple[int, int]:
            return (across * (max(1, int(round(w * s))) + frame[0]) + gap * (across - 1), max(1, int(round(h * s))) + frame[1])

        if self.unlimited or self.allows(*size(want)):
            return want
        s = want
        fixed_w = across * frame[0] + gap * (across - 1)
        if self.edge is not None:
            s = min(s, (self.edge - fixed_w) / (across * w), (self.edge - frame[1]) / h)
        if self.pixels is not None:
            # (across*w*s + fixed_w) * (h*s + frame_h) <= pixels: the positive root of the quadratic in s
            qa, qb, qc = across * w * h, across * w * frame[1] + fixed_w * h, fixed_w * frame[1] - self.pixels
            s = min(s, (-qb + math.sqrt(max(0.0, qb * qb - 4 * qa * qc))) / (2 * qa))
        s = math.floor(s * 1000) / 1000          # the printed scale is exactly the scale used
        while s > 0 and not self.allows(*size(s)):
            s = round(s - 0.001, 3)              # rounding to whole pixels can tip a size over by one
        if s <= 0 or max(w, h) * s < 16:
            die(f"a {int(w)}x{int(h)} px area does not fit the view budget {self.text} ({self.origin}) at any readable size: "
                f"crop a smaller box, or raise the budget with --view-max or {ENV}")
        return s

    def square_at_full_size(self, frame: tuple[int, int] = FRAME) -> int:
        """Side of the largest square page area a ruler crop shows at 1x: the size to name when a view was reduced."""
        side = 10 ** 6
        if self.edge is not None:
            side = min(side, self.edge - max(frame))
        if self.pixels is not None:
            side = min(side, int(math.sqrt(self.pixels)) - max(frame))
        return max(1, side)


def parse(text: str, origin: str) -> Budget:
    s = str(text).strip().lower().replace(" ", "")
    if s in ("none", "off", "0", "unlimited"):
        return Budget(None, None, origin)
    edge = pixels = None
    for part in [p for p in s.split(",") if p]:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(mp)?", part)
        if not m:
            die(f"view budget {text!r} ({origin}) is not understood: write {FORMS}")
        if m.group(2):
            pixels = int(float(m.group(1)) * 1e6)
        elif "." in m.group(1):
            die(f"view budget {text!r} ({origin}): {part!r} has a decimal point but no \"mp\"; write {FORMS}")
        else:
            edge = int(m.group(1))
    if edge is None and pixels is None:
        die(f"view budget {text!r} ({origin}) is empty: write {FORMS}")
    if (edge is not None and edge < MIN_EDGE) or (pixels is not None and pixels < MIN_PIXELS):
        die(f"view budget {text!r} ({origin}) is too small to hold a picture and its rulers: "
            f"the longest edge must be at least {MIN_EDGE} px and the pixel count at least {MIN_PIXELS / 1e6:g}mp")
    return Budget(edge, pixels, origin)


def resolve(a=None) -> Budget:
    """The budget in force: the command's own --view-max, else MT_VIEW_MAX, else the default."""
    flag = getattr(a, "view_max", None)
    if flag:
        return parse(flag, "--view-max")
    env = os.environ.get(ENV, "").strip()
    if env:
        return parse(env, ENV)
    return parse(DEFAULT, "the default")


@dataclass(frozen=True)
class Fit:
    scale: float                # page px -> view px, as used
    want: float                 # the scale asked for, or the command's own default
    budget: Budget

    @property
    def reduced(self) -> bool:
        return self.scale < self.want


def fit(a, w: float, h: float, want: float, frame: tuple[int, int] = FRAME, across: int = 1, gap: int = 0) -> Fit:
    b = resolve(a)
    return Fit(b.fit(w, h, float(want), frame, across, gap), float(want), b)


def scale_text(scale: float) -> str:
    return f"{scale:.3f}".rstrip("0").rstrip(".") + "x"


def lines(path: str, size: tuple[int, int], f: Fit, more: str | None = None) -> list[str]:
    """What a view command prints about the picture it wrote: size, scale against the page, and, when the budget
    made it smaller than asked, that it did and how to see more."""
    if f.scale < 1:
        rel = f"1 view px = {1 / f.scale:.2f} page px"
    elif f.scale > 1:
        rel = f"1 page px = {f.scale:.2f} view px"
    else:
        rel = "1 view px = 1 page px"
    out = [f"  view {size[0]}x{size[1]} px at {scale_text(f.scale)} the page ({rel}) -> {path}"]
    if f.reduced:
        at = max(1.0, f.want)
        side = int(f.budget.square_at_full_size() / at)
        lost = (f"detail finer than about {math.ceil(1 / f.scale)} page px is lost in this picture. " if f.scale < 1
                else "it is not as enlarged as was asked. ")
        out.append(f"  REDUCED from {scale_text(f.want)} to fit the view budget {f.budget.text} ({f.budget.origin}): " + lost
                   + (more or f"To see more, crop a smaller box: `mt crop IMAGE --box x0,y0,x1,y1 --scale {at:g}` shows "
                              f"up to about {side}x{side} page px at {scale_text(at)}."))
    return out


def over_budget_note(path: str, w: int, h: int, a=None) -> str | None:
    """For a page-size picture that is kept at page size because other commands take it as a page (a heat map):
    one line when it is over the budget, saying how to look at it within the budget."""
    b = resolve(a)
    if b.unlimited or b.allows(w, h):
        return None
    return (f"  {path} is page size ({w}x{h} px), over the view budget {b.text} ({b.origin}), and was not reduced because "
            f"it lines up with the page pixel for pixel. Look at it in pieces: `mt crop {path} --box x0,y0,x1,y1`.")
