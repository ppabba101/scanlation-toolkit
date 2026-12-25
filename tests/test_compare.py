"""rig/compare.py: two versions of a chapter on one scroll bar."""
import json
import os
import re
import sys

from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "rig"))
import compare


def folder(root, name, pages):
    d = root / name
    d.mkdir()
    for p, size in pages.items():
        Image.new("RGB", size, "white").save(d / p)
    return str(d)


def data(path):
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', path.read_text(encoding="utf-8"), re.S).group(1).replace("<\\/", "</"))


def test_pages_are_matched_by_name_in_reading_order_and_a_missing_one_is_named(tmp_path):
    a = folder(tmp_path, "raw pages", {"2.jpg": (60, 90), "10.jpg": (60, 40), "1.jpg": (60, 90)})
    b = folder(tmp_path, "out", {"1.png": (60, 90), "2.png": (60, 90)})
    out = tmp_path / "c.html"
    compare.build(str(out), [("Korean", a), ("English", b)], title="A </script> title")
    d = data(out)
    assert [p["name"] for p in d["pages"]] == ["1", "2", "10"] and d["pages"][2]["size"] == [60, 40]
    assert d["pages"][0]["src"] == ["raw%20pages/1.jpg", "out/1.png"]
    assert d["pages"][2]["src"][1] == "out/10.png"          # made later: a reload finds it
    assert "A &lt;/script&gt; title" in out.read_text(encoding="utf-8")


def test_embedded_file_stands_alone_and_wide_pictures_are_made_smaller(tmp_path):
    a = folder(tmp_path, "a", {"1.png": (400, 200)})
    b = folder(tmp_path, "b", {"2.png": (50, 50)})
    out = tmp_path / "c.html"
    compare.build(str(out), [("A", a), ("B", b)], embed=True, width=100)
    d = data(out)
    assert d["pages"][0]["src"][0].startswith("data:image/jpeg;base64,") and d["pages"][0]["src"][1] is None
    import base64, io
    assert Image.open(io.BytesIO(base64.b64decode(d["pages"][0]["src"][0].split(",")[1]))).size == (100, 50)
    assert str(tmp_path) not in out.read_text(encoding="utf-8")


def test_the_first_layout_does_not_ask_where_the_reader_is():
    """Rows without a height yet all lie above the screen: asked for the reader's place, the page opened at its end."""
    assert "return r});lay(true)}" in compare.PAGE and "fresh||!rows.length?null:where()" in compare.PAGE


def test_three_versions_can_stand_in_columns(tmp_path):
    three = [(n, folder(tmp_path, n, {"1.png": (60, 90)})) for n in ("raw", "first", "second")]
    out = tmp_path / "c.html"
    compare.build(str(out), three)
    page = out.read_text(encoding="utf-8")
    assert len(data(out)["pages"][0]["src"]) == 3 and 'data-way="all"' in page and "if(!many)$('all').hidden=true" in page
