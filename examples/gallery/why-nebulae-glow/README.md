# Why nebulae glow

A five-minute explainer for curious adults: nothing in the Orion Nebula is burning, so why does it glow? It follows one hydrogen atom through a single trip: stripped by the Trapezium's ultraviolet, catching an electron, falling down its energy levels, and giving out red light at 656 nm. It opens and ends on the same nebula.

**Made by Claude Code with manimvox 0.10.0,** following the concept workflow: a brief from the person's answers, three storylines in `DIRECTION.md`, facts from three sources, the script, the code, drafts and the render. The nebula behind the opening, the first chapter, the last chapter and the ending is rendered on the GPU: `shaders/orion.wgsl` raymarches a volume of 3D noise. The Trapezium's ultraviolet carves a hollow in it, makes hydrogen glow red and oxygen glow close to the stars, and lights the dust. The dust absorbs the light behind it and scatters blue at its edges, and stars dim behind dust lanes. The chapter 1 push toward the stars is rendered, not scaled, so it stays sharp. `tools/nebula_frames.py` draws the frames through manimvox's GPU runtime (the header, theme uniforms and backends of the experimental `gpu` feature) on the renderer that `manimvox gpu status` picks (`wgpu:metal#apple-m1` here). The episode plays them as three clips: wide, fly-in and close. An episode render can't use a GPU layer directly yet (phase 3 of [#77](https://github.com/LaplacianAI/manimvox/issues/77)), so this is the workaround. The video labels the nebula as a simulation, not a photograph.

Chapter 5 shows Hubble's real image of the Orion Nebula (ESA/Hubble heic0601a, CC BY 4.0, cropped), with its credit on screen.

## Make it

1. Install manimvox 0.10.0 or later with the offline voice and the GPU extra: `uv tool install "manimvox[kokoro,gpu]"`.
2. In this folder (`series.json` already turns on the experimental `gpu` feature):

   ```bash
   manimvox gpu status                                        # see which renderer auto picks
   uv run python tools/nebula_frames.py build/orion-wide 0 60
   uv run python tools/nebula_frames.py build/orion-fly 0 2.4 --fly-to 2.6 --fly-time 2.4 --time-offset 30.63
   uv run python tools/nebula_frames.py build/orion-close 0 55 --zoom 2.6 --time-offset 33.03
   mkdir -p build/hubble && curl -L -o build/hubble/heic0601a.jpg \
     https://cdn.esahubble.org/archives/images/publicationjpg/heic0601a.jpg   # 2 MB, CC BY 4.0
   manimvox draft ep01                                        # look at the contact sheets in sheets/
   manimvox render ep01
   ```

The video is `out/ep01_why_nebulae_glow.mp4`, with subtitles in `out/ep01_why_nebulae_glow.srt`.

## What is where

| File | What it is |
|---|---|
| `episodes/ep01_why_nebulae_glow.py` | the episode: the nebula, the stars, one atom, the fall, why red, other colours |
| `episodes/ep01_why_nebulae_glow.md` | the script, written before the code, with its critique |
| `shaders/orion.wgsl` | the raymarched nebula: gas, dust, starlight, a star field with diffraction spikes |
| `tools/nebula_frames.py` | renders the shader's clips on the renderer the GPU probe picks, in this project's theme |
| `BRIEF.md` | who it is for, what they take away, how it opens and ends |
| `DIRECTION.md` | three storylines, the chosen look and motion, and the BANNED list |
| `FACTS.md` | every claim, with its source |
| `SERIES.md` | the outline |
| `research/sources.md` | the pages read, with the short quotes each claim rests on |
| `series.json` | the night-sky theme, the voice and `"experimental": ["gpu"]` |

## Credits

- Made by: Claude Code with manimvox. Voice: Kokoro (`af_heart`).
- Facts: OpenStax, *Astronomy 2e*, sections [5.5](https://openstax.org/books/astronomy-2e/pages/5-5-formation-of-spectral-lines), [20.2](https://openstax.org/books/astronomy-2e/pages/20-2-interstellar-gas) and [20.3](https://openstax.org/books/astronomy-2e/pages/20-3-cosmic-dust) (CC BY-NC-SA 4.0), and NASA Science, [Messier 42 (The Orion Nebula)](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-42/).
- Image: Hubble's Orion Nebula mosaic, [heic0601a](https://esahubble.org/images/heic0601a/). Credit: NASA, ESA, M. Robberto (Space Telescope Science Institute/ESA) and the Hubble Space Telescope Orion Treasury Project Team. [CC BY 4.0](https://esahubble.org/copyright/), cropped to 16:9. Downloaded at build time, not stored here.
