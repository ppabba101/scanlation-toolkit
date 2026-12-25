"""The restore network (LaMa, manga fine-tune) on Modal GPUs, so page agents do not run it on this machine.

  modal deploy skills/manga-localize/tools/lama_modal.py     # once, and again after changing this file

Why: on a CPU one restore of a large crop can take tens of GB of memory and minutes, and only one can run at a
time while every other page agent waits. A T4 does the same crop in about a second, and Modal runs as many at once
as are asked for.

What leaves the machine: the crops being restored (a piece of a page and its mask), to your own Modal account,
where they are processed in memory and returned; nothing is stored there. Used only when the restore backend
names it: MT_RESTORE_BACKEND=modal (or modal,local), or "backend" in a run's mt-restore.json.

Cost: a container stays up for MT_MODAL_IDLE_S seconds (default 120, read when you deploy) after its last crop,
and up to 8 run at once. MT_MODAL_CAP_USD in the page tools' environment stops sending work near a monthly figure.

The model file is uploaded from this machine when you deploy. If it is not in the cache yet it is downloaded
first and checked against a known SHA-256; a deploy never goes out without it.
"""
import hashlib
import io
import os
import urllib.request

import modal

MODEL = os.path.expanduser(os.environ.get("MT_LAMA_MODEL", "~/.cache/manga-localize/manga-lama.pt"))
MODEL_URL = "https://github.com/Sanster/models/releases/download/AnimeMangaInpainting/anime-manga-big-lama.pt"
MODEL_SHA256 = "479d3afdcb7ed2fd944ed4ebcc39ca45b33491f0f2e43eb1000bd623cfb41823"
app = modal.App("manga-restore")
image = modal.Image.debian_slim(python_version="3.12").pip_install("torch<2.16", "numpy", "pillow")
if modal.is_local():                                    # deploying: the container itself already has /models/manga-lama.pt
    if not os.path.exists(MODEL):
        if os.environ.get("MT_LAMA_MODEL"):
            raise SystemExit(f"MT_LAMA_MODEL={MODEL} does not exist: nothing was deployed")
        print(f"downloading the model (about 200 MB, once) -> {MODEL}")
        os.makedirs(os.path.dirname(MODEL), exist_ok=True)
        tmp = f"{MODEL}.{os.getpid()}.part"
        try:
            urllib.request.urlretrieve(MODEL_URL, tmp)
            with open(tmp, "rb") as fh:
                got = hashlib.file_digest(fh, "sha256").hexdigest()
            if got != MODEL_SHA256:
                raise SystemExit(f"the downloaded model has sha256 {got}, not the expected {MODEL_SHA256}: nothing was deployed")
            os.replace(tmp, MODEL)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    image = image.add_local_file(MODEL, "/models/manga-lama.pt", copy=True)


@app.cls(image=image, gpu=["T4", "L4", "A10G"], max_containers=8,
         scaledown_window=int(os.environ.get("MT_MODAL_IDLE_S", "120")), timeout=300)
class Restorer:
    @modal.enter()
    def load(self):
        import torch
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = torch.jit.load("/models/manga-lama.pt", map_location=self.dev)
        self.model.eval()

    @modal.method()
    def inpaint(self, crops: list) -> list:
        """crops: [(rgb_png_bytes, mask_png_bytes), ...] -> [rgb_png_bytes, ...], each the size it came in.
        The whole crop comes back as the network painted it; the caller keeps only what lies under its mask."""
        import numpy as np
        import torch
        from PIL import Image
        out = []
        for rgb_b, mask_b in crops:
            sub = np.asarray(Image.open(io.BytesIO(rgb_b)).convert("RGB"))
            m = np.asarray(Image.open(io.BytesIO(mask_b)).convert("L")) > 127
            h, w = sub.shape[:2]
            ph, pw = (-h) % 8, (-w) % 8
            sub_p = np.pad(sub, ((0, ph), (0, pw), (0, 0)), mode="symmetric")
            m_p = np.pad(m, ((0, ph), (0, pw)), mode="symmetric")
            it = torch.from_numpy(sub_p.astype(np.float32) / 255.0).permute(2, 0, 1)[None].to(self.dev)
            mt = torch.from_numpy(m_p.astype(np.float32))[None, None].to(self.dev)
            with torch.no_grad():
                res = self.model(it, mt)[0].permute(1, 2, 0).float().cpu().numpy()
            res = (res * 255.0).clip(0, 255).round().astype(np.uint8)[:h, :w]
            b = io.BytesIO()
            Image.fromarray(res, "RGB").save(b, format="PNG")
            out.append(b.getvalue())
            del it, mt
        if self.dev == "cuda":
            torch.cuda.empty_cache()
        return out
