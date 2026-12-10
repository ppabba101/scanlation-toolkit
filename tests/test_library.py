"""The runner's library: where archives go, what they tell a reader app, the record inside, and moving a flat library.
Driven by the runner's stand-in agent on drawn pages. No model, no paid call."""
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "rig"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "skills", "manga-localize", "tools"))
import library  # noqa: E402
import pack  # noqa: E402
import review  # noqa: E402
import run as rig  # noqa: E402
from test_runner import make_run  # noqa: E402


def packing_run(tmp_path, chapters=(("ch1", 3), ("ch2", 2)), **pack_settings):
    """A run with [pack] on. Settings are given as TOML values, e.g. series='"My Series"'."""
    root = make_run(tmp_path, chapters=chapters)
    head, rest = (root / "run.toml").read_text().split("[pack]\n")
    mine, tail = rest.split("\n[", 1)                                # the [pack] section alone: [series] has a `notes` too
    lines = [x for x in mine.splitlines() if x.split(" =")[0] not in ("preset", *pack_settings)]
    lines += ['preset = "lossless"'] + [f"{k} = {v}" for k, v in pack_settings.items()]
    (root / "run.toml").write_text(head + "[pack]\n" + "\n".join(lines) + "\n\n[" + tail)
    return root


def member(archive, name):
    with zipfile.ZipFile(archive) as z:
        return z.read(name)


def lib(root):
    return sorted(os.path.relpath(os.path.join(d, f), root / "library") for d, _, fs in os.walk(root / "library") for f in fs)


def cli(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "rig", "library.py")] + [str(a) for a in args], capture_output=True, text=True)


def test_with_no_series_title_the_library_is_flat_and_the_archive_says_what_made_it(tmp_path):
    root = packing_run(tmp_path)
    rig.Run(str(root)).run()
    assert lib(root) == ["ch1.cbz", "ch2.cbz"]
    ci = member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()
    for line in ("<Manga>YesAndRightToLeft</Manga>", "<Translator>machine translation (not reviewed by a person)</Translator>",
                 "<LanguageISO>en</LanguageISO>", "<Tags>machine translated</Tags>", "<Title>The First Step</Title>", "<PageCount>3</PageCount>"):
        assert line in ci, line
    assert "a person had approved 0 of 3 pages" in ci and "<Year>" in ci
    for tag in ("Series", "Summary", "Count", "Web"):                # never set in this run: left out, not guessed
        assert f"<{tag}>" not in ci, tag
    with zipfile.ZipFile(root / "library" / "ch1.cbz") as z:
        for n in z.namelist():
            if n.endswith(".webp"):
                assert pack.source_type(Image.open(io.BytesIO(z.read(n)))) == library.SOURCE_TYPE
    assert "checked against the finished pages" in (root / "run.log").read_text()


def test_settings_reach_comicinfo_and_an_empty_setting_leaves_its_tag_out(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),), series='"A Series"', translator='""', tags="[]", language='""', date='""',
                       summary='"Two people talk."', web='"https://example.org/work"', count="40", notes='"Read right to left."')
    rig.Run(str(root)).run()
    ci = member(root / "library" / "A Series" / "ch1.cbz", "ComicInfo.xml").decode()
    for line in ("<Series>A Series</Series>", "<Summary>Two people talk.</Summary>", "<Web>https://example.org/work</Web>", "<Count>40</Count>",
                 "<Notes>Read right to left. Lettered with scanlation-toolkit"):
        assert line in ci, line
    for tag in ("Translator", "Tags", "LanguageISO", "Year"):
        assert f"<{tag}>" not in ci, tag


