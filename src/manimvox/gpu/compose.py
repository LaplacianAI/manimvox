"""Draw an episode's GPU layers under Manim's picture (issue #77, section 7.2; experimental, feature "gpu").

Manim renders the episode with a clear background (a .mov with alpha) and writes the GPU timeline
(build/<stem>/gpu.json). For every frame, at t = i / fps, `compose` paints the theme's background and ground, then
each layer the timeline has on screen at t (in the order the episode made them, each at its opacity, brightness
and uniform values then), then Manim's frame over them, and writes the result with the narration to an MP4. With no
backend (no renderer works and the caller chose to fall back) the layers are left out and the rest is the same.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import numpy as np

from .backend import Backend, GpuLayer
from .timeline import Layer, state


def ground_rgb(theme, size: tuple[int, int]) -> np.ndarray:
    """The theme's background with its ground texture, (h, w, 3) float32: what the kit's ground mobject draws."""
    from PIL import Image

    from ..kit.ground import _rgb, ground_pixels

    w, h = size
    g = theme.ground
    if not g or g["kind"] == "solid":
        return np.broadcast_to(_rgb(theme["bg"]), (h, w, 3)).astype(np.float32)
    px = ground_pixels(g["kind"], g["amount"], theme["bg"], theme["ink"])
    if px.shape[1::-1] != (w, h):
        px = np.asarray(Image.fromarray(px).resize((w, h), Image.BILINEAR))
    return px.astype(np.float32)


def shaders(layers: list[Layer], roots: list[Path]) -> dict[str, tuple[str, tuple[dict, ...]]]:
    """Block name -> (WGSL body, uniforms) for every block the layers use."""
    from ..blocks import get_block_multi, gpu_shader_file

    out = {}
    for lay in layers:
        if lay.block not in out:
            b = get_block_multi(lay.block, roots)
            data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
            out[lay.block] = (gpu_shader_file(b.path, data).read_text(encoding="utf-8"), tuple(data.get("uniforms", ())))
    return out


def compose(src: Path, layers: list[Layer], theme, dst: Path, backend: Backend | None, roots: list[Path],
            progress: Callable[[int], None] | None = None) -> int:
    """Write `dst`: `src` (Manim's clear render) over the theme's ground and the GPU `layers`, with `src`'s sound.
    Returns the number of frames. On any failure `dst` is removed."""
    from ..post.audio import read_audio
    from ..post.encode import Writer, frames, video_info
    from .theme import ThemeUniform

    w, h, fps = video_info(src)
    fps = Fraction(fps).limit_denominator(1001)  # the rate Writer encodes at, so both clocks agree
    base = ground_rgb(theme, (w, h))
    code = shaders(layers, roots) if backend is not None else {}
    tu = ThemeUniform.from_theme(theme)
    out = Writer(dst, (w, h), fps)
    n = 0
    try:
        out.audio(read_audio(src))
        for _t, rgba in frames(src, fmt="rgba"):
            t = float(n / fps)  # frames count, not the container's timestamps: the timeline is on Manim's clock
            img = base.copy()
            for lay in layers if backend is not None else ():
                s = state(lay, t)
                if s.opacity <= 0:
                    continue
                shader, uniforms = code[lay.block]
                drawn = backend.render([GpuLayer(shader, "under", uniforms, s.values, lay.seed)], tu, (w, h),
                                       time=t, dt=float(1 / fps))
                px = np.frombuffer(drawn, np.uint8).reshape(h, w, 4).astype(np.float32)
                a = px[..., 3:] * (s.opacity / 255.0)
                img += (np.minimum(px[..., :3] * s.gain, 255.0) - img) * a
            a = rgba[..., 3:].astype(np.float32) / 255.0
            img = img * (1.0 - a) + rgba[..., :3]  # Manim's clear render is premultiplied (cairo ARGB32)
            out.add(np.clip(img + 0.5, 0, 255).astype(np.uint8))
            n += 1
            if progress is not None:
                progress(n)
        out.sync()
        out.close()
    except BaseException:
        out.abort()
        Path(dst).unlink(missing_ok=True)
        raise
    return n
