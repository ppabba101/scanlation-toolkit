"""`mt restore --model redraw`: what the image model drew behind erased lettering is brought to the page, and nothing else of its picture is taken."""
import argparse
import io
import os
import sys

import cv2
import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools"))
from mtlib import lama, model, redraw  # noqa: E402
from mtlib.common import dilate  # noqa: E402


def drawing(size=(420, 520), step=17):
    """A blue ground with paper grain, darker to the bottom, full of black lines."""
    rng = np.random.default_rng(1)
    h, w = size
    g = np.linspace(150, 90, h)[:, None] * np.ones(w) + cv2.GaussianBlur(rng.normal(0, 9, size), (0, 0), 0.8)
    img = np.clip(np.stack([g * 0.7, g * 0.85, g], 2), 0, 255).astype(np.uint8)
    for k in range(-h, w, step):
        cv2.line(img, (k, 0), (k + h, h), (6, 8, 12), 2, cv2.LINE_AA)
    return img


@pytest.fixture
def lettered():
    art = drawing()
    page, mask = art.copy(), np.zeros(art.shape[:2], np.uint8)
    for y in (120, 200, 280):
        cv2.putText(mask, "HO", (200, y), cv2.FONT_HERSHEY_SIMPLEX, 2, 255, 9)
    page[mask > 0] = 250
    return art, page, dilate(mask > 0, 2.5)                                            # with the margin that `restore` puts round the strokes


def test_what_comes_back_has_the_pages_light_and_lines_and_the_rest_stays(lettered):
    art, page, mask = lettered
    off = np.clip(cv2.GaussianBlur(art, (0, 0), 0.9).astype(float) * 1.18 + 9, 0, 255).astype(np.uint8)      # as such models do: paler, softer, no grain
    out = redraw.settle(page, off, mask)
    assert (out[~mask] == page[~mask]).all()
    raw, mine = np.abs(off[mask].astype(float) - art[mask]).mean(), np.abs(out[mask].astype(float) - art[mask]).mean()
    assert mine < 0.75 * raw
    assert abs(out[mask].mean() - art[mask].mean()) < 0.3 * abs(off[mask].mean() - art[mask].mean())


def test_a_bright_thing_at_the_edge_does_not_light_up_the_ground(lettered):
    art, page, mask = lettered
    page = page.copy()
    page[300:360, 210:270] = 235                                                       # a stamp under the title, which the model drew dark
    out = redraw.settle(page, art, mask)
    near = mask & (np.arange(420)[:, None] > 262)
    assert abs(out[near].mean() - art[near].mean()) < 8


def test_the_soft_shadow_of_the_lettering_is_found_and_a_plain_page_has_none(lettered):
    art, page, mask = lettered
    assert redraw.shadow_reach(page, mask) == 0
    d = cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, 5)
    dark = (page * (1 - 0.5 * np.exp(-(d / 9) ** 2))[..., None]).astype(np.uint8)
    dark[mask] = 250
    assert 8 <= redraw.shadow_reach(dark, mask) <= 24


def test_the_command_asks_once_for_lettering_that_stands_together_and_the_reply_can_be_used_again(lettered, tmp_path, monkeypatch, capsys):
    art, page, mask = lettered
    asked = []

    def reply(name, prompt, images, hole, size, quality, timeout=0):
        asked.append((len(images), quality))
        w, h = map(int, size.split("x"))
        x0, y0, x1, y1 = redraw.boxes(mask)[0]
        b = io.BytesIO()
        Image.fromarray(art[y0:y1, x0:x1]).resize((w, h)).save(b, "PNG")
        return b.getvalue()
    monkeypatch.setattr(model, "call_edit", reply)
    Image.fromarray(page).save(tmp_path / "p.png")
    Image.fromarray(mask.astype(np.uint8) * 255).save(tmp_path / "m.png")
    a = argparse.Namespace(image=str(tmp_path / "p.png"), mask=str(tmp_path / "m.png"), grow=2.5, box=None, model="redraw", pad=96, behind="", n=1,
                           work=str(tmp_path / "model"), reuse=False, out=str(tmp_path / "o.png"))
    lama.cmd_restore(a)
    a.reuse = True
    lama.cmd_restore(a)
    assert asked == [(2, "high")]
    out = np.array(Image.open(a.out))
    assert np.abs(out[mask].astype(float) - art[mask]).mean() < 14


def test_dense_line_art_is_told_from_a_plain_ground(lettered):
    art, page, mask = lettered
    plain = np.full_like(page, 180)
    plain[mask] = 0
    assert redraw.busy(page, mask)[0] > 0.2 + redraw.busy(plain, mask)[0]
