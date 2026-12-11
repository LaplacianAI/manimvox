# Why nebulae glow

A five-minute explainer for curious adults: nothing in the Orion Nebula is burning, so why does it glow? It follows one hydrogen atom through a single trip: stripped by the Trapezium's ultraviolet, catching an electron, falling down its energy levels, and giving out red light at 656 nm. It opens and ends on the same nebula.

**Made by Claude Code with manimvox 0.10.0,** following the concept workflow: a brief from the person's answers, three storylines in `DIRECTION.md`, facts from three sources, the script, the code, drafts and the render. The nebula behind the opening, the first chapter, the last chapter and the ending is the experimental GPU block `nebula-bg`. Its frames were rendered by `tools/nebula_frames.py` on the renderer that `manimvox gpu status` picks (`wgpu:metal#apple-m1` here), then played in the episode. A GPU layer cannot go into an episode render directly yet (phase 3 of [#77](https://github.com/LaplacianAI/manimvox/issues/77)), so this is the workaround. The video labels the nebula as an illustration, not a photograph.

## Make it

1. Install manimvox 0.10.0 or later with the offline voice and the GPU extra: `uv tool install "manimvox[kokoro,gpu]"`.
2. In this folder (`series.json` already turns on the experimental `gpu` feature):

   ```bash
   manimvox gpu status                                        # see which renderer auto picks
   uv run python tools/nebula_frames.py build/nebula 0 60     # 1,800 nebula frames, about 30 s on an M1
   manimvox draft ep01                                        # look at the contact sheets in sheets/
   manimvox render ep01
   ```

The video is `out/ep01_why_nebulae_glow.mp4`, with subtitles in `out/ep01_why_nebulae_glow.srt`.

## What is where

| File | What it is |
|---|---|
| `episodes/ep01_why_nebulae_glow.py` | the episode: the nebula, the stars, one atom, the fall, why red, other colours |
| `episodes/ep01_why_nebulae_glow.md` | the script, written before the code, with its critique |
| `tools/nebula_frames.py` | renders the `nebula-bg` frames on the renderer the GPU probe picks, in this project's theme |
| `BRIEF.md` | who it is for, what they take away, how it opens and ends |
| `DIRECTION.md` | three storylines, the chosen look and motion, and the BANNED list |
| `FACTS.md` | every claim, with its source |
| `SERIES.md` | the outline |
| `research/sources.md` | the pages read, with the short quotes each claim rests on |
| `series.json` | the night-sky theme, the voice and `"experimental": ["gpu"]` |

## Credits

- Made by: Claude Code with manimvox. Voice: Kokoro (`af_heart`).
- Facts: OpenStax, *Astronomy 2e*, sections [5.5](https://openstax.org/books/astronomy-2e/pages/5-5-formation-of-spectral-lines), [20.2](https://openstax.org/books/astronomy-2e/pages/20-2-interstellar-gas) and [20.3](https://openstax.org/books/astronomy-2e/pages/20-3-cosmic-dust) (CC BY-NC-SA 4.0), and NASA Science, [Messier 42 (The Orion Nebula)](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-42/). No images from either source are used; every picture is drawn.
