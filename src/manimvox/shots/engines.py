"""Render engines for shots (issue #91 section 4.1), looked up by name like voice engines.

An engine turns a shot, its timing and a quality into a Job (`compile`), then draws the job's frames (`run`).
`blender` renders with Blender as a separate program, `bloodshot` draws solid objects with Bloodshot, and `fake` draws
flat colours, so the whole pipeline runs in tests without either. Where a job runs (this machine, a render farm, a cloud GPU) is a later, separate choice
(phase 4); today it is this machine."""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import fluids, physics
from .presets import FLUIDS, MATERIALS, PARTICLES, PARTICLES_LIVES, PARTICLES_MOST
from .shot import (
    BUILTIN_HDRIS,
    Shot,
    Timing,
    clip_at,
    clip_time,
    clips_of,
    effect_at,
    first_clip,
    focus_at,
    placed_at,
    shaken,
    view,
)
from .sims import Sim, ready


class UnknownEngine(ValueError):
    pass


@dataclass(frozen=True)
class Quality:
    name: str
    size: tuple[int, int]
    fps: int


# preview: one frame to look at; draft: quick, like `manimvox draft` (480p, 10 fps); final: 1080p30, like a render
QUALITIES = {
    "preview": Quality("preview", (960, 540), 30),
    "draft": Quality("draft", (854, 480), 10),
    "final": Quality("final", (1920, 1080), 30),
}


@dataclass(frozen=True)
class EngineStatus:
    ready: bool
    detail: str  # where it was found and its version, or why it cannot render


@dataclass
class Job:
    """What an engine draws: `input` is plain JSON with every path relative to the project, so the same job can run
    elsewhere; `files` are the project files it reads."""
    engine: str
    quality: Quality
    times: list[float]  # seconds into the shot, one per frame: frame n (from 1) is times[n - 1]
    input: dict
    files: list[Path]
    sims: dict[str, Sim] = field(default_factory=dict)  # what to work out first, by its folder (see sims.py)

    @property
    def frames(self) -> int:
        return len(self.times)


def frame_name(n: int) -> str:
    return f"{n:05d}.png"


def write_atomic(path: Path, write: Callable[[Path], None]) -> None:
    """Write a frame by its own temporary name, then put it in place: a frame that exists is always whole, so an
    interrupted render goes on from the frames already there."""
    part = path.with_name(f".{path.stem}.part{path.suffix}")
    write(part)
    os.replace(part, path)


class RenderEngine:
    name = ""
    licence = ""  # of the program that renders, shown by `shots status`
    description = ""

    def status(self) -> EngineStatus:
        raise NotImplementedError

    def fingerprint(self) -> str:
        """What else the picture depends on (the engine's version, its bridge): part of a render's cache key."""
        raise NotImplementedError

    def check(self, shot: Shot) -> list[str]:
        """What in `shot` this engine cannot draw; empty when it can draw all of it."""
        return []

    def compile(self, shot: Shot, when: Timing, quality: Quality, times: list[float], root: Path) -> Job:
        raise NotImplementedError

    def prepare(self, job: Job, root: Path, frames: list[int], note: Callable[[str], None] = lambda _: None) -> None:
        """Work out, on this machine, what `frames` of `job` read that is not in the project yet, and add it to the
        job's files; called once before `run`, wherever that is."""

    def run(self, job: Job, root: Path, out: Path, frames: list[int],
            progress: Callable[[str], None] = lambda _: None) -> str:
        """Draw `frames` (numbered from 1) of `job` into `out` as frame_name(n), each written whole; returns what
        drew them (the device)."""
        raise NotImplementedError


def _track(shot: Shot, when: Timing, times: list[float]) -> list[list[float]]:
    """The camera on every frame: [azimuth, distance, elevation, slide] (see shot.View)."""
    return [[v.azimuth, v.distance, v.elevation, v.slide] for v in (view(shot, when, t) for t in times)]


def _shake(shot: Shot, when: Timing, times: list[float]) -> dict:
    """The job's `shake`, the camera's shake on every frame (see shot.shaken), only when the shot has a handheld
    move: a shot without one has the job it had before."""
    if not any(m.kind == "handheld" for m in shot.moves):
        return {}
    return {"shake": [shaken(shot, when, t) for t in times]}


