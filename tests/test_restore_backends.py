"""The restore step's backend chain, with a stand-in worker (no model, no GPU, no paid call)."""
import argparse
import io
import json
import os
import sys
import threading
from http.server import ThreadingHTTPServer

import numpy as np
import pytest
from PIL import Image

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
import restore_server  # noqa: E402
from mtlib import lama  # noqa: E402


def paint_grey(crops):
    """Stand-in for the network: every crop comes back flat grey, the size it came in."""
    out = []
    for rgb, _ in crops:
        w, h = Image.open(io.BytesIO(rgb)).size
        b = io.BytesIO()
        Image.new("RGB", (w, h), (128, 128, 128)).save(b, format="PNG")
        out.append(b.getvalue())
    return out


@pytest.fixture()
def worker():
    def start(token=None, run=paint_grey):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), restore_server.make_handler(token, 64, run))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"
    servers = []
    yield start
    for s in servers:
        s.shutdown()


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(lama, "CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(lama, "HEALTH", str(tmp_path / "cache" / "restore-health.json"))
    for v in ("MT_RESTORE_BACKEND", "MT_RESTORE_URL", "MT_RESTORE_TOKEN", "MT_MODAL_CAP_USD", "MT_MODAL_PROFILE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.chdir(tmp_path)


def page():
    img = np.full((300, 400, 3), 255, np.uint8)
    img[::7] = 0                                         # some art
    mask = np.zeros((300, 400), bool)
    mask[100:140, 150:260] = True
    return img, mask


def test_http_worker_restores_only_under_the_mask(worker, monkeypatch):
    monkeypatch.setenv("MT_RESTORE_BACKEND", "http")
    monkeypatch.setenv("MT_RESTORE_URL", worker())
    img, mask = page()
    out = lama.lama_inpaint(img, mask)
    assert np.array_equal(out[~mask], img[~mask]), "nothing outside the mask may change"
    assert abs(int(out[120, 200, 0]) - 128) <= 2, "the worker's result is under the mask"
    assert "restore worker" in lama.LAST_WHERE


def test_token_is_sent_and_a_wrong_one_is_refused(worker, monkeypatch):
    url = worker(token="s3cret")
    monkeypatch.setenv("MT_RESTORE_BACKEND", "http")
    monkeypatch.setenv("MT_RESTORE_URL", url)
    img, mask = page()
    with pytest.raises(SystemExit):                      # no token, and no local backend allowed: it must stop, not guess
        lama.lama_inpaint(img, mask)
    # a worker that is up and says "wrong token" is not set aside: the fix is the token, and it must work at once
    assert not os.path.exists(lama.HEALTH)
    monkeypatch.setenv("MT_RESTORE_TOKEN", "s3cret")
    out = lama.lama_inpaint(img, mask)
    assert abs(int(out[120, 200, 0]) - 128) <= 2


def test_a_dead_worker_is_set_aside_and_the_next_one_is_used(worker, monkeypatch):
    monkeypatch.setenv("MT_RESTORE_BACKEND", "http")
    monkeypatch.setenv("MT_RESTORE_URL", "http://127.0.0.1:9," + worker())
    img, mask = page()
    out = lama.lama_inpaint(img, mask)
    assert abs(int(out[120, 200, 0]) - 128) <= 2
    assert any(k.startswith("http:http://127.0.0.1:9") for k in json.load(open(lama.HEALTH)))


def test_a_wrong_sized_result_is_not_used(worker, monkeypatch):
    def half(crops):
        b = io.BytesIO()
        Image.new("RGB", (8, 8), (0, 0, 0)).save(b, format="PNG")
        return [b.getvalue() for _ in crops]
    monkeypatch.setenv("MT_RESTORE_BACKEND", "http")
    url = worker(run=half)
    monkeypatch.setenv("MT_RESTORE_URL", url)
    img, mask = page()
    with pytest.raises(SystemExit):
        lama.lama_inpaint(img, mask)
    assert "http:" + url in json.load(open(lama.HEALTH)), "a worker that answers with the wrong size is broken: set aside"


def test_a_run_pins_the_backend_over_the_environment(worker, tmp_path, monkeypatch):
    url = worker()
    (tmp_path / "mt-restore.json").write_text(json.dumps({"backend": "http"}))
    page_dir = tmp_path / "groups" / "g1" / "p001"
    page_dir.mkdir(parents=True)
    monkeypatch.chdir(page_dir)
    monkeypatch.setenv("MT_RESTORE_URL", url)
    monkeypatch.setenv("MT_RESTORE_BACKEND", "local")    # what a page agent might set to keep the restore on the machine
    monkeypatch.setattr(lama, "_remote", lambda *a, **k: False)   # ... or patch from a wrapper script
    img, mask = page()
    out = lama.lama_inpaint(img, mask)
    assert abs(int(out[120, 200, 0]) - 128) <= 2 and "restore worker" in lama.LAST_WHERE


def test_backend_names(monkeypatch):
    assert lama._backends() == ["local"]
    monkeypatch.setenv("MT_RESTORE_BACKEND", "http, local")
    assert lama._backends() == ["http", "local"]
    monkeypatch.setenv("MT_RESTORE_BACKEND", "cloud")
    with pytest.raises(SystemExit):
        lama._backends()


def test_another_model_never_gets_round_a_remote_only_backend(worker, tmp_path, monkeypatch):
    """`--model big-lama` runs only on this machine. Where the run allows no local restore it must stop, not
    quietly restore here (it used to replace the backend list with "local")."""
    (tmp_path / "mt-restore.json").write_text(json.dumps({"backend": "http"}))
    monkeypatch.setenv("MT_RESTORE_URL", worker())
    monkeypatch.setattr(lama, "_load", lambda name: pytest.fail("the model was loaded on this machine"))
    img, mask = page()
    with pytest.raises(SystemExit):
        lama.lama_inpaint(img, mask, name="big-lama")


def test_a_pin_file_that_cannot_be_read_stops_the_restore(tmp_path, monkeypatch):
    (tmp_path / "mt-restore.json").write_text("{not json")
    monkeypatch.setenv("MT_RESTORE_BACKEND", "local")
    with pytest.raises(SystemExit):
        lama._backends()


def test_a_temp_folder_named_like_a_crop_does_not_confuse_the_file_names(worker, tmp_path, monkeypatch):
    import tempfile
    odd = tmp_path / "crop_cache"
    odd.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(odd))
    monkeypatch.setenv("MT_RESTORE_BACKEND", "http")
    monkeypatch.setenv("MT_RESTORE_URL", worker())
    img, mask = page()
    out = lama.lama_inpaint(img, mask)
    assert abs(int(out[120, 200, 0]) - 128) <= 2


def _post(url, body, headers=None):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url + "/inpaint", data=body, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _png(w, h, mode="RGB"):
    b = io.BytesIO()
    Image.new(mode, (w, h)).save(b, format="PNG")
    return b.getvalue()


def test_the_worker_refuses_what_it_should_not_run(worker):
    import base64
    import struct
    import zlib
    ran = []
    url = worker(run=lambda crops: ran.append(len(crops)) or paint_grey(crops))
    enc = lambda b: base64.b64encode(b).decode()  # noqa: E731
    body = lambda crops: json.dumps({"crops": [{"image": enc(i), "mask": enc(m)} for i, m in crops]}).encode()  # noqa: E731
    assert _post(url, body([(_png(40, 30), _png(40, 30, "L"))]))[0] == 200
    code, got = _post(url, body([(_png(40, 30), _png(20, 30, "L"))]))
    assert code == 400 and "mask" in got["error"], "a mask of another size"
    code, got = _post(url, body([(_png(8, 8), _png(8, 8, "L"))] * 65))
    assert code == 400 and "at most" in got["error"], "too many crops in one request"
    code, got = _post(url, body([(b"not a png", _png(8, 8, "L"))]))
    assert code == 400
    # a PNG whose header claims 60000 x 60000 pixels: refused from the header, never decoded
    ihdr = struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0)
    bomb = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    code, got = _post(url, body([(bomb, bomb)]))
    assert code == 400 and "pixels" in got["error"]
    assert ran == [1], "only the well-formed request reached the network"


