#!/usr/bin/env python3
"""A restore worker: the art-restoration network behind one small HTTP endpoint.

Run it on any machine with a GPU (your own, a rented one, a VM behind a tunnel) and point the page tools at it:

    python restore_server.py --host 0.0.0.0 --port 8765 --token SECRET [--model /path/to/manga-lama.pt]
    export MT_RESTORE_BACKEND=http MT_RESTORE_URL=http://that-host:8765 MT_RESTORE_TOKEN=SECRET

It needs torch, numpy and pillow, nothing else. The model (about 200 MB) is downloaded on first start and checked
against a known SHA-256. What it receives is the crops being restored (a piece of a page and its mask); they are
processed in memory and returned, and nothing is written to disk.

By default it listens on this machine only (127.0.0.1): reach it through an SSH tunnel or a private network. To
listen on another address it must be given a token. It is plain HTTP, so the token and the crops travel
unencrypted: use a private network (a VPN) or your own TLS proxy, never the open internet.

    POST /inpaint   {"crops": [{"image": <base64 PNG>, "mask": <base64 PNG, white = restore>}, ...]}
                 -> {"results": [<base64 PNG, the size it came in>, ...]}
    GET  /health -> {"ok": true, "device": "cuda" | "cpu", "model": "..."}
"""
import argparse
import base64
import hashlib
import hmac
import io
import json
import os
import struct
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_URL = "https://github.com/Sanster/models/releases/download/AnimeMangaInpainting/anime-manga-big-lama.pt"
MODEL_SHA256 = "479d3afdcb7ed2fd944ed4ebcc39ca45b33491f0f2e43eb1000bd623cfb41823"   # a TorchScript file is code: only this one is installed
CACHE = os.path.expanduser(os.environ.get("MT_CACHE") or "~/.cache/manga-localize")
LOCK = threading.Lock()                                 # one crop batch on the device at a time
STATE = {}


def fetch(url, path, sha256):
    """Download to a name no other process shares, check it, and only then move it into place."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.part"
    try:
        urllib.request.urlretrieve(url, tmp)
        h = hashlib.sha256()
        with open(tmp, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != sha256:
            raise SystemExit(f"the file downloaded from {url} has sha256 {h.hexdigest()}, not the expected {sha256}: "
                             "not installed. If you trust another copy, pass it with --model.")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def load(path):
    try:
        import numpy  # noqa: F401
        import torch
        from PIL import Image  # noqa: F401
    except ImportError as e:
        raise SystemExit(f"the restore worker needs torch, numpy and pillow ({e}): pip install \"torch<2.16\" numpy pillow")
    if not path:
        path = os.path.join(CACHE, "manga-lama.pt")
        if not os.path.exists(path):
            print(f"downloading the model (about 200 MB, once) -> {path}", flush=True)
            fetch(MODEL_URL, path, MODEL_SHA256)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    if not hasattr(torch.jit, "load"):
        raise SystemExit(f"torch {torch.__version__} can no longer read the model (torch.jit.load is gone since 2.16): pip install \"torch<2.16\"")
    model = torch.jit.load(path, map_location=dev)
    model.eval()
    STATE.update(model=model, dev=dev, path=path)


def inpaint(crops):
    """[(rgb PNG bytes, mask PNG bytes)] -> [rgb PNG bytes]. The whole crop comes back as the network painted it;
    the caller keeps only what lies under its mask."""
    import numpy as np
    import torch
    from PIL import Image
    out = []
    model, dev = STATE["model"], STATE["dev"]
    for rgb_b, mask_b in crops:
        sub = np.asarray(Image.open(io.BytesIO(rgb_b)).convert("RGB"))
        m = np.asarray(Image.open(io.BytesIO(mask_b)).convert("L")) > 127
        h, w = sub.shape[:2]
        ph, pw = (-h) % 8, (-w) % 8
        sub_p = np.pad(sub, ((0, ph), (0, pw), (0, 0)), mode="symmetric")
        m_p = np.pad(m, ((0, ph), (0, pw)), mode="symmetric")
        it = torch.from_numpy(sub_p.astype(np.float32) / 255.0).permute(2, 0, 1)[None].to(dev)
        mt = torch.from_numpy(m_p.astype(np.float32))[None, None].to(dev)
        with torch.no_grad():
            res = model(it, mt)[0].permute(1, 2, 0).float().cpu().numpy()
        res = (res * 255.0).clip(0, 255).round().astype(np.uint8)[:h, :w]
        b = io.BytesIO()
        Image.fromarray(res, "RGB").save(b, format="PNG")
        out.append(b.getvalue())
        del it, mt
    if dev == "cuda":
        torch.cuda.empty_cache()
    return out


def png_size(data):
    """(width, height) from a PNG's header, without decoding it; (0, 0) if it is not a PNG."""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return 0, 0
    return struct.unpack(">II", data[16:24])


