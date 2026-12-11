"""The GPU layers an episode asked for, and what each looks like at a time t (issue #77, section 6.1).

`Episode.gpu()` records one `Layer` per call and one `Event` per verb its handle plays: show, hide, pulse or set. Events
run on the narration clock, the scene time at which their animation began. `state` is a pure function of a layer
and t, so a frame can be rendered alone, in any order. The episode writes the timeline to build/<stem>/gpu.json;
the compositor (`gpu.compose`) reads it back.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

RATES = ("smooth", "linear", "rush_into", "rush_from", "there_and_back")
VERBS = ("show", "hide", "pulse", "set")
# Times are stored to 4 places (0.1667 for frame 5 at 30 fps, 0.16666...), so "has it begun" allows that much:
# far less than a frame at any rate, and enough that a rounded-up start still lands on its own frame
SLACK = 1e-4
PULSE = 0.6  # how much brighter a layer gets at the top of a pulse
VERSION = 1


def rate(name: str, x: float) -> float:
    """The easing `name` (a Manim rate function) at x in 0..1."""
    from manim.utils import rate_functions

    if name not in RATES:
        raise ValueError(f"rate must be one of {', '.join(RATES)}, got {name!r}")
    return float(getattr(rate_functions, name)(min(1.0, max(0.0, x))))


@dataclass(frozen=True)
class Event:
    t: float  # seconds into the episode
    dur: float  # seconds it takes; 0 is at once
    verb: str  # show, hide, pulse or set
    values: dict = field(default_factory=dict)  # for set: uniform name -> new value
    rate: str = "smooth"


@dataclass
class Layer:
    block: str  # the GPU block's name
    t0: float  # when it was created
    values: dict  # uniform values it starts with (missing ones take the block's defaults)
    shown: bool = True  # on screen from t0; else it waits for show()
    seed: int = 1
    events: list[Event] = field(default_factory=list)


@dataclass(frozen=True)
class State:
    opacity: float  # 0 hidden .. 1 shown
    gain: float  # 1, or brighter during a pulse
    values: dict


def _progress(e: Event, t: float) -> float:
    return 1.0 if e.dur <= 0 else (t - e.t) / e.dur


def _eased(e: Event, until: float) -> float:
    """How far event `e` has got by `until`: its eased progress, 0 to 1."""
    x = _progress(e, until)
    return 1.0 if x >= 1 else rate(e.rate, x)


def state(layer: Layer, t: float) -> State:
    """What `layer` looks like at `t`. Opacity (show, hide) and each uniform (set) change one event at a time: an
    event eases from what the layer was when it began, and the next event on the same thing takes over from wherever
    the last one had got to. Pulses are separate flashes and add up. A layer before its t0 is not there."""
    if t < layer.t0 - SLACK:
        return State(0.0, 1.0, dict(layer.values))
    happened = sorted((e for e in layer.events if e.t <= t + SLACK), key=lambda e: e.t)
    fades = [e for e in happened if e.verb in ("show", "hide")]
    opacity = 1.0 if layer.shown else 0.0
    for i, e in enumerate(fades):
        until = fades[i + 1].t if i + 1 < len(fades) else t
        target = 1.0 if e.verb == "show" else 0.0
        opacity += (target - opacity) * _eased(e, until)
    gain = 1.0
    for e in happened:
        if e.verb == "pulse" and _progress(e, t) < 1:
            gain *= 1.0 + PULSE * rate(e.rate, _progress(e, t))
    values = dict(layer.values)
    sets = [e for e in happened if e.verb == "set"]
    for name in {n for e in sets for n in e.values}:
        mine = [e for e in sets if name in e.values]
        for i, e in enumerate(mine):
            until = mine[i + 1].t if i + 1 < len(mine) else t
            old, new = values.get(name), e.values[name]
            k = _eased(e, until)
            if k < 1 and isinstance(new, (int, float)) and isinstance(old, (int, float)) and not isinstance(new, bool):
                values[name] = old + (new - old) * k
            else:  # done, a theme role, or a value with nothing to ease from: exactly the value set (an i32 stays one)
                values[name] = new
    return State(max(0.0, min(1.0, opacity)), gain, values)


def dump(layers: list[Layer]) -> str:
    return json.dumps({"version": VERSION, "layers": [asdict(lay) for lay in layers]})


def load(path: Path) -> list[Layer]:
    """The layers in a gpu.json; no file means none. Raises ValueError for one this version did not write."""
    p = Path(path)
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError(f"{p}: not a GPU timeline this manimvox wrote (version {VERSION})")
    out = []
    for lay in data["layers"]:
        events = [Event(**e) for e in lay.pop("events", [])]
        out.append(Layer(**lay, events=events))
    return out
