"""Realistic 3D shots in an episode (experimental, feature "shots"): `self.shot("heart")` and its handle.

A shot is shots/<name>.json, rendered by a 3D engine (Blender) and drawn under Manim's picture by the compositor
after Manim has rendered, so labels, arrows and equations stay on top, crisp. In the episode it is a handle whose
verbs return animations, so they go where any animation goes and run on the narration clock:

    heart = self.shot("heart", shown=False)
    self.say("This is the heart, from the front.", heart.show())
    self.say("Each beat starts here.", heart.mark("beat"))      # the shot's mark "beat" is now
    self.say("Now look inside.", heart.mark("close"), FadeIn(label))
    self.play(heart.hide())

`place="framed"` with `box=` a mobject shows the shot inside that mobject's bounds (as they are when the shot is
made) rather than over the whole frame. Nothing is drawn while Manim renders: each verb records an event when the
play() holding it begins, and the episode writes them to build/<stem>/shots.json.
"""
from __future__ import annotations

import os

from manim import Mobject, config

from ..shots.timeline import PLACES, ShotUse
from .gpu import GpuEvent


class MarkEvent(GpuEvent):
    """A mark placed when its play begins; placing one twice, or before a mark the shot lists earlier, stops the
    episode there rather than after Manim has rendered it all."""

    def record(self, start: float, dur: float, play: object = None) -> None:
        super().record(start, dur, play)
        use, order = self.handle.layer, self.handle._marks
        placed = [e for e in use.events if e.verb == "mark"]
        name = self.values["mark"]
        if sum(e.values["mark"] == name for e in placed) > 1:
            raise ValueError(f"shot {use.name}: mark {name!r} is placed twice; place each mark once")
        later = [e.values["mark"] for e in placed
                 if order.index(e.values["mark"]) > order.index(name) and e.t <= start]
        if later:
            raise ValueError(f"shot {use.name}: mark {name!r} is placed after {later[0]!r}, which the shot lists "
                             f"later (its marks in order: {', '.join(order)})")


class ShotHandle:
    """One shot of an episode. Its verbs return animations; play them, or hand them to say() or steps()."""

    def __init__(self, use: ShotUse, marks: tuple[str, ...]):
        self.layer, self._marks = use, marks  # `layer`: where GpuEvent records the events

    @property
    def name(self) -> str:
        return self.layer.name

    def show(self, run_time: float = 1.0, rate: str = "smooth") -> GpuEvent:
        """Fade the shot in."""
        return GpuEvent(self, "show", run_time, rate=rate)

    def hide(self, run_time: float = 1.0, rate: str = "smooth") -> GpuEvent:
        """Fade the shot out. Its frames end when this has finished, unless it is shown again."""
        return GpuEvent(self, "hide", run_time, rate=rate)

    def mark(self, name: str) -> GpuEvent:
        """Place the shot's mark `name` (one of the marks in its file) at the moment the play holding this begins:
        the camera moves that start or end there follow the narration."""
        if name not in self._marks:
            raise ValueError(f"shot {self.name} has no mark {name!r} (its marks: {', '.join(self._marks) or 'none'}; "
                             "start and end are placed by the shot itself)")
        return MarkEvent(self, "mark", 0.0, values={"mark": name})


def _box(mob: Mobject) -> list[float]:
    """A mobject's bounds as [left, top, width, height], shares of the frame from its top left."""
    fw, fh = config.frame_width, config.frame_height
    left, right = mob.get_left()[0], mob.get_right()[0]
    top, bottom = mob.get_top()[1], mob.get_bottom()[1]
    box = [(left + fw / 2) / fw, (fh / 2 - top) / fh, (right - left) / fw, (top - bottom) / fh]
    if box[2] <= 0.01 or box[3] <= 0.01:
        raise ValueError("box= must have a width and a height (at least 1% of the frame each)")
    if box[0] < -1e-6 or box[1] < -1e-6 or box[0] + box[2] > 1 + 1e-6 or box[1] + box[3] > 1 + 1e-6:
        raise ValueError("box= must lie inside the frame")
    return [round(min(1.0, max(0.0, v)), 5) for v in box]


def new_shot(scene, name: str, place: str = "full", box: Mobject | None = None, shown: bool = True) -> ShotHandle:
    """What Episode.shot() does: check the shot and its placement, and start it at the scene's time now."""
    from ..shots.shot import load_shot
    from ._context import PROJECT

    if os.environ.get("MANIMVOX_SHOTS") != "1":
        raise ValueError('shots are drawn by `manimvox render` and `draft`, which find self.shot(...) in the '
                         'episode\'s file or a project module it imports (needs the experimental feature "shots")')
    if place not in PLACES:
        raise ValueError(f"place must be one of {', '.join(PLACES)}, got {place!r}")
    if (place == "framed") != (box is not None):
        raise ValueError('place="framed" needs box= (a mobject whose bounds the shot fills); place="full" takes none')
    shot = load_shot(PROJECT.root, name)  # a bad shot stops the episode here, with every fault listed
    use = ShotUse(name, round(scene.time, 4), bool(shown), place, _box(box) if box is not None else None)
    return ShotHandle(use, shot.marks)
