# Effect prompts that worked

Each of these replaced a prompt that failed review, on the same crop and the same image
model. They are here to be copied from: find the construction that matches your effect,
keep the structure, and rewrite the particulars from what you see at 6x (`mt sfxdescribe` saves
that view). The page's own characters are replaced by `{SOURCE CHARACTERS}` and the English is
made up; put yours in. When a new prompt fixes a failed effect, add it here the same way.

What they share, and the earlier prompts lacked:
- how each stroke is BUILT (what runs down its middle, how thick in px, tapered or even, single or bundled)
- the FILL, named, with the wrong one forbidden ("white needles, NOT black strokes"; "do NOT fill them white")
- every PART of the effect, where it is, and which piece of the English replaces it
- the PATH the word takes, so it covers the same ground as the original
- for anything not an effect (a title card, a logo's tagline): where it is, and that it is replaced, not added

Small handwritten asides are not here: they are typeset in a `hand` face, because image models
fail at small handwriting.

## White strokes with a black outline (thin needles, lightning)

First described as "black blades with a white edge": came back black, twice. At 6x each stroke was a white needle with a black line down both sides. Say what runs down the middle of a stroke, and say it both ways.

```
This is a crop of a black-and-white manga page. In the upper left, over the stormy grey background and the black figure with the white skeleton, ONE Japanese sound effect ("{SOURCE CHARACTERS}", the crackle of an electric shock) is drawn in two parts: above the skull, a bundle of four or five long needles slanting steeply; and below it, beside the raised arm, a zigzag of the same needles.
Look closely at how every stroke is made: it is a long, very slender WHITE needle, white inside, with a thin black outline along both sides, tapering to a sharp point at both ends, widest in the middle (about 16 px in this picture, of which the white inside is about 8 px). The needles are perfectly straight, cross one another at sharp angles and overshoot where they cross, so the whole effect looks jagged and spiky. They are white needles outlined in black, NOT black strokes: where a needle crosses the black figure it stays white.
Replace the effect with the English ZZAP!

Requirements:
1. Remove both parts of the Japanese sound effect completely.
2. Draw ZZAP! exactly once, built only from the same strokes: every stroke of every letter is a long slender WHITE needle with a thin black outline, tapering to a sharp point at both ends, straight, crossing the other strokes at sharp angles and overshooting where they meet. The letters are white inside like the original, jagged and spiky like the original. Do NOT draw black letters, do not fill the strokes black, no curves, no heavy block letters, no white halo round black strokes.
3. Size and placement: the word climbs steeply from the lower left, where the zigzag is beside the raised arm, to the upper right, where the bundle of needles is above the skull, and is as long as both parts together. Do not cover the skull's face or the white ribs.
4. Where the Japanese strokes covered drawn lines of the artwork, continue those lines naturally across the cleared area.
5. Change nothing else in the picture. No box, no caption, no other text.
```

## One effect drawn in two parts, far apart

The prompt and the hull covered only the first part; the second stayed on the page in Japanese on every model. Name both parts, where each is, and which piece of the English replaces which. The mask must cover both.

```
This is a crop of a black-and-white manga page. Over the dark scaly legs of a monster there is ONE Japanese sound effect drawn in TWO separate parts ("{SOURCE CHARACTERS}" and "{SOURCE CHARACTERS}", a blade slash):
- Part 1, upper left: a huge cross-shaped character. One stroke runs from the top of the panel down to the lower left corner; a long cross-stroke cuts across it from the far left edge up to the right; and two short slanted bars sit at its upper right.
- Part 2, lower right of part 1: a zigzag character like a slanted Z with a long tail running down to the lower left.
Both parts are drawn the same way: every stroke is a long slender WHITE blade with a thick, slightly rough black outline, tapering to a needle point.
Replace the effect with the English SLASH! split across the same two places: "SLA" replaces part 1 and "SH!" replaces part 2.

Requirements:
1. Remove every stroke of BOTH parts of the Japanese sound effect completely, including the zigzag at the lower right.
2. Hand-letter SLA where part 1 was and SH! where part 2 was, each exactly once, built the same way as the original: tall, narrow, slashing letters made of long slender white blades with a thick, slightly rough black outline, each stroke tapering to a needle point, leaning the way the original leans. NOT wide block letters and not a tidy comic-book word.
3. Size and placement: SLA covers the ground part 1 covered (from the lower left corner of the panel up to its top); SH! covers the ground part 2 covered, at the lower right, the same size as the zigzag was. Leave the other black lettering at the far right edge of the crop exactly as it is.
4. Where the Japanese strokes covered drawn lines of the artwork, continue those lines naturally across the cleared area.
5. Change nothing else in the picture. No box, no caption, no other text.
```

## Letters filled with dot screentone, on a black ground

The prompt asked for "flat white block letters" to be toned afterwards: the letterforms came back as a different style. Ask for the source's own fill; composite with `--composite shapes`.

```
This is a crop of a black-and-white manga page: a computer control room drawn mostly in solid black. At the right, on the black background next to the spiky speech burst, a tall jagged Japanese sound effect "{SOURCE CHARACTERS}" (an alarm buzzer) runs down a steep column from the top of the panel to the keyboard at the bottom, leaning so its top is further right than its bottom. Its letters are angular, lightning-bolt-like blocks. Replace it with the English sound effect VWEEE

Requirements:
1. Remove every stroke of the Japanese sound effect completely.
2. Hand-letter VWEEE exactly once in its place. Draw each letter the way the Japanese letters are drawn: an angular lightning-bolt block with a thin black outline (about 6 px thick in this picture), its body filled with the same fine grey dot screentone as the original, and a thin white edge (about 5 px) outside the outline that separates the letter from the black background. Do NOT draw solid white letters and do not leave the bodies white: grey dot tone inside, like the original. Sharp corners, pointed ends, the same steep lean. All letters must be clearly legible.
3. Placement: stack the five letters one under another down the same steep leaning column, V at the top right and the last E at the bottom left, filling the full height the Japanese filled (from just under the top border to just above the bottom border) and the same width. Stay clear of the spiky speech burst on the left and inside the panel's right border. No larger than the Japanese was.
4. Where the Japanese strokes covered drawn lines of the artwork, continue those lines naturally across the cleared area.
5. Change nothing else in the picture. No box, no caption, no other text, no exclamation mark.
```

## Slender hollow letters (thin outline, white inside, thin halo)

"Hollow letters with a bold black outline" came back wide and heavy. Give the outline thickness in px and say the strokes are slender.

```
This is a crop of a black-and-white manga page. On the right side of the crop, running from the top edge down to the bottom right corner, there is a large Japanese sound effect of five hollow characters stacked in one slanted column: "{SOURCE CHARACTERS}". Replace it with the English sound effect SHUDDER!

Requirements:
1. Remove every stroke of the Japanese sound effect completely.
2. Hand-letter SHUDDER! exactly once in its place. Draw the letters the way the Japanese is drawn: hollow letters with a thin black outline (about 5 px thick in this picture), white inside, and a thin white halo outside the outline. Each stroke is a slender blade that tapers to a point, slightly shaky. The Japanese strokes are narrow: keep the English letters as slender and light as the original, not wide, not heavy, not rounded. All letters must be clearly legible.
3. Placement: stack the letters one under another, S at the top and the exclamation mark at the bottom, in a single column that follows the same slanted path as the Japanese, from the top centre of the crop down to the bottom right; stay to the right of the eye and the face, inside the panel's right border, and no larger than the Japanese was.
4. Where the Japanese strokes covered drawn lines of the artwork, continue those lines naturally across the cleared area.
5. Change nothing else in the picture. No outline, no box, no caption, no other text.
```

## Solid black even strokes with a thin white edge, on a busy screen (title card, logo)

Failed two ways before it was right: "white letters with a black outline, chunky rounded" (the model's default game logo); then "a see-through outline", which was a misreading at 2x. At 6x every stroke is solid black, even in width, with a thin white edge that lifts it off the screen's pattern.

```
This is a crop of a black-and-white manga page showing a TV screen with a busy black-and-white mosaic of small squares as its background. On the screen is the title card of a video game in Japanese, "{SOURCE CHARACTERS}", in three centred lines. Look closely at how it is drawn: plain, geometric, monoline digital lettering, every stroke the same even width with rounded ends. Each stroke is solid BLACK down its middle (about 13 px thick in this picture) with a thin WHITE edge (about 4 px) along both sides that separates it from the mosaic. The letters are light and open: nothing is filled in, and the mosaic shows between the strokes and through the inside of every closed letter (the inside of the 0s is mosaic, not white). Replace it with the English game title, in three lines exactly like this:
NEON
RACER 2000
mk2

Requirements:
1. Remove every stroke of the Japanese title completely; keep the mosaic background.
2. Letter the English title exactly once in the same lettering: plain geometric even-stroked letters with rounded stroke ends, each stroke solid black about 13 px thick in this picture with the same thin white edge along both sides, the mosaic showing between the strokes and through the inside of closed letters (O, R, A, 0). Do NOT draw white letters, do not fill the letters or their insides white, do not put a white box or glow behind the words, do not make the strokes heavier, and do not make the letters chunky, rounded-bubbly or bouncy: they are as thin and plain as the Japanese ones. Spelled exactly "NEON", "RACER 2000", "mk2" (the last line in lower case with the digit 2, as it is now).
3. Placement: the same three-line block centred on the screen where the Japanese was, each line as tall as the Japanese line it replaces (capitals as tall as the Japanese characters) and no wider than the widest Japanese line; make the letters of "RACER 2000" narrow rather than small. Do not touch the small version number at the bottom right of the screen, the screen's frame, or the speech balloons.
4. Where the Japanese strokes covered the mosaic, continue the mosaic naturally across the cleared area.
5. Change nothing else in the picture. No box, no caption, no other text.
```

## See-through blocky hand-drawn logo over a texture

Came back white-filled and bouncy. Say outline only, the texture shows through, square corners.

```
This is a crop of a black-and-white manga page. In the middle is a game-screen title card: a rectangle filled with a dark woven texture, with the Japanese game-title logo "{SOURCE CHARACTERS}" in two lines of big letters, a thin line of small letters "{SOURCE CHARACTERS}" along the top edge, small diamond dots as decoration, and at the top right a small cat mascot face with a tiny speech balloon containing "{SOURCE CHARACTERS}". Look closely at how the logo is drawn: blocky, angular, hand-drawn letters with square corners, each one only a black OUTLINE; the letters are not filled, and the woven texture of the card shows through the inside of every letter. Replace the Japanese lettering with this English logo:
- along the top edge, small: "CAPTAIN'S"
- the big logo, two lines: "TUMBLE" and "TREASURE HUNT"
- inside the cat's tiny speech balloon: "MEW~"

Requirements:
1. Remove every stroke of the Japanese lettering completely; keep the woven texture.
2. Hand-letter each English text exactly once in the same lettering: blocky, angular hand-drawn capitals with square corners, each letter a black outline of the same thickness as the original's, NOT filled: the woven texture shows through the inside of every letter exactly as in the original. Do not fill the letters white and do not make them rounded or bouncy.
3. Placement: each text where its Japanese was, the same size; keep the cat, its balloon outline, the diamond dots and the card's border.
4. Where the Japanese strokes covered drawn lines of the artwork, continue those lines naturally across the cleared area.
5. Change nothing else in the picture. No box, no caption, no other text.
```
