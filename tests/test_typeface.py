"""mtlib/typeface.py: letters are drawn where the layout put them."""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
from mtlib import typeface  # noqa: E402

FONTS = os.path.join(ROOT, "skills", "manga-localize", "fonts")


def test_every_letter_stands_where_it_was_worked_out_to_the_tenth_of_a_pixel():
    """FreeType puts a letter on whole pixels: at the size of speech, "objection" came out as "objec tion"."""
    path = os.path.join(FONTS, "sourceserif4", "SourceSerif4-Regular.ttf")
    text, size = "without objection?", 32
    xs, _ = typeface.face(path).pen(text, size)

    def middle(ch, x, k):
        im = Image.new("RGBA", (340 * k, 60 * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if k == 1:
            typeface.draw_run(d, x, 42, ch, typeface.font_at(path, size), (0, 0, 0))
        else:
            d.text((x * k, 42 * k), ch, font=typeface.font_at(path, size * k), fill=(0, 0, 0, 255), anchor="ls")
        a = np.asarray(im)[..., 3].astype(float).sum(0)
        return (a * (np.arange(len(a)) + 0.5)).sum() / a.sum() / k
    off = [abs(middle(ch, 10 + x, 1) - middle(ch, 10 + x, 16)) for ch, x in zip(text, xs) if ch.strip()]
    assert max(off) < 0.2
