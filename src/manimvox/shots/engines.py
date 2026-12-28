"""Render engines for shots (issue #91 section 4.1), looked up by name like voice engines.

An engine turns a shot, its timing and a quality into a Job (`compile`), then draws the job's frames (`run`).
`blender` renders with Blender as a separate program; `fake` draws flat colours, so the whole pipeline runs in
tests without Blender. Where a job runs (this machine, a render farm, a cloud GPU) is a later, separate choice
(phase 4); today it is this machine."""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .presets import MATERIALS
from .shot import (
    BUILTIN_HDRIS,
    Shot,
    Timing,
    clip_at,
    clips_of,
    effect_at,
    first_clip,
    focus_at,
    placed_at,
    shaken,
    view,
)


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


def _motion(shot: Shot, when: Timing, times: list[float], rel) -> tuple[dict, dict, dict]:
    """What moves each asset on every frame: its clips and, per frame, [which clip, the clip's time in seconds];
    for an asset that turns, moves or scales, [turn, right, up, toward, scale] per frame (see shot.placed_at); and
    for a model with animations, its first one, whose first pose it stands in when no clip plays."""
    clips, placed, still = {}, {}, {}
    for aid in sorted(shot.assets):
        first = first_clip(shot.assets[aid])
        if first is not None:
            still[aid] = _play(first)
        mine = clips_of(shot, when, aid)
        if mine:
            clips[aid] = {
                "clips": [_play(c) if c.bvh is None else
                          {"bvh": rel(c.bvh), "bones": [list(b) for b in c.bones], "face": c.face,
                           "frame_time": c.frame_time} for c in (m.clip for m in mine)],
                "track": [list(clip_at(shot, when, aid, t)) for t in times],
            }
        if any(m.asset == aid and not m.clip for m in shot.motion):
            placed[aid] = [placed_at(shot, when, aid, t) for t in times]
    return clips, placed, still


def _effects(shot: Shot, when: Timing, times: list[float]) -> list[dict]:
    """Each effect track: the asset, its kind, the parts it is on, the cut's side or the glow's colour and
    strength, and its value on every frame."""
    xray = MATERIALS["xray"]
    out = []
    for group in dict.fromkeys(e.group() for e in shot.effects):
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
        # a shot with motion is framed around every place its models go: FRAMING times over the whole shot follow
        # the frames' own in each track, whatever frames this job draws, so a preview frames as the render does
        framing = [when.length * k / (FRAMING - 1) for k in range(FRAMING)] if shot.motion else []
        motion, placed, still = _motion(shot, when, list(times) + framing, rel)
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
        return Job(self.name, quality, list(times), data, shot.depends())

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
register("fake", FakeEngine)
