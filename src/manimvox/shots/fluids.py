"""Smoke and fire in a shot (issue #91 phase 6b): simulated once on this machine, then only read.

A fluid needs every moment before the one drawn, which takes minutes, and another machine or another Blender need not
work out quite the same one. So a frame never simulates its own: Blender (the bridge's `simulate`) works the whole effect out once, RATE steps a second, into
build/shots/<shot>/fluid-<key>/, a volume file (.vdb) for each step, and every preview, draft, final and farm reads
those. The key is a hash of what the simulation depends on: the models, how they move, the marks, and the bridge.
The camera, the lights, the colour and the quality are not in it, so changing one of them simulates nothing again."""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .blender_app import BRIDGE, run_job
from .presets import FLUIDS
from .shot import Shot, Timing

RATE = 30  # steps a second: a final's frames
OUT = 1.0  # seconds over which the last of it fades, however much is left
KEEP = 12  # a shot's newest simulations kept besides the ones in use: each may be hundreds of MB
RECENT = 24 * 3600  # and none used in the last day is deleted: another render may be reading it, or about to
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


def simulation(shot: Shot, e, when: Timing, scene: Callable[[list[float]], dict], root: Path) -> tuple[str, dict]:
    """The folder of `e`'s simulation, relative to the project, and the bridge's job for it. `scene` gives the
    models, and the motion of `e`'s, at some times of the shot (see engines.BlenderEngine).

    It goes on until all of it is gone, though the shot may end sooner, or, when it lasts to the shot's end, to a whole
    second after that. So a shot that gets a frame longer, as an episode's final may be than its draft, does not
    simulate again for that alone."""
    from .render import OUT as BUILD
    from .render import file_digest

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
    bvh = [m.clip.bvh for m in shot.motion if m.clip and m.clip.bvh]
    files = [file_digest(Path(p)) for p in dict.fromkeys([*shot.assets.values(), *shot.parts, *bvh])]
    bridge = hashlib.sha256(BRIDGE.read_bytes()).hexdigest()
    key = hashlib.sha256(json.dumps([job, files, bridge], sort_keys=True).encode()).hexdigest()[:16]
    return (BUILD / shot.name / f"fluid-{key}").as_posix(), job


def _jumps(shot: Shot, aid: str, when: Timing, times: list[float], clips: list | None) -> list[int]:
    """The steps (from 1) at which the asset is suddenly somewhere else than on the one before: a move between two
    marks at one time, another clip, a loop that starts over (`clips` has the clip and its time on each step)."""
    at_once = [when.times[m.start] for m in shot.motion
               if m.asset == aid and not m.clip and when.times[m.end] <= when.times[m.start]]
    return [k + 1 for k in range(1, len(times))
            if any(times[k - 1] < t <= times[k] for t in at_once)
            or (clips and (clips[k][0] != clips[k - 1][0] or clips[k][1] < clips[k - 1][1]))]


def step_file(n: int) -> str:
    return f"{n:05d}.vdb"


def _whole(there: Path, steps: int) -> bool:
    try:
        have = set(os.listdir(there))
    except OSError:
        return False
    return DONE in have and all(step_file(k) in have for k in range(1, steps + 1))


def ready(root: Path, sims: dict[str, dict], blender: Callable[[], Path],
          note: Callable[[str], None] = lambda _: None) -> None:
    """Work out each simulation of `sims` (its folder and its job) that is not there yet, whole or not at all."""
    for folder, job in sims.items():
        there, spec = root / folder, job["simulate"]
        if _whole(there, spec["steps"]):
            os.utime(there)  # used again: newest, so pruning keeps it
            continue
        note(f"shots: simulating {spec['steps']} steps of smoke or fire on {spec['asset']}, once: later previews and "
             "renders reuse it")
        app = blender()
        for old in there.parent.glob(".fluid-*"):  # left by one that was interrupted
            if not _alive(old):
                shutil.rmtree(old, ignore_errors=True)
        work = there.with_name(f".{there.name}-{os.getpid()}-{threading.get_ident()}")
        shutil.rmtree(work, ignore_errors=True)
        try:
            run_job({**job, "root": str(root), "out": str(work)}, work, app, lambda e: _told(e, note))
            if _whole(there, spec["steps"]):  # another manimvox finished it meanwhile
                continue
            shutil.rmtree(there, ignore_errors=True)  # one that lost some of its files, if any
            os.replace(work, there)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    _prune(root, sims)


def _told(event: dict, note: Callable[[str], None]) -> None:
    if event.get("event") == "step":
        note(f"shots: simulated {event['n']} of {event['of']} steps in {event['ms'] / 1000:.0f} s")


def _alive(work: Path) -> bool:
    """Whether the manimvox that is working in this folder still runs."""
    pid = work.name.split("-")[-2]  # .fluid-KEY-PID-THREAD
    if not pid.isdigit():
        return False
    if os.name == "nt":  # there os.kill ends the process instead of asking: an old folder is left alone
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def files(root: Path, effects: list[dict], frames: list[int]) -> list[Path]:
    """The files `frames` (from 1) read of the simulations in a job's effects."""
    out: dict[Path, None] = {}
    for fx in effects:
        if fx["kind"] == "fluid":
            steps = sorted({fx["steps"][n - 1] for n in frames} - {0})
            out.update(dict.fromkeys(root / fx["folder"] / f for f in (DONE, *map(step_file, steps))))
    return list(out)


def _prune(root: Path, used: dict[str, dict]) -> None:
    mine = {root / f for f in used}
    for parent in {p.parent for p in mine}:
        others = sorted((p for p in parent.glob("fluid-*") if p.is_dir() and p not in mine),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        for old in others[KEEP:]:
            if time.time() - old.stat().st_mtime > RECENT:
                shutil.rmtree(old, ignore_errors=True)
