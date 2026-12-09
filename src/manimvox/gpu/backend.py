"""The small interface every GPU backend implements (issue #77, section 7), and the pass preparation they share.

A backend takes a list of `GpuLayer`, a `ThemeUniform`, a size and an optional Manim frame (straight-alpha sRGB RGBA
bytes) and returns the composited frame as straight-alpha sRGB RGBA bytes. Layers run in order, each one composited
under or over everything drawn so far (the Manim frame first), so an `under` layer always ends up below the Manim
frame and an `over` layer above it. Nothing here imports `wgpu` or `playwright`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .header import build_shader, pack_frame, pack_params
from .theme import ThemeUniform, stage_rect

# WebGPU's default maxTextureDimension2D: every adapter must take at least this, so a frame of this size draws the
# same everywhere. manimvox renders at 1080p (4K at most), well inside it; a larger frame would depend on one
# adapter's higher limit, so it is refused rather than drawn on some machines and not others.
MAX_SIDE = 8192


@dataclass(frozen=True)
class GpuLayer:
    """One shader: the WGSL body (defines `fn shade`), where it sits, its uniforms and their values, and its seed."""

    shader: str
    layer: str = "under"
    uniforms: tuple[dict, ...] = ()
    values: dict = field(default_factory=dict)
    seed: int = 0


@dataclass(frozen=True)
class Pass:
    """Everything one render pass needs, as plain data: the module text and the three uniform buffers."""

    wgsl: str
    frame: bytes
    theme: bytes
    params: bytes
    with_input: bool


class BackendUnavailable(RuntimeError):
    """The backend cannot run here (no adapter, package or browser), or broke while rendering; the message says why."""


class FrameRejected(BackendUnavailable):
    """The block's WGSL did not compile. Told by where it failed, not by its message: wgpu's shader-module creation,
    or Chromium's compilation messages. Anything later (a pipeline, a limit of one adapter, a crash) is a plain
    BackendUnavailable, since there the machine may be at fault."""


class Backend(Protocol):
    name: str

    def open(self) -> str:
        """Start the backend and return its adapter's name. Raises BackendUnavailable."""

    def render(self, layers: list[GpuLayer], theme: ThemeUniform, size: tuple[int, int] = (1280, 720),
               time: float = 0.0, dt: float = 1 / 30, manim: bytes | None = None) -> bytes:
        """Straight-alpha sRGB RGBA8 bytes, `size[0] * size[1] * 4` long."""

    def close(self) -> None:
        """Release the device or the browser. Safe to call twice."""


def check_manim(manim: bytes | None, size: tuple[int, int]) -> None:
    if manim is not None and len(manim) != size[0] * size[1] * 4:
        raise ValueError(f"manim frame is {len(manim)} bytes, expected {size[0] * size[1] * 4} for {size[0]}x{size[1]} RGBA")


def prepare(layers: list[GpuLayer], theme: ThemeUniform, size: tuple[int, int], time: float, dt: float,
            manim: bytes | None) -> list[Pass]:
    """One `Pass` per layer. The first pass has an input texture only when a Manim frame is given."""
    if len(size) != 2 or min(size) < 1:
        raise ValueError(f"a frame needs a width and height of at least 1, not {size}")
    if max(size) > MAX_SIDE:
        raise ValueError(f"a frame is at most {MAX_SIDE} pixels a side, the size every WebGPU adapter supports, "
                         f"not {size[0]}x{size[1]}")
    check_manim(manim, size)
    if not layers:
        raise ValueError("no layers to render")
    theme_bytes = theme.pack()
    passes = []
    for i, lay in enumerate(layers):
        with_input = manim is not None or i > 0
        if lay.layer == "post" and not with_input:
            raise ValueError("a post layer reads the Manim frame, so one must be given")
        wgsl = build_shader(lay.shader, lay.layer, list(lay.uniforms), with_input)
        frame = pack_frame(time, dt, size, stage_rect(), lay.seed)
        params = pack_params(list(lay.uniforms), lay.values, theme)
        passes.append(Pass(wgsl, frame, theme_bytes, params, with_input))
    return passes
