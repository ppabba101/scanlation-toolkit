"""A line the artist drew loud stays loud.

Japanese shouts are set half again as large as the speech beside them, and that is what a reader hears. The English of such a line is held down by the
width of its balloon, and in the ordinary face it then looks like ordinary speech ("WOW!!" in the plain face where the Japanese stood twice as large as
its neighbours). The bold of the same family brings the voice back, though it comes out a little smaller: a style sheet asks for it anyway, but it was
forgotten on every third such line, and a reader shown both without names preferred the bold every time (three balloons, each asked twice).
(WOW / !! with the marks on a line of their own stands a quarter larger still. Readers were divided over it, so it is left to the job's "lines".)

A region says "loud": false to be left alone; a "font" on the region itself is a choice and is kept."""
from __future__ import annotations

LARGE = 1.25             # source characters this much larger than the page's usual speech are a raised voice
BOLD = {"dialogue": "shout"}


def usual(glyphs: list) -> float:
    """The page's ordinary speech. Under the median, so that a page of cheering is not measured against its own cheers."""
    g = sorted(glyphs)
    return g[int(0.35 * (len(g) - 1))] if g else 0.0


def raised(raw: dict, font: str, glyph: float, plain: float) -> bool:
    return bool(raw.get("loud") is not False and "font" not in raw and font in BOLD and plain and glyph >= LARGE * plain
                and "!" in str(raw.get("text") or "").replace("！", "!"))
