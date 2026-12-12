"""GPU layers in an episode (experimental, feature "gpu"): `self.gpu("nebula-bg", hue="accent")` and its handle.

A GPU layer is a block's WGSL shader drawn under, over or after (post) Manim's picture, as the block's "layer"
says, by the compositor after Manim has rendered
(`manimvox.gpu.compose`). In the episode it is a handle whose verbs return animations, so they go where any
animation goes and run on the narration clock:

    sky = self.gpu("nebula-bg", hue="accent", shown=False)
    self.say("A cloud of gas, lit from inside.", sky.show())   # for as long as say() plays it
    self.say("The stars flare.", FadeIn(stars), sky.pulse(), lag_ratio=0.5)   # at its own turn
    self.play(sky.set(intensity=0.3, run_time=2))

Nothing is drawn while Manim renders: each verb records an event when the play() holding it begins, and the episode
writes them to build/<stem>/gpu.json for the compositor.
"""
from __future__ import annotations

import json
import os
import re

from manim import Animation, AnimationGroup, Mobject, config, rate_functions

from ..gpu.header import LAYERS
from ..gpu.timeline import RATES, Event, Layer


def _block(name: str, roots: list | None = None):
    """The GPU block `name` and its block.json, checked as a render needs it: searched in `roots`, by default the
    project's blocks/ folder, then the bundled ones."""
    from ..blocks import blocks_path, get_block_multi, gpu_shader_file
    from ._context import PROJECT

    if roots is None:
        roots = [r for r in ((PROJECT.root / "blocks") if PROJECT else None, blocks_path())
                 if r is not None and r.is_dir()]
    b = get_block_multi(name, roots)
    if b.kind != "gpu":
        raise ValueError(f"block {name!r} is a Manim block, not a GPU block: copy it with `manimvox add {name}`")
    data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
    gpu_shader_file(b.path, data)  # the shader must be there now, not when the compositor runs
    where = data.get("layer", "under")
    if where not in LAYERS:
        raise ValueError(f"block {name!r} has layer {where!r}; it must be one of {', '.join(LAYERS)}")
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", gpu_shader_file(b.path, data).read_text(encoding="utf-8"), flags=re.DOTALL)
    if where != "post" and re.search(r"\bmanim_tex\b", code):
        # an under or over layer is drawn alone, with no frame to read: it would fail mid-render
        raise ValueError(f"block {name!r} reads manim_tex, which only a post layer has; set its layer to \"post\"")
    return b, data


def _check_values(uniforms: list[dict], values: dict, theme=None) -> None:
    """Every name is a uniform of the block and every value packs (a role the theme has, a number in range); the
    theme is the episode's unless given."""
    from ..gpu.header import pack_params
    from ..gpu.theme import ThemeUniform
    from ._context import THEME

    theme = THEME if theme is None else theme
    known = {u["name"] for u in uniforms}
    for name in values:
        if name not in known:
            raise ValueError(f"no uniform {name!r} (the block has {', '.join(sorted(known)) or 'none'})")
    pack_params(uniforms, values, ThemeUniform.from_theme(theme))


RETURNING = ("there_and_back",)  # rates that end where they start: only a pulse may


class GpuEvent(Animation):
    """An animation that draws nothing; `stamp` records its GPU event when the play() holding it begins."""

    def __init__(self, handle: GpuHandle, verb: str, run_time: float, values: dict | None = None,
                 rate: str = "smooth"):
        if rate not in RATES:
            raise ValueError(f"rate must be one of {', '.join(RATES)}, got {rate!r}")
        if rate in RETURNING and verb != "pulse":  # it would end where it began, then snap to the target
            raise ValueError(f"{verb}() cannot use rate {rate!r}, which comes back to the start; use pulse() for that")
        if not run_time >= 0:
            raise ValueError(f"run_time must be 0 or more, got {run_time!r}")
        self.handle, self.verb, self.values, self.rate_name = handle, verb, values or {}, rate
        self.instant = run_time == 0
        # Manim needs a positive run time; a "now" event lasts one frame on screen and 0 s in the timeline
        super().__init__(Mobject(), run_time=max(run_time, 1 / config.frame_rate),
                         rate_func=getattr(rate_functions, rate), remover=True)

    def record(self, start: float, dur: float, play: object = None) -> None:
        # stamped twice by one play at one time (the same object twice in a group): one event, not a stacked one.
        # The same object in another play, or at another time in this one (Succession(p, p)), records again.
        seen = self.__dict__.setdefault("_recorded", set())
        key = (play, round(start, 6), round(dur, 6))  # group offsets may differ in the last bit
        if play is not None and key in seen:
            return
        seen.add(key)
        # play(rate_func=...) replaces the verb's rate; one the timeline cannot name keeps the verb's own
        rate = next((n for n in RATES if getattr(rate_functions, n) is self.rate_func
                     and (self.verb == "pulse" or n not in RETURNING)), self.rate_name)
        self.handle.layer.events.append(Event(round(start, 4), 0.0 if self.instant else round(dur, 4), self.verb,
                                              dict(self.values), rate))