def _play(c) -> dict:
    return {"play": c.index, "name": c.name, "start": c.start, "end": c.start + c.length}


PLAY_BLENDER = (4, 4)  # its glTF importer makes one action per animation (the bridge's MOTION_BLENDER)
FRAMING = 24  # times over a shot with motion where the camera checks that every model is in the frame
SWING = 8  # and times a second across one cycle of each clip, at least FRAMING of them,
SWINGS = 3 * FRAMING  # but this many at most for all the clips together: every model is posed and measured at each
FEWEST = 8  # though no clip has fewer than this
BIRTHS = 15  # times a second a moving model's surface is read for the particles it gives off


def _motion(shot: Shot, when: Timing, times: list[float], rel) -> tuple[dict, dict, dict]:
    """What moves each asset on every frame: its clips and, per frame, [which clip, the clip's time in seconds];
    for an asset that turns, moves or scales, [turn, right, up, toward, scale] per frame (see shot.placed_at); and
    for a model with animations, its first one, whose first pose it stands in when no clip plays. One that falls is
    held as it was when let go: its fall moves it from there (see physics.py)."""
    clips, placed, still = {}, {}, {}
    for aid in sorted(shot.assets):
        first = first_clip(shot.assets[aid])
        if first is not None:
            still[aid] = _play(first)
        mine, held = clips_of(shot, when, aid), physics.held(shot, when, aid)
        if mine:
            clips[aid] = {
                "clips": [_play(c) if c.bvh is None else
                          {"bvh": rel(c.bvh), "bones": [list(b) for b in c.bones], "face": c.face,
                           "frame_time": c.frame_time} for c in (m.clip for m in mine)],
                # where each clip starts and is left: what a later clip does not move keeps that pose
                "ends": [[clip_time(m, when, when.times[m.start]), clip_time(m, when, min(
                    when.times[n.start if n else m.end] for n in (None, *mine[k + 1:k + 2])))]
                    for k, m in enumerate(mine)],
                "track": [list(clip_at(shot, when, aid, min(t, held))) for t in times],
            }
        if any(m.asset == aid and m.moves for m in shot.motion):
            placed[aid] = [placed_at(shot, when, aid, min(t, held)) for t in times]
    return clips, placed, still


def _framing(shot: Shot, when: Timing) -> list[float]:
    """The times to see how far the models of a shot with motion reach, for the camera and the cuts: FRAMING over the
    whole shot, the marks of every motion, and more across one cycle of each clip. Without those a loop in step with
    the first would show the same pose at each, and a short clip in a long shot might show none. They follow from the
    shot alone, not from the frames a job draws, so a preview frames and cuts as the render does."""
    if not shot.motion:
        return []
    steps = {when.length * k / (FRAMING - 1) for k in range(FRAMING)}
    cycles = set()  # so models that play in step count once
    for m in shot.motion:
        a, b = max(0.0, when.times[m.start]), min(when.times[m.end], when.length)
        steps.update(t for t in (a, b) if t <= when.length)  # a model that moves out and back is furthest at a mark
        if m.clip and b > a:
            cycle = min(b - a, m.clip.length / m.speed)
            cycles.add((a, cycle, min(max(math.ceil(cycle * SWING), FRAMING), SWINGS)))
    share = min(1.0, SWINGS / max(sum(n for _, _, n in cycles), 1))
    for a, cycle, n in cycles:
        n = max(int(n * share), FEWEST)
        steps.update(a + cycle * (k / n) for k in range(n))
        steps.add(max(a, a + cycle - 1e-4))  # just before a loop starts over
    return sorted(steps)


def _jumps(shot: Shot, when: Timing, aid: str) -> list[float]:
    """When the asset is somewhere else from one moment to the next: a move between two marks at one time, a clip
    that starts, a loop that starts over (unless it does so too often for BIRTHS to follow it)."""
    out = []
    for m in shot.motion:
        a, b = when.times[m.start], when.times[m.end]
        if m.asset != aid or m.physics or not (m.clip or b <= a):
            continue
        out.append(a)
        if m.clip and m.loop and m.clip.length / m.speed > 1 / BIRTHS:
            step = m.clip.length / m.speed
            out += [a + k * step for k in range(1, math.ceil((b - a) / step - 1e-9))]
    return out


