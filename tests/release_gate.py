#!/usr/bin/env python3
"""Release gate: nothing private, machine-specific or licensed may be in the tree.

Run before every push:  python tests/release_gate.py [-v]
It fails on home-directory paths, e-mail addresses, key-like strings, private network addresses, backup files,
model weights, page images and archives outside examples/ (each of which must be listed by its path in
examples/SOURCES.md), an unfinished licence note ("TO VERIFY") in THIRD_PARTY.md, and on any term listed in
`.private-terms` (one per line, not committed: names, account ids and series titles that belong to whoever is
releasing). Every file that reads as text is searched, whatever its extension.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".jxl", ".psd", ".pdf",
             ".cbz", ".cbr", ".cb7", ".cbt", ".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".xz", ".bz2"}
WEIGHT_EXT = {".pt", ".pth", ".safetensors", ".onnx", ".ckpt", ".bin", ".gguf"}
FONT_EXT = {".ttf", ".otf", ".ttc", ".woff", ".woff2"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", "build", "dist"}
NOT_A_DOMAIN = {"png", "jpg", "jpeg", "json", "py", "md", "txt", "sh", "html", "toml", "pt"}     # final@2x.png is a file name
RULES = [
    ("home directory path", re.compile(r"/(Users|home)/[A-Za-z0-9._-]+")),
    ("e-mail address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*\.([A-Za-z]{2,})\b")),
    ("cloud-drive mount", re.compile(r"CloudStorage|GoogleDrive-|My Drive")),
    ("key-like string", re.compile(
        r"\b(sk-[A-Za-z0-9_-]{16,}|org-[A-Za-z0-9]{16,}|ak-[A-Za-z0-9]{16,}|as-[A-Za-z0-9]{16,}"
        r"|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}"
        r"|hf_[A-Za-z0-9]{24,}|xox[abprs]-[A-Za-z0-9-]{10,})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    # four octets, so a version such as 10.15.7 is not an address
    ("private network address", re.compile(
        r"(?<![\d.])(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
        r"|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})(?!\.?\d)|\.ts\.net\b")),
]
ALLOW = {"tests/release_gate.py"}
FONT_NOTICE = re.compile(r"^(OFL|LICEN[CS]E|README|FONTLOG|AUTHORS|CONTRIBUTORS|COPYRIGHT|DESCRIPTION|METADATA)", re.I)


def files(root=ROOT):
    try:
        out = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True, check=True).stdout
        return [f for f in out.splitlines() if f]
    except Exception:  # not a git checkout: walk, leaving out only what is never released
        found = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            found += [os.path.relpath(os.path.join(d, f), root) for f in fs]
        return found


def listed_paths(root):
    """Every path-like word in examples/SOURCES.md: a file is covered only by its own path, not by a name that
    merely contains its file name."""
    p = os.path.join(root, "examples", "SOURCES.md")
    if not os.path.isfile(p):
        return set()
    with open(p, errors="replace") as fh:
        words = set(re.findall(r"[^\s`|()\[\]<>\"']+", fh.read()))
    return words | {"examples/" + w for w in words}


def scan(root=ROOT, names=None, terms=()):
    """[(file, line, what, hit)] for everything in the tree that must not be released."""
    names = files(root) if names is None else names
    listed = listed_paths(root)
    bad = []
    for f in names:
        f = f.replace(os.sep, "/")
        ext = os.path.splitext(f)[1].lower()
        base = os.path.basename(f)
        if ".bak" in base or base == ".DS_Store" or base.endswith((".pyc", ".orig", ".rej", "~")):
            bad.append((f, 0, "backup or junk file", base))
            continue
        if ext in WEIGHT_EXT:
            bad.append((f, 0, "model weights (they are downloaded, never committed)", base))
            continue
        if ext in IMAGE_EXT:
            if not f.startswith("examples/") or f not in listed:
                bad.append((f, 0, "image or archive not listed by its path in examples/SOURCES.md", base))
            continue
        if ext in FONT_EXT or f in ALLOW:
            continue
        try:
            with open(os.path.join(root, f), "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        if b"\0" in raw[:8192]:                          # not text
            continue
        text = raw.decode("utf-8", "replace")
        font_notice = "/fonts/" in "/" + f and bool(FONT_NOTICE.match(base))
        for n, line in enumerate(text.splitlines(), 1):
            for what, rx in RULES:
                for m in rx.finditer(line):
                    if what == "e-mail address" and (font_notice or m.group(1).lower() in NOT_A_DOMAIN):
                        continue                         # a type designer's address in a font's own licence file; a file name
                    bad.append((f, n, what, m.group(0)))
            low = line.lower()
            for t in terms:
                if t in low:
                    bad.append((f, n, "private term", t))
            if f == "THIRD_PARTY.md" and "TO VERIFY" in line:
                bad.append((f, n, "licence not verified", "TO VERIFY"))
    return bad


def main() -> int:
    terms = []
    pt = os.path.join(ROOT, ".private-terms")
    if os.path.isfile(pt):
        with open(pt) as fh:
            terms = [t.strip().lower() for t in fh if t.strip() and not t.startswith("#")]
    bad = scan(ROOT, None, terms)
    by = {}
    for f, n, what, hit in bad:
        by.setdefault(f, []).append((n, what, hit))
    for f in sorted(by, key=lambda k: -len(by[k])):
        print(f"{f}: {len(by[f])}")
        if "-v" in sys.argv:
            for n, what, hit in by[f][:40]:
                print(f"   {n}: {what}: {hit}")
    print(f"\n{'RELEASE GATE PASSED' if not bad else f'RELEASE GATE FAILED: {len(bad)} finding(s) in {len(by)} file(s)'}"
          + ("" if terms else "  (no .private-terms file: only the generic rules ran)"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
