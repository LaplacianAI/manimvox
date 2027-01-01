---
description: "The floor that never repeats: how one shape, the hat, covers a floor forever without its pattern ever repeating. A 2024 maths paper, explained without any maths."
image: assets/hat-floor-poster.jpg
---

# The floor that never repeats

<video controls preload="metadata" width="100%" poster="../../assets/hat-floor-poster.jpg">
  <source src="https://github.com/LaplacianAI/manimvox/releases/download/gallery/hat-floor.mp4" type="video/mp4">
  <track kind="subtitles" srclang="en" label="English" src="../assets/hat-floor.vtt">
  <a href="https://github.com/LaplacianAI/manimvox/releases/download/gallery/hat-floor.mp4">Download the video</a>.
</video>

A four-minute explainer of one paper, for curious adults who do not want any maths. Can one shape cover a floor forever, without the pattern ever repeating? In 2023 four people showed that it can. The shape is called the hat.

!!! info "Made by Claude Code with manimvox 0.14.1"
    This video was made by [Claude Code](https://claude.com/claude-code) (Opus 5.6) with the `manimvox-paper` skill: the brief, three storylines, the facts, the script, the code, drafts and the render. A person chose the paper, the audience and the opening, and approved the script. They also sent a finished first version back. It explained the paper's other proof, with lengths and a list of numbers, and was too hard to follow. This version gives a reason you can see.

## What it shows

1. **What a repeat is.** Copy a floor onto tracing paper and slide the paper. If every line matches again, the floor repeats.
2. **The hat.** Eight small kites, joined together. Some hats in the floor are flipped over.
3. **Groups inside groups.** Hats gather into small groups, those into bigger groups, and it never stops. Every hat is in exactly one group of each size.
4. **The group that is too big.** Pretend the floor repeats after some slide. A small group can move right off its old place. A giant group hardly moves, like a huge rug pushed one step, so its hats would be in two giant groups at once. That can never happen.
5. **The answer.** For every slide you try, there is a group too big to move that way.

## What is exact, and what is taken on trust

- **The floor is real.** It has 1,156 hats, placed by the paper's own rules. [`tools/check.py`](https://github.com/LaplacianAI/manimvox/blob/main/examples/gallery/hat-floor/tools/check.py) checks that they leave no gap and never overlap, that every hat is in one group of each size, and that the small group in the video lands exactly on its twin.
- **One step is taken on trust,** and the video says so: that *every* floor of hats forms groups this way. The paper proves it in Sections 4 and 5, with a computer going through many cases.

## Source

David Smith, Joseph Samuel Myers, Craig S. Kaplan and Chaim Goodman-Strauss, *An aperiodic monotile*, Combinatorial Theory 4 (1), #6, 2024: [doi:10.5070/C64163843](https://doi.org/10.5070/C64163843), [arXiv:2303.10798](https://arxiv.org/abs/2303.10798). Released under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Craig Kaplan has [a hat floor you can play with](https://cs.uwaterloo.ca/~csk/hat/).

## Source project

The brief, the direction, the facts, the script, the episode and the code that builds the floor are in [`examples/gallery/hat-floor`](https://github.com/LaplacianAI/manimvox/tree/main/examples/gallery/hat-floor).

**Credits:** made by Claude Code with manimvox. The pictures are drawn for this video from the paper's construction. The floor is built with the rules of [hatviz](https://github.com/isohedral/hatviz), © 2023 Craig S. Kaplan, BSD-3-Clause. Voice: Kokoro (`af_heart`).
