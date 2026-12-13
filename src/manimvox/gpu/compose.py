"""Draw an episode's GPU layers and effects around Manim's picture (issue #77, sections 6.3 and 7.2; experimental,
feature "gpu").

Manim renders the episode with a clear background (a .mov with alpha) and writes the GPU timeline
(build/<stem>/gpu.json). For every frame, at t = i / fps, `compose` builds the picture in this order:

    text "crisp" (default): ground, shots, under layers, over layers, post layers, effects, then Manim on top
    text "soft":            ground, shots, under layers, Manim, over layers, post layers, effects

Shots (realistic 3D shots, feature "shots") are frames a 3D engine has already rendered, each laid over the ground
in its place (the whole frame, or a box) at its opacity; they need no GPU renderer.

Each layer is drawn at its opacity, brightness and uniform values at t, in the order the episode made it; the
effects are post.gpu's bloom, grain and vignette (`passes`). The result is written with the narration to an MP4. With
no backend (no renderer works and the caller chose to fall back) the layers and effects are left out.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from ..shots.timeline import ShotUse
from .backend import Backend, GpuLayer
from .header import LAYERS
from .timeline import Layer, state

CHUNK = 300  # frames a chunk: 10 s at 30 fps, so an interrupted render loses at most that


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


@dataclass
class ShotFrames:
    """One shot's rendered frames and where they go: `use` says when and how strongly (show, hide), `rect` where in
    pixels (left, top, width, height), and `folder` holds 00001.png on, `fps` of them a second."""
    use: ShotUse
    folder: Path
    fps: int
    frames: int
    rect: tuple[int, int, int, int]

    def pixels(self, t: float, cache: dict) -> np.ndarray:
        """The frame to draw at `t`, (h, w, 3) float32 at the rect's size; the last one read is kept in `cache`."""
        from PIL import Image

        n = self.use.frame(t, self.fps, self.frames)
        key = (str(self.folder), n)
        if cache.get(id(self), (None,))[0] != key:
            img = Image.open(self.folder / f"{n:05d}.png").convert("RGB")
            w, h = self.rect[2:]
            if img.size != (w, h):
                img = img.resize((w, h), Image.LANCZOS)
            cache[id(self)] = (key, np.asarray(img, np.float32))
        return cache[id(self)][1]


def _rgba(img: np.ndarray) -> bytes:
    """An (h, w, 3) float frame as opaque sRGB RGBA bytes, the input a post pass reads."""
    rgb = np.clip(img + 0.5, 0, 255).astype(np.uint8)
    return np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)]).tobytes()


