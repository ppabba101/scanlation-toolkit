# Bubbles only — the lean procedure

`mt` below means `python <skill folder>/tools/mt.py` (`mt <command> -h` for options);
the chapter runner puts a `./mt` launcher in each page folder. Rights, what leaves the
machine, setup and every rule are in SKILL.md; this file is the short path for pages
whose work is dialogue.

## Several pages (a chapter)

Work as a chapter, not as separate pages: it is cheaper and the English stays
consistent. 1) Look at every page and read every balloon first. 2) Read `glossary.json`
in the folder above the page folders (lists `characters`, `terms`, `signs`, `effects`;
entries `{"ja", "en", "note"}`). Use every rendering in it exactly and never change
one; write each new name, nickname and recurring term, with ONE English rendering and
a note on the speaker's voice (a dialect, a lisp, a catchphrase stays one in English),
to `proposals.json` beside it in the same shape. The chapter runner merges proposals
into the glossary; working by hand, merge them yourself between jobs. 3) Then do each
page with the steps below, about 25 tool calls a page.

## One page

Translate and re-letter every speech balloon, thought balloon, burst, caption, loose
line and small aside on one page. Sound effects drawn loose on the art are out of
scope: leave them as they are. Run the tools from the page folder.

## Steps

1. **Look.** `mt grid source.png --step 50 --scale 1.6 --out views/grid.png` (on a page
   much taller than 1170 px, a smaller scale and a larger step). Then read the text:
   crop whole panels at about 2x (`mt crop source.png --box … --out …`), several
   balloons per crop. Read every balloon, including narration boxes and small asides.
   Japanese reads in vertical columns, right to left.

   While you look: on a cleaned scan, white areas (balloons, faces, white clothing) can
   carry paper grain, seen as fine grey dots or faint grey blotches. Clear each such
   area before anything else: `mt whiten source.png --box x0,y0,x1,y1 --out work/white.png`
   (or `--mask` with a balloon interior), then work from that file. Only areas meant to
   be white: over a pale screentone or a wash it removes that too.

   On a colour story page, also compare the paper in the margins: if one side is still
   yellow or cream while the other is white, `mt deyellow source.png --out work/even.png`
   and work from that. Never on a cover, a title page or a page with a tinted background.

