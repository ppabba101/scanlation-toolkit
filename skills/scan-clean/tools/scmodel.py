#!/usr/bin/env python3
"""scmodel — run a restoration / upscaling network over a page, in tiles, on the local GPU.

  scmodel.py run MODEL IN OUT [--tile 256] [--overlap 16] [--device mps|cpu]

MODEL is a .pth or .safetensors file (ESRGAN, SPAN, FDAT, DAT2 ... anything spandrel can load). The page is cut
into overlapping tiles so memory stays flat whatever the page size; tile seams are cross-faded. Networks that take
one channel get the grey page; networks that take three get grey copied to all three when the page is grey.

Used by scanclean.py; also importable: load(path) -> model, run(model, array) -> array.
Needs torch, spandrel (0.4.2 or later, which includes the colour model's architecture, FDAT), einops
and safetensors: pip install -e ".[scanclean]" from the repository root.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(os.path.dirname(HERE), "vendor")):       # an optional private copy of the packages
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "vendor"))

_cache: dict = {}


def device(name: str | None = None):
    import torch
    if name:
        return torch.device(name)
    return torch.device("mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu"))


def _has_fdat() -> bool:
    """Does the installed spandrel know the colour model's architecture, FDAT? Version 0.4.2 does."""
    from spandrel import MAIN_REGISTRY
    return "FDAT" in [a.architecture.id for a in MAIN_REGISTRY.architectures()]


def load(path: str, dev=None):
    """Load a model once per process. Returns a spandrel descriptor on the device, in float32."""
    dev = dev or device()                               # resolved first: load(p) and load(p, device()) are one entry
    key = (os.path.abspath(path), str(dev))
    if key in _cache:
        return _cache[key]
    try:
        from spandrel import ModelLoader
    except ImportError:
        sys.exit('upscaling needs spandrel: pip install -e ".[scanclean]" from the repository root (or pass --scale 1)')
    try:
        m = ModelLoader().load_from_file(path)
    except Exception:  # noqa: BLE001
        if "fdat" in os.path.basename(path).lower() and not _has_fdat():
            sys.exit(f"{path} needs the FDAT architecture, which this spandrel does not have: "
                     "pip install -U 'spandrel>=0.4.2'")
        raise
    m.model.float()
    m.to(dev)
    m.eval()
    _cache[key] = m
    return m


def run(m, img: np.ndarray, tile: int = 256, overlap: int = 16) -> np.ndarray:
    """img: HxW (grey) or HxWx3 (RGB), uint8. Returns the same kind at the model's scale."""
    import torch
    grey = img.ndim == 2
    cin = m.input_channels
    x = img.astype(np.float32) / 255.0
    if grey:
        x = x[..., None] if cin == 1 else np.repeat(x[..., None], 3, axis=2)
    elif cin == 1:
        x = x.mean(2, keepdims=True)
    h, w = x.shape[:2]
    s = m.scale
    cout = m.output_channels
    out = np.zeros((h * s, w * s, cout), np.float32)
    wsum = np.zeros((h * s, w * s, 1), np.float32)
    if not 0 < overlap < tile:
        raise ValueError(f"overlap must be more than 0 and less than the tile ({tile}), not {overlap}")
    step = tile - overlap
    dev = next(m.model.parameters()).device
    ramp = np.minimum(np.arange(1, tile * s + 1), np.arange(tile * s, 0, -1)).astype(np.float32)
    ramp = np.minimum(ramp, overlap * s) / (overlap * s)        # 0..1 across the overlap, 1 inside
    ys = list(range(0, max(h - tile, 0) + 1, step))
    xs = list(range(0, max(w - tile, 0) + 1, step))
    if ys[-1] + tile < h:
        ys.append(h - tile)
    if xs[-1] + tile < w:
        xs.append(w - tile)
    with torch.no_grad():
        for y in ys:
            for x0 in xs:
                t = x[max(y, 0): y + tile, max(x0, 0): x0 + tile]
                th, tw = t.shape[:2]
                tt = torch.from_numpy(np.ascontiguousarray(t.transpose(2, 0, 1)))[None].to(dev)
                ph, pw = (-th) % 16, (-tw) % 16                     # some networks want a multiple of their window
                if ph or pw:
                    tt = torch.nn.functional.pad(tt, (0, pw, 0, ph), mode="reflect")
                o = m(tt)[0, :, : th * s, : tw * s].clamp(0, 1).float().cpu().numpy().transpose(1, 2, 0)
                wy = ramp[: th * s] if th == tile else np.ones(th * s, np.float32)
                wx = ramp[: tw * s] if tw == tile else np.ones(tw * s, np.float32)
                wgt = (wy[:, None] * wx[None, :])[..., None] + 1e-3
                out[y * s: (y + th) * s, x0 * s: (x0 + tw) * s] += o * wgt
                wsum[y * s: (y + th) * s, x0 * s: (x0 + tw) * s] += wgt
    out = out / np.maximum(wsum, 1e-6)
    res = (np.clip(out, 0, 1) * 255.0 + 0.5).astype(np.uint8)
    if grey:
        return res[..., 0] if cout == 1 else res.mean(2).round().astype(np.uint8)
    return res if cout == 3 else np.repeat(res, 3, axis=2)


def main() -> None:
    from PIL import Image
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("model"); s.add_argument("inp"); s.add_argument("out")
    s.add_argument("--tile", type=int, default=256); s.add_argument("--overlap", type=int, default=16); s.add_argument("--device")
    a = ap.parse_args()
    import time
    m = load(a.model, device(a.device))
    im = Image.open(a.inp)
    arr = np.asarray(im.convert("L") if im.mode in ("L", "1", "LA") else im.convert("RGB"))
    t0 = time.time()
    res = run(m, arr, a.tile, a.overlap)
    Image.fromarray(res).save(a.out)
    print(f"{a.out}: {arr.shape[1]}x{arr.shape[0]} -> {res.shape[1]}x{res.shape[0]} ({m.architecture.id}, {m.scale}x, {m.input_channels} channel(s) in) in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
