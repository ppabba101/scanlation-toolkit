"""A webtoon's printed speech has faces of its own in the box, and a face that came with the computer is named."""
import os

from test_typeset import job, letter_here, letter

FACES = {"sign": "BarlowSemiCondensed-SemiBold.ttf", "system": "SairaSemiCondensed-SemiBold.ttf"}


def test_plain_printed_type_is_bundled():
    for role, name in FACES.items():
        got = letter.find_font(role, {}, ".")
        assert os.path.basename(got) == name and got.startswith(letter.SKILL_FONTS)


def test_speech_can_be_mapped_to_the_plain_face_and_stays_speech():
    """The checks know speech by its role, so a webtoon gives "dialogue" another face instead of using another role."""
    got = letter.find_font("dialogue", {"dialogue": "BarlowSemiCondensed-Medium.ttf"}, ".")
    assert os.path.basename(got) == "BarlowSemiCondensed-Medium.ttf" and got.startswith(letter.SKILL_FONTS)


def test_a_system_face_is_named_and_a_bundled_one_is_not(tmp_path, monkeypatch, capsys):
    region = {"id": "b1", "text": "Let me help.", "shape": {"box": [20, 20, 380, 280]}, "font": "BarlowSemiCondensed-Medium.ttf"}
    job(tmp_path, [region])
    letter_here(tmp_path)
    assert "came with this computer" not in capsys.readouterr().out
    monkeypatch.setattr(letter, "STOCK_DIRS", (letter.SKILL_FONTS,))
    letter_here(tmp_path)
    assert "NOTE: BarlowSemiCondensed-Medium.ttf came with this computer's system" in capsys.readouterr().out
