# An aperiodic monotile — facts

Every claim the video puts on screen or in the voice comes from this file, one claim per line, with its source.

**The paper:** David Smith, Joseph Samuel Myers, Craig S. Kaplan and Chaim Goodman-Strauss, *An aperiodic monotile*, Combinatorial Theory 4 (1), #6, 2024, doi:10.5070/C64163843. "© The authors. Released under the CC BY license (International 4.0)" (page 1). Read from the authors' copy of the journal version, arXiv:2303.10798v3, on 2027-01-01; <https://arxiv.org/abs/2303.10798v3>. Page numbers are that file's.

Labels: **[SOURCE]** stated by the paper; **[COMPUTED]** worked out for this video by `tools/check.py`, from the paper's rules; **[OPEN]** undecided in the paper.

## The discovery

- [SOURCE] David Smith, the first author, began with an open-ended visual exploration of shapes and how they tile. — page 10
- [SOURCE] He worked largely by hand, with the help of a puzzle-solving program (Jaap Scherphuis's PolyForm Puzzle Solver). — page 10
- [SOURCE] He found no obvious barrier to building large patches, "and yet no clear cluster of tiles that filled the plane periodically". — page 10
- [SOURCE] A computer check showed: if the hat could not cover the plane, at least 16 rings could still be built round it; the record for a shape that fails is 6. — pages 5, 10
- [SOURCE] If it did repeat, the pattern would need at least 64 kinds of tile position (isohedral number); the record the paper names is 10. — pages 5, 10
- [SOURCE] So either way it would have broken one of the two records by a wide margin. — page 10
- [SOURCE] The paper was submitted in March 2023 and published in June 2024. — page 1

## The problem

- [SOURCE] A set of tiles is aperiodic when it can cover the plane but never with a repeating (translational) pattern. — pages 1, 3
- [SOURCE] Robert Berger made the first aperiodic set, of 20,426 tiles; his work is from 1966. — pages 2, 88
- [SOURCE] Smaller and smaller sets followed, down to just two tiles, by Penrose and others. — page 3
- [SOURCE] Whether a single tile could do it, by its shape alone, was a longstanding open question. Such a tile is called an "einstein", from the German "ein stein", roughly "one shape". — page 3

## The hat

- [SOURCE] The hat is the union of eight kites from a grid of kites. — page 5
- [SOURCE] It is a 13-sided polygon that is not convex. — page 48
- [SOURCE] It needs no markings or extra matching rules: the shape alone does it. — page 5
- [SOURCE] Every tiling by hats mixes the hat and its mirror image; by long tradition a shape and its mirror image count as the same shape. — pages 7, 8
- [SOURCE] The hat covers the plane (Theorem 2.1) and none of its tilings repeats (Theorem 1.1). — pages 5, 16

## It covers the floor

- [SOURCE] The hats group into four kinds of cluster (metatiles H, T, P, F). — pages 13, 14
- [SOURCE] A patch of clusters makes a bigger version of each cluster, which fits together in the same way, and this can go on any number of times. — pages 14 to 16
- [SOURCE] The bigger versions are not exact enlargements; their outlines differ slightly each time. — page 15
- [COMPUTED] The floor in the video holds 1,156 hats after three rounds, with no gap and no overlap: 9,248 kites, each covered once. — `tools/check.py`

## Why it cannot repeat

- [SOURCE] In any floor of hats, every hat belongs to exactly one cluster, every cluster to exactly one bigger cluster, and so on at every size. — pages 6, 7; proved in Sections 4 and 5. The video says so and does not show it.
- [SOURCE] The clusters can be made as large as you like. — page 7
- [SOURCE] If a floor repeated, a large enough cluster would overlap its own image under that slide. A tile in the overlap would lie in two clusters of the same size, which cannot happen. — page 7, footnote 3
- [COMPUTED] Small patches do come round again: a patch of 9 or 10 hats, and one of 25, has a twin elsewhere on our floor; one of 51 has none on it. — `tools/hats.py`, slide test on 1,156 hats
- [SOURCE] No slide lands a whole hat tiling on itself. — pages 2, 5
- [COMPUTED] On the floor in the video, every hat is in exactly one group of each of four sizes, and the small group shown sliding lands exactly on another one like it. — `tools/check.py`

## What it leaves out

- [SOURCE] That every floor of hats must group this way is shown by a computer going through many cases; two authors wrote separate programs to cross-check it. — page 7
- [SOURCE] The paper also has another proof, by squashing the hats' edges, that needs no computer. — pages 5, 21 to 25
- [SOURCE] In later work the same authors made a related tile that needs no mirror images. — page 48, footnote 5
- [SOURCE] The simplest such tile has at least 5 sides and at most 13. — page 48
- [OPEN] Whether one with fewer than 13 sides exists. — page 48

## Credits

- [SOURCE] The rules that build the floor follow hatviz by Craig S. Kaplan, BSD-3-Clause. — https://github.com/isohedral/hatviz, `tools/LICENSE-hatviz.txt`
- [SOURCE] The authors' interactive version is at cs.uwaterloo.ca/~csk/hat. — page 16
