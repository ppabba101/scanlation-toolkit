"""A computer's default python3 seldom has numpy, and the first thing a newcomer sees should not be a traceback.
`need()` stands before a tool's other imports: with the packages there it does nothing; with a virtual environment near this
toolkit that has them, it starts the same command again with that Python; otherwise it says in two lines what to install."""
import importlib.util
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
NEEDED = ("numpy", "cv2", "PIL")


def candidates(root: str = ROOT) -> list:
    """Pythons of the virtual environments in the toolkit's folder and those above it, nearest first."""
    out, here = [], root
    while True:
        out += [p for env in (".venv", "venv") for p in (os.path.join(here, env, "bin", "python"), os.path.join(here, env, "Scripts", "python.exe")) if os.path.exists(p)]
        up = os.path.dirname(here)
        if up == here:
            return out
        here = up


def has(python: str, names=NEEDED) -> bool:
    code = "import importlib.util as u, sys; sys.exit(any(u.find_spec(n) is None for n in %r))" % (tuple(names),)
    try:
        return subprocess.run([python, "-c", code], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def need(names=NEEDED) -> None:
    if all(importlib.util.find_spec(n) for n in names):
        return
    if not os.environ.get("MT_FOUND_PYTHON"):
        for p in candidates():
            if has(p, names):
                print(f"(this Python has no {'/'.join(n for n in names if not importlib.util.find_spec(n))}; going on with {p}, use that one)", file=sys.stderr)
                sys.exit(subprocess.run([p, *sys.argv], env={**os.environ, "MT_FOUND_PYTHON": p}).returncode)
    sys.exit(f"{sys.executable} lacks the packages these tools need. In {ROOT}:\n"
             "  python3 -m venv .venv && .venv/bin/pip install -e \".[restore]\"\nand then run the tools with .venv/bin/python (Python 3.11 or newer).")
