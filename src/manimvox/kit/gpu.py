"""GPU layers in an episode (experimental, feature "gpu"): `self.gpu("nebula-bg", hue="accent")` and its handle.

A GPU layer is a block's WGSL shader drawn under Manim's picture by the compositor after Manim has rendered
(`manimvox.gpu.compose`). In the episode it is a handle whose verbs return animations, so they go where any
animation goes and run on the narration clock:

    sky = self.gpu("nebula-bg", hue="accent", shown=False)
    self.say("A cloud of gas, lit from inside.", sky.show(run_time=1.5))
    self.say("The stars flare.", sky.pulse())
    self.play(sky.set(intensity=0.3, run_time=2))

Nothing is drawn while Manim renders: each verb records an event when its animation begins, and the episode
writes them to build/<stem>/gpu.json for the compositor.
"""
from __future__ import annotations

import json
import os

from manim import Animation, Mobject, config

from ..gpu.timeline import RATES, Event, Layer


def _block(name: str):
    from ..blocks import blocks_path, get_block_multi, gpu_shader_file
    from ._context import PROJECT

    roots = [r for r in ((PROJECT.root / "blocks") if PROJECT else None, blocks_path()) if r is not None and r.is_dir()]
    b = get_block_multi(name, roots)
    if b.kind != "gpu":
        raise ValueError(f"block {name!r} is a Manim block, not a GPU block: copy it with `manimvox add {name}`")
    data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
    gpu_shader_file(b.path, data)  # the shader must be there now, not when the compositor runs
    return b, data


def _check_values(uniforms: list[dict], values: dict) -> None:
    """Every name is a uniform of the block and every value packs (a role the theme has, a number in range)."""
    from ..gpu.header import pack_params
    from ..gpu.theme import ThemeUniform
    from ._context import THEME

    known = {u["name"] for u in uniforms}
    for name in values:
        if name not in known:
            raise ValueError(f"no uniform {name!r} (the block has {', '.join(sorted(known)) or 'none'})")
    pack_params(uniforms, values, ThemeUniform.from_theme(THEME))


class GpuEvent(Animation):
    """An animation that draws nothing and records a GPU event when it begins, at the scene's time then."""

    def __init__(self, handle: GpuHandle, verb: str, run_time: float, values: dict | None = None,
                 rate: str = "smooth"):
        if rate not in RATES:
            raise ValueError(f"rate must be one of {', '.join(RATES)}, got {rate!r}")
        if not run_time >= 0:
            raise ValueError(f"run_time must be 0 or more, got {run_time!r}")
        self.handle, self.verb, self.dur, self.values, self.rate_name = handle, verb, float(run_time), values or {}, rate
        # Manim needs a positive run time; a "now" event lasts one frame on screen and 0 s in the timeline
        super().__init__(Mobject(), run_time=max(run_time, 1 / config.frame_rate), remover=True)

    def begin(self) -> None:
        super().begin()
        self.handle.layer.events.append(Event(round(self.handle.scene.time, 4), self.dur, self.verb,
                                              dict(self.values), self.rate_name))


class GpuHandle:
    """One GPU layer of an episode. Its verbs return animations; play them, or hand them to say() or steps()."""

    def __init__(self, scene, layer: Layer, uniforms: list[dict], events: list[str]):
        self.scene, self.layer, self._uniforms, self._events = scene, layer, uniforms, events

    def _verb(self, verb: str) -> None:
        if verb not in self._events:
            raise ValueError(f"block {self.layer.block!r} has no {verb!r} event (it has {', '.join(self._events)})")

    def show(self, run_time: float = 1.0, rate: str = "smooth") -> GpuEvent:
        """Fade the layer in."""
        self._verb("show")
        return GpuEvent(self, "show", run_time, rate=rate)

    def hide(self, run_time: float = 1.0, rate: str = "smooth") -> GpuEvent:
        """Fade the layer out."""
        self._verb("hide")
        return GpuEvent(self, "hide", run_time, rate=rate)

    def pulse(self, run_time: float = 0.8) -> GpuEvent:
        """Brighten the layer and let it settle back."""
        self._verb("pulse")
        return GpuEvent(self, "pulse", run_time, rate="there_and_back")

    def set(self, run_time: float = 0.0, rate: str = "smooth", **values) -> GpuEvent:
        """Ease uniforms to new values over `run_time` (0: at once); a theme role changes at once."""
        if not values:
            raise ValueError("set() needs at least one uniform, such as set(intensity=0.3)")
        _check_values(self._uniforms, {**self.layer.values, **values})
        return GpuEvent(self, "set", run_time, values=values, rate=rate)


def new_layer(scene, block: str, shown: bool = True, seed: int = 1, **values) -> GpuHandle:
    """What Episode.gpu() does: check the block and values, and start a layer at the scene's time now."""
    if os.environ.get("MANIMVOX_GPU") != "1":
        raise ValueError('GPU layers are drawn by `manimvox render` and `draft` when series.json sets '
                         '"post": {"gpu": {"enabled": true}} (needs the experimental feature "gpu")')
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 32:
        raise ValueError(f"seed must be a whole number from 0 to 4294967295, got {seed!r}")
    _b, data = _block(block)
    uniforms = list(data.get("uniforms", ()))
    start = {u["name"]: u["default"] for u in uniforms if "default" in u}
    start.update(values)
    _check_values(uniforms, start)
    layer = Layer(block, round(scene.time, 4), start, bool(shown), seed)
    return GpuHandle(scene, layer, uniforms, list(data.get("events", ("show", "hide", "pulse"))) + ["set"])