def test_a_series_title_gives_a_folder_per_series_with_a_cover_and_a_record_in_each_archive(tmp_path):
    root = packing_run(tmp_path, series='"My: Series?"', rights='"drawn for this test"')
    rig.Run(str(root)).run()
    assert lib(root) == ["My Series/ch1.cbz", "My Series/ch2.cbz", "My Series/cover.jpg"]
    with Image.open(root / "library" / "My Series" / "cover.jpg") as im:
        assert im.format == "JPEG" and im.size == (60, 90)
    assert "<Series>My: Series?</Series>" in member(root / "library" / "My Series" / "ch1.cbz", "ComicInfo.xml").decode()
    rec = json.loads(member(root / "library" / "My Series" / "ch2.cbz", "provenance.json"))
    assert rec["rights"] == {"confirmed_by_the_operator": True, "statement": "drawn for this test"}
    assert rec["review"]["pages"] == 2 and rec["review"]["approved_by_a_person"] == 0 and rec["review"]["sample"] is None
    assert [m["kind"] for m in rec["models"]] == ["language-model agent", "inpainting network"] and rec["models"][0]["names"] == ["codex"]
    assert rec["digital_source_type"].endswith("/compositeWithTrainedAlgorithmicMedia") and rec["process"]["mode"] == "full"
    assert [p["file"] for p in rec["pages"]] == ["001.png", "002.png"] and all(len(p["sha256"]) == 64 and p["approved"] is False for p in rec["pages"])
    assert str(tmp_path) not in json.dumps(rec), "no path of this machine goes into the record"
    assert not [f for f in os.listdir(root / "library" / "My Series") if "unverified" in f]


def test_the_record_counts_image_and_reader_calls_from_the_tools_own_log(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),))
    stub = (root / "agent-stub.sh").read_text()
    (root / "agent-stub.sh").write_text(stub + '''echo '{"model": "image-model-x", "size": "1024x1024"}' >> image-calls.jsonl
echo '{"model": "image-model-x"}' >> image-calls.jsonl
echo '{"kind": "readback", "model": "reader-y"}' >> image-calls.jsonl
''')
    rig.Run(str(root)).run()
    models = json.loads(member(root / "library" / "ch1.cbz", "provenance.json"))["models"]
    assert {"kind": "image model", "names": ["image-model-x"], "calls": 2} == {k: models[1][k] for k in ("kind", "names", "calls")}
    assert {"kind": "vision model", "names": ["reader-y"], "calls": 1} == {k: models[2][k] for k in ("kind", "names", "calls")}


def test_a_library_that_already_lies_flat_stays_flat_until_its_owner_moves_it(tmp_path, capsys):
    root = packing_run(tmp_path, chapters=(("ch1", 1), ("ch2", 1), ("ch3", 1)))
    (root / "run.toml").write_text((root / "run.toml").read_text().replace("only = []", 'only = ["ch1"]'))
    rig.Run(str(root)).run()                                          # an earlier run, before a series title was set
    assert lib(root) == ["ch1.cbz"]
    (root / "run.toml").write_text((root / "run.toml").read_text().replace('only = ["ch1"]', 'only = ["ch1", "ch2"]').replace('series = ""', 'series = "My Series"'))
    os.remove(root / "queue.json")
    rig.Run(str(root)).run()
    assert lib(root) == ["ch1.cbz", "ch2.cbz"], "nothing moved, and the new chapter went beside the old one"
    log = (root / "run.log").read_text()
    assert "already holds 1 archive(s) outside a series folder" in log and "library.py migrate" in log and 'layout = "flat"' in log
    assert log.count("already holds") == 1, "said once, not on every pass"
    old = (root / "library" / "ch1.cbz").read_bytes()

    r = cli("migrate", root, "--dry-run")
    assert r.returncode == 0 and "would move library/ch1.cbz -> library/My Series/ch1.cbz" in r.stdout and lib(root) == ["ch1.cbz", "ch2.cbz"]
    r = cli("migrate", root)
    assert r.returncode == 0 and "moved library/ch2.cbz -> library/My Series/ch2.cbz" in r.stdout
    assert lib(root) == ["My Series/ch1.cbz", "My Series/ch2.cbz"]
    assert (root / "library" / "My Series" / "ch1.cbz").read_bytes() == old, "moved, not rewritten"

    (root / "run.toml").write_text((root / "run.toml").read_text().replace('only = ["ch1", "ch2"]', "only = []"))
    os.remove(root / "queue.json")
    rig.Run(str(root)).run()                                          # ch1 and ch2 are done again by the stand-in, ch3 is new
    assert lib(root) == ["My Series/ch1.cbz", "My Series/ch2.cbz", "My Series/ch3.cbz", "My Series/cover.jpg"]
    assert "nothing to move" in cli("migrate", root).stdout


