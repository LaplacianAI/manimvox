# GPU layers (experimental)

A GPU layer is a shader, drawn on every frame under, over or after Manim's picture: light, glow, clouds, a field, fine grain, a full-frame effect. Manim still draws everything the viewer reads, and with the default settings it stays on top, untouched. GPU layers are experimental: they are off unless you turn them on, and they may change.

## Turn them on

```bash
pip install "manimvox[gpu]"          # wgpu, and playwright for the Chromium fallback
manimvox experimental on gpu         # in the project folder: adds "gpu" to series.json's "experimental"
manimvox gpu status                  # which renderers work here, and which one auto picks
```

Then turn the layers on in `series.json`:

```json
"post": {"gpu": {"enabled": true, "bloom": 0.3}}
```

The keys (`renderer`, `text`, `bloom`, `grain`, `vignette`) are in [Configuration](configuration.md). An agent never turns the feature on by itself: its tools only list experimental features, and the skills tell it to ask you first.

`gpu status` tries each renderer with a small test frame. `auto` picks wgpu on a GPU (through Vulkan, Metal, D3D12 or OpenGL), then wgpu on a CPU driver such as Mesa llvmpipe, then headless Chromium (WebGPU on SwiftShader, after `playwright install chromium`). A GPU is fast; a CPU driver or Chromium works anywhere but is many times slower, so a long final render can take a while there.

## Use one in an episode

```python
sky = self.gpu("nebula-bg", hue="accent", shown=False)
self.say("Far from any star, the gas is dark.", sky.show())
self.say("Until a hot star lights it from inside.", sky.pulse())
self.say("Then the colour tells you the element.", sky.set(hue="warn"))
```

`self.gpu(name, **values)` returns a handle; its `show()`, `hide()`, `pulse()` and `set(...)` are animations, so they go into `say`, `steps` or `play` and happen when the line is spoken. A value is a number or a theme role name, so a layer always matches the theme. The block's `layer` says where it sits: `under` the picture, `over` it, or `post` (an effect that reads the frame).

`draft` and `render` draw the layers around Manim's picture. A draft with no working renderer leaves them out with a warning; a render stops before Manim, unless you pass `--gpu-fallback` to make the video without them. A final render stopped while it draws the layers keeps its work: run the same `render` again and it goes on from the last whole 10 seconds.

## Preview a block

```bash
manimvox gpu preview nebula-bg --time 2 --set hue=violet --set intensity=0.8
```

draws one frame of the block in this project's theme and effects (the effects only while `post.gpu` is on, as in a render), on its renderer, to `build/gpu_preview/nebula-bg@2s-<hash>.png` (the hash stands for the values, so each set of values keeps its own file), in a second or two and without Manim. Preview a few `--time` values to see the motion. The agent tool is `preview_gpu_block`.

## Your own blocks

`manimvox add nebula-bg` copies the block into `blocks/nebula-bg/`, where it wins over the bundled one: change its shader and preview it again. To write a new one, copy a block's folder under a new name and follow [Writing a GPU block](https://github.com/LaplacianAI/manimvox/blob/main/skills/manimvox-blocks/references/writing-a-gpu-block.md): the `block.json` fields, the shader's `fn shade(uv)`, what it can read (time, seed, the theme's colours, its own values) and the rules that keep it in the theme. `manimvox blocks check blocks/NAME` checks the folder, and `gpu preview` compiles the shader and names the line of any error.

A block's `block.py` is Python and runs when the block is checked or used, like any block: use only blocks you trust. The shader runs on the GPU and cannot read files.

## When something goes wrong

| What you see | What to do |
|---|---|
| `GPU layers are experimental and off` | `manimvox experimental on gpu`, or set `MANIMVOX_EXPERIMENTAL=gpu` |
| `no renderer works here` | read each renderer's reason in `manimvox gpu status`; install the extra, a GPU or CPU driver, or `playwright install chromium` |
| `wgpu rejected the shader ... wgsl:70:53` | the line counts the whole module, header included: search `block.wgsl` for the text shown under it |
| a render is slow | `gpu status` shows a CPU driver or Chromium; a real GPU is far faster |
| bloom barely shows | bloom glows from light above the background, so it is faint on a light theme; use grain or a vignette |
