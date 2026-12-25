"""`mt readback`: letters judged by where they stand."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools"))
from mtlib import read  # noqa: E402


def line(word, x, y, slope=-0.5, step=48, h=110):
    return [{"ch": c, "box": [x + i * step, y + slope * i * step, x + i * step + 55, y + slope * i * step + h]} for i, c in enumerate(word)]


def test_slanted_lines_one_under_the_other_read_as_lines():
    """An attack's name brushed over four slanted lines was sent back as GWTOAUANL..., and a good drawing was drawn again."""
    got = line("SILVER", 60, 240) + line("HERON", 90, 390) + line("FALLING", 80, 540) + line("STEP", 150, 680) + [{"ch": "!", "box": [360, 640, 400, 760]}]
    r = read.judge_reading("SILVER HERON FALLING STEP!", got)
    assert "SILVER" not in "".join(r["rows"]), "the plain rule runs these lines together"
    assert r["verdict"] == "OK"


def test_what_really_reads_wrong_is_still_named():
    split = line("OTS", 200, 100, 0) + line("OMP", 60, 300, 0)
    assert read.judge_reading("STOMP", [split[i] for i in (2, 1, 0, 4, 5)])["verdict"] == "OUT OF ORDER"
    upside = line("SILVER", 60, 500) + line("HERON", 90, 340)                       # the second word stands above the first
    assert read.judge_reading("SILVER HERON", upside)["verdict"] == "OUT OF ORDER"
    back = list(reversed(line("REVLIS", 60, 240))) + line("HERON", 90, 390)         # a word that runs right to left
    assert read.judge_reading("SILVER HERON", back)["verdict"] == "OUT OF ORDER"