def test_migrate_never_writes_over_an_archive_and_says_what_it_needs(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    r = cli("migrate", root)
    assert r.returncode == 1 and "[pack] series is empty" in r.stderr
    (root / "run.toml").write_text((root / "run.toml").read_text().replace('series = ""', 'series = "S"'))
    os.makedirs(root / "library" / "S")
    (root / "library" / "S" / "ch1.cbz").write_bytes(b"someone's own file")
    r = cli("migrate", root)
    assert r.returncode == 1 and "already has ch1.cbz" in r.stderr and "nothing was moved" in r.stderr
    assert (root / "library" / "S" / "ch1.cbz").read_bytes() == b"someone's own file" and (root / "library" / "ch1.cbz").exists()


def test_layout_flat_keeps_a_titled_series_flat_without_a_notice(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),), series='"My Series"', layout='"flat"')
    rig.Run(str(root)).run()
    assert lib(root) == ["ch1.cbz"] and "already holds" not in (root / "run.log").read_text()
    assert "<Series>My Series</Series>" in member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()


def test_a_setting_that_cannot_be_followed_packs_nothing_and_says_what_to_change(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),), layout='"folders"')
    rig.Run(str(root)).run()
    assert not (root / "library").exists() and 'it must be "series" or "flat"' in (root / "run.log").read_text()
    r = cli("pack", root)
    assert r.returncode == 1 and 'it must be "series" or "flat"' in r.stderr


def test_a_cover_put_there_by_hand_is_left_alone_and_the_setting_names_another(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),), series='"S"')
    os.makedirs(root / "library" / "S")
    (root / "library" / "S" / "cover.jpg").write_bytes(b"a cover put there by hand")
    rig.Run(str(root)).run()
    assert (root / "library" / "S" / "cover.jpg").read_bytes() == b"a cover put there by hand"

    root = packing_run(tmp_path / "b", chapters=(("ch1", 1),), series='"S"', cover='"art/front.png"')
    os.makedirs(root / "art")
    Image.new("RGB", (400, 3200), (10, 120, 200)).save(root / "art" / "front.png")
    rig.Run(str(root)).run()
    with Image.open(root / "library" / "S" / "cover.jpg") as im:
        assert im.size == (200, 1600) and abs(im.getpixel((100, 800))[2] - 200) < 8


def test_the_cover_follows_the_first_chapter_when_it_is_packed_after_a_later_one(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1), ("ch2", 1)), series='"S"')
    Image.new("RGB", (60, 90), (0, 0, 0)).save(root.parent / "pages" / "ch1" / "001.png")           # ch1's first page is black
    (root / "run.toml").write_text((root / "run.toml").read_text().replace("only = []", 'only = ["ch2"]'))
    rig.Run(str(root)).run()
    with Image.open(root / "library" / "S" / "cover.jpg") as im:
        assert im.getpixel((30, 45))[0] > 240, "ch2's white first page, the only chapter there is"
    (root / "run.toml").write_text((root / "run.toml").read_text().replace('only = ["ch2"]', "only = []"))
    os.remove(root / "queue.json")
    rig.Run(str(root)).run()
    with Image.open(root / "library" / "S" / "cover.jpg") as im:
        assert im.getpixel((30, 45))[0] < 15, "now the first page of the first chapter"


def test_an_archive_that_does_not_match_its_pages_never_gets_the_archives_name(tmp_path, monkeypatch):
    root = packing_run(tmp_path, chapters=(("ch1", 1),))
    real = subprocess.run

    def spoiled(cmd, **kw):
        if isinstance(cmd, list) and "verify" in cmd:                # the pages change between packing and checking
            Image.new("RGB", (60, 90), (0, 0, 0)).save(root / "out" / "ch1" / "001.png")
        return real(cmd, **kw)
    monkeypatch.setattr(library.subprocess, "run", spoiled)
    rig.Run(str(root)).run()
    assert not os.path.exists(root / "library" / "ch1.cbz") and os.listdir(root / "library") == []
    log = (root / "run.log").read_text()
    assert "checking the archive against the finished pages failed" in log and "DOES NOT MATCH" in log
    assert not os.path.exists(root / "packed.json"), "it is not recorded as packed, so the next start tries again"