def test_the_worker_listens_beyond_this_machine_only_with_a_token(monkeypatch):
    monkeypatch.delenv("MT_RESTORE_TOKEN", raising=False)
    monkeypatch.setattr(restore_server, "load", lambda path: pytest.fail("the model was loaded before the refusal"))
    monkeypatch.setattr(sys, "argv", ["restore_server.py", "--host", "0.0.0.0"])
    with pytest.raises(SystemExit):
        restore_server.main()


def test_a_download_is_installed_only_if_it_is_the_expected_file(tmp_path):
    import hashlib
    src = tmp_path / "weights.bin"
    src.write_bytes(b"model bytes")
    dst = tmp_path / "cache" / "model.pt"
    with pytest.raises(SystemExit):
        lama.fetch(src.as_uri(), str(dst), "0" * 64)
    assert not dst.exists() and not list((tmp_path / "cache").glob("*.part")), "nothing installed, nothing left behind"
    lama.fetch(src.as_uri(), str(dst), hashlib.sha256(b"model bytes").hexdigest())
    assert dst.read_bytes() == b"model bytes"
    for name in ("manga-lama", "big-lama"):
        assert len(lama.SHA256[name]) == 64
    assert restore_server.MODEL_SHA256 == lama.SHA256["manga-lama"]


def test_the_modal_cap_reads_the_bill_on_a_machine_with_no_cache_folder_yet(tmp_path, monkeypatch):
    """The lock file was opened in a folder that did not exist yet; the error was taken for "another worker is
    reading" and the account was reported at its cap for ever."""
    import time
    month = time.strftime("%Y-%m", time.gmtime())
    fake = tmp_path / "fakepy"
    fake.write_text("#!/bin/sh\necho '{\"month\": \"%s\", \"usd\": 1.5, \"last_hour_usd\": 0}'\n" % month)
    fake.chmod(0o755)
    monkeypatch.setenv("MT_MODAL_CAP_USD", "30")
    assert not os.path.exists(lama.CACHE)
    assert lama.modal_budget_ok("default", str(fake)) is True
    broken = tmp_path / "brokenpy"
    broken.write_text("#!/bin/sh\necho boom >&2\nexit 3\n")
    broken.chmod(0o755)
    assert lama.modal_budget_ok("other", str(broken)) is False, "an unreadable bill is not a safe one"


def test_a_torch_that_cannot_read_the_model_is_named_before_the_first_page(monkeypatch, capsys):
    """A newcomer's `pip install torch` brought 2.16, which no longer has torch.jit.load. `mt doctor` said ok, and every restore
    of the run ended in an AttributeError."""
    torch = pytest.importorskip("torch")
    from mtlib import doctor, lama
    monkeypatch.delattr(torch.jit, "load")
    monkeypatch.setenv("MT_RESTORE_BACKEND", "local")
    monkeypatch.setattr(lama, "_LOADED", {})
    with pytest.raises(SystemExit):
        lama._load("manga-lama", "cpu")
    try:
        doctor.cmd_doctor(argparse.Namespace(image_model="", read_model=""))
    except SystemExit:
        pass
    out = capsys.readouterr().out
    assert any("local: torch" in x and "torch<2.16" in x for x in out.splitlines()), out
