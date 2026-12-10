"""The README states things about the tree that drift when the tree grows: how many `mt` subcommands there are and
which documents `docs/` holds. No model, no network."""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()


def test_the_readme_counts_the_subcommands_mt_really_has():
    out = subprocess.run([sys.executable, os.path.join(ROOT, "skills", "manga-localize", "tools", "mt.py"), "--help"], capture_output=True, text=True).stdout
    names = re.search(r"\{([^}]*)\}", out).group(1).split(",")
    stated = int(re.search(r"`tools/mt\.py` \((\d+) subcommands\)", README).group(1))
    assert stated == len(names), f"README says {stated} subcommands; `mt --help` lists {len(names)}"


def test_the_readme_links_every_document_in_docs():
    docs = sorted(f for f in os.listdir(os.path.join(ROOT, "docs")) if f.endswith(".md"))
    missing = [f for f in docs if f"(docs/{f})" not in README]
    assert docs and not missing, f"README does not link: {missing}"