def test_a_chapter_is_packed_again_when_what_its_label_says_about_review_stops_being_true(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 2), ("ch2", 1)))
    rig.Run(str(root)).run()
    before = os.path.getmtime(root / "library" / "ch2.cbz")
    rv = review.Review(str(root))
    rv.approve("ch1/001")
    r = cli("status", root)
    assert 'ch1: ready (its archive says "not reviewed by a person", which is no longer so)' in r.stdout and "[1 of 2 pages approved]" in r.stdout
    assert 'ch2: packed library/ch2.cbz label: "not reviewed by a person"' in r.stdout
    r = cli("pack", root)
    assert r.returncode == 0 and "1 chapter(s) packed" in r.stdout, r.stdout + r.stderr
    ci = member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()
    assert "<Translator>machine translation (some pages approved by a person)</Translator>" in ci and "approved 1 of 2 pages" in ci
    rec = json.loads(member(root / "library" / "ch1.cbz", "provenance.json"))
    assert rec["review"]["approved_by_a_person"] == 1 and [p["approved"] for p in rec["pages"]] == [True, False]
    rv.approve("ch1/002")
    assert cli("pack", root).returncode == 0
    assert "(every page approved by a person)</Translator>" in member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()
    assert "0 chapter(s) packed" in cli("pack", root).stdout, "nothing changed: nothing is packed twice"
    assert os.path.getmtime(root / "library" / "ch2.cbz") == before, "a chapter whose label is still true is left alone"


def test_an_archive_packed_before_labels_were_recorded_is_left_alone_until_forced(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),))
    rig.Run(str(root)).run()
    os.remove(root / "library.json")                                  # as an earlier version of the runner left it
    (root / "library" / "ch1.cbz").write_bytes(b"an older archive")
    assert "0 chapter(s) packed" in cli("pack", root).stdout and (root / "library" / "ch1.cbz").read_bytes() == b"an older archive"
    assert "packed before labels were recorded" in cli("status", root).stdout
    assert "1 chapter(s) packed" in cli("pack", root, "--force").stdout
    assert "<Translator>" in member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()


def test_a_run_whose_own_skill_copy_is_older_is_packed_with_this_repositorys_tools(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),))
    old = tmp_path / "old-skill"
    shutil.copytree(os.path.join(ROOT, "skills", "manga-localize"), old, ignore=shutil.ignore_patterns("__pycache__"))
    os.remove(old / "tools" / "mtlib" / "sampling.py")
    (old / "tools" / "pack.py").write_text("import sys\nsys.exit('an old pack.py')\n")
    cfg = (root / "run.toml").read_text()
    assert cfg.count("[series]\n") == 1
    (root / "run.toml").write_text(cfg.replace("[series]\n", f'[series]\nskill = "{old}"\n'))
    r = rig.Run(str(root))
    assert r.skill == str(old)
    r.run()
    assert lib(root) == ["ch1.cbz"] and "provenance.json" in zipfile.ZipFile(root / "library" / "ch1.cbz").namelist()


def test_the_library_tool_explains_itself_and_refuses_what_it_does_not_know(tmp_path):
    r = cli("--help")
    assert r.returncode == 0 and "migrate" in r.stdout and "e.g." in r.stdout
    assert cli("tidy", tmp_path).returncode == 1
    root = make_run(tmp_path, chapters=(("ch1", 1),))
    r = cli("pack", root)
    assert r.returncode == 1 and "set [pack] preset" in r.stderr
    assert cli("pack", root, "--everything").returncode == 1


def test_folder_names_keep_the_title_and_drop_only_what_a_file_system_refuses():
    assert library.folder_name("My: Series?") == "My Series"
    assert library.folder_name("  よつばと！ vol. 1.  ") == "よつばと！ vol. 1"
    assert library.folder_name("a/b\\c") == "a b c" and library.folder_name("...") == "series"


# ---- [pack] require: a chapter reaches the library only once a person has checked it

def sampled_ids(root, ch):
    from mtlib import sampling
    return sorted(i for i, p in sampling.state(str(root))["pages"].items() if p["sampled"] and p["chapter"] == ch)


def test_by_default_a_finished_chapter_is_packed_whether_or_not_anyone_looked(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),))
    assert 'require = "none"' in (root / "run.toml").read_text(), "a new run.toml shows the setting and its default"
    rig.Run(str(root)).run()
    assert lib(root) == ["ch1.cbz"]
    assert json.loads(member(root / "library" / "ch1.cbz", "provenance.json"))["review"]["required_before_packing"] == "none"