def stamp(anim: Animation, start: float, scale: float = 1.0, play: object = None) -> None:
    """Record every GPU event in `anim`, which a play() at scene time `start` has just begun.

    Called once the play's keywords are applied, so an event gets the run time it really plays for (say() and
    steps() set their own) and, inside a group such as LaggedStart or Succession, its own start in the group.
    A group's rate_func, if not linear, is not followed: its children are placed as if it were.
    """
    if isinstance(anim, GpuEvent):
        anim.record(start, anim.run_time * scale, play)
    elif isinstance(anim, AnimationGroup):
        span = anim.max_end_time
        s = scale * (anim.run_time / span if span > 0 else 1.0)
        for child, t0, t1 in anim.anims_with_timings:  # where Manim places each child, whatever its run_time now
            if isinstance(child, GpuEvent):
                child.record(start + t0 * s, (t1 - t0) * s, play)
            else:
                span_c = child.run_time
                stamp(child, start + t0 * s, s * ((t1 - t0) / span_c if span_c > 0 else 1.0), play)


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

    def pulse(self, run_time: float = 0.8, rate: str = "there_and_back") -> GpuEvent:
        """Brighten the layer and let it settle back; `rate` is the shape of the flash over `run_time`."""
        self._verb("pulse")
        if not run_time > 0:
            raise ValueError(f"pulse() needs a run_time above 0 to be seen, got {run_time!r}")
        return GpuEvent(self, "pulse", run_time, rate=rate)

    def set(self, run_time: float = 0.0, rate: str = "smooth", **values) -> GpuEvent:
        """Ease uniforms to new values over `run_time` (0: at once). Only an f32 uniform eases: a theme role, an
        integer or a vector changes at once, so setting one needs run_time=0. This run_time decides: a set() made with
        run_time=0 stays instant inside say() or a play(run_time=...), while one made with a run_time eases over the
        time the play gives it, like show() and pulse()."""
        if not values:
            raise ValueError("set() needs at least one uniform, such as set(intensity=0.3)")
        _check_values(self._uniforms, {**self.layer.values, **values})
        types = {u["name"]: u["type"] for u in self._uniforms}
        stepped = [name for name in values if types[name] != "f32"]
        if run_time and stepped:  # the timeline eases plain numbers only
            raise ValueError(f"{stepped[0]}: a {types[stepped[0]]} uniform changes at once and cannot ease; "
                             "set it with run_time=0")
        return GpuEvent(self, "set", run_time, values=values, rate=rate)


RESERVED = frozenset({"block", "shown", "seed", "run_time", "rate"})  # the verbs' own arguments, not uniforms


def new_layer(scene, block: str, shown: bool = True, seed: int = 1, **values) -> GpuHandle:
    """What Episode.gpu() does: check the block and values, and start a layer at the scene's time now."""
    if os.environ.get("MANIMVOX_GPU") == "plain":
        raise ValueError("post.gpu is on, but neither this episode's file nor a project module it imports calls "
                         "self.gpu(...), so it was rendered without GPU layers: call self.gpu() there")
    if os.environ.get("MANIMVOX_GPU") != "1":
        raise ValueError('GPU layers are drawn by `manimvox render` and `draft` when series.json sets '
                         '"post": {"gpu": {"enabled": true}} (needs the experimental feature "gpu")')
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 32:
        raise ValueError(f"seed must be a whole number from 0 to 4294967295, got {seed!r}")
    _b, data = _block(block)
    uniforms = list(data.get("uniforms", ()))
    taken = sorted({u["name"] for u in uniforms} & RESERVED)
    if taken:  # set(rate=...) would be read as the easing, gpu(seed=...) as the seed: never the uniform
        raise ValueError(f"block {block!r} has a uniform named {taken[0]!r}, which the GPU verbs use for their own "
                         f"arguments ({', '.join(sorted(RESERVED))}); rename it in the block")
    start = {u["name"]: u["default"] for u in uniforms if "default" in u}
    start.update(values)
    _check_values(uniforms, start)
    layer = Layer(block, round(scene.time, 4), start, bool(shown), seed)
    return GpuHandle(scene, layer, uniforms, list(data.get("events", ("show", "hide", "pulse"))) + ["set"])
