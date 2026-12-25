"""`mt over`: lay a drawn effect across type that is already set, the way the artist did.

Where a sound effect lies over a text, the two are two layers. Asked for both at once, an image model moves the text aside or makes it smaller so
that nothing is covered; and text it draws is never twice the same. So the effect is drawn on an empty ground, the text is set in type where it
belongs, and this puts the effect back on top, covering what it covered."""
import numpy as np

from .common import die, load_mask, load_rgb, parse_box, save_rgb
from .model import composite_changed


def lay_over(page: np.ndarray, plate: np.ndarray, drawn: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """What `drawn` has and `plate` has not, with its soft edge, on `page`."""
    h, w = page.shape[:2]
    return composite_changed(page, plate, drawn, (0, 0, w, h), np.ones((h, w), bool), low=12, high=36, exact=True)


def cmd_over(a) -> None:
    page, plate, drawn = (load_rgb(p) for p in (a.image, a.plate, a.drawn))
    if not page.shape == plate.shape == drawn.shape:
        die(f"the three pictures must be the same size: {page.shape[1::-1]}, {plate.shape[1::-1]}, {drawn.shape[1::-1]}")
    if a.strength < 1:                                          # a half-transparent thing lies on top (a window over a window): the text under it shows through
        if not a.mask:
            die("--strength needs --mask: where the see-through thing lies")
    out, took = lay_over(page, plate, drawn) if not a.mask else (page.copy(), None)
    if a.mask:
        m = np.zeros(page.shape[:2], bool)
        for one in a.mask:
            if one.lower().endswith(".png"):
                m |= load_mask(one, page.shape[:2])
            else:
                x0, y0, x1, y1 = parse_box(one, page.shape[:2])
                m[y0:y1, x0:x1] = True
        out[m] = (page[m] * (1 - a.strength) + drawn[m].astype(np.float32) * a.strength).round().clip(0, 255).astype(np.uint8)
        took = m
    save_rgb(out, a.out)
    if not took.any():
        print("WARNING: the drawn picture and its plate are the same: nothing was laid over the page")
    print(f"laid {int(took.sum())} px over the type -> {a.out}")