class Drawing:
    """How every frame of one picture is drawn: the theme's ground, the GPU `layers` stacked by placement, then the
    `effects` (name -> amount, see `passes`), with Manim's picture placed as `text` says. With no backend the
    layers and effects are left out. `frame` draws one; `compose` and the block preview both use it."""

    def __init__(self, layers: list[Layer], theme, backend: Backend | None, roots: list[Path],
                 size: tuple[int, int], text: str = "crisp", effects: dict[str, float] | None = None,
                 shots: list[ShotFrames] | None = None):
        from .passes import chain
        from .theme import ThemeUniform

        if text not in ("crisp", "soft"):
            raise ValueError(f"text must be crisp or soft, got {text!r}")
        self.layers, self.backend, self.size, self.text, self.effects = layers, backend, size, text, effects or {}
        self.base = ground_rgb(theme, size)
        self.code = shaders(layers, roots) if backend is not None else {}
        self.placed = {where: [lay for lay in layers if self.code and self.code[lay.block][2] == where]
                       for where in ("under", "over", "post")}
        self.post_fx = chain(self.effects) if backend is not None else []
        self.tu = ThemeUniform.from_theme(theme)
        self.shots, self._shot_cache = list(shots or ()), {}

    def _shots(self, img: np.ndarray, t: float) -> np.ndarray:
        """Each shot's frame at `t` over `img`, in its rect, at its opacity."""
        for sh in self.shots:
            k = sh.use.opacity(t)
            if k <= 0:
                continue
            x, y, w, h = sh.rect
            region = img[y:y + h, x:x + w]
            region += (sh.pixels(t, self._shot_cache) - region) * k
        return img

    def _stack(self, img: np.ndarray, lays: list[Layer], t: float, dt: float) -> np.ndarray:
        """Draw each layer on its own and lay it over `img` at its opacity and brightness."""
        w, h = self.size
        for lay in lays:
            s = state(lay, t)
            if s.opacity <= 0:
                continue
            shader, uniforms, where = self.code[lay.block]
            # drawn alone (no input frame), so under and over give the same pixels; the stacking order places it
            drawn = self.backend.render([GpuLayer(shader, where, uniforms, s.values, lay.seed)], self.tu, (w, h),
                                        time=t, dt=dt)
            px = np.frombuffer(drawn, np.uint8).reshape(h, w, 4).astype(np.float32)
            a = px[..., 3:] * (s.opacity / 255.0)
            img += (np.minimum(px[..., :3] * s.gain, 255.0) - img) * a
        return img

    # Each post layer and the effects pass read the frame as 8-bit sRGB (what a backend takes), so the frame is
    # rounded once per post layer on screen, plus once for the effects; the effects run last, with grain last of
    # all, which dithers the rounding. Under and over layers mix in floats.
    def _post(self, img: np.ndarray, t: float, dt: float) -> np.ndarray:
        """Post layers, each mixed in by its opacity and its own alpha (a pulse strengthens a layer shown in part,
        never past the effect itself), then the effects."""
        w, h = self.size
        for lay in self.placed["post"]:
            s = state(lay, t)
            if s.opacity <= 0:
                continue
            shader, uniforms, _ = self.code[lay.block]
            drawn = self.backend.render([GpuLayer(shader, "post", uniforms, s.values, lay.seed)], self.tu, (w, h),
                                        time=t, dt=dt, manim=_rgba(img))
            px = np.frombuffer(drawn, np.uint8).reshape(h, w, 4).astype(np.float32)
            k = min(1.0, s.opacity * s.gain) * px[..., 3:] / 255.0
            img = img + (px[..., :3] - img) * k
        if self.post_fx:
            drawn = self.backend.render(self.post_fx, self.tu, (w, h), time=t, dt=dt, manim=_rgba(img))
            img = np.frombuffer(drawn, np.uint8).reshape(h, w, 4)[..., :3].astype(np.float32)
        return img

    @staticmethod
    def _manim_over(img: np.ndarray, rgba: np.ndarray) -> np.ndarray:
        a = rgba[..., 3:].astype(np.float32) / 255.0
        return img * (1.0 - a) + rgba[..., :3]  # Manim's clear render is premultiplied (cairo ARGB32)

    def frame(self, t: float, dt: float, rgba: np.ndarray | None = None) -> np.ndarray:
        """The (h, w, 3) uint8 frame at time `t`, with Manim's premultiplied `rgba` placed by `text`, or none."""
        img = self._stack(self._shots(self.base.copy(), t), self.placed["under"], t, dt)
        if self.text == "soft" and rgba is not None:
            img = self._manim_over(img, rgba)
        img = self._post(self._stack(img, self.placed["over"], t, dt), t, dt)
        if self.text == "crisp" and rgba is not None:
            img = self._manim_over(img, rgba)
        return np.clip(img + 0.5, 0, 255).astype(np.uint8)


def compose(src: Path, layers: list[Layer], theme, dst: Path, backend: Backend | None, roots: list[Path],
            progress: Callable[[int], None] | None = None, text: str = "crisp",
            effects: dict[str, float] | None = None, chunks: Path | None = None, key: str = "",
            note: Callable[[str], None] | None = None, shots: list[ShotFrames] | None = None) -> int:
    """Write `dst`: `src` (Manim's clear render) with the theme's ground, the GPU `layers` and the `effects` (name ->
    amount, see `passes`), stacked as `text` says, with `src`'s sound. Returns the number of frames. On any failure
    `dst` is removed.

    With `chunks`, a folder, the frames are written there CHUNK at a time and joined at the end, and a chunk already
    there from an earlier, interrupted call with the same `key` (what the caller knows of `src`) and the same
    drawing (layers, theme, effects, renderer, shaders) is kept rather than drawn again."""
    from ..post.audio import read_audio
    from ..post.encode import Writer, frames, video_info

    if text not in ("crisp", "soft"):
        raise ValueError(f"text must be crisp or soft, got {text!r}")
    w, h, fps = video_info(src)
    fps = Fraction(fps).limit_denominator(1001)  # the rate Writer encodes at, so both clocks agree
    dt = float(1 / fps)
    d = Drawing(layers, theme, backend, roots, (w, h), text, effects, shots)

    def draw(n: int, rgba: np.ndarray) -> np.ndarray:
        return d.frame(float(n / fps), dt, rgba)  # frames count, not the container's timestamps: Manim's clock

    if chunks is not None:
        drawing = json.dumps([key, [asdict(lay) for lay in layers], d.tu.pack().hex(),
                              hashlib.sha256(d.base.tobytes()).hexdigest(), text, effects or {},
                              getattr(backend, "name", None),
                              getattr(backend, "adapter", None), sorted(d.code.items()), [w, h], str(fps), CHUNK,
                              [[asdict(sh.use), str(sh.folder), sh.fps, sh.frames, sh.rect] for sh in d.shots]],
                             sort_keys=True, default=str)
        return _compose_chunked(src, dst, chunks, hashlib.sha256(drawing.encode()).hexdigest(), (w, h), fps, draw,
                                progress, note or (lambda line: None))
    out = Writer(dst, (w, h), fps)
    n = 0
    try:
        out.audio(read_audio(src))
        for _t, rgba in frames(src, fmt="rgba"):
            out.add(draw(n, rgba))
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


