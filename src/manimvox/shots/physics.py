"""Models that fall (issue #91 phase 6c): worked out once on this machine by Blender's rigid-body solver, then only read.

Where a falling model is follows from every moment before, and from every other model in its way, so a frame never
works it out by itself: Blender (the bridge's `tumble`) does the whole shot once, in seconds, into
build/shots/<shot>/physics-<key>/, and every preview, draft, final and farm reads where each model is from there. The key
is a hash of what that depends on (see sims.folder): the models, how all of them move, the marks, and the bridge; not
the camera, the lights or the quality.

Until its mark a model stands or moves as the shot says. Its other motion ends there: it is held as it was, and the
fall moves it from then on. A model that falls hits things as its outer shell; one that does not, as its real shape."""
from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

from . import sims
from .shot import Shot, Timing

RATE = 60  # steps a second written: two for a final's frame, for what happens between two
LEAD = 0.01  # seconds, the last before a model is let go, that its speed is read over
JUMP = 0.001  # seconds that takes which happens at once
DONE = "physics.json"  # written by the bridge last: what fell, from where, and when each step is
STEPS = "steps.npy"  # and where each was on each step


def held(shot: Shot, when: Timing, asset: str) -> float:
    """From when on only its fall moves the whole asset, in seconds of the shot; never (inf) for one that does not."""
    return min((when.times[m.start] for m in falling(shot, when) if m.asset == asset and not m.parts),
               default=math.inf)


def falling(shot: Shot, when: Timing) -> list:
    """The falls the shot has time for."""
    return [m for m in shot.motion if m.physics and when.times[m.start] < min(when.times[m.end], when.length)]


def simulation(shot: Shot, when: Timing, scene: Callable[[list[float], Timing], dict],
               jumps: Callable[[str], list[float]]) -> tuple[str, sims.Sim] | None:
    """The shot's falls as one simulation, as they may hit each other, and its folder relative to the project; None
    when nothing falls. `scene` gives the models and how each moves at some times of the shot, and then at those its
    ground is found from; `jumps` when an asset is suddenly somewhere else.

    What lasts to the shot's end is worked out to a whole second after it. So a shot that gets a frame longer, as an
    episode's final may be than its draft, does not simulate again for that alone, unless something else moves until
    the end."""
    falls = falling(shot, when)
    if not falls:
        return None
    last = math.ceil(when.length + 0.25)
    until = [last if when.times[m.end] >= when.length else when.times[m.end] for m in falls]
    first, end = min(when.times[m.start] for m in falls), max(until)
    bodies, marks = [], {end}
    for m, b in zip(falls, until):
        a = round(when.times[m.start], 6)
        # as fast as it went before it is let go; or, when it is put elsewhere that very moment, as a loop that starts
        # over is, as it went until then; at rest when the shot starts with it
        till = min([a, *(round(j - 1e-4, 6) for j in jumps(m.asset) if a - LEAD < j <= a)])
        lead = [round(till - LEAD, 6), till] if till > LEAD else None
        marks.update({a, b, *(lead or [])})
        bodies += [{"asset": m.asset, "part": part, "from": a, "until": round(b, 6), "lead": lead,
                    "push": list(m.push), "bounce": m.bounce} for part in m.parts or (None,)]
    start = max(first - 3 * LEAD, 0.0)
    # what is suddenly elsewhere, as a loop that starts over, is so between two steps close together: it is not on its way
    # there for a whole step, hitting all that is between
    marks.update(t for aid in shot.assets for j in jumps(aid) if start < j <= end for t in (j - JUMP, j))
    marks = {round(t, 6) for t in marks}
    grid = {round(k / RATE, 6) for k in range(math.ceil(start * RATE), int(end * RATE) + 1)}
    times = sorted(marks | {t for t in grid if min(abs(t - m) for m in marks) > 1e-3})
    job = {**scene(times, Timing({**when.times, "end": float(last)}, float(last))),
           "fall": {"times": times, "bodies": bodies}}
    what = ", ".join(dict.fromkeys(m.asset for m in falls))
    return sims.folder(shot, "physics", job), sims.Sim(job, (DONE, STEPS), f"the fall of {what}")


def read(folder: str, times: list[float], when: Timing) -> dict:
    """A job's `physics`: where to read the falls, the time of each entry of its tracks, and the shot's length."""
    return {"folder": folder, "clock": list(times), "length": when.length}


def files(root: Path, physics: dict | None) -> list[Path]:
    return [root / physics["folder"] / f for f in (DONE, STEPS)] if physics else []
