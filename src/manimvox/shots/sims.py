"""What Blender works out once on this machine before a shot is drawn, and every preview, render and farm then only
reads: smoke and fire (fluids.py) and falls (physics.py). Each simulation has a folder of its own in build/shots/<shot>/,
named by a hash of all it depends on, which is there whole or not at all."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .blender_app import BRIDGE, run_job
from .shot import Shot

KEEP = 12  # a shot's newest simulations of a kind kept besides the ones in use: each may be hundreds of MB
RECENT = 24 * 3600  # and none used in the last day is deleted: another render may be reading it, or about to


@dataclass(frozen=True)
class Sim:
    job: dict  # for the bridge
    files: tuple[str, ...]  # what it leaves in its folder
    what: str  # it works out, for the person waiting: "240 steps of smoke or fire on chimney"


def folder(shot: Shot, kind: str, job: dict) -> str:
    """The folder of the simulation `job`, relative to the project: its key is the job, the files the models and
    their motion read, and the bridge."""
    from .render import OUT, file_digest

    bvh = [m.clip.bvh for m in shot.motion if m.clip and m.clip.bvh]
    files = [file_digest(Path(p)) for p in dict.fromkeys([*shot.assets.values(), *shot.parts, *bvh])]
    bridge = hashlib.sha256(BRIDGE.read_bytes()).hexdigest()
    key = hashlib.sha256(json.dumps([job, files, bridge], sort_keys=True).encode()).hexdigest()[:16]
    return (OUT / shot.name / f"{kind}-{key}").as_posix()


def _whole(there: Path, sim: Sim) -> bool:
    try:
        return set(sim.files) <= set(os.listdir(there))
    except OSError:
        return False


def ready(root: Path, sims: dict[str, Sim], blender: Callable[[], Path],
          note: Callable[[str], None] = lambda _: None) -> None:
    """Work out each simulation of `sims` (by its folder) that is not there yet, whole or not at all, in their order:
    a later one may read an earlier one's."""
    for name, sim in sims.items():
        there = root / name
        if _whole(there, sim):
            os.utime(there)  # used again: newest, so pruning keeps it
            continue
        note(f"shots: simulating {sim.what}, once: later previews and renders reuse it")
        app = blender()
        for old in there.parent.glob(f".{_kind(there)}-*"):  # left by one that was interrupted
            if not _alive(old):
                shutil.rmtree(old, ignore_errors=True)
        work = there.with_name(f".{there.name}-{os.getpid()}-{threading.get_ident()}")
        shutil.rmtree(work, ignore_errors=True)
        try:
            run_job({**sim.job, "root": str(root), "out": str(work)}, work, app, lambda e: _told(e, note))
            if _whole(there, sim):  # another manimvox finished it meanwhile
                continue
            shutil.rmtree(there, ignore_errors=True)  # one that lost some of its files, if any
            os.replace(work, there)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    _prune(root, sims)


def _kind(there: Path) -> str:
    return there.name.split("-")[0]


def _told(event: dict, note: Callable[[str], None]) -> None:
    if event.get("event") == "step":
        note(f"shots: simulated {event['n']} of {event['of']} steps in {event['ms'] / 1000:.0f} s")


def _alive(work: Path) -> bool:
    """Whether the manimvox that is working in this folder still runs."""
    pid = work.name.split("-")[-2]  # .KIND-KEY-PID-THREAD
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


def _prune(root: Path, used: dict[str, Sim]) -> None:
    mine = {root / f for f in used}
    for parent, kind in {(p.parent, _kind(p)) for p in mine}:
        others = sorted((p for p in parent.glob(f"{kind}-*") if p.is_dir() and p not in mine),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        for old in others[KEEP:]:
            if time.time() - old.stat().st_mtime > RECENT:
                shutil.rmtree(old, ignore_errors=True)