def test_require_sampled_holds_a_chapter_until_its_sampled_pages_are_approved(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 6), ("ch2", 3)), require='"sampled"')
    rig.Run(str(root)).run()
    assert not os.path.exists(root / "library") or lib(root) == []
    log = (root / "run.log").read_text()
    assert "ch1 is finished and not packed" in log and "no sample has been drawn" in log and "sample" in log and "--rate 10 --seed 7" in log
    assert log.count("ch1 is finished and not packed") == 1, "said once, not on every pass"

    tool = [sys.executable, os.path.join(ROOT, "skills", "manga-localize", "tools", "review.py")]
    assert subprocess.run(tool + ["sample", str(root), "--rate", "3", "--seed", "7"], capture_output=True, text=True).returncode == 0
    one, two = sampled_ids(root, "ch1")
    r = cli("pack", root)
    assert r.returncode == 0, "held is not a failure"
    assert '0 chapter(s) packed; 2 held back by [pack] require = "sampled" (ch1 ch2)' in r.stdout
    assert f"2 of its 2 sampled page(s) are not approved yet ({one} {two})" in r.stdout and "serve" in r.stdout
    s = cli("status", root).stdout
    assert "ch1: held (" in s and "[0 of 6 pages approved; sample 0 of 2 approved]" in s

    rv = review.Review(str(root))
    rv.approve(one)
    assert "0 chapter(s) packed" in cli("pack", root).stdout, "one of two is not the sample"
    rv.approve(two)
    r = cli("pack", root)
    assert "1 chapter(s) packed; 1 held back" in r.stdout and lib(root) == ["ch1.cbz"], r.stdout
    ci = member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()
    assert "<Translator>machine translation (a sample of 1 page in 3 checked by a person)</Translator>" in ci
    assert "of the 2 sampled, 2 passed and 0 had a confirmed defect" in ci
    rec = json.loads(member(root / "library" / "ch1.cbz", "provenance.json"))["review"]
    assert rec["required_before_packing"] == "sampled" and rec["sample"] == {"rate": 3, "seed": "7", "pages": 2, "passed": 2, "had_a_confirmed_defect": 0, "not_checked": 0}
    assert [p["in_sample"] for p in json.loads(member(root / "library" / "ch1.cbz", "provenance.json"))["pages"]].count(True) == 2


def test_require_approved_holds_a_chapter_until_every_page_is_approved_and_force_does_not_pass_it(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 2),), require='"approved"')
    rig.Run(str(root)).run()
    assert "2 of its 2 pages are not approved by a person yet" in (root / "run.log").read_text()
    rv = review.Review(str(root))
    rv.approve("ch1/001")
    r = cli("pack", root, "--force")
    assert r.returncode == 0 and "0 chapter(s) packed; 1 held back" in r.stdout and "1 of its 2 pages are not approved" in r.stdout
    assert not os.path.exists(root / "library") or lib(root) == []
    rv.approve("ch1/002")
    assert "1 chapter(s) packed" in cli("pack", root).stdout and lib(root) == ["ch1.cbz"]
    assert "(every page approved by a person)</Translator>" in member(root / "library" / "ch1.cbz", "ComicInfo.xml").decode()


def test_every_page_approved_also_satisfies_require_sampled_without_a_sample(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 2),), require='"sampled"')
    rig.Run(str(root)).run()
    rv = review.Review(str(root))
    rv.approve("ch1/001")
    rv.approve("ch1/002")
    assert "1 chapter(s) packed" in cli("pack", root).stdout


def test_an_archive_already_in_the_library_stays_when_its_chapter_is_held_after_a_change(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 2),), require='"approved"')
    rig.Run(str(root)).run()
    rv = review.Review(str(root))
    rv.approve("ch1/001")
    rv.approve("ch1/002")
    assert "1 chapter(s) packed" in cli("pack", root).stdout
    before = (root / "library" / "ch1.cbz").read_bytes()
    rv.approve("ch1/002", undo=True)
    r = cli("pack", root)
    assert "0 chapter(s) packed; 1 held back" in r.stdout and "the archive in the library is from before that" in r.stdout
    assert (root / "library" / "ch1.cbz").read_bytes() == before, "nothing of the reader's is taken away"


def test_a_require_value_that_is_not_one_of_the_three_packs_nothing_and_names_them(tmp_path):
    root = packing_run(tmp_path, chapters=(("ch1", 1),), require='"reviewed"')
    rig.Run(str(root)).run()
    assert not os.path.exists(root / "library") and 'it must be "none", "sampled" or "approved"' in (root / "run.log").read_text()
    r = cli("status", root)
    assert r.returncode == 1 and "[pack] require is 'reviewed'" in r.stderr
