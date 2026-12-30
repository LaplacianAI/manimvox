# Blocks, charts and finishing

### Blocks

A block is a ready-made scene component, copied into your project so you own it.

```bash
manimvox add --list          # every block, with what it draws
manimvox add bar-ranking     # writes blocks/bar_ranking.py and prints the import line
```

```python
from blocks.bar_ranking import bar_ranking, grow, value_x
```

Every block is [shown below](#every-block). `manimvox add` never replaces a block already in the project; `--force` does.

### Charts

`manimvox.scenes` turns frames from Pillow, Cairo, Matplotlib, Plotly or a 3D model into a clip you place and play like any mobject, in the theme's colours.

```python
import matplotlib.pyplot as plt
from manimvox.scenes import from_matplotlib, mpl_style
with plt.rc_context(mpl_style()):
    fig, ax = plt.subplots(figsize=(9.6, 5.4)); ax.plot([1, 2, 3], [2, 5, 3])
clip = from_matplotlib(fig)   # then clip.move_to(...), self.add(clip), self.play(clip.play(), ...)
```

Install the `matplotlib` or `plotly` extra for them (see the extras table). Plotly exports through Kaleido, which needs Chrome; manimvox never downloads it for you.

### Finishing

`series.json` may hold a `post` object that `manimvox render` applies after the audio check:

```json
"post": {"music": "music/bed.mp3", "music_db": -16, "duck_db": -12, "captions": "burn", "end_card": ["Sources: FACTS.md"], "card_seconds": 3}
```

`music` is a file you provide; it loops under the narration and dips by `duck_db` while someone speaks. `captions` is `"srt"` (default) or `"burn"`. `end_card` is up to 4 lines. `manimvox join` then makes one video of the rendered episodes: a title card, then each episode with its own end card.

`"gpu": {"enabled": true, "renderer": "auto", "text": "crisp", "bloom": 0, "grain": 0, "vignette": 0}` (experimental: needs the `gpu` feature and `manimvox[gpu]`) draws an episode's GPU layers and the built-in effects. A block's `layer` puts it under Manim's picture, over it, or after it (`post`, an effect that reads the frame). `bloom`, `grain` and `vignette` go from 0 (off) to 1. With `text` `"crisp"` (the default) Manim's picture stays on top, untouched by any layer or effect; `"soft"` lets over and post layers and the effects reach it too. An episode makes one with `sky = self.gpu("nebula-bg", hue="accent")`, whose `show()`, `hide()`, `pulse()` and `set(...)` are animations on the narration clock. `renderer` is an id from `manimvox gpu status`. With no working renderer a render stops before Manim, unless you pass `--gpu-fallback`, which leaves the layers and effects out; a draft leaves them out with a warning. A final render stopped while it composites (a crash, a lost device, Ctrl-C) keeps its work: run the same `render` again and, if nothing in the project changed, it skips Manim and goes on from the last whole 10 seconds.

`"shots": {"engine": "blender", "where": "local"}` (experimental: needs the `shots` feature and Blender 4.2 or later) sets how realistic 3D shots render. `engine` is `blender` (the default) or `fake`, flat colours for tests. `where` is the target for finals: `local`, `flamenco` (with `"flamenco": {"manager": "http://farm.local:8080"}`) or `modal` (with `"modal": {"gpu": "L40S", "gpus": 10}`; needs `manimvox[modal]`). Previews and drafts render here unless `--where` says otherwise. A farm or Modal receives the shot's scene and files, so a render there asks first: pass `--yes` or set `MANIMVOX_ALLOW_UPLOAD=1`. See [Realistic 3D shots](https://laplacianai.github.io/manimvox/shots/).

## Every block

--8<-- "docs/blocks-gallery.md"
