# Why rockets drop their stages

A two-minute explainer for curious adults. A Saturn V weighs nearly three thousand tonnes on the pad, and less than a twentieth of that can reach orbit. Why does it throw so much of itself away? The video treats Apollo 11's rocket as a budget of kilograms, and every number in it is NASA's or worked out from NASA's.

It is the first gallery video with manimvox's **realistic 3D shots** (experimental): the lift-off, a look inside the rocket and the moment the first stage lets go are rendered by Blender, 20 seconds in all. The rest is drawn by Manim.

**Made by Claude Code with manimvox 0.14.0.** A person chose the topic and how much footage to have, reviewed the drafts and sent the lift-off's smoke back until it behaved like a real launch.

## Make it

You need [Blender](https://www.blender.org/download/) 4.4 or later (this was made with 5.3.1) and manimvox 0.14.0 or later with the offline voice: `uv tool install "manimvox[kokoro]"`. `series.json` already turns on the experimental `shots` feature.

The models are not committed. Each is built by a script in `research/models/`, and the sky by `tools/sky.py`. In this folder (on a Mac, `blender` is `/Applications/Blender.app/Contents/MacOS/Blender`):

```bash
blender -b --factory-startup --python tools/sky.py
for m in blast first inside launch pad upper; do manimvox assets add make:$m -y; done
manimvox draft ep01      # minutes: look at the contact sheets in sheets/
manimvox render ep01     # hours: see below
```

The video is `out/ep01_rocket_stages.mp4`, with subtitles in `out/ep01_rocket_stages.srt`.

**The final took 5.2 hours of rendering on an Apple M1** (7-core GPU), at 64 Cycles samples:

| Shot | Frames | Time | A frame |
|---|---|---|---|
| `liftoff` | 212 | 3.9 h | 20 s at first, about 2 minutes once the smoke fills the picture |
| `inside` | 154 | 0.5 h | 12 s |
| `letgo` | 243 | 0.8 h | 12 s |

`manimvox render` uses 128 samples, which takes longer. To render at 64 as we did, run `tools/render64.py` with a Python that has manimvox: `uv run --no-project --with "manimvox[kokoro]" python tools/render64.py render ep01 --where local`. On a laptop, plug it in and keep the lid open: a closed lid puts it to sleep. If it stops, the same command goes on from the last finished frame.

## What is where

| File | What it is |
|---|---|
| `episodes/ep01_rocket_stages.py` | the episode: the drawn rocket, the narration and where each shot comes in |
| `episodes/ep01_rocket_stages.md` | the script, written before the code |
| `shots/*.json` | the three realistic shots, and the project's own light presets |
| `research/models/` | the scripts that build the rocket, the pad and what the smoke comes off |
| `tools/sky.py` | draws the stars and the edge of the Earth |
| `tools/render64.py` | renders the final at 64 samples |
| `BRIEF.md`, `DIRECTION.md`, `SERIES.md` | the brief, three storylines and the one chosen, the outline |
| `FACTS.md` | every claim, with its source |

## Credits

- Made by: Claude Code with manimvox. Voice: Kokoro (`af_heart`).
- Rocket, pad and sky: made for this video, CC0. The rocket is a simplified model built to NASA's dimensions; the fire, the smoke and the fall are simulated for their look.
- Facts: NASA SP-4029, *Apollo by the Numbers*; NASA SP-4012, *NASA Historical Data Book*, vol. III; NASA Glenn, [Ideal Rocket Equation](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/ideal-rocket-equation); Dresia et al., 2020, [arXiv:2009.01664](https://arxiv.org/abs/2009.01664). `FACTS.md` links each table.
