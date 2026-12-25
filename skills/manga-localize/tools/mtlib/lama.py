"""Art restoration under erased lettering with LaMa (the network: Apache-2.0, Samsung AI; the weights used here
are third-party releases, listed with their sources in THIRD_PARTY.md).

LaMa is an inpainting network that continues line structure across a hole:
speed lines, hatching, screentone, hair. It is what a human cleaner would
reach for, and it is far better at this than a general image-editing model,
which redraws the area instead of continuing it.

The model is a single TorchScript file, downloaded once to
~/.cache/manga-localize/ (another folder: MT_CACHE; one model file: MT_LAMA_MODEL=/path/to/model.pt).
Only pixels under the mask are replaced; everything else stays byte-identical.
"""
from __future__ import annotations

import glob
import os
import urllib.error
import urllib.request

import cv2
import numpy as np

from .common import dilate, die, load_mask, load_rgb, parse_box, save_rgb

MODELS = {
    # general model, Apache-2.0
    "big-lama": "https://github.com/enesmsahin/simple-lama-inpainting/releases/download/v0.1.0/big-lama.pt",
    # the same architecture fine-tuned on manga/anime line art; distributed by the IOPaint project
    "manga-lama": "https://github.com/Sanster/models/releases/download/AnimeMangaInpainting/anime-manga-big-lama.pt",
}
# SHA-256 of each file as first downloaded from the address above. A download that does not match is refused: a
# TorchScript file is code, and it is loaded with torch.jit.load.
SHA256 = {
    "big-lama": "7ba7aa7ac37a4d41fdbbeba3a2af7ead18058552997e3a3cd1a3b2210c9e6b4c",
    "manga-lama": "479d3afdcb7ed2fd944ed4ebcc39ca45b33491f0f2e43eb1000bd623cfb41823",
}
CACHE = os.path.expanduser(os.environ.get("MT_CACHE") or "~/.cache/manga-localize")
_LOADED: dict = {}


