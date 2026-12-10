"""The tools' own self-tests, run as part of the suite. None of them calls a model."""
import os
import subprocess
import sys

import pytest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")


@pytest.mark.parametrize("cmd", [["selftest_readback.py"], ["selftest_surface.py"], ["pack.py", "selftest"]], ids=["readback", "surface", "pack"])
def test_selftest(cmd):
    r = subprocess.run([sys.executable, os.path.join(TOOLS, cmd[0])] + cmd[1:], capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]
