"""Regression tests for faults found in review of the page tools, the scan cleaner and the release gate.
Synthetic pages only; no model, no network beyond 127.0.0.1, no paid call."""
import io
import json
import os
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "skills", "manga-localize", "tools")
SCAN = os.path.join(ROOT, "skills", "scan-clean", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, SCAN)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from mtlib import common, letter, model, read, surface  # noqa: E402

MT = [sys.executable, os.path.join(TOOLS, "mt.py")]
NO_ENDPOINT = {"MT_IMAGE_BASE_URL": "http://127.0.0.1:9/v1", "MT_IMAGE_API_KEY": "none"}     # a dead port: any call fails


def mt(cwd, *args, env=None):
    return subprocess.run(MT + [str(a) for a in args], cwd=cwd, capture_output=True, text=True,
                          env={**os.environ, **NO_ENDPOINT, **(env or {})})


def lettered_page(d):
    """A white page with a line of dark lettering and a line of art below it; the lettering's mask; the page with
    the lettering erased."""
    img = np.full((600, 400, 3), 255, np.uint8)
    cv2.putText(img, "HELLO THERE", (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
    cv2.line(img, (0, 400), (400, 430), (0, 0, 0), 2)
    g = img[..., 0] < 128
    g[380:] = False
    g = cv2.dilate(g.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    clean = img.copy()
    clean[g] = 255
    Image.fromarray(img).save(d / "source.png")
    Image.fromarray(clean).save(d / "clean.png")
    Image.fromarray(g.astype(np.uint8) * 255).save(d / "glyph.png")
    return img, g


# ------------------------------------------------------------------------------------------------ check

def test_check_fails_a_page_whose_lettering_was_never_removed(tmp_path):
    """The source itself, given as the final, used to read "0 px -> OK": thin strokes left in place are neither a
    stub, a smear nor a ghost."""
    lettered_page(tmp_path)
    r = mt(tmp_path, "check", "--source", "source.png", "--final", "source.png", "--glyph", "glyph.png", "--json", "c.json")
    assert r.returncode == 1 and "NOT REMOVED" in r.stdout, r.stdout + r.stderr
    got = json.load(open(tmp_path / "c.json"))
    assert got["untouched_px"] > 500 and got["residue_px"] >= got["untouched_px"] and not got["ok"]
    r = mt(tmp_path, "check", "--source", "source.png", "--final", "clean.png", "--glyph", "glyph.png", "--json", "c.json")
    assert r.returncode == 0 and json.load(open(tmp_path / "c.json"))["untouched_px"] == 0, r.stdout + r.stderr


# ------------------------------------------------------------------------------------------------ edit: money

def test_reuse_without_a_saved_reply_stops_instead_of_paying(tmp_path):
    lettered_page(tmp_path)
    r = mt(tmp_path, "edit", "source.png", "--box", "20,120,380,260", "--mask", "glyph.png", "--prompt", "redraw",
           "--tag", "fx1", "--work", "model", "--out", "out.png", "--reuse")
    assert r.returncode != 0 and "NO paid call" in r.stderr, r.stdout + r.stderr
    assert not os.path.exists(tmp_path / "out.png")
    r = mt(tmp_path, "edit", "source.png", "--box", "20,120,380,260", "--mask", "glyph.png", "--prompt", "redraw",
           "--tag", "../fx1", "--work", "model", "--out", "out.png", "--reuse")
    assert r.returncode != 0 and "plain name" in r.stderr


def test_reuse_refuses_a_reply_made_for_another_box(tmp_path):
    lettered_page(tmp_path)
    os.makedirs(tmp_path / "model")
    Image.new("RGB", (64, 64), "white").save(tmp_path / "model" / "fx1.v1.raw.png")
    json.dump([{"box": [0, 100, 400, 300], "request_size": "1x1"}], open(tmp_path / "model" / "fx1.receipt.json", "w"))
    r = mt(tmp_path, "edit", "source.png", "--box", "20,120,380,260", "--mask", "glyph.png", "--prompt", "redraw",
           "--tag", "fx1", "--work", "model", "--out", "out.png", "--reuse")
    assert r.returncode != 0 and "was made for --box" in r.stderr, r.stdout + r.stderr


def test_a_failed_download_of_a_finished_image_does_not_buy_it_again(tmp_path, monkeypatch):
    posts = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            posts.append(self.path)
            body = json.dumps({"data": [{"url": f"http://127.0.0.1:{srv.server_address[1]}/gone.png"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("MT_IMAGE_BASE_URL", f"http://127.0.0.1:{srv.server_address[1]}/v1")
        monkeypatch.setenv("MT_IMAGE_API_KEY", "k")
        monkeypatch.setattr(model.time, "sleep", lambda s: None)
        b = io.BytesIO()
        Image.new("RGB", (16, 16)).save(b, format="PNG")
        with pytest.raises(SystemExit):
            model.call_edit("m", "p", [b.getvalue()], None, "1024x1024", "high", timeout=10)
    finally:
        srv.shutdown()
    assert len(posts) == 1, "the edit was asked for once; only the download was retried"


def test_a_key_with_no_address_says_where_the_calls_go(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(model, "_dotenv", lambda: {})
    for v in ("MT_IMAGE_BASE_URL", "MT_IMAGE_API_KEY", "LLM_BASE_URL", "LLM_API_KEY", "OPENAI_BASE_URL"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    with pytest.raises(SystemExit):                    # spending is never a default: it stops and says how to go on
        model.endpoint()
    err = capsys.readouterr().err
    assert "OPENAI_BASE_URL" in err and "api.openai.com" in err


# ------------------------------------------------------------------------------------------------ letter

def job(d, regions, **top):
    Image.new("RGB", (400, 300), "white").save(d / "page.png")
    json.dump({"defaults": {"font": "dialogue", "min_size": 7, "max_size": 40, "fill": "#111", "line_spacing": 1.14,
                            "margin": 5, "caps": True}, "regions": regions, **top}, open(d / "job.json", "w"))


def test_blank_text_is_skipped_not_a_crash(tmp_path):
    job(tmp_path, [{"id": "a", "text": "   ", "shape": {"box": [20, 20, 380, 280]}},
                   {"id": "b", "text": "HELLO", "shape": {"box": [20, 20, 380, 280]}}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert r.returncode == 0, r.stdout + r.stderr
    rep = {x["id"]: x["status"] for x in json.load(open(tmp_path / "out.png.letter.json"))["regions"]}
    assert rep == {"a": "skipped", "b": "set"}


def test_a_width_given_in_the_job_is_the_width_the_fit_is_measured_at(tmp_path):
    """`scale_x` was applied after fitting at full width: a line that fits only when narrowed came out NOT LETTERED."""
    words = "INCONTROVERTIBLE"
    FACE = "ComicNeue-Bold.ttf"                                      # a bundled face by name: the "dialogue" role picks up whatever
                                                                    # comic face the machine has installed, and widths differ
    job(tmp_path, [{"id": "a", "text": words, "font": FACE, "shape": {"box": [100, 20, 300, 280]}, "min_size": 44, "max_size": 44, "scale_x": 0.55}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    rep = json.load(open(tmp_path / "out.png.letter.json"))["regions"][0]
    assert rep["status"] == "set" and rep["scale_x"] == 0.55, r.stdout + r.stderr
    assert "SQUEEZED to 55% width" in r.stdout, "a width under the floor is the job's exception to make, and is called out"
    job(tmp_path, [{"id": "a", "text": words, "font": FACE, "shape": {"box": [100, 20, 300, 280]}, "min_size": 44, "max_size": 44, "scale_x": 1.0}])
    mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    assert json.load(open(tmp_path / "out.png.letter.json"))["regions"][0]["status"] == "overflow", "the test needs a line too wide at full width"
    # with no width given the typesetter stops at 90%: it used to go on to 65%, and this line needs less than that
    job(tmp_path, [{"id": "a", "text": words, "font": FACE, "shape": {"box": [100, 20, 300, 280]}, "min_size": 44, "max_size": 44, "lines": [words]}])
    r = mt(tmp_path, "letter", "page.png", "--job", "job.json", "--out", "out.png")
    rep = json.load(open(tmp_path / "out.png.letter.json"))["regions"][0]
    assert rep["status"] == "overflow" and rep["shortfall"]["width_needed"] < 0.65 and "90% width" in r.stdout, r.stdout


def test_a_style_keeps_its_own_size_limit_and_colour_when_the_region_copies_the_source(tmp_path):
    img, g = lettered_page(tmp_path)
    styles = {"styles": {"small": {"font": "dialogue", "max_size": 9, "fill": "#123456"}}}
    json.dump(styles, open(tmp_path / "styles.json", "w"))
    json.dump({"source": "source.png", "defaults": {"font": "dialogue", "min_size": 7, "max_size": 40, "fill": "#111",
                                                    "line_spacing": 1.14, "margin": 5, "caps": True},
               "regions": [{"id": "a", "text": "HI", "style": "small", "like": "glyph.png", "shape": {"box": [20, 150, 380, 230]}}]},
              open(tmp_path / "job.json", "w"))
    r = mt(tmp_path, "letter", "clean.png", "--job", "job.json", "--out", "out.png")
    rep = json.load(open(tmp_path / "out.png.letter.json"))["regions"][0]
    assert rep["status"] == "set" and rep["size"] <= 9.01, (rep, r.stdout, r.stderr)


def test_fonts_are_found_in_subfolders_and_sign_has_a_face_everywhere():
    assert os.path.basename(letter.find_font("ComicNeue-Bold.ttf", {}, ".")) == "ComicNeue-Bold.ttf"     # bundled, one folder down
    assert os.path.isfile(letter.find_font("sign", {}, "."))
    order = letter.BUILTIN["sign"]
    assert order.index("DejaVuSans-Bold.ttf") < order.index("ComicNeue-Bold.ttf"), "a plain sans before the comic face"
    assert letter.font_safe("A—B…", letter.find_font("heavy-condensed", {}, ".")) in ("A—B…", "A--B...", "A--B…", "A—B...")
    deps = open(os.path.join(ROOT, "pyproject.toml")).read().split("[project.optional-dependencies]")[0]
    assert "fonttools" in deps, "font_safe needs fontTools: without it missing glyphs silently vanish"


# ------------------------------------------------------------------------------------------------ balloons, erase, masks

def regions_file(d, regions):
    Image.new("RGB", (400, 300), "white").save(d / "page.png")
    json.dump(regions, open(d / "regions.json", "w"))


def test_balloons_names_a_bad_region_list_instead_of_crashing(tmp_path):
    regions_file(tmp_path, [{"id": "a", "box": [50, 50, 150, 150], "ja": "あ", "text": "A"},
                            {"id": "a", "box": [200, 50, 300, 150], "ja": "い", "text": "B"}])
    r = mt(tmp_path, "balloons", "page.png", "--regions", "regions.json", "--out", "clean.png")
    assert r.returncode == 2 and "used twice" in r.stderr, r.stdout + r.stderr
    regions_file(tmp_path, [{"id": "a", "box": [150, 150, 50, 50], "ja": "あ", "text": "A"}])
    r = mt(tmp_path, "balloons", "page.png", "--regions", "regions.json", "--out", "clean.png")
    assert r.returncode == 2 and "x1 > x0" in r.stderr and "Traceback" not in r.stderr, r.stdout + r.stderr


def test_a_polygon_outline_is_drawn_with_its_polygon_not_after_everything(tmp_path):
    Image.new("RGB", (200, 200), "white").save(tmp_path / "page.png")
    sq = [[40, 40], [160, 40], [160, 160], [40, 160]]
    json.dump([{"op": "poly", "pts": sq, "fill": "#fff", "outline": "#000", "width": 4},
               {"op": "poly", "pts": [[0, 0], [200, 0], [200, 200], [0, 200]], "fill": "#fff"}], open(tmp_path / "ops.json", "w"))
    r = mt(tmp_path, "paint", "page.png", "--ops", "ops.json", "--out", "out.png")
    assert r.returncode == 0, r.stderr
    assert np.asarray(Image.open(tmp_path / "out.png")).min() > 240, "the later white polygon covers the earlier outline"
    json.dump([{"op": "clone", "src": [0, 0, 50, 50], "dst": [-10, 20]}], open(tmp_path / "ops.json", "w"))
    r = mt(tmp_path, "paint", "page.png", "--ops", "ops.json", "--out", "out.png")
    assert r.returncode == 2 and "clone" in r.stderr


def test_fill_with_nothing_to_sample_stops_with_a_reason(tmp_path):
    Image.new("RGB", (80, 80), (200, 200, 200)).save(tmp_path / "page.png")
    Image.new("L", (80, 80), 255).save(tmp_path / "all.png")
    r = mt(tmp_path, "fill", "page.png", "--mask", "all.png", "--out", "out.png")
    assert r.returncode == 2 and "no unmasked pixels" in r.stderr and not os.path.exists(tmp_path / "out.png"), r.stdout + r.stderr


def test_deyellow_says_when_the_area_is_too_small(tmp_path):
    Image.new("RGB", (400, 400), (250, 248, 235)).save(tmp_path / "page.png")
    r = mt(tmp_path, "deyellow", "page.png", "--box", "0,0,100,100", "--out", "out.png")
    assert r.returncode == 2 and "too small" in r.stderr


def test_the_box_overlay_draws_job_regions_which_have_shapes_not_boxes(tmp_path):
    job(tmp_path, [{"id": "a", "text": "A", "shape": {"box": [20, 20, 180, 120]}},
                   {"id": "b", "text": "B", "shape": {"poly": [[200, 40], [380, 40], [380, 200]]}}])
    r = mt(tmp_path, "grid", "page.png", "--boxes", "job.json", "--out", "grid.png")
    assert r.returncode == 0 and "2 box(es) drawn" in r.stdout, r.stdout + r.stderr


def test_bad_point_lists_are_named(tmp_path):
    with pytest.raises(SystemExit):
        common.parse_pts("10,20;30")
    with pytest.raises(SystemExit):
        common.parse_ids("1,b")
    assert common.parse_pts("1,2; 3,4") == [(1, 2), (3, 4)] and common.parse_ids("1,3-5") == {1, 3, 4, 5}


def test_files_are_written_whole_or_not_at_all(tmp_path):
    p = tmp_path / "a.json"
    common.write_json({"v": 1}, str(p))
    with pytest.raises(TypeError):
        common.write_json({"v": object()}, str(p))       # cannot be written: the old file stands, nothing is left behind
    assert json.load(open(p)) == {"v": 1} and os.listdir(tmp_path) == ["a.json"]
    common.save_rgb(np.zeros((4, 4, 3), np.uint8), str(tmp_path / "x.png"))
    common.save_mask(np.ones((4, 4), bool), str(tmp_path / "m.png"))
    assert sorted(os.listdir(tmp_path)) == ["a.json", "m.png", "x.png"]


# ------------------------------------------------------------------------------------------------ surface, read

def test_a_mirrored_quad_is_refused():
    cw = [[10, 10], [110, 20], [100, 90], [5, 80]]
    assert surface.load_quad(cw).shape == (4, 2)
    with pytest.raises(SystemExit):
        surface.load_quad(cw[::-1])                      # anticlockwise: the text would be set backwards


def test_effects_are_read_from_an_item_list_by_kind():
    inv = {"items": [{"id": "b1", "kind": "balloon", "text": "HI", "box": [0, 0, 10, 10]},
                     {"id": "s1", "kind": "sound effect", "en": "STOMP", "box": [5, 5, 50, 60]}],
           "effects": [{"id": "s2", "text": "BAM", "box": [1, 2, 3, 4]}]}
    out = []
    read._effects(inv, out)
    assert sorted(x[0] for x in out) == ["s1", "s2"]


# ------------------------------------------------------------------------------------------------ scan-clean

def test_an_archive_cannot_write_outside_its_folder(tmp_path):
    import scanclean
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("ok/model.pth", b"x")
        zf.writestr("../escaped.txt", b"x")
    with pytest.raises(SystemExit):
        scanclean.unzip_safely(str(z), str(tmp_path / "models"))
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "models").exists()
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr("set/model.pth", b"x")
    scanclean.unzip_safely(str(good), str(tmp_path / "models"))
    assert (tmp_path / "models" / "set" / "model.pth").read_bytes() == b"x"
    assert "spandrel-fdat" not in scanclean.ARCHIVES, "no Python code is downloaded: spandrel 0.4.2 includes FDAT"


def test_a_refs_file_that_cannot_be_read_stops_the_run(tmp_path):
    import scanclean
    with pytest.raises(SystemExit):
        scanclean.load_refs(str(tmp_path / "missing.json"), str(tmp_path))
    (tmp_path / "refs.json").write_text(json.dumps({"vol1": [250, 245, 230], ".": [251, 246, 231]}))
    refs = scanclean.load_refs(str(tmp_path / "refs.json"), str(tmp_path))
    assert refs[os.path.join(str(tmp_path), "vol1")] == [250, 245, 230] and refs[str(tmp_path)] == [251, 246, 231]


def test_the_gallery_handles_a_small_page_and_keeps_names_apart():
    import scangallery
    assert scangallery.busiest(np.zeros((120, 90), np.uint8)) == (0, 0)
    src = open(os.path.join(SCAN, "scangallery.py")).read()
    assert 'stem.replace("/", "_")' not in src


# ------------------------------------------------------------------------------------------------ release gate

def test_the_release_gate_sees_what_it_used_to_miss(tmp_path):
    import release_gate as rg
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "SOURCES.md").write_text("| `pages/a_b.png` | drawn for this repository |\n")
    key = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"                  # put together here so this file is not itself a finding
    files = {
        "viewer.html": f"<script>const k = '{key}'</script>",
        "notes.txt": "tested on macOS 10.15.7 and at 172." + "20.1.9",
        "run.sh": "curl http://10." + "0.0.12:8317/v1",
        "final@2x.png.txt": "see final@2x.png and decorate with @app.cls",
        "THIRD_PARTY.md": "| model | licence TO " + "VERIFY |",
        "examples/pages/a_b.png": "",
        "examples/b.png": "",
        "weights/model.safetensors": "",
        "skills/x/fonts/fam/OFL.txt": "Copyright (c) A Designer (designer@" + "foundry.example)",
        "skills/x/fonts/fam/notes.py": "contact = 'someone@" + "foundry.example'",
    }
    for f, text in files.items():
        os.makedirs(os.path.dirname(tmp_path / f), exist_ok=True)
        (tmp_path / f).write_text(text)
    bad = rg.scan(str(tmp_path), list(files) + ["examples/SOURCES.md"], ["secretseries"])
    got = {(f, what) for f, _, what, _ in bad}
    assert ("viewer.html", "key-like string") in got
    assert ("notes.txt", "private network address") in got and len([b for b in bad if b[0] == "notes.txt"]) == 1, "10.15.7 is a version"
    assert ("run.sh", "private network address") in got
    assert not [b for b in bad if b[0] == "final@2x.png.txt"], bad
    assert ("THIRD_PARTY.md", "licence not verified") in got
    assert not [b for b in bad if b[0] == "examples/pages/a_b.png"], "listed by its own path"
    assert [b for b in bad if b[0] == "examples/b.png"], "a file whose name is only PART of a listed name is not listed"
    assert [b for b in bad if b[0] == "weights/model.safetensors"]
    assert not [b for b in bad if b[0].endswith("OFL.txt")] and [b for b in bad if b[0].endswith("notes.py")]
