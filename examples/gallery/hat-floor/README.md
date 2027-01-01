# The floor that never repeats

A four-minute explainer of one paper, *An aperiodic monotile* (2024), for curious adults who do not want any maths. One shape, the hat, can cover a floor forever, and its pattern can never repeat. The video shows why with groups of hats inside bigger groups, and a rug.

It is the gallery's example of the `manimvox-paper` skill.

**Made by Claude Code with manimvox 0.14.1.** A person chose the paper, the audience and the opening, approved the script, and sent a first version back because its proof was too hard to follow.

## Make it

You need manimvox 0.14.1 or later with the offline voice: `uv tool install "manimvox[kokoro]"`. In this folder:

```bash
python tools/check.py    # a second: checks the floor of 1,156 hats
manimvox draft ep01      # a minute or two: look at the contact sheets in sheets/
manimvox render ep01     # less than ten minutes on an Apple M1
```

The video is `out/ep01_hat.mp4`, with subtitles in `out/ep01_hat.srt`.

## What is where

| File | What it is |
|---|---|
| `episodes/ep01_hat.py` | the episode |
| `episodes/ep01_hat.md` | the script, written before the code |
| `tools/hats.py` | builds the floor, and says which groups each hat is in |
| `tools/check.py` | checks it: no gap, no overlap, one group of each size for every hat |
| `BRIEF.md`, `DIRECTION.md`, `SERIES.md` | the brief, three storylines and the one chosen, the outline |
| `FACTS.md` | every claim, with its page in the paper |

The paper is not committed. Its page numbers are those of [arXiv:2303.10798v3](https://arxiv.org/abs/2303.10798v3).

## Credits

- Made by: Claude Code with manimvox. Voice: Kokoro (`af_heart`).
- The paper: David Smith, Joseph Samuel Myers, Craig S. Kaplan and Chaim Goodman-Strauss, *An aperiodic monotile*, Combinatorial Theory 4 (1), #6, 2024, [doi:10.5070/C64163843](https://doi.org/10.5070/C64163843), CC BY 4.0. The pictures are drawn for this video from the paper's construction.
- The rules in `tools/hats.py` that place the hats follow [hatviz](https://github.com/isohedral/hatviz), © 2023 Craig S. Kaplan, BSD-3-Clause: see `tools/LICENSE-hatviz.txt`.