def fetch(url: str, path: str, sha256: str | None = None) -> None:
    """Download `url` to `path`: into a temporary name no other process shares, checked against `sha256` when one
    is known, and only then moved into place, so a half-written or altered file is never loaded."""
    import hashlib
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.part"
    try:
        urllib.request.urlretrieve(url, tmp)
        if sha256:
            h = hashlib.sha256()
            with open(tmp, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != sha256:
                die(f"the file downloaded from {url} is not the one this tool was written against "
                    f"(sha256 {h.hexdigest()[:16]}..., expected {sha256[:16]}...). It was not installed. "
                    "If you trust another copy, point MT_LAMA_MODEL at it.")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def model_path(name: str) -> str:
    override = os.environ.get("MT_LAMA_MODEL")
    if override:
        return override
    if name not in MODELS:
        die(f"unknown inpainting model {name!r}; choose from {sorted(MODELS)}")
    path = os.path.join(CACHE, f"{name}.pt")
    if not os.path.exists(path):
        print(f"downloading {name} (about 200 MB, once) -> {path}")
        fetch(MODELS[name], path, SHA256.get(name))
    return path


def _devices() -> list:
    """Where the network can run here, best first. An NVIDIA or Apple GPU does a crop in a second or two; the processor takes ten
    times as long. MT_LAMA_DEVICE names one of cuda, mps, cpu and leaves out the rest (the processor always stays, last)."""
    import torch
    have = ["cuda"] if torch.cuda.is_available() else ["mps"] if torch.backends.mps.is_available() else []
    want = os.environ.get("MT_LAMA_DEVICE", "").lower()
    return [d for d in have if not want or d == want] + ["cpu"]


def unreadable() -> str:
    """Why the torch installed here cannot read the model, or "". The model is a TorchScript file; torch 2.16 took out what reads it."""
    import torch
    return "" if hasattr(torch.jit, "load") else f'torch {torch.__version__} can no longer read the model (torch.jit.load is gone since 2.16): pip install "torch<2.16"'


def _load(name: str, dev: str):
    import torch
    if why := unreadable():
        die(why)
    if (name, dev) not in _LOADED:
        _LOADED.clear()                                  # one copy of the network in memory
        model = torch.jit.load(model_path(name), map_location=dev)
        model.eval()
        _LOADED[name, dev] = model
    return _LOADED[name, dev]


def _run(model, it, mt, dev: str):
    """The network's answer for one crop. On a processor its last layer (a 7 x 7 kernel over 64 channels at full size) is worked out
    in strips: in one piece PyTorch unfolds all of it first, 12 GB for each megapixel of the crop. The numbers are the same."""
    import torch
    if dev != "cpu":
        return model(it, mt)
    try:
        blocks = [b for _, b in model.model.generator.model.named_children()]
        last = blocks[-2]
        assert last.original_name == "Conv2d" and last.weight.shape[-1] == 7 and blocks[-3].original_name == "ReflectionPad2d"
        hole = torch.where(mt > 0.5, 1.0, mt)
        x = (torch.cat([it * (1 - hole), hole], 1),)
        for b in blocks[:-2]:
            x = torch.relu(x[0]) if b.original_name == "ReLU" else b(*x)      # one ReLU is shared: only its first place in the file can be called
            x = x if isinstance(x, tuple) else (x,)
        x, rows = x[0], x[0].shape[2] - 6
        y = torch.cat([last(x[:, :, a:min(rows, a + 64) + 6]) for a in range(0, rows, 64)], 2)
        return hole * blocks[-1](y) + (1 - hole) * it
    except (AttributeError, AssertionError, RuntimeError, IndexError):      # a network built another way: run whole
        return model(it, mt)


LAST_WHERE = "locally"                                 # where the last restore ran: for the line cmd_restore prints


def _areas(mask: np.ndarray, pad: int):
    """The separate areas to restore: (x0, y0, x1, y1, mask-in-box) for each group of nearby masked pixels."""
    H, W = mask.shape
    n, labels, stats, _ = cv2.connectedComponentsWithStats(dilate(mask, pad // 3).astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
        m = mask[y0:y1, x0:x1] & (labels[y0:y1, x0:x1] == i)
        if m.any():
            out.append((x0, y0, x1, y1, m))
    return out


def _shrink(sub: np.ndarray, m: np.ndarray, cap: float):
    """A crop larger than `cap` pixels is worked on at reduced size (the network's memory and time grow with the
    pixels it is shown: one restore over most of a large page can take tens of GB on a CPU). Returns (crop, mask, scale)."""
    sc = min(1.0, (cap / float(sub.shape[0] * sub.shape[1])) ** 0.5)
    if sc >= 1.0:
        return sub, m, 1.0
    sw, sh = max(16, int(round(sub.shape[1] * sc))), max(16, int(round(sub.shape[0] * sc)))
    return (cv2.resize(sub, (sw, sh), interpolation=cv2.INTER_AREA),
            dilate(cv2.resize(m.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0, 1.0), sc)


def _place(out: np.ndarray, box, m: np.ndarray, res: np.ndarray, sc: float) -> None:
    """Put the network's fill into the page under the mask only, bringing a reduced-size fill back up first."""
    x0, y0, x1, y1 = box
    sub = out[y0:y1, x0:x1]
    if sc < 1.0:
        res = cv2.resize(res, (sub.shape[1], sub.shape[0]), interpolation=cv2.INTER_CUBIC).astype(np.float32)
        if float(np.abs(sub[..., 0].astype(np.int16) - sub[..., 2].astype(np.int16)).mean()) < 4:
            # a levelled black-and-white page: ink is black, paper white, edges sharp; a resized fill is soft,
            # so its mid-greys go back toward black and white (colour pages are left as they come)
            # (the curve is stretched so that white stays 255: left at 252, an erased effect showed as a pale grey ghost)
            g = res.mean(2, keepdims=True) / 255.0
            low = 1.0 / (1.0 + np.exp(4.5))
            res = res * (((1.0 / (1.0 + np.exp(-(g - 0.5) * 9.0)) - low) / (1.0 - 2.0 * low)) / np.maximum(g, 1e-3))
        res = res.clip(0, 255).round().astype(np.uint8)
    # soft seam just inside the mask; nothing outside the mask changes
    a = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 0.8)
    a = np.where(m, np.maximum(a, 0.85), 0.0)[..., None]
    out[y0:y1, x0:x1] = (sub * (1 - a) + res * a).round().clip(0, 255).astype(np.uint8)


# ------------------------------------------------------------------------------------------------ where it runs
#
# The network needs a few GB of memory per crop on a CPU and about a second on any GPU, so where it runs is a
# deployment choice, not the page agent's:
#
#   MT_RESTORE_BACKEND   comma-separated, tried in order; the default is "local"
#       local   this machine (CUDA when there is one, otherwise the CPU; MT_LAMA_SLOTS at a time, default 1)
#       http    a restore worker you run anywhere that has a GPU: tools/restore_server.py on your own box, a
#               rented GPU (RunPod, Lambda, Vast, any VM) or behind a tunnel. MT_RESTORE_URL=http://host:port
#               (several, comma-separated, are tried in turn); MT_RESTORE_TOKEN if the worker asks for one.
#       modal   the same network as a Modal app (tools/lama_modal.py, `modal deploy` it once). MT_MODAL_PROFILE
#               names the Modal profile if it is not the active one; MT_MODAL_CAP_USD, if set, keeps the
#               account's month under that figure.
#   A remote backend that fails is set aside for ten minutes and the next one in the list is used, so
#   "http,local" or "modal,local" degrade to this machine and "http" alone never touches it.
#
# A RUN PINS ITS BACKEND. A file named mt-restore.json in the page folder or any folder above it, e.g.
#   {"backend": "modal", "local_max_px": 600000, "local_slots": 1}
# overrides the environment. It exists because a page agent, told that "everything stays in the group folder",
# will unset the variable and restore on the machine it shares with every other agent, which can run that machine
# out of memory. What leaves the machine is then the decision of the person who started the run, written down
# once. When the file and MT_RESTORE_BACKEND disagree, the file wins and a line says so.

POLICY_FILE = ""                                       # the mt-restore.json last found, for messages


def _policy() -> dict:
    import json
    global POLICY_FILE
    d = os.getcwd()
    for _ in range(8):
        f = os.path.join(d, "mt-restore.json")
        if os.path.isfile(f):
            POLICY_FILE = f
            try:
                with open(f) as fh:
                    got = json.load(fh)
                if isinstance(got, dict):
                    return got
            except Exception:  # noqa: BLE001
                pass
            # a run's file that cannot be read must not quietly hand the choice back to the environment
            die(f"{f} is not a JSON object such as {{\"backend\": \"local\"}}: fix or remove it")
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return {}


def _names(spec) -> list:
    return [x.strip().lower() for x in str(spec).split(",") if x.strip()]


def _backends() -> list:
    pol = _policy()
    env = os.environ.get("MT_RESTORE_BACKEND") or ""
    spec = pol.get("backend") or env
    if pol.get("backend") and env and _names(env) != _names(pol["backend"]):
        print(f"(restore backend {pol['backend']!r} from {POLICY_FILE} is used, not MT_RESTORE_BACKEND={env!r})")
    names = _names(spec or "local")
    bad = [x for x in names if x not in ("local", "http", "modal")]
    if bad:
        die(f"unknown restore backend {bad[0]!r}: use local, http or modal")
    return names


def _in_run() -> bool:
    """Is the backend pinned by a run's mt-restore.json?"""
    return bool(_policy())


HEALTH = os.path.join(CACHE, "restore-health.json")


def _down() -> dict:
    import json
    try:
        with open(HEALTH) as fh:
            return {k: float(v) for k, v in json.load(fh).items()}
    except Exception:  # noqa: BLE001
        return {}


def _mark_down(key: str, seconds: int = 600) -> None:
    """A remote that failed is set aside for ten minutes in a small file every worker reads, so the others stop
    trying it at once; after that one call tries it again, so one that has been fixed comes back by itself."""
    import json
    import time as _time
    try:
        h = _down(); h[key] = _time.time() + seconds
        os.makedirs(CACHE, exist_ok=True)
        tmp = f"{HEALTH}.{os.getpid()}.tmp"
        with open(tmp, "w") as fh:
            json.dump(h, fh)
        os.replace(tmp, HEALTH)
    except Exception:  # noqa: BLE001
        pass


def _is_up(key: str) -> bool:
    import time as _time
    return _down().get(key, 0) <= _time.time()


MODAL_MAX_RATE = 9.0      # $/h with every container of tools/lama_modal.py busy: the most an unbilled hour is assumed to cost
MODAL_REFRESH_S = 600


def modal_budget_ok(prof: str, py: str) -> bool:
    """May this Modal account take more work this month? Only asked when MT_MODAL_CAP_USD is set. Its month-to-date
    bill (tools/modal_spend.py, read at most every ten minutes by one worker at a time and shared through a file)
    plus what has not been billed yet must stay under the cap less MT_MODAL_KEEP_USD (default 2). Modal bills whole
    hours only, so the unbilled part is the time since the last whole hour (plus 20 minutes of reporting delay) at
    the rate of the last billed hour, never below $1.50/h. With no reading this month, or none in the last two
    hours, the account is not used: an unknown bill is not a safe one."""
    import json
    import subprocess
    import time as _time
    cap = float(os.environ["MT_MODAL_CAP_USD"]); keep = float(os.environ.get("MT_MODAL_KEEP_USD", "2"))
    path = os.path.join(CACHE, "modal-spend.json")
    def _load():
        try:
            with open(path) as fh:
                return json.load(fh)
        except Exception:  # noqa: BLE001
            return {}
    month = _time.strftime("%Y-%m", _time.gmtime())
    rec = _load().get(prof) or {}
    if rec.get("month") != month or _time.time() - rec.get("at", 0) > MODAL_REFRESH_S:
        os.makedirs(CACHE, exist_ok=True)
        lock = os.path.join(CACHE, f"modal-spend.{prof}.lock")
        try:
            if os.path.exists(lock) and _time.time() - os.path.getmtime(lock) > 180:
                os.remove(lock)                          # a reader that died
        except OSError:
            pass
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            fd = None                                   # another worker is reading it: use what is there
        if fd is not None:
            try:
                tool = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modal_spend.py")
                env = dict(os.environ)
                if prof != "default":
                    env["MODAL_PROFILE"] = prof
                r = subprocess.run([py, tool], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL, env=env)
                if r.returncode != 0:
                    tail = [ln for ln in (r.stderr or "").splitlines() if ln.strip()]
                    raise RuntimeError(tail[-1] if tail else f"modal_spend.py exited {r.returncode}")
                got = json.loads(r.stdout.strip().splitlines()[-1])
                rec = {"month": got["month"], "usd": float(got["usd"]), "at": _time.time(),
                       "last_hour_usd": float(got.get("last_hour_usd") or 0)}
                allrec = _load(); allrec[prof] = rec
                tmp = f"{path}.{os.getpid()}.tmp"
                with open(tmp, "w") as fh:
                    json.dump(allrec, fh, indent=1)
                os.replace(tmp, path)
            except Exception as e:  # noqa: BLE001
                print(f"(Modal bill for {prof} could not be read: {type(e).__name__}: {str(e)[:120]})")
            finally:
                os.close(fd)
                try:
                    os.remove(lock)
                except OSError:
                    pass
            rec = _load().get(prof) or {}
    if rec.get("month") != month or _time.time() - rec.get("at", 0) > 7200:
        return False
    now = _time.time()
    unbilled_h = (rec["at"] % 3600 + 1200 + (now - rec["at"])) / 3600.0
    rate = min(MODAL_MAX_RATE, max(1.5, float(rec.get("last_hour_usd") or 0)))
    return rec["usd"] + unbilled_h * rate < cap - keep


def _via_modal(td: str) -> tuple:
    """Run the crops in `td` on the Modal app. -> (where, "") or ("", why). The crops go out through a Python that
    has the Modal client (MT_MODAL_PY, default this one); nothing is kept on Modal, which runs as many at once as
    are asked. The account is the active Modal profile, or the one MT_MODAL_PROFILE names."""
    import subprocess
    import sys
    py = os.environ.get("MT_MODAL_PY") or sys.executable
    client = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lama_modal_client.py")
    if not (os.path.exists(py) and os.path.exists(client)):
        return "", "the Modal client is missing (MT_MODAL_PY, tools/lama_modal_client.py)"
    prof = (os.environ.get("MT_MODAL_PROFILE") or "default").strip()
    if not _is_up("modal:" + prof):
        return "", f"the Modal account ({prof}) failed in the last ten minutes and is set aside"
    if os.environ.get("MT_MODAL_CAP_USD") and not modal_budget_ok(prof, py):
        return "", (f"the Modal account ({prof}) is at its monthly cap (MT_MODAL_CAP_USD), or its bill could not be "
                    "read: an unknown bill is not treated as a safe one")
    for f in glob.glob(os.path.join(td, "out_*.png")):
        os.remove(f)                                    # never mix one attempt's results with another's
    env = dict(os.environ)
    if prof != "default":
        env["MODAL_PROFILE"] = prof
    try:
        r = subprocess.run([py, client, td], capture_output=True, text=True, timeout=150, stdin=subprocess.DEVNULL, env=env)
        tail = [ln for ln in ((r.stderr or "") + "\n" + (r.stdout or "")).splitlines() if ln.strip()]
        why = "" if r.returncode == 0 else (tail[-1][:180] if tail else f"client exited {r.returncode} with no message")
    except subprocess.TimeoutExpired:
        why = "no answer in 150 s"
    if not why:
        return f"on Modal (account {prof})", ""
    _mark_down("modal:" + prof)
    print(f"(Modal account {prof} failed and is set aside for ten minutes: {why[:150]})")
    return "", why


def png_size(data: bytes) -> tuple:
    """(width, height) from a PNG's header, without decoding it; (0, 0) if it is not a PNG."""
    import struct
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return 0, 0
    return struct.unpack(">II", data[16:24])


def _sibling(path: str, kind: str) -> str:
    """crop_007.png -> mask_007.png / out_007.png, in the same folder (only the file's own name is changed)."""
    d, base = os.path.split(path)
    return os.path.join(d, kind + base[len("crop"):])


def _via_http(td: str) -> tuple:
    """Run the crops in `td` on a restore worker (tools/restore_server.py). -> (where, "") or ("", why)."""
    import base64
    import json
    urls = [u.strip().rstrip("/") for u in os.environ.get("MT_RESTORE_URL", "").split(",") if u.strip()]
    if not urls:
        return "", "MT_RESTORE_URL is not set"
    names = sorted(glob.glob(os.path.join(td, "crop_*.png")))
    def _read(f):
        with open(f, "rb") as fh:
            return fh.read()
    sent = [_read(c) for c in names]
    body = json.dumps({"crops": [{"image": base64.b64encode(b).decode(),
                                  "mask": base64.b64encode(_read(_sibling(c, "mask"))).decode()} for c, b in zip(names, sent)]}).encode()
    headers = {"Content-Type": "application/json"}
    if os.environ.get("MT_RESTORE_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["MT_RESTORE_TOKEN"]
    why = ""
    for u in [u for u in urls if _is_up("http:" + u)] or []:
        try:
            req = urllib.request.Request(u + "/inpaint", data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=float(os.environ.get("MT_RESTORE_TIMEOUT", "300"))) as r:
                got = json.loads(r.read())
            res = got.get("results") or []
            if len(res) != len(names):
                raise ValueError(f"{len(res)} results for {len(names)} crops")
            res = [base64.b64decode(b) for b in res]
            for b, s in zip(res, sent):                  # a worker that answers with the wrong size is a broken worker
                if png_size(b) != png_size(s):
                    raise ValueError("a result of %dx%d for a crop of %dx%d" % (png_size(b) + png_size(s)))
            for c, b in zip(names, res):
                with open(_sibling(c, "out"), "wb") as fh:
                    fh.write(b)
            return f"on the restore worker at {u}", ""
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 413):          # the worker is up and said no: setting it aside would hide the cause
                try:
                    said = json.loads(e.read()).get("error", "")
                except Exception:  # noqa: BLE001
                    said = ""
                why = f"{u} refused the request ({e.code}{': ' + said[:120] if said else ''})"
                if e.code in (401, 403):
                    why += "; check MT_RESTORE_TOKEN"
                print(f"(restore worker not used: {why})")
                continue
            why = f"{u}: HTTP {e.code}"
            _mark_down("http:" + u)
            print(f"(restore worker failed and is set aside for ten minutes: {why})")
        except Exception as e:  # noqa: BLE001
            why = f"{u}: {type(e).__name__}: {str(e)[:160]}"
            _mark_down("http:" + u)
            print(f"(restore worker failed and is set aside for ten minutes: {why})")
    return "", why or "every restore worker is set aside"


def _remote(out: np.ndarray, areas, backend: str) -> bool:
    """Restore every area on a remote backend. True if the page in `out` was updated; False, with nothing changed,
    on ANY problem, so the caller goes on to the next backend."""
    import shutil
    import tempfile
    import time as _time
    from PIL import Image
    cap = float(os.environ.get("MT_LAMA_REMOTE_MAX_PX", "1500000"))
    td = tempfile.mkdtemp(prefix="mt-restore-")
    try:
        jobs = []
        for k, (x0, y0, x1, y1, m) in enumerate(areas):
            sub, sm, sc = _shrink(out[y0:y1, x0:x1], m, cap)
            Image.fromarray(sub).save(os.path.join(td, f"crop_{k:03d}.png"))
            Image.fromarray((sm * 255).astype(np.uint8)).save(os.path.join(td, f"mask_{k:03d}.png"))
            jobs.append(((x0, y0, x1, y1), m, sub.shape[:2], sc))
        t0 = _time.time()
        where, why = (_via_modal if backend == "modal" else _via_http)(td)
        if why:
            print(f"({backend} restore not used: {why})")
            return False
        results = []
        for k, (_, _, shape, _) in enumerate(jobs):
            res = np.asarray(Image.open(os.path.join(td, f"out_{k:03d}.png")).convert("RGB"))
            if res.shape[:2] != tuple(shape):
                print(f"({backend} restore returned a {res.shape[1]}x{res.shape[0]} result for a {shape[1]}x{shape[0]} crop: not used)")
                return False
            results.append(res)
        for (box, m, _, sc), res in zip(jobs, results):  # nothing is written to the page until every area has come back whole
            _place(out, box, m, res, sc)
        global LAST_WHERE
        LAST_WHERE = f"{where} ({len(jobs)} area(s), {_time.time() - t0:.0f} s)"
        return True
    except Exception as e:  # noqa: BLE001
        print(f"({backend} restore failed: {type(e).__name__}: {str(e)[:160]})")
        return False
    finally:
        shutil.rmtree(td, ignore_errors=True)


_REMOTE_REAL = _remote
_BACKENDS_REAL = _backends


def lama_inpaint(img: np.ndarray, mask: np.ndarray, name: str = "manga-lama", pad: int = 96) -> np.ndarray:
    """Inpaint `mask` (bool) in `img` (HxWx3 uint8). Works on the mask's bounding
    box plus `pad` px of context, so a small hole on a large page stays fast and
    the network sees the hole at full resolution."""
    global LAST_WHERE
    out = img.copy()
    if not mask.any():
        return out
    if name == "manga-lama":                             # a smooth ground is carried on, not invented: the network leaves a tint and a ghost there
        from . import ground
        out, mask, places = ground.carry_on(out, mask)
        if not mask.any():
            LAST_WHERE = "- no, not with it: all of it is smooth ground, carried on from its rim"
            return out
    areas = _areas(mask, pad)
    # A run's pinned backend holds even if a page agent replaces this module's functions from a wrapper script of
    # its own to keep the restore on the machine: the real ones are used.
    pinned = _in_run()
    order = (_BACKENDS_REAL if pinned else _backends)()
    remote = _REMOTE_REAL if pinned else _remote
    if name != "manga-lama":
        # the remote workers carry the manga model only; another model runs here, and only if this machine is allowed
        if "local" not in order:
            die(f"--model {name} runs only on this machine, and the restore backend chosen here "
                f"({', '.join(order)}) does not allow that. Use the default model or add \"local\" to the backend.")
        order = ["local"]
    for backend in order:
        if backend == "local":
            break
        if remote(out, areas, backend):
            return out
    else:
        die("no restore backend could do the job, and this run does not allow restoring on this machine "
            f"(backends: {', '.join(order)}). Fix the backend or add \"local\" to it.")
    LAST_WHERE = "locally"
    try:
        import torch
    except ImportError:
        die("restoring art on this machine needs PyTorch: pip install torch "
            "(or send restores to a GPU worker or Modal: MT_RESTORE_BACKEND, see docs/compute.md)")
    # A limited number of restores at a time on this machine (MT_LAMA_SLOTS, default 1), however many page agents
    # are running: each call loads a 200 MB network into a fresh process and runs it on the CPU, and many at once
    # exhaust the memory. Workers wait their turn here instead.
    import fcntl
    import time as _time
    os.makedirs(CACHE, exist_ok=True)
    pol = _policy()
    slots = max(1, int(pol.get("local_slots") or os.environ.get("MT_LAMA_SLOTS", "1")))
    lock = None
    t0 = _time.time()
    while lock is None:
        for k in range(slots):
            f = open(os.path.join(CACHE, f"lama.{k}.lock"), "w")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                lock = f
                break
            except OSError:
                f.close()
        if lock is None:
            _time.sleep(0.5)
    try:
        waited = _time.time() - t0
        if waited > 5:
            print(f"(waited {waited:.0f}s for another worker's inpainting to finish)")
        try:
            torch.set_num_threads(max(1, min(4, (os.cpu_count() or 4) // 2)))
        except Exception:  # noqa: BLE001
            pass
        small = float(pol.get("local_max_px") or os.environ.get("MT_LAMA_MAX_PX", "1200000"))     # memory grows with the crop
        done = 0
        for dev in _devices():
            # A GPU has room for more (MT_LAMA_GPU_MAX_PX), but larger is not plainly better: of the areas compared by eye, some hatching came
            # back sharper at 1.2 million pixels and a wide hole over fine hatching came back grey and soft, where 0.6 million kept the strokes.
            cap = small if dev == "cpu" else float(os.environ.get("MT_LAMA_GPU_MAX_PX") or small)
            try:
                model = _load(name, dev)
                for x0, y0, x1, y1, m in areas[done:]:
                    sub, sm, sc = _shrink(out[y0:y1, x0:x1], m, cap)
                    ph, pw = (-sub.shape[0]) % 8, (-sub.shape[1]) % 8
                    sub_p = np.pad(sub, ((0, ph), (0, pw), (0, 0)), mode="symmetric")
                    m_p = np.pad(sm, ((0, ph), (0, pw)), mode="symmetric")
                    it = torch.from_numpy(sub_p.astype(np.float32) / 255.0).permute(2, 0, 1)[None].to(dev)
                    mt = torch.from_numpy(m_p.astype(np.float32))[None, None].to(dev)
                    with torch.inference_mode():
                        res = _run(model, it, mt, dev)[0].permute(1, 2, 0).cpu().numpy()
                    if not np.isfinite(res).all():
                        raise RuntimeError("the result has undefined numbers in it")
                    res = (res * 255.0).clip(0, 255).round().astype(np.uint8)[: sub.shape[0], : sub.shape[1]]
                    _place(out, (x0, y0, x1, y1), m, res, sc)
                    done += 1
                    if dev == "mps":
                        torch.mps.empty_cache()             # the next crop has another shape: what this one kept is no use to it
                LAST_WHERE = "locally" + ("" if dev == "cpu" else f" on the GPU ({dev})")
                break
            except (RuntimeError, NotImplementedError) as e:
                if dev == "cpu":
                    raise
                print(f"(the GPU could not do it, the processor takes over: {type(e).__name__}: {str(e)[:120]})")
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)                # released even when the model fails to load or run
        lock.close()
    return out


BUSY = 0.55      # share of lines in the ground beside the lettering from which the network was seen to leave murk


def cmd_restore(a) -> None:
    """Erase what is under the mask and restore the art behind it."""
    img = load_rgb(a.image)
    m = load_mask(a.mask, img.shape[:2])
    if a.grow:
        m = dilate(m, a.grow)
    if a.box:
        x0, y0, x1, y1 = parse_box(a.box, img.shape)
        lim = np.zeros_like(m)
        lim[y0:y1, x0:x1] = True
        m &= lim
    import cv2 as _cv2
    from .common import warn_blanket
    warn_blanket(_cv2.cvtColor(img, _cv2.COLOR_RGB2GRAY), m,
                 "Restoring it invents everything inside: the art there comes back as a plain patch.")
    # Restoring a plate a second time to tidy what the first pass left is how a clean removal turns into a mess:
    # the network takes the leftover fragments for art and continues them (a hollow effect comes back as dashed
    # outlines and grey ghosts), where the same mask restored ONCE from the source is clean. So: say so when the
    # neighbourhood of this mask has already been restored.
    try:
        srcp = os.path.join(os.path.dirname(os.path.abspath(a.image)), "source.png")
        if not os.path.exists(srcp):
            srcp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(a.image))), "source.png")
        if os.path.exists(srcp) and os.path.abspath(srcp) != os.path.abspath(a.image):
            src = load_rgb(srcp)
            if src.shape == img.shape:
                ring = dilate(m, 30) & ~m
                was = (np.abs(src.astype(np.int16) - img.astype(np.int16)).max(axis=2) > 40) & ring
                if ring.any() and float(was.sum()) / float(ring.sum()) > 0.03:
                    print(f"WARNING: {was.sum() / ring.sum():.0%} of the area round this mask was ALREADY restored: you are patching a plate. "
                          "Leftovers mean the first mask was short. Do not patch: widen the mask (every white body and the whole outline of a hollow effect, "
                          "with a margin) and restore again FROM source.png with the union of all masks, then re-composite the effects with --reuse (free).")
    except Exception:  # noqa: BLE001
        pass
    from . import redraw
    if a.model == "redraw":
        reach = redraw.shadow_reach(img, m)
        if reach:
            m = dilate(m, reach)
            print(f"the lettering has a soft shadow or glow of its own, {reach} px wide: it is drawn again too. Take the page as it comes; if only the strokes are pasted back from it, the shadow stays behind as a dark smudge")
        tag = "redraw-" + os.path.splitext(os.path.basename(a.out))[0]
        pages = redraw.redraw(img, m, a.work, tag, a.behind, a.reuse, a.n)
        for v, out in enumerate(pages):
            path = a.out if len(pages) == 1 else "%s.v%d%s" % (os.path.splitext(a.out)[0], v + 1, os.path.splitext(a.out)[1])
            save_rgb(out, path)
            print(f"-> {path}")
        print("LOOK at it beside the source at 2x: lines should run through where the lettering was, and nothing that was not there should have come in. Look too for the old letters' shapes: now and then a box or a stem of one comes back as dark lines; then take the other picture, or ask again.")
        return
    share, thick = redraw.busy(img, m)
    if share > BUSY and thick > 3:
        print(f"NOTE: the lettering stands on dense line art ({share:.0%} of the ground beside it is lines). This network leaves murk there. Look at the "
              "result at 2x; if lines stop or smear, do not mend it by hand: `restore --model redraw` with the same mask, from the same picture, has the image model carry the drawing on.")
    out = lama_inpaint(img, m, a.model, a.pad)
    save_rgb(out, a.out)
    changed = int((np.abs(out.astype(np.int16) - img.astype(np.int16)).max(axis=2) > 0)[~m].sum())
    print(f"restored {int(m.sum())} px under the mask with {a.model} {LAST_WHERE}; changed outside mask: {changed} -> {a.out}")
