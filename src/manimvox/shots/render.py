"""Render a shot (issue #91 section 5; experimental, feature "shots"): one preview frame, or every frame of a draft
or final, cached and resumed.

Frames go in build/shots/<name>/<quality>-<engine>-<key>/, numbered from 00001.png. The key is a hash of everything the
picture depends on: the engine's job (the shot, its timing, the quality's settings), the bytes of every file it
reads, and the engine's own version. An unchanged shot is never rendered again, and an interrupted render goes on
from the frames already there: each frame is written whole or not at all. A new key replaces the shot's older
frames of that quality and engine, so only the latest are kept."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .engines import QUALITIES, Job, Quality, frame_name, get_engine
from .shot import Shot, Timing, load_shot, timing
from .targets import Usage

OUT = Path("build") / "shots"
DEFAULT_ENGINE = "blender"


class ShotsError(ValueError):
    """A shot cannot be rendered here: the message says why and what to do."""


@dataclass(frozen=True)
class Rendered:
    path: Path  # the frames' folder, or the preview's PNG
    engine: str
    quality: str
    frames: int  # in the shot (1 for a preview)
    drawn: int  # rendered by this call; the rest were already there
    seconds: float  # this call's rendering time
    device: str  # what drew them, as the engine names it ("" when nothing was drawn)
    timing: Timing
    usage: Usage | None = None  # what the render used, on rented GPUs


def settings(root: Path) -> dict:
    """series.json's "shots" object, or {} when it has none."""
    try:
        data = json.loads((Path(root) / "series.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    value = data.get("shots", {}) if isinstance(data, dict) else {}
    if not isinstance(value, dict):
        raise ShotsError(f"series.json: 'shots' must be an object such as {{\"engine\": \"blender\"}}, got {value!r}")
    return value


def engine_name(root: Path, override: str | None = None) -> str:
    """The engine to render with: `override`, else series.json's shots.engine, else blender. Raises ShotsError
    when it is not a known engine."""
    from .engines import engine_names

    name = override or settings(root).get("engine", DEFAULT_ENGINE)
    if not isinstance(name, str) or name not in engine_names():
        where = "" if override else "series.json shots.engine: "
        raise ShotsError(f"{where}unknown render engine {name!r} (known: {', '.join(engine_names())})")
    return name


def target_name(root: Path, quality: str, override: str | None = None) -> str:
    """Where to render: `override`, else series.json's shots.where for a final, else this machine. Raises ShotsError
    when it is not a known target."""
    from .targets import target_names

    name = override or (settings(root).get("where", "local") if quality == "final" else "local")
    if not isinstance(name, str) or name not in target_names():
        where = "" if override else "series.json shots.where: "
        raise ShotsError(f"{where}unknown render target {name!r} (known: {', '.join(target_names())})")
    return name


TIMINGS = "timings.json"  # in build/shots/: how long this project's frames took, for the estimate before a render


def _timing_key(engine: str, quality: str, target: str) -> str:
    return f"{engine}/{quality}/{target}"


def record_timing(root: Path, engine: str, quality: Quality, target: str, seconds: float, frames: int) -> None:
    """Remember the seconds a megapixel of `quality` took on `target`, so a later render can say how long it will
    take. A failed write only loses the estimate."""
    if frames < 1 or seconds <= 0:
        return
    path = root / OUT / TIMINGS
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        data = data if isinstance(data, dict) else {}
        megapixels = quality.size[0] * quality.size[1] / 1e6
        data[_timing_key(engine, quality.name, target)] = round(seconds / frames / megapixels, 6)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, ValueError):
        pass


def estimate(root: Path, engine: str, quality: Quality, target: str, frames: int, price=None):
    """How long `frames` of `quality` take, from this project's renders: timed on `target`, else on this machine;
    with the target's `price`, what that much GPU time costs."""
    from .targets import Estimate

    try:
        data = json.loads((root / OUT / TIMINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    megapixels = quality.size[0] * quality.size[1] / 1e6
    for where in dict.fromkeys((target, "local")):
        per = data.get(_timing_key(engine, quality.name, where)) if isinstance(data, dict) else None
        if isinstance(per, (int, float)) and per > 0:
            return Estimate(frames, per * megapixels * frames, where, price)
    return Estimate(frames, None, price=price)


def parse_times(items: list[str] | None) -> dict[str, float]:
    """MARK=SECONDS strings, such as open=1.5, as each mark's time."""
    times = {}
    for item in items or ():
        mark, eq, text = item.partition("=")
        try:
            if not eq:
                raise ValueError
            times[mark.strip()] = float(text)
        except ValueError:
            raise ShotsError(f"a mark's time is MARK=SECONDS, such as open=1.5, got {item!r}") from None
    return times


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def cache_key(job: Job, root: Path, fingerprint: str) -> str:
    files = {Path(p).relative_to(root).as_posix(): file_digest(p) for p in job.files}
    blob = json.dumps({"engine": job.engine, "version": fingerprint, "quality": job.quality.name,
                       "times": job.times, "input": job.input, "files": files}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def frame_times(when: Timing, fps: int) -> list[float]:
    """The time of every frame: one each 1/fps s from 0, as many as fit in the shot's length (at least one). As in
    any video, the last frame is 1/fps before `end`: a move that ends at `end` is held there by the next shot or
    picture, and `preview --at end` shows where it arrives."""
    n = max(1, round(when.length * fps))
    return [round(i / fps, 6) for i in range(n)]


def _prepare(root: Path, name: str, engine: str | None, times: dict[str, float] | None, length: float | None,
             where: str = "local", check: bool = True):
    """The shot, its engine, the target and the timing; with `check`, stops unless the target can render now."""
    from ..experimental import require
    from .targets import get_target

    require("shots", root)
    shot = load_shot(root, name)
    eng = get_engine(engine_name(root, engine))
    missing = eng.check(shot)
    if missing:
        raise ShotsError(f"the {eng.name} engine cannot draw shot {name}: {'; '.join(missing)}")
    target = get_target(where)
    if check:
        status = target.status(root, eng)
        if not status.ready:
            raise ShotsError(status.detail)
    return shot, eng, target, timing(shot, times, length)


def render_shot(root: Path, name: str, quality: str = "draft", *, engine: str | None = None,
                where: str | None = None, confirm: Callable[[str], bool] = lambda _: False,
                times: dict[str, float] | None = None, length: float | None = None,
                size: tuple[int, int] | None = None, fps: int | None = None, use: str = "",
                note: Callable[[str], None] = lambda _: None) -> Rendered:
    """Every frame of shot `name` at `quality` ("draft" or "final"), rendering only those not already there. `size`
    and `fps` replace the quality's own, as an episode needs them (a framed shot is its box's size). `use` names
    one use of the shot, such as an episode's (ep01.0): a render replaces older frames of its own use only.
    `where` is the render target (default: series.json's shots.where for a final, else this machine); a remote one
    renders only when `confirm` agrees to the question, which starts "Send shot"."""
    if quality not in ("draft", "final"):
        raise ShotsError(f"a shot renders as draft or final, got {quality!r} (for one frame, preview it)")
    root = Path(root).resolve()
    # the target is checked only when frames are missing: a cached final needs no farm
    shot, eng, target, when = _prepare(root, name, engine, times, length, target_name(root, quality, where), False)
    q = QUALITIES[quality]
    if size is not None or fps is not None:
        q = Quality(q.name, tuple(size or q.size), fps or q.fps)
        if min(q.size) < 16 or q.fps < 1:
            raise ShotsError(f"a shot is at least 16x16 pixels at 1 fps or more, got {q.size[0]}x{q.size[1]} at "
                             f"{q.fps} fps")
    job = eng.compile(shot, when, q, frame_times(when, q.fps), root)
    try:
        key = cache_key(job, root, target.fingerprint(root, eng))
    except RuntimeError as e:  # the engine is not here to name its version (BlenderError): say why, as status does
        raise ShotsError(str(e)) from e
    if use and not re.fullmatch(r"[A-Za-z0-9_.-]+", use):  # an episode's stem may hold any of these
        raise ShotsError(f"use must be letters, digits, _, . and -, got {use!r}")
    # the engine is in the name, so a draft drawn by the fake engine in a pinch never replaces Blender's frames
    # a farm's frames have a name of their own, so rendering on the farm never replaces this machine's, nor back
    by = f"{eng.name}-{target.name}" if target.remote else eng.name
    prefix = f"{quality}-{by}-{use}-" if use else f"{quality}-{by}-"
    folder = root / OUT / name / f"{prefix}{key}"
    for part in folder.glob(".*.part.png"):  # cut short by an earlier run (none when the folder is not there yet)
        part.unlink(missing_ok=True)
    todo = [n for n in range(1, job.frames + 1) if not (folder / frame_name(n)).is_file()]
    if todo and len(todo) < job.frames:
        note(f"shots: {job.frames - len(todo)} of {job.frames} frames already rendered, going on from there")
    device, usage, t0 = "", None, time.perf_counter()
    if todo:
        status = target.status(root, eng)
        if not status.ready:
            raise ShotsError(status.detail)
        eng.prepare(job, root, todo, note)  # before a farm's question: it says how much is sent
    if todo and target.remote:
        try:
            files = sum(Path(p).stat().st_size for p in job.files)
        except OSError as e:
            raise ShotsError(f"shot {name} reads {e.filename}, which is gone: {e.strerror}") from None
        guess = estimate(root, eng.name, q, target.name, len(todo), target.price(root)).text()
        question = (f"Send shot {name} to {target.destination(root)}? It sends the {eng.name} job and "
                    f"{len(job.files)} project file{'s' if len(job.files) != 1 else ''} ({files / 1e6:.1f} MB) to "
                    f"render {guess}.")
        if not confirm(question):
            raise ShotsError(f"not sent: {question} Ask the user; with their go-ahead pass --yes (agent tools: "
                             "allow_upload=true), or render here with --where local")
        note(f"shots: {name}: {guess} on {target.name}")
    if todo:
        folder.mkdir(parents=True, exist_ok=True)  # only now: a render refused above leaves nothing behind
        t0 = time.perf_counter()  # after the question: an answer's wait is not rendering
        on = "" if target.name == "local" else f" on {target.name}"
        note(f"shots: rendering {len(todo)} {quality} frames of {name} with {eng.name}{on}")
        drawn = target.run(eng, job, root, folder, todo, note)
        device, usage = drawn.by, drawn.usage
        if usage is not None:
            note(f"shots: {target.name}: {usage.text()}")
        if not target.remote:  # a farm's time includes its queue, staging and frames from an earlier job
            record_timing(root, eng.name, q, target.name, time.perf_counter() - t0, len(todo))
    # an older picture of this use, quality and engine, kept until this one is whole
    for old in (root / OUT / name).glob(prefix + "?" * len(key)):
        if old != folder and old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    return Rendered(folder, eng.name, quality, job.frames, len(todo), time.perf_counter() - t0, device, when, usage)


def preview_shot(root: Path, name: str, at: str | float = "start", *, engine: str | None = None,
                 times: dict[str, float] | None = None, length: float | None = None, out: Path | None = None,
                 note: Callable[[str], None] = lambda _: None) -> Rendered:
    """One frame of shot `name` at a mark or a time in seconds, at preview quality: the look, check, fix loop."""
    root = Path(root).resolve()
    shot, eng, _target, when = _prepare(root, name, engine, times, length)  # a preview always renders here
    t = when.at(at)
    q = QUALITIES["preview"]
    job = eng.compile(shot, when, q, [t], root)
    key = cache_key(job, root, eng.fingerprint())
    cached = root / OUT / name / f"preview-{key}.png"
    device, t0, drawn = "", time.perf_counter(), 0
    if cached.is_file():
        os.utime(cached)  # used again: newest, so pruning keeps it
    else:
        work = root / OUT / name / f".preview-{key}"
        for old in (root / OUT / name).glob(".preview-*"):  # left by an interrupted preview
            shutil.rmtree(old, ignore_errors=True)
        eng.prepare(job, root, [1], note)
        device = eng.run(job, root, work, [1], note)
        cached.parent.mkdir(parents=True, exist_ok=True)
        (work / frame_name(1)).replace(cached)
        shutil.rmtree(work, ignore_errors=True)
        drawn = 1
        _prune_previews(cached)
    path = cached
    if out is not None:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, out)
        path = out
    return Rendered(path, eng.name, "preview", 1, drawn, time.perf_counter() - t0, device, when)


KEEP_PREVIEWS = 20  # a shot's newest previews kept, so a look-and-fix loop does not fill the disk


def _prune_previews(newest: Path) -> None:
    """Keep `newest` and the shot's other most recent previews, KEEP_PREVIEWS in all."""
    others = [p for p in newest.parent.glob("preview-*.png") if p != newest]
    others.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for old in others[KEEP_PREVIEWS - 1:]:
        old.unlink(missing_ok=True)


def check_shot(root: Path, name: str) -> tuple[Shot, list[str]]:
    """The shot, if it is valid (else ShotError), and warnings: assets with no source or licence on record."""
    from ..assets import AssetError, load

    root = Path(root).resolve()
    shot = load_shot(root, name)
    try:
        recorded = {a.get("file") for a in load(root)}
    except AssetError as e:
        return shot, [str(e)]
    warnings = [f"{p.relative_to(root).as_posix()} has no source or licence in research/assets.json; record it "
                "(manimvox assets add) and credit it in FACTS.md before the video is shared"
                for p in shot.files() if p.relative_to(root).as_posix() not in recorded]
    from .presets import project_presets
    from .shot import FOLDER, hdri_in

    warnings += [f"motion {m.text()}: {len(m.clip.unpaired)} joint(s) of {m.clip.bvh.name} pair with no one bone of the "
                 f"model by name, so they stay still ({', '.join(m.clip.unpaired[:6])}"
                 f"{'...' if len(m.clip.unpaired) > 6 else ''}); pair them in bones if they should move"
                 for m in shot.motion if m.clip and m.clip.unpaired]
    _m, _l, faults = project_presets(root / FOLDER, lambda v, at, errs: hdri_in(root, v, at, errs))
    warnings += [f"{f} (no shot can use it until it is fixed)" for fs in faults.values() for f in fs]
    return shot, warnings + _units(shot) + _drops(shot)


UNITS_APART = 100  # models whose files' sizes differ this many times are likely in different units (mm and m)


def _units(shot: Shot) -> list[str]:
    """A warning when two models no `size` scales differ in their files' sizes by UNITS_APART times or more: one is
    likely in millimetres and the other in metres, and the small one would vanish beside the big one."""
    from .shot import model_size

    sizes = {aid: model_size(p) for aid, p in sorted(shot.assets.items())
             if not (shot.places.get(aid) and shot.places[aid].size)}
    sizes = {k: v for k, v in sizes.items() if v}
    if len(sizes) < 2:
        return []
    small, big = min(sizes, key=sizes.get), max(sizes, key=sizes.get)
    if sizes[big] < UNITS_APART * sizes[small]:
        return []
    return [(f"assets {small} and {big} differ about {sizes[big] / sizes[small]:,.0f} times in size in their files "
             f"({sizes[small]:.4g} and {sizes[big]:.4g} along the longest side), likely different units; give each "
             "a size in metres (assets.ID.size) unless that is meant")]


DROPS = (0.01, 50)  # metres: a falling model shorter or longer than these is likely in another unit


def _drops(shot: Shot) -> list[str]:
    """A warning for a falling model with no `size` whose file makes it tiny or huge: things fall by their real size,
    so a cup drawn 80 units high would fall as slowly as a tower."""
    from .shot import model_size

    out = []
    for aid in dict.fromkeys(m.asset for m in shot.motion if m.physics):
        long = None if shot.places.get(aid) and shot.places[aid].size else model_size(shot.assets[aid])
        if long and not DROPS[0] <= long <= DROPS[1]:
            out.append(f"{aid} falls as something {long:.4g} m long, its size in its file, so it looks "
                       f"{'slow' if long > DROPS[1] else 'very quick'}; give it its size in metres (assets.{aid}.size) "
                       "unless that is meant")
    return out
