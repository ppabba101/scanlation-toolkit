"""scanclean on Modal: the same cleaner, many pages at once on cloud GPUs.

  modal run skills/scan-clean/tools/scanclean_modal.py --in-dir IN_DIR [--out-dir OUT_DIR] [--limit N]
            [--min-volume N] [--keep-1x] [--refs-file FILE] [--old-method]

--refs-file   paper colours measured on the real volumes (the JSON `scanclean.py paperref` prints), for a folder
              of picked pages that cannot measure its own.
--old-method  cleans without the paper fix: only for remaking an earlier version to compare against.

Each page is sent to a GPU container, cleaned and upscaled there by the SAME scanclean.py / scmodel.py that run
locally, and the 2x PNG (plus a scan-size 1x one with --keep-1x) comes back and is written under OUT_DIR (default "<IN_DIR>_cleaned"),
with scanclean.log.json and a run.done marker. Resumable: pages already written are skipped.

One-time setup (the networks, about 240 MB, go into a Modal Volume; `scanclean.py models --fetch` downloads them):
  modal volume create scan-clean-models
  modal volume put scan-clean-models ~/.cache/scan-clean/models/MangaJaNai_V1 /MangaJaNai_V1
  modal volume put scan-clean-models ~/.cache/scan-clean/models/IllustrationJaNai_V3denoise /IllustrationJaNai_V3denoise

This uploads the page images to your own Modal account for processing. Use it only where you have
said so; `scanclean.py clean` does the same job with nothing leaving the machine. Up to 10 GPU containers run
at once and each stops 90 seconds after its last page; nothing here caps the bill, so try --limit first.
"""
import json
import os
import sys
import time

import modal

HERE = os.path.dirname(os.path.abspath(__file__))
EXTS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp")

app = modal.App("scan-clean")
models = modal.Volume.from_name("scan-clean-models", create_if_missing=True)
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("libgl1", "libglib2.0-0")
    .pip_install("torch", "numpy", "opencv-python-headless", "pillow", "spandrel==0.4.2", "einops", "safetensors")
    .env({"SCANCLEAN_MODELS": "/models"})
    .add_local_file(os.path.join(HERE, "scanclean.py"), "/root/tools/scanclean.py")
    .add_local_file(os.path.join(HERE, "scmodel.py"), "/root/tools/scmodel.py")
)


# gpu is a LIST: one named type can be out of capacity for many minutes (one container gets scheduled and the
# rest sit "waiting to be scheduled", which makes the cloud slower than a laptop).
# cpu=4 because the colour path smooths the page on the CPU before the network sees it; on the default fraction
# of a core that step alone took over ten seconds a page.
@app.function(image=image, gpu=["T4", "L4", "A10G"], cpu=4.0, volumes={"/models": models}, max_containers=10, timeout=900, scaledown_window=90)
def clean_page(rel: str, data: bytes, keep_1x: bool = False, ref=None, paper_fix: bool = True) -> dict:
    import argparse
    import io

    import cv2
    import numpy as np
    from PIL import Image

    sys.path.insert(0, "/root/tools")
    import scanclean as sc

    ap = argparse.ArgumentParser()
    sc.add_options(ap)
    o = ap.parse_args([])
    o.tile = 384                                        # a 24 GB card takes bigger tiles than a laptop: fewer seams, faster
    o.paper_fix = paper_fix                             # False = the method without the paper fix, for remaking an earlier version to compare
    rgb = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
    c = sc.classify(rgb, ref)
    kind = c["kind"]
    out, info = sc.clean_colour(rgb, o, ref, c["background_is_print"], c["flat_tint"]) if kind == "colour" else sc.clean_bw(rgb, o)
    mode = "RGB" if kind == "colour" else "L"

    def png(a, optimize):
        b = io.BytesIO()
        Image.fromarray(a, mode).save(b, format="PNG", optimize=optimize)
        return b.getvalue()

    res = {"file": rel, "kind": kind, **c, **info, "png2x": png(out, True)}
    if keep_1x:                                         # the scan-size set: off unless asked for (it is a quarter of the disk)
        res["png1x"] = png(cv2.resize(out, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA), True)
    return res


def _dump(obj, path: str) -> None:
    tmp = f"{path}.{os.getpid()}.part"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=1)
    os.replace(tmp, path)