def _births(shot: Shot, when: Timing, times: list[float]) -> list[float]:
    """The times to read the surface of a moving model that gives off particles: BIRTHS a second over the lives of
    those in the air on the frames drawn, and just either side of a jump, so that no particle is born half way. They
    are always whole steps from 0, so a frame drawn alone reads the surface at the very times the render does."""
    moving, steps = {m.asset for m in shot.motion}, set()
    for e in shot.effects:
        if e.emit in PARTICLES and e.asset in moving:
            a, b = max(0.0, when.times[e.start]), min(when.times[e.end], when.length)
            longest = PARTICLES[e.emit]["life"] * PARTICLES_LIVES[1] + 0.2
            for t in times:
                lo, hi = max(a, t - longest), min(b, t + 0.2)
                if lo <= hi:
                    steps.update(k / BIRTHS for k in range(int(lo * BIRTHS), int(hi * BIRTHS) + 2))
            first, last = min(steps, default=0.0), max(steps, default=0.0)
            steps.update(j + by for j in _jumps(shot, when, e.asset) if first < j < last for by in (-1e-4, 1e-4))
    return sorted({round(t, 6) for t in steps})


def _effects(shot: Shot, when: Timing, times: list[float]) -> list[dict]:
    """Each effect track: the asset, its kind, the parts it is on, the cut's side or the glow's colour and
    strength, and its value on every frame. Then each `emit` of particles (see _emit)."""
    xray = MATERIALS["xray"]
    out = []
    for group in dict.fromkeys(e.group() for e in shot.effects if e.kind != "emit"):
        items = [e for e in shot.effects if e.group() == group]
        aid, kind, parts = group
        track = {"asset": aid, "kind": kind, "parts": list(parts),
                 "track": [effect_at(shot, when, group, t) for t in times]}
        if kind == "cut":
            track.update(side=items[0].side, fill=items[0].fill)
        else:
            color = next((e.color for e in items if e.color), None)
            track.update(color=list(color or xray["Color"]), strength=xray["Strength"])
        out.append(track)
    return out + [_emit(shot, e, k, when, times) for k, e in enumerate(e for e in shot.effects if e.emit in PARTICLES)]


def _emit(shot: Shot, e, seed: int, when: Timing, times: list[float]) -> dict:
    """An `emit` for the bridge: what it gives off (presets.PARTICLES), when, and the time of every frame. All of it
    follows from the whole shot, so a frame drawn alone has the particles it has in the render."""
    look = {**PARTICLES[e.emit], "lives": list(PARTICLES_LIVES), **({"color": list(e.color)} if e.color else {})}
    a, b = when.times[e.start], when.times[e.end]
    if a <= 0:  # from the shot's start: already in the air as it opens
        a -= look["life"] * PARTICLES_LIVES[1]
    look["rate"] = min(look["rate"] * e.amount, PARTICLES_MOST / max(b - a, 1e-6))
    out = {"asset": e.asset, "kind": "emit", "parts": list(e.parts), "look": look, "window": [a, b], "seed": seed,
           "clock": list(times)}
    # how far each cut on the asset has come while it gives off: nothing comes off what is cut away
    cuts = [c for c in shot.effects if c.kind == "cut" and c.asset == e.asset]
    sides = {c.group(): c.side for c in cuts}
    if sides:
        # just either side of the cuts' marks too, so one that is made at once is not spread out
        marks = {when.times[m] + by for c in cuts for m in (c.start, c.end) for by in (-1e-4, 1e-4)}
        first, last = int(max(a, 0) * BIRTHS), int(max(b, 0) * BIRTHS) + 1
        grid = sorted({k / BIRTHS for k in range(first, last + 1)}
                      | {t for t in marks if first / BIRTHS < t < last / BIRTHS})
        out["cuts"] = [{"parts": list(group[2]), "side": side, "times": grid,
                        "track": [effect_at(shot, when, group, t) for t in grid]} for group, side in sides.items()]
    return out


