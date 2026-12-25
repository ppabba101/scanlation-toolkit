# Third-party material

The code in this repository is MIT-licensed (see `LICENSE`). It bundles or downloads the following, each under
its own terms.

## Fonts bundled in `skills/manga-localize/fonts/`

Each family sits in its own folder with its licence file beside it. All are redistributable.

| Folder | Files | Licence | Licence file |
|---|---|---|---|
| `anton` | Anton-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `architectsdaughter` | ArchitectsDaughter-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `barlowsemicondensed` | BarlowSemiCondensed-Light.ttf, BarlowSemiCondensed-Regular.ttf, BarlowSemiCondensed-Medium.ttf, BarlowSemiCondensed-MediumItalic.ttf, BarlowSemiCondensed-SemiBold.ttf, BarlowSemiCondensed-Bold.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `bangers` | Bangers-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `bowlbyonesc` | BowlbyOneSC-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `caveatbrush` | CaveatBrush-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `chewy` | Chewy-Regular.ttf | Apache License 2.0 | `LICENSE.txt` |
| `comicneue` | ComicNeue-Bold.ttf, ComicNeue-BoldItalic.ttf, ComicNeue-Italic.ttf, ComicNeue-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `comicrelief` | ComicRelief-Bold.ttf, ComicRelief-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `coveredbyyourgrace` | CoveredByYourGrace.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `creepster` | Creepster-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `gloriahallelujah` | GloriaHallelujah.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `gochihand` | GochiHand-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `justanotherhand` | JustAnotherHand-Regular.ttf | Apache License 2.0 | `LICENSE.txt` |
| `kalam` | Kalam-Bold.ttf, Kalam-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `knewave` | Knewave-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `lilitaone` | LilitaOne-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `londrinaoutline` | LondrinaOutline-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `londrinasolid` | LondrinaSolid-Black.ttf, LondrinaSolid-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `luckiestguy` | LuckiestGuy-Regular.ttf | Apache License 2.0 | `LICENSE.txt` |
| `mansalva` | Mansalva-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `merienda` | Merienda-Bold.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `patrickhand` | PatrickHand-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `patrickhandsc` | PatrickHandSC-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `permanentmarker` | PermanentMarker-Regular.ttf | Apache License 2.0 | `LICENSE.txt` |
| `rocksalt` | RockSalt-Regular.ttf | Apache License 2.0 | `LICENSE.txt` |
| `sairasemicondensed` | SairaSemiCondensed-Medium.ttf, SairaSemiCondensed-SemiBold.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `sedgwickavedisplay` | SedgwickAveDisplay-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `shadowsintolighttwo` | ShadowsIntoLightTwo-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `shipporimincho` | ShipporiMincho-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `sourceserif4` | SourceSerif4-Regular.ttf, SourceSerif4-Semibold.ttf, SourceSerif4-It.ttf, SourceSerif4Variable-Italic.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `sriracha` | Sriracha-Regular.ttf | SIL Open Font License 1.1 | `OFL.txt` |
| `walterturncoat` | WalterTurncoat-Regular.ttf | Apache License 2.0 | `LICENSE.txt` |

To use a font you have licensed yourself (most professional comic lettering faces are not redistributable),
put it where `skills/manga-localize/FONTS.md` says; it is picked up ahead of the bundled ones.

## Models downloaded at run time (not in this repository)

| Model | Used by | Source | Licence |
|---|---|---|---|
| LaMa, `big-lama` | `mt restore --model big-lama` | github.com/enesmsahin/simple-lama-inpainting (weights from the LaMa authors, Samsung AI) | Apache-2.0 |
| LaMa manga fine-tune, `anime-manga-big-lama` | `mt restore` (default), `restore_server.py`, `lama_modal.py` | github.com/Sanster/models (release "AnimeMangaInpainting"), which mirrors huggingface.co/dreMaz/AnimeMangaInpainting | MIT, as stated on the Hugging Face model card; a fine-tune of LaMa (Apache-2.0). The mirror itself states no licence |
| MangaJaNai / IllustrationJaNai | `skills/scan-clean` upscaling only (`--scale 2`) | github.com/the-database/MangaJaNai | **CC BY-NC 4.0: non-commercial use only**, attribution required |

## Python packages (installed, not vendored)

numpy, opencv-python, pillow; optionally torch, spandrel, safetensors, einops, modal, pyspellchecker (MIT; the
spelling rule of `mt lint`). See `pyproject.toml`.

## Not included

No code from `manga-image-translator` (GPL-3.0) or any other copyleft project is in this tree. A line-level
comparison against that project's source found no shared non-trivial lines.

No manga pages, crops or translations of licensed works are included. The pages under `examples/`
are drawn by a script (`examples/demo_pages.py`), public-domain scans (two pages of a 1926 book), or two pages of
*Give My Regards to Black Jack* by SHUHO SATO, which are NOT under this repository's licence: they are used under
the publisher's own free-use terms (`examples/give-my-regards-to-black-jack/CREDIT.md`). Every image there is listed
with its source and rights statement in `examples/SOURCES.md`; the release gate refuses one that is not.

Licences above were read from the linked pages on 2026-12-09. The weights are downloaded by the tools on first use and
are not part of this repository; whoever runs the tools accepts those licences. Note the consequence of the last row:
this repository's code is MIT, but **upscaling scans with `skills/scan-clean` uses non-commercially licensed models**.
Everything else (page tools, restoration, review, runner) involves no non-commercial component.
