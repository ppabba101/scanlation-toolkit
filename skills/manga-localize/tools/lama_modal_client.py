"""Send the crops in a folder to the deployed Modal restore app and write the results beside them.

  <python with modal installed> lama_modal_client.py FOLDER

FOLDER holds crop_000.png + mask_000.png, crop_001.png + mask_001.png, ...; this writes out_000.png, ... and
exits 0 only if every result came back at its crop's size. Run as a separate process because the page tools'
own Python need not have the Modal client; any failure here means the caller goes on to its next restore backend."""
import glob
import os
import struct
import sys

import modal


def png_size(data):
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return 0, 0
    return struct.unpack(">II", data[16:24])


def sibling(path, kind):
    d, base = os.path.split(path)                       # only the file's own name changes, never its folder's
    return os.path.join(d, kind + base[len("crop"):])


folder = sys.argv[1]
crops = []
names = sorted(glob.glob(os.path.join(glob.escape(folder), "crop_*.png")))
for c in names:
    with open(c, "rb") as a, open(sibling(c, "mask"), "rb") as b:
        crops.append((a.read(), b.read()))
if not crops:
    sys.exit("no crops in " + folder)
res = modal.Cls.from_name("manga-restore", "Restorer")().inpaint.remote(crops)
if len(res) != len(crops):
    sys.exit(f"{len(res)} results for {len(crops)} crops")
for (rgb, _), r in zip(crops, res):
    if png_size(r) != png_size(rgb):
        sys.exit("a result of %dx%d came back for a crop of %dx%d" % (png_size(r) + png_size(rgb)))
for c, r in zip(names, res):
    with open(sibling(c, "out"), "wb") as fh:
        fh.write(r)
print(f"{len(res)} crop(s) restored on Modal")