class FakeEngine(RenderEngine):
    """Flat colours: the background from the shot, a bar that moves with the camera. For tests and for trying the
    pipeline without Blender; it never says anything true about the picture."""
    name = "fake"
    licence = "MIT (part of manimvox)"
    description = "flat colours for tests, no 3D"

    def status(self) -> EngineStatus:
        return EngineStatus(True, "built in")

    def fingerprint(self) -> str:
        return "fake 2"

    def compile(self, shot, when, quality, times, root) -> Job:
        return Job(self.name, quality, list(times), {"shot": shot.data(root), "size": list(quality.size),
                                                     "track": _track(shot, when, times), **_shake(shot, when, times)},
                   shot.depends())

    def run(self, job, root, out, frames, progress=lambda _: None) -> str:
        from PIL import Image, ImageDraw

        w, h = job.input["size"]
        base = hashlib.sha256(json.dumps(job.input["shot"], sort_keys=True).encode()).digest()
        out.mkdir(parents=True, exist_ok=True)
        for n in frames:
            az, dist, elev, _slide = job.input["track"][n - 1]
            if "shake" in job.input:  # the bar goes where the subject does: right as the camera pans left, down as
                tilt, pan = job.input["shake"][n - 1][3:5]  # it tilts up
                az, elev = az + pan, elev - tilt
            img = Image.new("RGB", (w, h), tuple(base[:3]))
            bar = max(2, int(w / 8 / dist))
            x = int((az + 180) % 360 / 360 * w - bar / 2)  # in the middle at 0, so a small turn either way moves it
            ImageDraw.Draw(img).rectangle([x, int(h * (0.5 - elev / 200)), x + bar, h - 1], fill=(240, 240, 240))
            write_atomic(out / frame_name(n), lambda p, img=img: img.save(p, format="PNG"))
            progress(f"frame {n}")
        return "fake"


# Blender's settings for each quality: EEVEE for looking and drafting, Cycles for the final
BLENDER = {
    "preview": {"engine": "eevee", "samples": 32},
    "draft": {"engine": "eevee", "samples": 16},
    "final": {"engine": "cycles", "samples": 128, "motion_blur": True},
}


