"""The first command a newcomer types is often run by a Python without the packages: it finds one that has them, or says what to install."""
import os
import subprocess
import sys

TOOLS = os.path.join(os.path.dirname(__file__), "..", "skills", "manga-localize", "tools")
sys.path.insert(0, TOOLS)
import findpython  # noqa: E402

BARE = [sys.executable, "-S", "-c"]                         # -S: no site-packages, as on a computer's own python3
CALL = "import sys; sys.path.insert(0, %r); sys.argv = ['x.py']; import findpython; findpython.candidates = lambda: %r; findpython.need(); print('went on')"


def run(pythons, **env):
    return subprocess.run([*BARE, CALL % (TOOLS, pythons)], capture_output=True, text=True, env={**os.environ, **env})


def test_it_does_nothing_where_the_packages_are():
    findpython.need()


def test_it_says_what_to_install_when_no_python_near_has_them():
    got = run([])
    assert got.returncode != 0 and "pip install -e" in got.stderr and "Traceback" not in got.stderr


def test_it_does_not_start_itself_for_ever():
    got = run([sys.executable], MT_FOUND_PYTHON=sys.executable)
    assert got.returncode != 0 and "pip install -e" in got.stderr


def test_the_same_command_goes_on_with_a_python_that_has_them(tmp_path):
    (tmp_path / "x.py").write_text("import numpy, sys; print('ran with numpy', sys.argv[1:])")
    code = CALL.replace("sys.argv = ['x.py']", "sys.argv = [%r, 'a b']" % str(tmp_path / "x.py")) % (TOOLS, [sys.executable])
    got = subprocess.run([*BARE, code], capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k != "MT_FOUND_PYTHON"})
    assert "ran with numpy ['a b']" in got.stdout and "went on" not in got.stdout, got.stderr
    assert "use that one" in got.stderr
