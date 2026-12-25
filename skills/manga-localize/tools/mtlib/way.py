"""Which way the pages are read, and from which language: MT_DIRECTION=ltr for a comic read from left to right (manhwa), MT_LANGUAGE=Korean.
Without them: right to left, Japanese."""
import os
import re


def ltr() -> bool:
    return os.environ.get("MT_DIRECTION") == "ltr"


def language() -> str:
    return os.environ.get("MT_LANGUAGE") or "Japanese"


KANA = re.compile(r"[\u3041-\u309f\u30a1-\u30fa\u30fc-\u30ff]")
FIELD = "original"


def asks_for_text(prompt: str) -> str:
    """For a prompt whose answer holds the words on the page. The tools keep them under "ja"; asked to fill a field of that name from a Korean page, a reader
    gave them in Japanese translation, on 17 of the first webtoon's 93 pages. So the field is called "original" there, and the prompt says to copy."""
    if language() == "Japanese":
        return prompt
    return prompt.replace('"ja": "<your reading,', f'"{FIELD}": "<the {language()} exactly as it is written there, copied in its own letters and never translated,')


def as_kept(piece: dict) -> dict:
    """The same answer under the name the tools use."""
    if isinstance(piece, dict) and FIELD in piece:
        piece = {**piece, "ja": piece[FIELD]}
        del piece[FIELD]
    return piece


def translated(texts) -> bool:
    """Do these readings hold Japanese though the pages are in another language? (A few signs may; a third of all letters may not.)"""
    if language() == "Japanese":
        return False
    letters = [c for t in texts for c in str(t) if c.isalpha()]
    return len(letters) >= 4 and sum(bool(KANA.match(c)) for c in letters) >= len(letters) * .3


def words(prompt: str) -> str:
    """A prompt written for Japanese pages read right to left, for these."""
    if ltr():
        prompt = prompt.replace("right to left", "left to right")
    return prompt if language() == "Japanese" else re.sub(r"\bJapanese\b", language(), prompt)