def done_chunks(chunks: Path) -> int:
    """How many whole chunks are in `chunks`: the frames before the first missing one are CHUNK times that."""
    n = 0
    while (chunks / f"{n:05d}.mp4").is_file():
        n += 1
    return n


def _compose_chunked(src: Path, dst: Path, chunks: Path, digest: str, size: tuple[int, int], fps: Fraction,
                     draw: Callable[[int, np.ndarray], np.ndarray], progress: Callable[[int], None] | None,
                     note: Callable[[str], None]) -> int:
    from ..post.audio import read_audio
    from ..post.encode import ChunkWriter, frames, join_chunks
    from ..post.options import PostError

    stamp = chunks / "key"
    if not stamp.is_file() or stamp.read_text(encoding="utf-8") != digest:  # another drawing: start again
        if done_chunks(chunks):
            note("gpu: the layers, theme, effects or renderer changed, so every frame is drawn again")
        shutil.rmtree(chunks, ignore_errors=True)
        chunks.mkdir(parents=True, exist_ok=True)
        for old in chunks.glob("*.mp4"):  # whatever rmtree could not take
            old.unlink(missing_ok=True)
        tmp = chunks / "key.tmp"
        tmp.write_text(digest, encoding="utf-8")
        tmp.replace(stamp)  # whole or not at all
    from ..post.encode import frame_count

    keep = done_chunks(chunks)
    total = frame_count(src) if keep else 0
    for i in range(keep):  # a kept chunk is trusted only whole: CHUNK frames, or the very end of the video
        try:
            whole = frame_count(chunks / f"{i:05d}.mp4") == min(CHUNK, total - i * CHUNK)
        except PostError:  # unreadable: not whole
            whole = False
        if not whole:
            for j in range(i, keep):
                (chunks / f"{j:05d}.mp4").unlink(missing_ok=True)
            keep = i
            break
    if keep:
        note(f"gpu: {sum(frame_count(chunks / f'{i:05d}.mp4') for i in range(keep))} frames already composited "
             "are kept")
    part = chunks / "part.mp4"
    part.unlink(missing_ok=True)  # a chunk cut short by the last failure
    writer, n = None, 0
    try:
        for _t, rgba in frames(src, fmt="rgba"):
            if n // CHUNK >= keep:  # an earlier call drew every frame before this chunk
                if writer is None:
                    writer = ChunkWriter(part, size, fps)
                writer.add(draw(n, rgba))
                if (n + 1) % CHUNK == 0:
                    writer.close()
                    part.replace(chunks / f"{n // CHUNK:05d}.mp4")  # whole, so only now under its name
                    writer = None
            n += 1
            if progress is not None:
                progress(n)
        if writer is not None:
            writer.close()
            part.replace(chunks / f"{n // CHUNK:05d}.mp4")
            writer = None
        if n == 0:
            raise PostError(f"{Path(src).name} has no frames to composite")
        parts = [chunks / f"{i:05d}.mp4" for i in range(done_chunks(chunks))]
        return join_chunks(parts, read_audio(src), dst, fps)
    except BaseException:
        if writer is not None:
            writer.abort()
        part.unlink(missing_ok=True)
        Path(dst).unlink(missing_ok=True)
        raise
