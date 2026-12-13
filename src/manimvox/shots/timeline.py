"""The shots an episode shows, on the narration clock (issue #91 phase 2; experimental, feature "shots").

`Episode.shot()` records one `ShotUse` per call: which shot, when it starts, where it goes (the whole frame, or a
box in it), and the events its handle plays: show, hide, and mark(NAME), which places one of the shot's marks at
the moment the play holding it begins. The episode writes them to build/<stem>/shots.json; the runner renders each
shot for its span and the compositor draws its frames under Manim's picture.

A shot's own clock starts when it first comes on screen: its `start` mark is the moment of `self.shot(...)` for a
shot made shown, else the moment its first show() begins, so its camera moves are seen from their start and nothing
is rendered before. Its `end` is when its last hide() has finished, or the end of the episode when it is still on
screen.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..gpu.timeline import Event, Layer, state

VERSION = 1
PLACES = ("full", "framed")


@dataclass
class ShotUse:
    name: str  # shots/<name>.json
    t0: float  # seconds into the episode when it was made: the shot's own 0
    shown: bool = True  # on screen from t0; else it waits for show()
    place: str = "full"
    box: list[float] | None = None  # framed: [left, top, width, height] as shares of the frame, from its top left
    events: list[Event] = field(default_factory=list)  # show, hide and mark, as gpu.timeline records them

    def layer(self) -> Layer:
        """The use as a GPU timeline layer, so its opacity follows show() and hide() exactly as a GPU layer's does."""
        return Layer(f"shot:{self.name}", self.t0, {}, self.shown, 0, [e for e in self.events if e.verb != "mark"])

    def opacity(self, t: float) -> float:
        return state(self.layer(), t).opacity

    def start(self) -> float | None:
        """When the shot's own clock starts, in seconds into the episode: t0 if made shown, else its first show();
        None if it is never shown."""
        if self.shown:
            return self.t0
        shows = [e.t for e in self.events if e.verb == "show"]
        return min(shows) if shows else None

    def marks(self) -> dict[str, float]:
        """Each mark placed, in seconds of the shot's own clock. Raises ValueError for a mark placed twice."""
        out: dict[str, float] = {}
        t0 = self.start() if self.start() is not None else self.t0
        for e in self.events:
            if e.verb != "mark":
                continue
            name = e.values["mark"]
            if name in out:
                raise ValueError(f"shot {self.name}: mark {name!r} is placed twice (at {out[name] + t0:g} s and "
                                 f"{e.t:g} s into the episode); place each mark once")
            out[name] = round(max(0.0, e.t - t0), 4)
        return out

    def end(self, episode_end: float) -> float:
        """When the shot leaves the screen for good, in seconds into the episode: its last hide() has finished, or
        the episode ends. Never before its start; its start (or t0) when it is never shown."""
        start = self.start()
        if start is None:
            return self.t0
        fades = sorted((e for e in self.events if e.verb in ("show", "hide")), key=lambda e: e.t)
        if fades and fades[-1].verb == "hide":
            return max(start, min(episode_end, fades[-1].t + fades[-1].dur))
        return max(start, episode_end)

    def length(self, episode_end: float) -> float:
        """The shot's length in seconds of its own clock, at least one frame's worth so it always has a frame."""
        start = self.start()
        return max(round(self.end(episode_end) - (self.t0 if start is None else start), 4), 1 / 30)

    def frame(self, t: float, fps: int, frames: int) -> int:
        """The shot's frame (from 1) to draw at `t` seconds into the episode: its frames hold still before its
        first and after its last."""
        start = self.start()
        n = math.floor((t - (self.t0 if start is None else start)) * fps + 1e-6) + 1
        return min(max(n, 1), frames)


def dump(uses: list[ShotUse]) -> str:
    return json.dumps({"version": VERSION, "shots": [asdict(u) for u in uses]})


def load(path: Path) -> list[ShotUse]:
    """The shots in a shots.json; no file means none. Raises ValueError for one this version did not write."""
    p = Path(path)
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError(f"{p}: not a shot timeline this manimvox wrote (version {VERSION})")
    out = []
    for raw in data["shots"]:
        events = [Event(**e) for e in raw.pop("events", [])]
        out.append(ShotUse(**raw, events=events))
    return out
