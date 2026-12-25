"""A region that stays exactly as it was set: `"as_set"` in a job.

Every line of a page is fitted with the others in view (one size for the ordinary speech, the two halves of a balloon together, the small words beside
the effects weighed as a set), so mending one line used to shift others that somebody had already looked at. `mt mend` writes the setting of the lines it was
not asked about into the job, and the typesetter puts them back as they were:

    "as_set": {"lines": […], "size": 15.6, "sx": 1.0, "line_h": 17.2, "ink": [x0, y0, x1, y1], "of": "3f9a…"}

"of" is the digest of everything else the region says. Whoever changes the region by hand (words, size, shape, anything) makes the digest wrong, and the
region is fitted afresh, as if "as_set" were not there: it can never hide an edit."""
from __future__ import annotations
import hashlib, json


def sig(raw: dict) -> str:
    """The digest of what a region says, "as_set" and the typesetter's own marks left out."""
    d = {k: v for k, v in raw.items() if k != "as_set" and not str(k).startswith("_")}
    return hashlib.sha1(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def take(regions: list) -> dict:
    """{id: digest} of a job's regions; "as_set" is moved to "_kept" where it still holds and dropped where the region was changed since."""
    digests = {}
    for x in regions:
        digests[str(x.get("id"))] = s = sig(x)
        k = x.pop("as_set", None)
        if not isinstance(k, dict) or k.get("of") != s or not k.get("lines") or not k.get("size") or not k.get("ink"):
            continue
        if x.get("mode") == "gloss":
            b = k["ink"]
            x.update(at=k.get("at") or [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], at_fixed=True, size=k["size"], lines=list(k["lines"]))
        elif x.get("quad") is None:
            x["_kept"] = k
    return digests


def fit(k: dict, r: dict, fpath: str) -> dict:
    """The stored setting in the form the fitter gives (page pixels). The place is put right by the ink itself when it is drawn: `at`."""
    from .typeface import font_at
    size, line_h, sx = float(k["size"]), float(k.get("line_h") or 1.12 * float(k["size"])), float(k.get("sx") or 1.0)
    box = font_at(fpath, 200).getbbox("H", anchor="ls")
    cap = (box[3] - box[1]) / 200.0 * size
    b = k["ink"]
    block = cap + (len(k["lines"]) - 1) * line_h
    return {"lines": list(k["lines"]), "size": size, "cap_h": cap, "line_h": line_h, "cx": (b[0] + b[2]) / 2, "top": (b[1] + b[3]) / 2 - block / 2,
            "block_w": b[2] - b[0], "block_h": block, "slack": 0.0, "off": 0.0, "sx": sx}


def at(k: dict, ink: tuple, S: float) -> tuple[int, int]:
    """Where the drawn layer goes (its top left corner on the output) so that its ink stands where it stood."""
    b = k["ink"]
    if S == 1.0 and abs((ink[2] - ink[0]) - (b[2] - b[0])) <= 1 and abs((ink[3] - ink[1]) - (b[3] - b[1])) <= 1:
        return round(b[0] - ink[0]), round(b[1] - ink[1])
    return round((b[0] + b[2]) / 2 * S - (ink[0] + ink[2]) / 2), round((b[1] + b[3]) / 2 * S - (ink[1] + ink[3]) / 2)
