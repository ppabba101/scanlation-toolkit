"""A sign that is cut off by the panel's frame, and one laid askew to its board: named by the tool, without anybody naming the old lettering."""
import json
import pathlib
import subprocess
import sys

import cv2
import numpy as np

TOOLS = pathlib.Path(__file__).resolve().parents[1] / "skills" / "manga-localize" / "tools"
sys.path.insert(0, str(TOOLS))
from mtlib import signcheck  # noqa: E402

LEAN = np.tan(np.radians(12))


def page(cut=True):
    """(source, cleaned page): a panel framed at x = 100, and in it a board leaning like "/", its right edge drawn, with two columns of
    blocks for the old characters. With `cut` the left column runs under the frame, else the board stands clear of it."""
    clean = np.full((420, 460, 3), 255, np.uint8); dx = 0 if cut else 90
    edge = lambda y: int(round(230 + dx - (y - 60) * LEAN))
    cv2.line(clean, (edge(60), 60), (edge(360), 360), (0, 0, 0), 3, cv2.LINE_AA)
    src = clean.copy()
    for y in range(80, 330, 44):
        for back in (44, 98):
            x = edge(y) - back; cv2.rectangle(src, (x, y), (x + 34, y + 30), (0, 0, 0), 5)
    for im in (src, clean):
        im[:, :97] = 255; im[:, 97:101] = 0
    return src, clean, edge


def quad(edge, far, near, lean=True):
    """Text running down the board, tops to the right: top-left is the upper right corner on the page."""
    at = (lambda y, d: edge(y) - d) if lean else (lambda y, d: edge(200) - d)
    return [[at(80, near), 80], [at(330, near), 330], [at(330, far), 330], [at(80, far), 80]]


def letters(q, shape, clip=0):
    m = np.zeros(shape, np.uint8); cv2.fillPoly(m, [np.int32(np.round(q))], 1); m[:, :clip] = 0
    return m > 0


def kinds(src, clean, q, clip=0, clipped=False):
    return [f["kind"] for f in signcheck.faults(src, clean, q, letters(q, src.shape[:2], clip), clipped=clipped)]


def test_the_old_lettering_is_found_as_what_was_erased():
    src, clean, edge = page()
    ink = signcheck.old_ink(src, clean, quad(edge, 60, 10))
    assert ink.sum() > 0.5 * (np.abs(src.astype(int) - clean).max(axis=2) > 45).sum()
    assert not signcheck.old_ink(clean, clean, quad(edge, 60, 10)).any()


def test_english_that_stops_short_of_a_frame_that_cuts_the_original_is_named():
    src, clean, edge = page()
    assert "stops short" in kinds(src, clean, quad(edge, 50, 12))


def test_english_that_runs_on_behind_the_frame_is_right():
    src, clean, edge = page()
    q = quad(edge, 110, 12)
    assert "stops short" not in kinds(src, clean, q, clip=101) and "stops short" not in kinds(src, clean, q, clip=101, clipped=True)


def test_a_board_that_stands_clear_of_the_frame_is_left_alone():
    src, clean, edge = page(cut=False)
    assert kinds(src, clean, quad(edge, 100, 12)) == []


def test_a_side_askew_to_the_drawn_edge_is_named():
    src, clean, edge = page(cut=False)
    assert "off the board" in kinds(src, clean, quad(edge, 100, 12, lean=False))
    q = quad(edge, 100, 12); q[1][0] += 26                                      # the side nearest the drawn edge turned by 6 degrees
    assert "off the board" in kinds(src, clean, q)


def test_letter_reports_it_and_the_groups_check_reads_it(tmp_path):
    src, clean, edge = page()
    cv2.imwrite(str(tmp_path / "source.png"), src); cv2.imwrite(str(tmp_path / "plate.png"), clean)
    job = {"source": "source.png", "regions": [{"id": "s1", "ja": "x", "text": "EVENING NEWS", "font": "sign", "turn": 90, "stretch": True,
                                               "min_size": 8, "quad": [[float(v) for v in p] for p in page_order(quad(edge, 50, 12))]}]}
    (tmp_path / "job.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, str(TOOLS / "mt.py"), "letter", "plate.png", "--job", "job.json", "--out", "final.png"], cwd=tmp_path, capture_output=True, text=True)
    assert "STOPS SHORT" in r.stdout, r.stdout + r.stderr
    (name, box, words), = signcheck.left(str(tmp_path))
    assert name == "s1" and "clip" in words
    job["regions"][0]["clip"] = [101, 0, 460, 420]                     # a cut the letters fit inside: the first agent told about "clip" gave one, and the check fell silent
    (tmp_path / "job.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, str(TOOLS / "mt.py"), "letter", "plate.png", "--job", "job.json", "--out", "final.png"], cwd=tmp_path, capture_output=True, text=True)
    assert "STOPS SHORT" in r.stdout, r.stdout + r.stderr
    job["regions"][0].update(quad=[[float(v) for v in p] for p in page_order(quad(edge, 116, 12))], lines=["EVENING", "NEWS"], clip=[101, 0, 460, 420])
    (tmp_path / "job.json").write_text(json.dumps(job))
    r = subprocess.run([sys.executable, str(TOOLS / "mt.py"), "letter", "plate.png", "--job", "job.json", "--out", "final.png"], cwd=tmp_path, capture_output=True, text=True)
    assert "STOPS SHORT" not in r.stdout and "the old lettering found" in r.stdout and signcheck.left(str(tmp_path)) == [], r.stdout + r.stderr


def page_order(q):
    """As a job gives it with "turn": corners from the page's top left, clockwise."""
    return [q[3], q[0], q[1], q[2]]


def test_the_panels_frame_is_not_taken_for_an_edge_of_the_board():
    src, clean, edge = page()
    cv2.line(clean, (80, 0), (80, 419), (0, 0, 0), 3)                         # the next panel's frame, across the gutter
    assert all(abs(l["off"]) < 2 for l in signcheck.leans(clean, quad(edge, 50, 12)))
    assert signcheck.faults(src, clean, quad(edge, 116, 12), letters(quad(edge, 116, 12), src.shape[:2], 101), clipped=True) == []
