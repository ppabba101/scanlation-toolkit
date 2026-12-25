"""`mt doctor`: is this machine set up to run the page tools? Makes no paid call, except with --try: then the reader is shown one small picture."""
from __future__ import annotations

import glob
import importlib
import json
import os
import shutil
import sys
import urllib.request

from . import lama, model

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _get(url, key=None, timeout=20):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key} if key else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


TRY = ("PAPER LANE", "7 34 PM")


def try_reader(reader: str, timeout: int = 120) -> str:
    """One small picture with two lines of lettering goes to the page reader. "" when it reads them, else what went wrong. A model can be listed by a
    gateway and still not take pictures, or be out of allowance: a list shows neither, and a run would find out an hour later."""
    import io
    import re

    from PIL import Image, ImageDraw, ImageFont

    from . import chat
    font = ImageFont.truetype(sorted(glob.glob(os.path.join(os.path.dirname(HERE), "fonts", "*", "*.[ot]tf")))[0], 44)
    im = Image.new("RGB", (420, 180), "white")
    for k, t in enumerate(TRY):
        ImageDraw.Draw(im).text((40, 28 + 64 * k), t, fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    try:
        said = chat.text_of(chat.ask(reader, "Copy the lettering in this picture, line by line, and nothing else.", buf.getvalue(), timeout, "doctor", max_tokens=1000)[0])
    except (Exception, SystemExit) as e:  # noqa: BLE001      whatever it is, it is the finding
        return f"{type(e).__name__}: {str(e)[:300]}"
    plain = re.sub(r"[^A-Z0-9]", "", said.upper())
    return "" if all(re.sub(r"[^A-Z0-9]", "", t) in plain for t in TRY) else f"it answered, but not with what the picture says: {said[:120]!r}"


def cmd_doctor(a) -> None:
    bad = 0

    def line(ok, what, detail=""):
        nonlocal bad
        bad += ok is False
        print(f"  {'ok  ' if ok else 'MISSING' if ok is False else '--  '} {what}" + (f": {detail}" if detail else ""))

    print("Python and packages")
    line(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]}", "" if sys.version_info >= (3, 11) else "3.11 or newer is needed")
    for mod, pip in (("numpy", "numpy"), ("cv2", "opencv-python-headless"), ("PIL", "pillow"), ("fontTools", "fonttools")):
        try:
            m = importlib.import_module(mod)
            line(True, f"{pip} {getattr(m, '__version__', '') or getattr(m, 'version', '')}")
        except ImportError:
            line(False, pip, f"pip install {pip}")
    fonts = [d for d in glob.glob(os.path.join(os.path.dirname(HERE), "fonts", "*")) if os.path.isdir(d)]
    line(bool(fonts), f"{len(fonts)} bundled font families")

    reader = os.environ.get("MT_READ_MODEL", a.read_model)
    own = reader.startswith("claude:")                               # read through the `claude` command and its login: no endpoint
    print("Models: the readers that check pages, and the image model that redraws sound effects")
    if own:
        line(bool(shutil.which("claude")), f"reader {reader}", "" if shutil.which("claude") else "the `claude` command is not on the PATH")
    try:
        base, key = model.endpoint()
    except SystemExit:
        base = key = None
        line(None, "not set", "put MT_IMAGE_BASE_URL and MT_IMAGE_API_KEY (or OPENAI_BASE_URL / OPENAI_API_KEY) in the environment or a .env file; needed to redraw sound effects"
             + ("" if own else ", and by the readers unless MT_READ_MODEL=claude:MODEL:EFFORT sends them through your Claude Code login") + " (docs/gateway.md)")
    if base:
        want = {"image model": os.environ.get("MT_IMAGE_MODEL", a.image_model), **({} if own else {"second reader": reader})}
        try:
            ids = {m.get("id") for m in _get(base + "/models", key).get("data", [])}
            line(True, base, f"{len(ids)} models listed")
            for what, name in want.items():
                line(name in ids, f"{what} {name}", "" if name in ids else "not in the endpoint's model list: set MT_IMAGE_MODEL / MT_READ_MODEL to one it has")
        except Exception as e:  # noqa: BLE001
            line(False, base, f"could not list models ({type(e).__name__}: {e})")
    if getattr(a, "try_it", False):
        wrong = try_reader(reader)
        line(not wrong, f"{reader} reads a picture", wrong or "one small call made")
    elif base or own:
        line(None, f"{reader} was not tried", "`mt doctor --try` shows it one small picture; worth it before the first page")

    print("Art restoration (erasing lettering that lies over art)")
    try:
        order = lama._backends()
    except SystemExit:
        order = []
        line(False, "MT_RESTORE_BACKEND", "names a backend that does not exist; use local, http, modal")
    for b in order:
        if b == "local":
            try:
                torch = importlib.import_module("torch")
                cached = os.path.exists(os.path.join(lama.CACHE, "manga-lama.pt"))
                why = lama.unreadable()
                line(not why, f"local: torch {torch.__version__}", why or ("model cached" if cached else "the model (about 200 MB) is downloaded on first use"))
            except ImportError:
                line(False, "local", 'pip install "torch<2.16", or send restores to a worker: MT_RESTORE_BACKEND=http')
        elif b == "http":
            urls = [u.strip().rstrip("/") for u in os.environ.get("MT_RESTORE_URL", "").split(",") if u.strip()]
            if not urls:
                line(False, "http", "MT_RESTORE_URL is not set")
            for u in urls:
                try:
                    h = _get(u + "/health", timeout=10)
                    line(bool(h.get("ok")), f"http worker {u}", f"device {h.get('device')}")
                except Exception as e:  # noqa: BLE001
                    line(False, f"http worker {u}", f"{type(e).__name__}: {e}")
        elif b == "modal":
            try:
                importlib.import_module("modal")
                line(True, "modal", "package installed; the app must be deployed once: modal deploy tools/lama_modal.py")
            except ImportError:
                line(False, "modal", "pip install modal")

    print("Agent command-line tools on this machine (any one will do)")
    found = [c for c in ("codex", "claude", "agy", "pi", "gemini") if shutil.which(c)]
    line(bool(found) or None, ", ".join(found) or "none found", "" if found else "the page tools still work by hand; a chapter run needs an agent CLI")
    if bad:
        raise SystemExit(f"{bad} thing(s) to fix above")
    print("ready")