@app.local_entrypoint()
def main(in_dir: str, out_dir: str = "", limit: int = 0, min_volume: int = 0, keep_1x: bool = False, old_method: bool = False, refs_file: str = ""):
    in_dir = os.path.abspath(os.path.expanduser(in_dir))
    out_dir = os.path.abspath(os.path.expanduser(out_dir)) if out_dir else in_dir.rstrip("/") + "_cleaned"
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for dp, _, fs in os.walk(in_dir):
        for f in fs:
            if f.lower().endswith(EXTS) and not f.startswith("."):
                files.append(os.path.join(dp, f))
    files.sort()
    log_path = os.path.join(out_dir, "scanclean.log.json")
    log = json.load(open(log_path)) if os.path.exists(log_path) else []
    todo = []
    skipped = 0
    for p in files:
        rel = os.path.relpath(p, in_dir)
        top = rel.split(os.sep)[0]
        if min_volume and top.isdigit() and int(top) < min_volume:      # folders named by volume number: skip the early ones
            skipped += 1
            continue
        if not os.path.exists(os.path.join(out_dir, "2x", os.path.splitext(rel)[0] + ".png")):
            todo.append((p, rel))
    # a limited run, or one that leaves the early volumes out, leaves pages undone: it must not mark the folder complete
    cut = (bool(limit) and len(todo) > limit) or skipped > 0
    n_todo = len(todo)
    if limit:
        todo = todo[:limit]
    print(f"{len(files)} page(s) in {in_dir}; {len(files) - n_todo - skipped} already done"
          + (f"; {skipped} left out by --min-volume" if skipped else "") + f"; sending {len(todo)}", flush=True)

    # each folder's normal paper colour, worked out locally by the cleaner itself (this script's Python may have no
    # image libraries): a page far more tinted than its volume's paper has a printed background, not a cast
    import subprocess
    py = os.environ.get("SCANCLEAN_PY") or sys.executable
    refs = {}
    if refs_file:                                       # a test folder of picked pages cannot measure its volumes' paper: take it from the real ones
        try:
            with open(os.path.expanduser(refs_file)) as fh:
                refs = json.load(fh)
            assert isinstance(refs, dict)
        except Exception as e:  # noqa: BLE001
            # asked for and unreadable: stop. Going on without it bleaches every page with a printed background.
            raise SystemExit(f"--refs-file {refs_file}: {type(e).__name__}: {e} (nothing was sent)")
    else:
        try:
            r = subprocess.run([py, os.path.join(HERE, "scanclean.py"), "paperref", in_dir], capture_output=True, text=True, timeout=600)
            refs = json.loads(r.stdout.strip().splitlines()[-1])
        except Exception as e:  # noqa: BLE001
            print(f"  no paper references ({e!r}): pages are judged one at a time", flush=True)

    def args():
        for p, rel in todo:
            with open(p, "rb") as fh:
                yield rel, fh.read(), keep_1x, refs.get(os.path.dirname(rel) or "."), not old_method

    t0 = time.time()
    n = failed = 0
    for res in clean_page.starmap(args(), order_outputs=False, return_exceptions=True):
        if isinstance(res, Exception):
            failed += 1
            print(f"  FAILED: {res!r}"[:300], flush=True)
            continue
        rel = res["file"]
        stem = os.path.splitext(rel)[0] + ".png"
        for size in ("2x", "1x"):
            if "png" + size not in res:
                continue
            dst = os.path.join(out_dir, size, stem)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = f"{dst}.{os.getpid()}.part"            # a page counts as done when its file exists: never leave half of one
            with open(tmp, "wb") as fh:
                fh.write(res.pop("png" + size))
            os.replace(tmp, dst)
        log = [r for r in log if r["file"] != rel] + [res]
        n += 1
        if n % 50 == 0 or n == len(todo):
            _dump(log, log_path)
            dt = time.time() - t0
            print(f"  {n}/{len(todo)}  {dt / 60:.1f} min  ({dt / n:.2f} s a page overall)", flush=True)
    _dump(log, log_path)
    lost = [f"{r['file']} ({r['tone_blocks_lost']} of {r['toned_blocks']})" for r in log if r.get("tone_blocks_lost", 0) >= 12]
    kinds = {}
    for r in log:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print(f"done: {n} page(s) written, {failed} failed, in {(time.time() - t0) / 60:.1f} min -> {out_dir}  ({', '.join(f'{v} {k}' for k, v in sorted(kinds.items()))})")
    if lost:
        print("LOOK AT THESE, a toned area may have come out white: " + ", ".join(lost[:30]))
    flipped = [r["file"] for r in log if r.get("blocks_dark_to_light", 0) + r.get("blocks_light_to_dark", 0) >= 12]
    if flipped:
        print("LOOK AT THESE, a dark area came out light or a light one dark: " + ", ".join(flipped[:30]))
    if not failed and n == len(todo) and not cut:
        with open(os.path.join(out_dir, "run.done"), "w") as fh:
            fh.write(str(int(time.time())))
