# The library: archives a reader app can use

With `[pack] preset` set in `run.toml`, the runner packs each chapter into a reader archive as soon as all of its
groups are done. This page says where the archives go, what a reader app is told about them, what record travels
inside them, and how to check that an archive holds the pages you finished.

**None of this was tested in a reader app.** Which app reads which tag is taken from each app's own
documentation as it stood in December 2026 ([Komga](https://komga.org/docs/guides/scan-analysis-refresh),
[Kavita](https://wiki.kavitareader.com/guides/metadata/comics/),
[Mihon](https://mihon.app/docs/guides/local-source/)). What was checked here: the `ComicInfo.xml` this tool writes
validates against the ComicInfo 2.1 draft schema, and everything below is covered by tests on drawn pages.

## Where the archives go

| `[pack]` | Result |
|---|---|
| `series = ""` | `library/<chapter>.cbz` |
| `series = "The Title"` | `library/The Title/<chapter>.cbz` and `library/The Title/cover.jpg` |
| `series = "The Title"`, `layout = "flat"` | `library/<chapter>.cbz`, with the title in ComicInfo only |

Mihon's local source needs one folder per series, takes the folder's name as the series title and shows a
`cover.jpg` in it as the cover. The folder is your title with only the characters a file system refuses taken out.
The cover is `[pack] cover` if you name an image, otherwise the first page of the first chapter in the folder.
A `cover.jpg` the tool did not write is yours and is never replaced.

**If your library already lies flat** (archives made before you set a series title), nothing is moved. New
chapters keep going beside the old ones, so a reader never finds half a series in each place, and the run log says
so once each time the runner starts. Then choose:

```bash
python rig/library.py migrate RUN --dry-run     # what would move
python rig/library.py migrate RUN               # move library/*.cbz into library/<series>/; never over an existing file
```

or set `layout = "flat"` to keep it flat and stop the notice. Moved archives keep the labels they were packed
with; `python rig/library.py pack RUN --force` writes every finished chapter again.

```bash
python rig/library.py status RUN    # each chapter: its archive and label, or why it is not packed
python rig/library.py pack RUN      # pack what is ready now, without starting any agent
```

## What a reader app is told

`ComicInfo.xml` sits at the root of each archive. A tag is written only when its value is set: nothing is guessed.

| Tag | Comes from | Who reads it, by their documentation |
|---|---|---|
| `Manga` = `YesAndRightToLeft` | always | Komga sets right-to-left reading from exactly this value |
| `Series` | `series` | Komga, Kavita, Mihon |
| `Title` | the chapter title the agent read off the page, if it reported one | all three |
| `Translator` | `translator`, plus how far review has gone (below) | Komga lists it as an author with that role; Kavita lists it; Mihon shows it as the scanlator under each chapter |
| `LanguageISO` | `language` (default `"en"`) | Komga (series language), Kavita |
| `Tags` | `tags` (default `["machine translated"]`) | Komga, Kavita, Mihon: lets a reader filter |
| `Summary` | `summary` | Komga, Kavita, Mihon |
| `Web` | `web`: an address for the work, such as its publisher's page | Kavita, Mihon |
| `Count` | `count`: how many chapters (or volumes) the finished series has | Kavita marks a series with any `Count` as ended, so set it only for a series that has ended |
| `Year`, `Month`, `Day` | `date`: `"finished"` (default) is the day the chapter's last page was lettered; a date as `YYYY-MM-DD` is written as given; `""` leaves them out | Kavita, and Mihon as the chapter's date |
| `Notes` | `notes`, then one sentence the runner writes: tool version, mode, agent, pages approved | none of the three documents reading it; it is there for the record |
| `PageCount` | counted | Kavita |

`Translator` is the one field all three show to a reader, so it is where the archive says what made it:

```
machine translation (not reviewed by a person)
machine translation (some pages approved by a person)
machine translation (a sample of 1 page in 10 checked by a person)
machine translation (every page approved by a person)
```

The first part is your `translator` setting; change the words if a person translated, or set it to `""` to leave
the tag out. The part in brackets is not a setting: the runner reads it from the review log when it packs, and
packs the chapter again when it stops being true (a page approved, an approval lapsed). That happens on the
runner's next pass; once the run has ended, `python rig/library.py pack RUN` does it. Komga splits this field at
commas, so keep commas out of it.

## Holding a chapter back until a person has checked it

By default a chapter is packed the moment its pages are done, read by nobody, and its label says so. `require`
changes when it reaches the library:

| `[pack] require` | A chapter is packed when |
|---|---|
| `"none"` (default) | all its groups are done |
| `"sampled"` | a review sample has been drawn and a person has approved every sampled page of the chapter (or every page) |
| `"approved"` | a person has approved every page |

A held chapter is named once in the run log with what it is waiting for and the command to run;
`library.py status RUN` shows the same at any time. The runner only looks while it is running: after reviewing,
`python rig/library.py pack RUN` packs what has become ready. `--force` does not pass the gate. An archive
already in the library is never taken away: if its chapter is held after a change, the older archive stays.

`"sampled"` means the sampled pages were read and approved, each after its confirmed problems were fixed. It does
not weigh how many of them had a problem: three defects in four sampled pages still packs once those four are
fixed, though the pages nobody read are probably no better. That count is in `review.py sample RUN`, in the
archive's `Notes` and in its record, and the judgement is yours ([review.md](review.md#a-sample-to-read-in-full)).

## The record inside each archive

`provenance.json`, beside `ComicInfo.xml`, is a small record of how the pages were made. It holds only what the
run's own files say, and no path or account name:

- the tool and its version, the mode, whether the brief was the toolkit's or your own;
- which kinds of model took part: the agent (by the name in `run.toml`), the image model and the vision model
  with their call counts from the tools' own log, and the inpainting network that was available for restoring art;
- review at the time of packing: pages, pages a person approved, the review sample if one was drawn (how many
  sampled pages passed and how many had a confirmed defect), and what `require` was;
- `rights`: that you confirmed your right to the pages, and your own sentence from `[pack] rights` if you wrote one;
- every page's file name, hash, and whether it was approved.

A copy is kept at `RUN/provenance/<chapter>.json`. `pack.py info ARCHIVE` prints the label, the record's review
line and the mark below. An archive made smaller with `pack.py make` keeps its record.

Each page the tool re-encodes also carries, in its own XMP metadata, the IPTC digital source type
`compositeWithTrainedAlgorithmicMedia` ("edited using generative AI"), the value that "made with AI" labels read.

- It is written for WebP, JPEG, AVIF and PNG pages and was read back from the files with Pillow and with macOS's
  own image framework. It was not checked with any other program or on any site.
- `preset = "original"` keeps each page's bytes exactly, so those pages cannot carry it; `pack.py` says so.
- Sites and converters often strip metadata. The record in the archive is the part that survives that.

There is no visible watermark and no credits page.

## Checking an archive against the finished pages

```bash
python skills/manga-localize/tools/pack.py verify library/ch-012.cbz --pages out/ch-012 --preset lossless
```

It decodes both and compares them in order: the same number of pages, each the expected size, the same pixels.
It exits non-zero and names the first page that differs, with where. The runner does this for every archive it
packs, and an archive that does not match never gets the archive's name.

- With `--preset original` or `lossless`, or no option, every pixel must be equal.
- A lossy archive cannot match pixel for pixel. Give its `--preset` (or `--tolerance T`): both pages are averaged
  over small blocks and no block may differ by more than 24 grey levels of 255. On six test pages (four drawn,
  two of the example scans), each at three sizes, in WebP, JPEG and AVIF, an unchanged page differed by at most
  10, a page with one short word changed differed by 46 or more, and a page with a single 6-pixel dot added
  differed by as little as 11. So it catches a wrong, missing or reordered page and a page whose wording changed
  after packing; a change of a few pixels passes. The number is a starting value from those pages, not a limit
  proven on a library.

## All `[pack]` settings

| Setting | Default | Meaning |
|---|---|---|
| `preset` | `""` | `original`, `lossless`, `high`, `medium`, `small` or `tiny`; empty turns packing off |
| `format` | `"cbz"` | the container: see `pack.py --help` |
| `series` | `""` | the series title; also switches to a folder per series |
| `layout` | `"series"` | `"flat"` keeps `library/<chapter>.cbz` even with a title |
| `cover` | `""` | an image to use as `cover.jpg` instead of the first page |
| `translator` | `"machine translation"` | see above |
| `language` | `"en"` | the language of the lettered pages |
| `tags` | `["machine translated"]` | |
| `summary`, `web`, `notes` | `""` | |
| `count` | `0` | `0` leaves the tag out |
| `date` | `"finished"` | |
| `rights` | `""` | one sentence of your own on your right to these pages, for the record |
| `require` | `"none"` | `"sampled"` or `"approved"`: hold a chapter back until a person has checked it |
