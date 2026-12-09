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

MAX_SIDE = 8192  # WebGPU's default maxTextureDimension2D: every adapter takes at least this, so it is the same on all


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
    """The backend ran and its validation refused the frame's shader (WGSL that does not compile or fit the
    pipeline). Not a broken renderer: the same shader would likely be refused anywhere. A limit of one adapter is a
    plain BackendUnavailable."""


def shader_fault(message: str) -> bool:
    """Whether a validation error is about the shader itself (WGSL that does not parse or validate, a shader module
    or entry point), not a limit of one adapter, whose message names a limit even when it mentions shaders."""
    m = message.lower()
    # what a compile or shader-validation error says about itself, checked first: its message may quote the
    # shader's own source, where a word such as `limit` or `max_steps` means nothing
    if any(k in m for k in ("wgsl", "parsing error", "createshadermodule", "shader module", "entry point")):
        return True
    if "limit" in m or "exceed" in m or "maximum" in m:  # maxBindingsPerShaderStage, "exceeds the limit"
        return False
    return "shader" in m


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
