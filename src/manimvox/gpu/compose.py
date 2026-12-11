"""Draw an episode's GPU layers and effects around Manim's picture (issue #77, sections 6.3 and 7.2; experimental,
feature "gpu").

Manim renders the episode with a clear background (a .mov with alpha) and writes the GPU timeline
(build/<stem>/gpu.json). For every frame, at t = i / fps, `compose` builds the picture in this order:

    text "crisp" (default): ground, under layers, over layers, post layers, effects, then Manim on top, untouched
    text "soft":            ground, under layers, Manim, over layers, post layers, effects

Each layer is drawn at its opacity, brightness and uniform values at t, in the order the episode made it; the
effects are post.gpu's bloom, grain and vignette (`passes`). The result is written with the narration to an MP4. With
no backend (no renderer works and the caller chose to fall back) the layers and effects are left out.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

import numpy as np

from .backend import Backend, GpuLayer
from .header import LAYERS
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
        px = np.asarray(Image.fromarray(px).resize((w, h), Image.BICUBIC))  # as Manim scales an ImageMobject
    return px.astype(np.float32)


def shaders(layers: list[Layer], roots: list[Path]) -> dict[str, tuple[str, tuple[dict, ...], str]]:
    """Block name -> (WGSL body, uniforms, placement: under, over or post) for every block the layers use."""
    from ..blocks import get_block_multi, gpu_shader_file

    out = {}
    for lay in layers:
        if lay.block not in out:
            b = get_block_multi(lay.block, roots)
            data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
            where = data.get("layer", "under")
            if where not in LAYERS:  # drawn nowhere otherwise, without a word
                raise ValueError(f"block {lay.block!r} has layer {where!r}; it must be one of {', '.join(LAYERS)}")
            out[lay.block] = (gpu_shader_file(b.path, data).read_text(encoding="utf-8"), tuple(data.get("uniforms", ())),
                              where)
    return out


def _rgba(img: np.ndarray) -> bytes:
    """An (h, w, 3) float frame as opaque sRGB RGBA bytes, the input a post pass reads."""
    rgb = np.clip(img + 0.5, 0, 255).astype(np.uint8)
    return np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)]).tobytes()


def compose(src: Path, layers: list[Layer], theme, dst: Path, backend: Backend | None, roots: list[Path],
            progress: Callable[[int], None] | None = None, text: str = "crisp",
            effects: dict[str, float] | None = None) -> int:
    """Write `dst`: `src` (Manim's clear render) with the theme's ground, the GPU `layers` and the `effects` (name ->
    amount, see `passes`), stacked as `text` says, with `src`'s sound. Returns the number of frames. On any failure
    `dst` is removed."""
    from ..post.audio import read_audio
    from ..post.encode import Writer, frames, video_info
    from .passes import chain
    from .theme import ThemeUniform

    if text not in ("crisp", "soft"):
        raise ValueError(f"text must be crisp or soft, got {text!r}")
    w, h, fps = video_info(src)
    fps = Fraction(fps).limit_denominator(1001)  # the rate Writer encodes at, so both clocks agree
    dt = float(1 / fps)
    base = ground_rgb(theme, (w, h))
    code = shaders(layers, roots) if backend is not None else {}
    placed = {where: [lay for lay in layers if code and code[lay.block][2] == where] for where in ("under", "over", "post")}
    post_fx = chain(effects or {}) if backend is not None else []
    tu = ThemeUniform.from_theme(theme)

    def stack(img: np.ndarray, lays: list[Layer], t: float) -> np.ndarray:
        """Draw each layer on its own and lay it over `img` at its opacity and brightness."""
        for lay in lays:
            s = state(lay, t)
            if s.opacity <= 0:
                continue
            shader, uniforms, where = code[lay.block]
            # drawn alone (no input frame), so under and over give the same pixels; the stacking order places it
            drawn = backend.render([GpuLayer(shader, where, uniforms, s.values, lay.seed)], tu, (w, h), time=t, dt=dt)
            px = np.frombuffer(drawn, np.uint8).reshape(h, w, 4).astype(np.float32)
            a = px[..., 3:] * (s.opacity / 255.0)
            img += (np.minimum(px[..., :3] * s.gain, 255.0) - img) * a
        return img

    # Each post layer and the effects pass read the frame as 8-bit sRGB (what a backend takes), so the frame is
    # rounded once per post layer on screen, plus once for the effects; the effects run last, with grain last of
    # all, which dithers the rounding. Under and over layers mix in floats.
    def post(img: np.ndarray, t: float) -> np.ndarray:
        """Post layers, each mixed in by its opacity and its own alpha (a pulse strengthens a layer shown in part,
        never past the effect itself), then the effects."""
        for lay in placed["post"]:
            s = state(lay, t)
            if s.opacity <= 0:
                continue
            shader, uniforms, _ = code[lay.block]
            drawn = backend.render([GpuLayer(shader, "post", uniforms, s.values, lay.seed)], tu, (w, h), time=t, dt=dt,
                                   manim=_rgba(img))
            px = np.frombuffer(drawn, np.uint8).reshape(h, w, 4).astype(np.float32)
            k = min(1.0, s.opacity * s.gain) * px[..., 3:] / 255.0
            img = img + (px[..., :3] - img) * k
        if post_fx:
            drawn = backend.render(post_fx, tu, (w, h), time=t, dt=dt, manim=_rgba(img))
            img = np.frombuffer(drawn, np.uint8).reshape(h, w, 4)[..., :3].astype(np.float32)
        return img

    def manim_over(img: np.ndarray, rgba: np.ndarray) -> np.ndarray:
        a = rgba[..., 3:].astype(np.float32) / 255.0
        return img * (1.0 - a) + rgba[..., :3]  # Manim's clear render is premultiplied (cairo ARGB32)

    out = Writer(dst, (w, h), fps)
    n = 0
    try:
        out.audio(read_audio(src))
        for _t, rgba in frames(src, fmt="rgba"):
            t = float(n / fps)  # frames count, not the container's timestamps: the timeline is on Manim's clock
            img = stack(base.copy(), placed["under"], t)
            if text == "soft":
                img = manim_over(img, rgba)
            img = post(stack(img, placed["over"], t), t)
            if text == "crisp":
                img = manim_over(img, rgba)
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
