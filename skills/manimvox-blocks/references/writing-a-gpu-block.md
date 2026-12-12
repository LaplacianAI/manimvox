# Writing a GPU block (experimental)

A GPU block is a WGSL shader that manimvox draws under, over or after Manim's picture, on every frame, on the narration clock. Use one for what Manim draws badly: light, glow, clouds, fields, fine grain, a full-frame effect. Keep text, diagrams and anything the viewer must read in Manim.

GPU blocks need the experimental feature `gpu`. Turn it on, or `post.gpu`, only after asking the user ([experimental features](../../manimvox-cli/SKILL.md#experimental-features)).

## Start from a copy

```bash
manimvox add nebula-bg          # copies blocks/nebula-bg/: block.json, block.py, block.wgsl
cp -r blocks/nebula-bg blocks/aurora
```

Then, in `blocks/aurora/`, set `"name": "aurora"` in `block.json` (it must equal the folder name: a-z, 0-9 and single hyphens), rename the function in `block.py` and in `block.json`'s `"function"`, and rewrite `block.wgsl`. A block in the project's `blocks/` folder wins over a bundled one of the same name, so editing `blocks/nebula-bg/` itself changes the nebula for this project.

An episode uses it by name. There is nothing to import:

```python
sky = self.gpu("aurora", hue="teal", intensity=0.5, shown=False)
self.say("The sky lights up.", sky.show())
self.say("A flare.", sky.pulse())
self.play(sky.set(intensity=0.2, run_time=2))
```

## The folder

| File | What it holds |
|---|---|
| `block.json` | The contract below. |
| `block.wgsl` | The shader: one `fn shade`. The file name is `block.json`'s `"shader"`. |
| `block.py` | A function named by `"function"`, taking the uniforms as parameters and checking them, with a docstring. Renders never call it; `manimvox blocks check` does. |

## `block.json`

```json
{
  "name": "aurora",
  "kind": "gpu",
  "layer": "under",
  "shader": "block.wgsl",
  "function": "aurora",
  "helpers": [],
  "description": "Slow curtains of light behind the scene, in a theme colour (GPU layer, experimental).",
  "tags": ["background", "gpu", "ambient"],
  "parameters": [
    {"name": "intensity", "description": "how bright the curtains are, 0 to 1"},
    {"name": "hue", "description": "the theme colour of the light, a role name such as teal"}
  ],
  "uniforms": [
    {"name": "intensity", "type": "f32", "default": 0.5, "min": 0, "max": 1},
    {"name": "hue", "type": "role", "default": "teal"}
  ],
  "events": ["show", "hide", "pulse"],
  "returns": "A dict naming the layer and its uniform values"
}
```

- `layer`: `under` (below Manim's picture), `over` (above it), or `post` (reads the frame drawn so far and returns a new one: an effect). With the default `post.gpu.text: "crisp"`, Manim's picture always goes on last, untouched, so `over` and `post` layers change only what is around it; `"soft"` lets them reach it.
- `uniforms` are the block's only inputs, by name: `f32` and `i32` (with `min` and `max`), `vec2`, `vec3`, and `role` (a theme role name, packed as its colour). Names are lowercase and may not be `block`, `shown`, `seed`, `run_time` or `rate`. Give every uniform a `default`; one without must be set by every episode that uses the block. `parameters` describes each one for people.
- `events`: the verbs the episode may use, from `show`, `hide` and `pulse` (`set` is always there). Only `f32` uniforms ease with `set(run_time=...)`; the rest change at once.

## The shader

Write one function. The runtime adds the rest (the structs, the bindings, the stages and the compositing):

```wgsl
fn shade(uv: vec2<f32>) -> vec4<f32> {
  // uv: (0, 0) is the top left, (1, 1) the bottom right
  // return premultiplied linear RGBA: colour already multiplied by alpha
}
```

What it can read:

| Name | What it is |
|---|---|
| `frame.time`, `frame.dt` | Seconds on the narration clock, and one frame's length. The only clock. |
| `frame.res` | The frame size in pixels. |
| `frame.stage` | The safe stage where Manim draws its content, as (left, top, right, bottom) in uv. |
| `frame.seed` | The layer's seed (`self.gpu(..., seed=N)`). The only source of randomness. |
| `theme.bg`, `theme.ink`, `theme.accent`, ... | Every theme role as a linear `vec4`: bg, panel, panel2, line, ink, muted, accent, ok, warn, error, code_bg, blue, orange, violet, pink, teal. |
| `theme.calm`, `theme.bg_luma` | 1 for a calm theme (less motion), else 0; how light the background is, 0 to 1. |
| `params.<name>` | Each uniform; a `role` uniform is a linear `vec4` colour (`params.hue.rgb`). |
| `srgb_to_linear`, `linear_to_srgb` | Colour conversions. |
| `manim_tex` | `post` layers only: the frame so far, straight sRGB, read with `textureLoad(manim_tex, vec2<i32>(uv * frame.res), 0)`. |

Rules, so a frame looks right in every theme and is the same on every run:

- **Colours only from the theme**: `theme.<role>` or a `role` uniform. No colour written into the shader (no `vec3(1.0, 0.2, 0.3)` as a colour, no hex).
- **Time only from `frame.time`, randomness only from `frame.seed`** and the pixel or cell (hash them, as `nebula-bg`'s `hash2` does). Nothing carries over from one frame to the next.
- **Calm themes move less**: scale speed and flicker down with `theme.calm`.
- **Light backgrounds take no glow**: on a light theme (`theme.bg_luma` near 1) blend towards a colour rather than adding light.
- **Leave the content readable**: soften what you draw inside `frame.stage`, where Manim puts its text.
- An `under` or `over` layer is drawn on its own and cannot read `manim_tex`; a block that does is refused. Return alpha below 1 where the layer should let what is under it show.

A `post` block that tints the frame towards a theme colour, with the uniforms `hue` (`role`) and `amount` (`f32`, 0 to 1):

```wgsl
fn shade(uv: vec2<f32>) -> vec4<f32> {
  let px = vec2<i32>(uv * frame.res);
  let c = srgb_to_linear(textureLoad(manim_tex, px, 0).rgb);
  return vec4<f32>(mix(c, params.hue.rgb * dot(c, vec3<f32>(0.2126, 0.7152, 0.0722)), params.amount), 1.0);
}
```

## Check it

```bash
manimvox blocks check blocks/aurora                       # block.json, the uniforms, block.py
manimvox gpu preview aurora --time 2 --set hue=accent      # compiles and draws one frame, in seconds
manimvox draft EP                                         # the block in the episode, under the narration
```

`gpu preview` (the `preview_gpu_block` tool without a shell) draws one frame of the block as the episode would show it: this project's theme and ground, the block at full opacity with the values you `--set` (a number, `0.5,0.5` for a `vec2` or `vec3`, or a role name), then `post.gpu`'s effects while `post.gpu` is on, on `post.gpu`'s renderer. It prints the PNG it wrote under `build/gpu_preview/` (or `--out FILE`), named for the time and the values; read that image. Preview two or three `--time` values to see the motion. The project's `blocks/aurora/` wins over a bundled block of the same name. A post layer has no Manim picture in a preview, so it reads the ground alone.

A WGSL error stops the preview, or a draft after Manim has rendered, as `wgpu rejected the shader` with the line it found wrong. Its line number counts from the top of the whole module, header included, so search for the line's text in `block.wgsl`.

Preview in a dark and a light theme, and with the theme's `"style": "calm"`, then look at the draft's contact sheets before the final render.