2. **Write `regions.json`**, one entry per balloon, in reading order:
   `{"id": "b1", "box": [x0, y0, x1, y1], "ja": "<Japanese as printed>", "text": "<English>"}`
   - `box`: tight round the TEXT only, a few px clear of the characters, inside the
     balloon, never touching the outline. Include small reading-aid characters.
   - `text`: natural English that fits the speaker and the moment. Write for the
     space: a narrow balloon takes short lines. Empty `text` for punctuation-only
     balloons ("!!", "…"): they are left as drawn.
   - `font`, only when you can see it in the source: `"shout"` (bold) or `"heavy"`.
     Default is the regular comic face. Speech never takes a serif face; `"serif"` is
     for narration or a document set in a plainly different typeface (FONTS.md). In a
     chapter give `"style"` from `styles.json` instead of `font`.
   - Small hand-written asides (a muttered remark beside a character, a whisper along
     a balloon's edge, a scrawl on the art): `"font": "hand"`, mixed case (`"caps":
     false`). They are always typeset; the image model fails at small handwriting.
     Every one goes in `regions.json`; none may be left in Japanese.
   - `"drawn": true` only for LARGE hand-drawn lettering that is the point of the
     balloon (a brushed scream filling it). It is cleaned and you letter it in step 5.
   - Text with no balloon (narration in a margin, a caption on the art) needs nothing
     special: the tool shapes it from the free space round the text.

3. **Run** `mt balloons source.png --regions regions.json --out work/clean.png --preview views/balloons.png --letter final.png`.
   This cleans every balloon, writes masks and `job.json`, and typesets the English
   at the source text's size and position. It prints one row per balloon. `final.png`
   is the deliverable, at the page's own size; the tool also writes a `final@2x.png`
   beside it, which is not one and can be deleted.

4. **Check.** `mt sheet source.png final.png --scale 0.8 --out views/check.png` and
   look; `mt tiles source.png final.png --regions job.json --out views/tiles.png` shows
   every balloon larger, source beside result, on numbered sheets. Then open `views/balloons.png` (red = what was painted out, magenta = the
   balloon found) only for flagged rows. Fixes:
   - text left behind at a balloon edge: tighten that box to the text, add `"cut": true`;
   - an outline painted red: the box takes in outline, tighten it;
   - English too small or breaking badly: shorten the line, or set `"lines": [...]`.
     `mt capacity work/clean.png --job job.json` says how many characters each balloon holds
     at its size, so the shorter wording is chosen by a number (it is a rough one, and
     never a reason to drop meaning).
     If you have a shorter wording ready, give it as `"text_short"` beside `"text"` and
     let the tool decide: it sets the full line first and takes the short one only when
     the full line does not fit, would be under 8 px or well under the source's size,
     or needs a word hyphenated. Type is narrowed to 90% of its width at most; a line
     that needs more than that does not fit. The report line says which
     wording was used and why. `letter` marks anything under 8 px (at a page about
     1170 px high) TOO SMALL: those must be shortened, they are unreadable in print.
     A word is never broken across lines without a hyphen.
     A person's name or a one-word shout goes on ONE line where it fits there at a
     readable size, unsqueezed. Where one line would be undersized (the typesetter
     prints UNDERSIZED), break it ONCE at a syllable boundary with a hyphen: a
     four-syllable name in a tall narrow balloon is set as two lines, `"lines":
     ["TAKA-", "HASHI"]`. It is never squeezed (`"scale_x": 1` holds it at full width)
     and never delivered undersized.
   - a `JOINED BALLOON` line under the table: two balloons drawn touching, open where
     they meet, are one piece of paper, and each region's interior ran into the other
     lobe. The tool cut the shape at its neck, gave each region its own lobe and marked
     them `"joined_with"` in `job.json`. Look at the cut in `views/balloons.png` (a
     magenta line across the neck). The typesetter sets the lobes at ONE size: each is
     fitted alone at full width, the smallest of those sizes is the balloon's, and the
     others are broken again for it; type is narrowed in none of them, or in all alike.
     It keeps each block a wider margin from the cut than from the outline
     (`"cut_margin"` px on a region changes it), and its line reads "centred on its
     lobe (joined with b2), sized with b2". Do not level the sizes by hand with
     `"max_size"`. Lobes are sized together only when they are the same lettering (the
     same style and face, source characters within about 15%); a small aside joined to
     a shout keeps its own size, and the line then names no "sized with". (Tried on
     drawn test pages only.)
   - "in ONE balloon with …, no neck between them": the list gave one balloon two
     regions. Make it one region holding the whole line; if the balloon really does
     hold two separate lines, leave it, each has the part nearest its own lettering;
   - "ground is toned or drawn": the tool has already erased that balloon with LaMa
     instead of a flat fill. Look at it; do not restore it again (SKILL.md, one restore).
   Edit `regions.json` and re-run step 3. Each run starts again from source.png.

5. **Hand-drawn balloons** (only if any): for each, use the image model like a sound
   effect (SKILL.md section 3):
   `mt edit source.png --onto final.png --box <2x the balloon> --mask masks/<id>.int.png --prompt-file <prompt> --tag <id> --out work/final.<id>.png`
   Prompt with the exact English, the source's letter style (zoom on it first) and
   "inside the balloon, no box, nothing else changed". Look at the result, then copy
   it over `final.png`. This is a paid call that sends the crop to the image model.

6. **Prove** `mt diff source.png work/clean.png --allow masks/balloons.text.png --json work/diff.clean.json`
   reports 0 px outside. If it does not, report it; do not patch pixels by hand.

7. **Second read.** `mt secondread final.png --out work/final.read.json` (a paid call
   that sends the page to the reader model). Every piece it reads as Japanese inside
   or beside a balloon is either removed (widen the box in `regions.json`, re-run) or
   named in your report as a sound effect left on purpose. Your own eye misses a single
   small character sitting under the new English.

Translation quality is the point: keep the voice (a speech impediment, a dialect, a
childish lisp stays in the English), keep jokes working, and keep each balloon's
meaning in that balloon.

Budget: aim for 25 tool calls a page. Do not look at other folders.
