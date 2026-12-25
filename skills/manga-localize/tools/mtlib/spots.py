"""mt spots OUT.png SPOT… [--scale 2] [--of source.png,final.png] [--mp 1.6]

Several places of several pages on one picture, each shown as source beside result. Run from the group folder.
A SPOT is PAGE (the whole page), PAGE/2 (the page in 2 bands, 3 for 3 …) or PAGE:x0,y0,x1,y1 (one place, page pixels).
  mt spots look.png p012/2 p013/2                       every row of two pages, for the look a reader would take
  mt spots mend.png p012:300,410,620,900 p013:80,60,400,300 --scale 3        the places just mended
What does not fit one picture of --mp megapixels goes on OUT-2.png, OUT-3.png …; each is named with its real scale. A page
has no other files opened or changed. --of work/plate.png,final.png compares other files of the page folder; one name shows one."""
import argparse, os
import cv2, numpy as np
from PIL import Image

GAP, BAR = 10, 26


def cells(spot, names, scale, cap):
    p, _, b = spot.partition(":"); p, _, n = p.partition("/"); ims = []
    for f in names:
        im = cv2.imread(os.path.join(p, f))
        if im is None: raise SystemExit(f"spots: cannot open {os.path.join(p, f)}")
        ims.append(im)
    h, w = ims[0].shape[:2]
    if b: boxes = [[int(float(v)) for v in b.split(",")]]
    else: k = int(n or 1); o = 0.03 * h if k > 1 else 0; boxes = [[0, int(max(0, i * h / k - o)), w, int(min(h, (i + 1) * h / k + o))] for i in range(k)]
    for x0, y0, x1, y1 in boxes:
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1); cw, ch = (x1 - x0) * len(ims) + GAP * (len(ims) - 1), y1 - y0
        k = min(scale, (cap / (cw * ch)) ** .5, 2560 / cw, 2000 / ch); R = []
        for i, im in enumerate(ims):
            c = cv2.resize(im[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
            R += ([np.full((c.shape[0], GAP, 3), (60, 60, 230), np.uint8)] if i else []) + [c]
        t = np.full((BAR, sum(r.shape[1] for r in R), 3), 235, np.uint8); s = f"{os.path.basename(p)} {x0},{y0},{x1},{y1}  x{k:.2f}"
        cv2.putText(t, s, (4, 18), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 0, 0), 1, cv2.LINE_AA); yield s, np.vstack([t, np.hstack(R)])


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); a.add_argument("out"); a.add_argument("spots", nargs="+")
    a.add_argument("--scale", type=float, default=2.0); a.add_argument("--of", default="source.png,final.png"); a.add_argument("--mp", type=float, default=1.6); a = a.parse_args(argv); cap = a.mp * 1e6
    C = [c for s in a.spots for c in cells(s, a.of.split(","), a.scale, cap if len(a.spots) == 1 or ":" not in s else .42 * cap)]; W = max(2300, max(c.shape[1] for _, c in C)); sheets, rows = [], []
    def close():
        if rows:
            w = max(sum(c.shape[1] for _, c in r) + GAP * (len(r) - 1) for r in rows); h = sum(max(c.shape[0] for _, c in r) for r in rows) + GAP * (len(rows) - 1); s = np.full((h, w, 3), 235, np.uint8); y = 0
            for r in rows:
                x = 0
                for _, c in r: s[y:y + c.shape[0], x:x + c.shape[1]] = c; x += c.shape[1] + GAP
                y += max(c.shape[0] for _, c in r) + GAP
            sheets.append((s, [n for r in rows for n, _ in r])); rows.clear()
    area = lambda R: max(sum(c.shape[1] + GAP for _, c in r) for r in R) * sum(max(c.shape[0] for _, c in r) + GAP for r in R)
    for c in C:
        if rows and sum(x.shape[1] + GAP for _, x in rows[-1]) + c[1].shape[1] <= W and area(rows[:-1] + [rows[-1] + [c]]) <= 1.15 * cap: rows[-1].append(c)
        elif rows and area(rows + [[c]]) <= 1.15 * cap: rows.append([c])
        else: close(); rows.append([c])
    close(); b, e = os.path.splitext(a.out)
    for i, (s, n) in enumerate(sheets):
        f = a.out if not i else f"{b}-{i + 1}{e}"; Image.fromarray(s[:, :, ::-1]).quantize(32, dither=Image.Dither.NONE).save(f, optimize=True); print(f"{f}  {s.shape[1]}x{s.shape[0]}, about {s.shape[0] * s.shape[1] // 750} tokens:", " | ".join(n))


if __name__ == "__main__":
    main()