class BlenderEngine(RenderEngine):
    name = "blender"
    licence = "GPL-3.0-or-later (Blender; the pictures it renders are yours)"
    description = "Blender: EEVEE for previews and drafts, Cycles for finals"

    FRESH = 60.0  # seconds a lookup of Blender is reused: one per preview or render, yet an upgrade is seen

    def __init__(self) -> None:
        self._found: tuple[float, str, Path, str] | None = None  # when, MANIMVOX_BLENDER then, path, version

    def _lookup(self) -> tuple[Path, str]:
        """Blender's path and version (starting it to ask), reused for FRESH seconds while MANIMVOX_BLENDER is
        unchanged. Raises BlenderError."""
        from .blender_app import ENV, require_blender

        env = os.environ.get(ENV, "")
        if self._found and time.monotonic() - self._found[0] < self.FRESH and self._found[1] == env:
            return self._found[2], self._found[3]
        path, version = require_blender()
        self._found = (time.monotonic(), env, path, ".".join(map(str, version)))
        return path, self._found[3]

    def status(self) -> EngineStatus:
        from .blender_app import BlenderError

        try:
            path, version = self._lookup()
        except BlenderError as e:
            return EngineStatus(False, str(e))
        return EngineStatus(True, f"Blender {version} at {path}")

    def _app(self) -> Path:
        return self._lookup()[0]

    def check(self, shot) -> list[str]:
        played = [m.text() for m in shot.motion if m.clip and m.clip.bvh is None]
        if not played:
            return []
        from .blender_app import BlenderError

        try:
            version = self._lookup()[1]
        except BlenderError:  # not on this machine: the target says what it needs, and the bridge checks again
            return []
        if tuple(int(v) for v in version.split(".")[:2]) >= PLAY_BLENDER:
            return []
        need = ".".join(map(str, PLAY_BLENDER))
        return [f"motion {t}: playing a model's own animations needs Blender {need} or later (this is {version})"
                for t in played]

    def fingerprint(self) -> str:
        from .blender_app import BRIDGE

        return f"blender {self._lookup()[1]} bridge {hashlib.sha256(BRIDGE.read_bytes()).hexdigest()[:16]}"

    def compile(self, shot, when, quality, times, root) -> Job:
        rel = lambda p: Path(p).relative_to(root).as_posix()
        settings = BLENDER[quality.name]
        # a shot with motion is framed around every place its models go: these times follow the frames' own in each
        # track
        framing = _framing(shot, when)
        births = _births(shot, when, times)
        motion, placed, still = _motion(shot, when, list(times) + framing + births, rel)
        dof = shot.focus is not None and quality.name == "final"
        racks = dof and any(m.kind == "rack_focus" for m in shot.moves)
        data = {
            "models": {aid: rel(p) for aid, p in sorted(shot.assets.items())},
            "hdri": shot.hdri if shot.hdri in BUILTIN_HDRIS else rel(shot.hdri),
            "hdri_strength": shot.strength, "hdri_rotation": shot.rotation, "ground": shot.ground,
            "lens": shot.lens, "dof": {"focus": shot.focus, "fstop": shot.fstop} if dof else None,
            "track": _track(shot, when, times),
            # where the focus is on each frame, [from asset, to asset, 0..1], when a rack_focus moves it
            "focus_track": [list(focus_at(shot, when, t)) for t in times] if racks else None,
            "materials": dict(sorted(shot.materials.items())),
            "motion": motion, "placed": placed, "still": still, "framing_from": len(times),
            "background": shot.light["background"] if shot.light else None,
            "lamps": shot.light["lamps"] if shot.light else [],
            "engine": settings["engine"], "samples": settings["samples"],
            "motion_blur": settings.get("motion_blur", False) and len(times) > 1,
            "size": list(quality.size), "fps": quality.fps, "seed": 0,
        }
        if shot.places:  # only when some asset is placed: a shot that places none has the job it had before
            data["places"] = {aid: p.data() for aid, p in sorted(shot.places.items())}
        data.update(_shake(shot, when, times))
        if shot.effects:
            data["effects"] = _effects(shot, when, times)
        if births:
            data["births"] = births
        falls = physics.falling(shot, when)
        # a model that falls from a height given in `at` falls to height 0, though nothing may stand there
        if any(m.asset in shot.places and shot.places[m.asset].at for m in falls):
            data["level"] = True
        same = {k: data[k] for k in ("models", "places", "level") if k in data}  # in every job about these models

        def whole(steps, long):  # all the models and their motion, for the falls: each step, then the framing times
            motion, placed, still = _motion(shot, when, [*steps, *_framing(shot, long)], rel)
            return {**same, "still": still, "framing_from": len(steps), "motion": motion, "placed": placed}
        fall, sims = physics.simulation(shot, when, whole, lambda aid: _jumps(shot, when, aid)), {}
        if fall:
            sims[fall[0]] = fall[1]
            data["physics"] = physics.read(fall[0], [*times, *framing, *births], when)

        def scene(steps, aid):  # the models, and the motion of the one that gives off a fluid, for its simulation:
            # each step, and then the shot's opening, which a turn is about (the bridge's `stand`)
            motion, placed, still = _motion(shot, when, [*steps, 0.0], rel)
            mine = {"physics": {"folder": fall[0], "clock": [*steps, 0.0]}} if any(m.asset == aid for m in falls) \
                else {}
            return {**same, "still": still, "framing_from": len(steps),
                    "motion": {k: v for k, v in motion.items() if k == aid},
                    "placed": {k: v for k, v in placed.items() if k == aid}, **mine}
        for e in shot.effects:
            shown = fluids.track(e, when, times) if e.emit in FLUIDS else None
            if shown and any(shown[0]):
                folder, sim = fluids.simulation(shot, e, when, lambda steps, aid=e.asset: scene(steps, aid))
                sims[folder] = sim
                look = {k: v for k, v in FLUIDS[e.emit].items() if k in ("color", "strength", "glow")}
                data["effects"].append({"asset": e.asset, "kind": "fluid", "folder": folder, "steps": shown[0],
                                        "left": shown[1], "look": {**look, **({"color": list(e.color)} if e.color
                                                                              else {})}})
        return Job(self.name, quality, list(times), data, shot.depends(), sims)

    def prepare(self, job, root, frames, note=lambda _: None):
        if job.sims:
            ready(root, job.sims, self._app, note)
            job.files += physics.files(root, job.input.get("physics"))
            job.files += fluids.files(root, job.input.get("effects") or [], frames)

    def run(self, job, root, out, frames, progress=lambda _: None) -> str:
        from .blender_app import run_job

        blender = self._app()
        device = ""

        def on_event(e: dict) -> None:
            nonlocal device
            if e.get("event") in ("ready", "device"):
                device = e.get("device", device)
            if e.get("event") == "frame":
                progress(f"frame {e['n']} in {e['ms'] / 1000:.1f} s")

        out.mkdir(parents=True, exist_ok=True)
        run_job({**job.input, "root": str(root), "out": str(out), "frames": list(frames)}, out / ".job", blender,
                on_event)
        return device


