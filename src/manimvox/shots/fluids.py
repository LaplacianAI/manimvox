"""Smoke and fire in a shot (issue #91 phase 6b): simulated once on this machine, then only read.

A fluid needs every moment before the one drawn, which takes minutes, and another machine or another Blender need not
work out quite the same one. So a frame never simulates its own: Blender (the bridge's `simulate`) works the whole effect out once, RATE steps a second, into
build/shots/<shot>/fluid-<key>/, a volume file (.vdb) for each step, and every preview, draft, final and farm reads
those. The key is a hash of what the simulation depends on: the models, how they move, the marks, and the bridge.
The camera, the lights, the colour and the quality are not in it, so changing one of them simulates nothing again."""
from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

from . import sims
from .presets import FLUIDS
from .shot import Shot, Timing

RATE = 30  # steps a second: a final's frames
OUT = 1.0  # seconds over which the last of it fades, however much is left
DONE = "fluid.json"  # written by the bridge once every step is: where the volume stands


def window(e, when: Timing) -> tuple[float, float] | None:
    """The seconds of the shot that effect `e` is simulated between: from its first mark, or from before the shot
    when that is its start, so it is already in the air as the shot opens; until it has thinned out after its
    second. None when there is nothing to show."""
    a, b, look = when.times[e.start], when.times[e.end], FLUIDS[e.emit]
    if e.amount <= 0 or b <= a or a >= when.length:
        return None
    return (a if a > 0 else -look["before"]), min(b + look["after"], when.length)


def track(e, when: Timing, times: list[float]) -> tuple[list[int], list[float]] | None:
    """For each of `times`, the step to show (from 1; 0 for none) and how much of it is left (0 to 1)."""
    span = window(e, when)
    if span is None:
        return None
    a, b = span
    gone = when.times[e.end] + FLUIDS[e.emit]["after"]  # it is all gone by then, though the shot may end sooner
    steps = [round((t - a) * RATE) + 1 if a <= t <= b else 0 for t in times]
    return steps, [round(min(max((gone - t) / OUT, 0.0), 1.0), 6) for t in times]


def simulation(shot: Shot, e, when: Timing, scene: Callable[[list[float]], dict]) -> tuple[str, sims.Sim]:
    """`e`'s simulation, and its folder relative to the project. `scene` gives the models, and the motion of `e`'s, at
    some times of the shot (see engines.BlenderEngine).

    It goes on until all of it is gone, though the shot may end sooner, or, when it lasts to the shot's end, to a whole
    second after that. So a shot that gets a frame longer, as an episode's final may be than its draft, does not
    simulate again for that alone."""
    a, stop = window(e, when)[0], when.times[e.end]
    b = math.ceil(when.length + 0.25) if stop >= when.length else stop + FLUIDS[e.emit]["after"]
    n = math.ceil((b - a) * RATE - 1e-6) + 1
    times = [a + k / RATE for k in range(n)]
    look = FLUIDS[e.emit]
    job = {**scene([max(t, 0.0) for t in times]), "ground": shot.ground}
    job["simulate"] = {
        "asset": e.asset, "parts": list(e.parts), "rate": RATE, "steps": n, "amount": e.amount,
        "on": n if stop >= when.length else sum(t < stop for t in times),
        "jumps": _jumps(shot, e.asset, when, times, (job["motion"].get(e.asset) or {}).get("track")),
        "look": look["flow"]}
    leaves = (DONE, *(step_file(k) for k in range(1, n + 1)))
    return sims.folder(shot, "fluid", job), sims.Sim(job, leaves, f"{n} steps of smoke or fire on {e.asset}")


def _jumps(shot: Shot, aid: str, when: Timing, times: list[float], clips: list | None) -> list[int]:
    """The steps (from 1) at which the asset is suddenly somewhere else than on the one before: a move between two
    marks at one time, another clip, a loop that starts over (`clips` has the clip and its time on each step)."""
    at_once = [when.times[m.start] for m in shot.motion
               if m.asset == aid and m.moves and when.times[m.end] <= when.times[m.start]]
    return [k + 1 for k in range(1, len(times))
            if any(times[k - 1] < t <= times[k] for t in at_once)
            or (clips and (clips[k][0] != clips[k - 1][0] or clips[k][1] < clips[k - 1][1]))]


def step_file(n: int) -> str:
    return f"{n:05d}.vdb"


def files(root: Path, effects: list[dict], frames: list[int]) -> list[Path]:
    """The files `frames` (from 1) read of the simulations in a job's effects."""
    out: dict[Path, None] = {}
    for fx in effects:
        if fx["kind"] == "fluid":
            steps = sorted({fx["steps"][n - 1] for n in frames} - {0})
            out.update(dict.fromkeys(root / fx["folder"] / f for f in (DONE, *map(step_file, steps))))
    return list(out)

