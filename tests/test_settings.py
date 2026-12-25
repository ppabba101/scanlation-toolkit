"""Settings from a `.env`, and what `mt doctor` tells somebody who has a Claude Code login and nothing else. No model."""
import os
import subprocess
import sys

MT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "manga-localize", "tools")


def python(code, cwd, **env):
    keep = {k: os.environ[k] for k in ("HOME", "PATH") if k in os.environ}
    return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {MT!r})\n" + code], cwd=cwd, env={**keep, **env}, capture_output=True, text=True)


def test_the_reader_named_in_a_dotenv_is_the_one_the_commands_use(tmp_path):
    (tmp_path / ".env").write_text("MT_READ_MODEL=claude:some-model:low\nMT_IMAGE_API_KEY=k\n")
    (tmp_path / "page").mkdir()
    show = "import os\nfrom mtlib import model\nmodel.settings()\nprint(os.environ['MT_READ_MODEL'], os.environ.get('MT_IMAGE_API_KEY'))"
    assert python(show, tmp_path / "page").stdout.split() == ["claude:some-model:low", "None"]
    assert python(show, tmp_path / "page", MT_READ_MODEL="mine").stdout.split()[0] == "mine", "the environment stands above the file"


def test_doctor_shows_the_reader_a_picture_only_when_asked(tmp_path):
    """A gateway listed a model that could not be used, and the set-up was called ready."""
    code = ("import types\nfrom mtlib import chat, doctor, model\nmodel.endpoint = lambda: (_ for _ in ()).throw(SystemExit(1))\n"
            "def ask(m, p, jpeg, *_, **k):\n    print('ASKED', jpeg[:2] == b'\\xff\\xd8')\n    return ANSWER, None\n"
            "chat.ask, chat.text_of = ask, lambda r: r\n"
            "try:\n    doctor.cmd_doctor(types.SimpleNamespace(image_model='i', read_model='r', try_it=TRY))\nexcept SystemExit as e:\n    print(e)\n")
    run = lambda answer, go: python(code.replace("ANSWER", repr(answer)).replace("TRY", str(go)), tmp_path, MT_READ_MODEL="gpt").stdout
    good, bad = run("Paper Lane\n7:34 PM", True), run("I cannot see a picture.", True)
    assert "ASKED True" in good and "ok   gpt reads a picture" in good, good
    assert "MISSING gpt reads a picture: it answered, but not with what the picture says" in bad, bad
    assert "ASKED" not in run("", False)


def test_doctor_does_not_ask_an_endpoint_for_a_reader_that_needs_none(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "claude").write_text("#!/bin/sh\n")
    (tmp_path / "bin" / "claude").chmod(0o755)
    code = ("import types\nfrom mtlib import doctor, model\nmodel.endpoint = lambda: (_ for _ in ()).throw(SystemExit(1))\n"
            "try:\n    doctor.cmd_doctor(types.SimpleNamespace(image_model='i', read_model='r'))\nexcept SystemExit:\n    pass\n")
    out = python(code, tmp_path, MT_READ_MODEL="claude:m:low", PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}").stdout
    assert "ok   reader claude:m:low" in out and "needed to redraw sound effects (docs" in out, out
    assert "MT_READ_MODEL=claude:MODEL:EFFORT" in python(code, tmp_path, MT_READ_MODEL="gpt").stdout