def refuse(crops, max_crops, max_px):
    """Why this batch is not run, or "". Sizes are read from the PNG headers, so nothing oversized is ever decoded."""
    if not crops:
        return "no crops"
    if len(crops) > max_crops:
        return f"{len(crops)} crops in one request; at most {max_crops}"
    for k, (rgb, mask) in enumerate(crops):
        w, h = png_size(rgb)
        if not w or not h:
            return f"crop {k}: the image is not a PNG"
        if w * h > max_px:
            return f"crop {k}: {w}x{h} is over the {max_px} pixels allowed in one crop"
        if png_size(mask) != (w, h):
            return f"crop {k}: the mask is {'x'.join(map(str, png_size(mask)))}, the image {w}x{h}"
    return ""


def make_handler(token, max_mb, run=inpaint, max_crops=64, max_px=6_000_000):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self):
            got = self.headers.get("Authorization", "").encode("utf-8", "replace")
            return not token or hmac.compare_digest(got, ("Bearer " + token).encode())

        def do_GET(self):  # noqa: N802
            if self.path.rstrip("/") == "/health":
                self._send(200, {"ok": True, "device": STATE.get("dev"), "model": os.path.basename(STATE.get("path") or "")})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            if self.path.rstrip("/") != "/inpaint":
                return self._send(404, {"error": "not found"})
            if not self._allowed():
                return self._send(401, {"error": "missing or wrong token"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "bad Content-Length"})
            if n <= 0 or n > max_mb * 1024 * 1024:
                return self._send(413, {"error": f"body must be between 1 byte and {max_mb} MB"})
            try:
                crops = [(base64.b64decode(c["image"]), base64.b64decode(c["mask"])) for c in json.loads(self.rfile.read(n))["crops"]]
            except Exception as e:  # noqa: BLE001
                return self._send(400, {"error": f"bad request: {type(e).__name__}: {e}"})
            why = refuse(crops, max_crops, max_px)
            if why:
                return self._send(400, {"error": why})
            try:
                with LOCK:
                    res = run(crops)
            except Exception as e:  # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})
            self._send(200, {"results": [base64.b64encode(r).decode() for r in res]})

        def log_message(self, fmt, *args):
            print("%s %s" % (self.address_string(), fmt % args), flush=True)

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on; anything but this machine needs --token")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default=os.environ.get("MT_RESTORE_TOKEN"), help="shared secret the page tools send (MT_RESTORE_TOKEN)")
    ap.add_argument("--model", help="a TorchScript LaMa model; default: the manga fine-tune, downloaded once")
    ap.add_argument("--max-mb", type=int, default=64, help="largest request body accepted")
    ap.add_argument("--max-crops", type=int, default=64, help="most crops accepted in one request")
    ap.add_argument("--max-px", type=int, default=6_000_000, help="most pixels accepted in one crop")
    a = ap.parse_args()
    local = a.host in ("127.0.0.1", "localhost", "::1")
    if not local and not a.token:
        ap.error(f"--host {a.host} is reachable from other machines: give --token (or MT_RESTORE_TOKEN), "
                 "or keep the default 127.0.0.1 and reach it through an SSH tunnel")
    load(a.model)
    print(f"restore worker on {a.host}:{a.port}, device {STATE['dev']}, token {'required' if a.token else 'not required'}", flush=True)
    if not local:
        print("this is plain HTTP: the token and the crops are not encrypted. Keep it on a private network or behind a TLS proxy.", flush=True)
    ThreadingHTTPServer((a.host, a.port), make_handler(a.token, a.max_mb, max_crops=a.max_crops, max_px=a.max_px)).serve_forever()


if __name__ == "__main__":
    main()