# Bloodshot's settings for each quality. A sample costs more the more there are, steeply past 64
BLOODSHOT = {"preview": 32, "draft": 16, "final": 64}
BOUNCES = 8


class BloodshotEngine(RenderEngine):
    name = "bloodshot"
    licence = "MIT (Bloodshot)"
    description = "Bloodshot, early and Apple silicon only: solid models that stand still, quicker than Cycles"

    def status(self) -> EngineStatus:
        from .bloodshot_app import VERSION, BloodshotError, built, require_bloodshot

        try:
            root = require_bloodshot()
        except BloodshotError as e:
            return EngineStatus(False, str(e))
        first = "" if built(root).is_file() else "; the first render builds manimvox's program, about 2 minutes"
        return EngineStatus(True, f"Bloodshot {VERSION} at {root}{first}")

    def fingerprint(self) -> str:
        from .bloodshot_app import VERSION, look

        return f"bloodshot {VERSION} {look()}"

    def check(self, shot) -> list[str]:
        from .bloodshot_scene import missing

        faults = missing(shot)
        hint = 'draw this shot with --engine blender (for an episode, "engine": "blender" under "shots" in series.json)'
        return [*faults, hint] if faults else []

    def compile(self, shot, when, quality, times, root) -> Job:
        from .bloodshot_scene import scene

        data = scene(shot, when, times, quality.size, quality.name == "final",
                     lambda p: Path(p).relative_to(root).as_posix())
        if shot.hdri not in BUILTIN_HDRIS:
            data["sky"] = Path(shot.hdri).relative_to(root).as_posix()
        data.update(size=list(quality.size), fps=quality.fps, samples=BLOODSHOT[quality.name], bounces=BOUNCES)
        return Job(self.name, quality, list(times), data, shot.depends())

    def prepare(self, job, root, frames, note=lambda _: None):
        from .bloodshot_app import build, require_bloodshot, sky_file

        bloodshot = require_bloodshot()
        sky_file(job.input["sky"], root)  # first: one that cannot be had is told before the build's 2 minutes
        build(bloodshot, note)

    def run(self, job, root, out, frames, progress=lambda _: None) -> str:
        from .bloodshot_app import build, require_bloodshot, run_job

        run_job(job.input, root, out, frames, build(require_bloodshot(), progress),
                lambda n, seconds: progress(f"frame {n} in {seconds:.1f} s"))
        return "Bloodshot on Metal"


_FACTORIES: dict[str, Callable[[], RenderEngine]] = {}
_LIVE: dict[str, RenderEngine] = {}


def register(name: str, factory: Callable[[], RenderEngine]) -> None:
    _FACTORIES[name] = factory
    _LIVE.pop(name, None)


def engine_names() -> list[str]:
    return sorted(_FACTORIES)


def get_engine(name: str) -> RenderEngine:
    if name not in _FACTORIES:
        raise UnknownEngine(f"unknown render engine {name!r} (known: {', '.join(engine_names())})")
    if name not in _LIVE:
        _LIVE[name] = _FACTORIES[name]()
    return _LIVE[name]


register("blender", BlenderEngine)
register("bloodshot", BloodshotEngine)
register("fake", FakeEngine)
