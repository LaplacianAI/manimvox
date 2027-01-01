"""Run Manim for one episode in a subprocess, with the environment the kit reads."""
from __future__ import annotations

import ast
import errno
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from .project import EpisodeRef, Project
from .voice import VoiceSpec

Quality = Literal["draft", "final"]


class RenderError(Exception):
    pass


def manim_command(ep: EpisodeRef, quality: Quality, media_dir: Path, transparent: bool = False) -> list[str]:
    q = ["-ql", "--fps", "10"] if quality == "draft" else ["-qh", "--fps", "30"]
    if quality == "draft" or transparent:
        # a draft never keeps a cache; a clear (GPU) render must not use one: a cached play advances scene.time by
        # its exact run_time, not the whole frames it adds, so the GPU timeline would drift from the video
        q.append("--disable_caching")
    if transparent:  # GPU layers and effects go around the picture afterwards: a .mov with alpha, cleared to black
        q += ["--transparent", "--config_file", str(Path(__file__).parent / "gpu" / "clear.cfg")]
    elif quality == "final":  # x264's "veryfast" at crf 20 looks like Manim's own "medium" at 23, for half the work
        q += ["--encoder-option", "preset=veryfast", "--encoder-option", "crf=20"]
    return [sys.executable, "-m", "manim", "render", *q, "--progress_bar", "none",
            "--media_dir", str(media_dir), "-o", ep.stem, str(ep.path), ep.cls]


def built_path(project: Project, ep: EpisodeRef, quality: Quality) -> Path:
    media = project.build_dir / ep.stem / ("media_draft" if quality == "draft" else "media")
    res = "480p10" if quality == "draft" else "1080p30"
    return media / "videos" / ep.stem / res / f"{ep.stem}.mp4"


def _gpu_backend(project: Project, quality: Quality, fallback: bool, note: Callable[[str], None]):
    """The renderer post.gpu names, open, or None to leave the GPU layers and effects out (a draft, or
    `fallback`). Raises RenderError when none works and the caller did not ask to fall back, before Manim spends any
    time."""
    from .experimental import ExperimentalOff, require
    from .gpu.backend import BackendUnavailable
    from .gpu.probe import select

    try:
        require("gpu", project.root)
    except ExperimentalOff as e:
        if quality != "draft" and not fallback:
            raise RenderError(f"{e}\nor render with --gpu-fallback to leave the GPU layers and effects out, "
                              "or set post.gpu.enabled to false") from e
        note(f"warning: the GPU layers and effects are left out: {e}")
        return None
    try:
        found, be = select(project.post.gpu.renderer)
    except ValueError as e:  # a renderer name select() does not know
        raise RenderError(f"post.gpu.renderer: {e}") from e
    except BackendUnavailable as e:
        if quality == "draft" or fallback:
            note(f"warning: no GPU renderer works here, so the GPU layers and effects are left out: {e}")
            return None
        raise RenderError(f"post.gpu is on but no GPU renderer works here: {e}\n"
                          "render with --gpu-fallback to leave the GPU layers and effects out, "
                          "or set post.gpu.enabled to false") from e
    note(f"gpu: renderer {found.id} ({getattr(be, 'adapter', '') or found.adapter})")
    return be


def render_episode(project: Project, ep: EpisodeRef, quality: Quality, voice: VoiceSpec | None,
                   gpu_fallback: bool = False, note: Callable[[str], None] | None = None, where: str | None = None,
                   confirm: Callable[[str], bool] = lambda _: False) -> Path:
    """Render `ep` with Manim and return the video. With post.gpu on and GPU layers in the episode or effects in
    post.gpu, Manim renders with a clear background and `gpu.compose` draws the layers and effects around it; a draft
    without a working renderer, or `gpu_fallback`, leaves them out with a warning. `where` is where its 3D shots
    render (default: series.json's shots.where for a final, else this machine); a farm or cloud GPU is used only when
    `confirm` agrees, asked once an episode, for the first shot with frames to render (after Manim, which places its
    marks)."""
    if not ep.path.exists():
        raise RenderError(f"{ep.path} does not exist")
    note = note or (lambda line: print(line, file=sys.stderr))
    opts = project.post.gpu
    if not opts.enabled and (opts.effects or opts.text != "crisp"):
        note("warning: post.gpu sets " + ", ".join([*opts.effects, *(["text"] if opts.text != "crisp" else [])])
             + " but not \"enabled\": true, so it changes nothing; set post.gpu.enabled to true to use it")
    # an episode with no layers, in a project with no effects, renders as if post.gpu were off
    layers = opts.enabled and _calls_gpu(ep, project.root)
    gpu = layers or (opts.enabled and bool(opts.effects))
    shots = _calls(ep, project.root, "shot")
    if where is not None:  # a typo is an error even for an episode with no shots
        from .shots.render import ShotsError, target_name

        try:
            target_name(project.root, quality, where)
        except ShotsError as e:
            raise RenderError(str(e)) from e
        if not shots:
            note(f"note: --where {where} is where 3D shots render, and {ep.stem} shows none, so it changes nothing")
    if shots:  # before Manim spends any time
        from .experimental import ExperimentalOff, require

        try:
            require("shots", project.root)
        except ExperimentalOff as e:
            raise RenderError(f"{ep.stem} shows a 3D shot (self.shot): {e}") from e
        from .shots.engines import get_engine
        from .shots.render import ShotsError, engine_name, target_name
        from .shots.targets import get_target

        try:
            eng = get_engine(engine_name(project.root))
            target = get_target(target_name(project.root, quality, where))
            # a final here draws its shots with the project's engine: it must work. A farm is asked about (and
            # checked) only for a shot whose frames are not cached yet, once Manim has placed its marks.
            status = target.status(project.root, eng) if quality == "final" and not target.remote else None
        except ShotsError as e:
            raise RenderError(f"{ep.stem} shows a 3D shot: {e}") from e
        if status is not None and not status.ready:
            raise RenderError(f"{ep.stem} shows a 3D shot, and its engine cannot render here: {status.detail}")
        shot_where = target.name
    backend = _gpu_backend(project, quality, gpu_fallback, note) if gpu else None
    if backend is None and not layers:
        gpu = False  # effects only, and nothing to draw them on: the plain render, not a clear one to composite
    # what Manim's run is told: GPU layers may be added ("1"), or would not be drawn ("plain")
    gpu_env = "1" if gpu else ("plain" if opts.enabled else None)
    if gpu and opts.bloom:
        _warn_idle_bloom(project, layers, note)  # before Manim spends any time
    gpu = gpu or shots  # either way Manim renders clear and the compositor draws what goes under it
    built = built_path(project, ep, quality)
    built.unlink(missing_ok=True)  # only now: a render refused above keeps the last good video
    try:
        return _render(project, ep, quality, voice, built, gpu, backend, note, gpu_env, shots,
                       shot_where if shots else "local", _once(confirm))
    finally:
        if backend is not None:
            from .gpu.probe import close_quietly

            close_quietly(backend)


def _warn_idle_bloom(project: Project, layers: bool, note: Callable[[str], None]) -> None:
    """Say when post.gpu.bloom cannot show: it glows only from light above the theme's background."""
    from .gpu.theme import ThemeUniform
    from .kit.theme import Theme

    if ThemeUniform.from_theme(Theme.from_dict(project.theme)).bg_luma > 0.8:
        note("warning: bloom glows from light above the background, and this theme's background is light, so it will "
             "barely show; leave post.gpu.bloom at 0 for a light theme")
    elif not layers and project.post.gpu.text == "crisp":
        note("warning: bloom has nothing to glow from: with text \"crisp\" it works on the GPU layers, and this "
             "episode has none; set post.gpu.text to \"soft\" to let it glow from Manim's picture")


def _calls_gpu(ep: EpisodeRef, root: Path) -> bool:
    """Whether the episode calls self.gpu(...); see `_calls`."""
    return _calls(ep, root, "gpu")


def _calls(ep: EpisodeRef, root: Path, method: str) -> bool:
    """Whether the episode calls self.<method>(...) (Episode.gpu, Episode.shot) in its code, not a comment or a
    string: in its file or in a project module it imports, such as a shared base class. Only an episode that calls
    self.gpu or self.shot is rendered clear and composited (GPU layers also need a renderer); another one renders as
    usual, and a layer or shot added from code this cannot see stops with a hint. A file that does not parse is left
    to Manim."""
    seen: set[Path] = set()
    todo = [ep.path.resolve()]
    root = root.resolve()
    while todo:
        path = todo.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        try:
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except (SyntaxError, ValueError):
            continue
        for n in ast.walk(tree):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == method
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"):
                return True
            todo += _local_modules(n, path, root)
    return False


def _local_modules(node: ast.AST, path: Path, root: Path) -> list[Path]:
    """The project files an import statement in `path` may load: from the project root or the file's folder (where
    Manim puts the episode), or relative; `from pkg import mod` may name a module too. Never the kit's own code."""
    if isinstance(node, ast.Import):
        names, bases = [a.name for a in node.names], [root, path.parent]
    elif isinstance(node, ast.ImportFrom):
        mod = node.module or ""
        # `from . import x` runs the package's __init__.py, then loads x; never a sibling file named after the folder
        names = ([mod] if mod else ([""] if node.level else [])) + [f"{mod}.{a.name}".lstrip(".") for a in node.names]
        if node.level:
            base = path.parent
            for _ in range(node.level - 1):
                base = base.parent
            bases = [base]
        else:
            bases = [root, path.parent]
    else:
        return []
    out = []
    for base in bases:
        for name in names:
            stem = base.joinpath(*name.split(".")) if name else base
            if not stem.name:  # a relative import above the filesystem root
                continue
            # stem.parent / name.py, not with_suffix: a folder named my.proj must not become my.py; "." is only the
            # package's own __init__.py
            for cand in ((stem.parent / f"{stem.name}.py",) if name else ()) + (stem / "__init__.py",):
                cand = cand.resolve()
                if cand.is_relative_to(root) and cand.is_file():
                    out.append(cand)
    return out


def _render(project: Project, ep: EpisodeRef, quality: Quality, voice: VoiceSpec | None, built: Path, gpu: bool,
            backend, note: Callable[[str], None], gpu_env: str | None = None, shots: bool = False,
            shot_where: str = "local", confirm: Callable[[str], bool] = lambda _: False) -> Path:
    """`gpu`: Manim renders clear and the compositor draws under it (GPU layers, effects or shots)."""
    timeline = project.build_dir / ep.stem / "gpu.json"
    made = built.with_suffix(".mov") if gpu else built
    # A final GPU render keeps what it has done when compositing fails or is stopped: Manim's clear render, the
    # chunks drawn so far, and the files the Manim run wrote. The next final render with the same inputs goes on
    # from there. A draft is quick, and always starts again.
    keep = gpu and quality == "final"
    resume = project.build_dir / ep.stem / "gpu_resume"
    # `kept`: on the way out, leave Manim's render and the resume folder as they are. True while an earlier run's
    # resume point may be all there is (a Ctrl-C now must not throw it away); false from the moment this run starts
    # Manim again, until a failed composite is found worth going on from.
    kept = keep
    try:
        stamp = _input_stamp(project, ep, quality, voice) if keep else ""
        resuming = keep and made.is_file() and _read(resume / "stamp") == stamp and _read(resume / "made") == \
            str(made.stat().st_size)
        if resuming:
            _restore(project, ep, resume, timeline)
            note("gpu: resuming: Manim's render is reused")  # compose says how many frames it keeps
        else:
            kept = False
            _start_fresh(project, ep, quality, voice, built, gpu, made, timeline, resume, note, gpu_env, shots)
            if keep and _input_stamp(project, ep, quality, voice) == stamp:
                _save(project, ep, resume, timeline, stamp, made)
                kept = True  # saved: from here a stop keeps it, until a failure is judged not worth keeping
            elif keep:  # the run changed project files (or someone did meanwhile): a resume could not be told apart
                note("note: this render changed files in the project, so a stopped composite could not resume safely")
                keep = False
        if gpu:
            try:
                _compose(project, ep, made, built, timeline, backend, note,
                         chunks=resume / "chunks" if keep else None, key=stamp, quality=quality,
                         shot_where=shot_where, confirm=confirm)
            except BaseException as e:
                kept = keep and _worth_retrying(e)
                if kept:
                    size = sum(f.stat().st_size for f in (made, *resume.rglob("*")) if f.is_file()) / 1e9
                    where = (f"the frames drawn so far are kept ({size:.1f} GB in {made.parent} and {resume}): run "
                             "the same render again to go on from there")
                    if isinstance(e, RenderError):
                        raise RenderError(f"{e}\n{where}") from e
                    note(where)  # stopped (Ctrl-C): no error of ours to carry it
                raise
            kept = False  # done: nothing to keep
    finally:
        if gpu and not kept:
            made.unlink(missing_ok=True)  # a clear 1080p .mov is gigabytes; the MP4 is what stays
            if quality == "final":  # a draft never touches a final's resume point
                shutil.rmtree(resume, ignore_errors=True)
    return built


def _worth_retrying(e: BaseException) -> bool:
    """Whether a failed composite may go further next time: stopped (Ctrl-C), the GPU lost or busy, the disk full.
    A shader that does not compile, or a bad value, fails the same way again, so nothing is kept for it."""
    from .gpu.backend import BackendUnavailable, FrameRejected

    chain, seen = [], set()
    while e is not None and id(e) not in seen:  # our errors wrap the real one (RenderError, PostError, ...)
        seen.add(id(e))
        chain.append(e)
        e = e.__cause__ or e.__context__
    if any(isinstance(c, FrameRejected) for c in chain):
        return False
    for c in chain:
        if isinstance(c, OSError) and c.errno in (errno.ENOSPC, errno.EIO, errno.EPIPE,
                                                   getattr(errno, "EDQUOT", errno.ENOSPC)):
            return True  # a full disk or an I/O fault may pass; a missing or unreadable file will not
    return any(isinstance(c, (KeyboardInterrupt, SystemExit, BackendUnavailable, MemoryError)) for c in chain)


def _start_fresh(project: Project, ep: EpisodeRef, quality: Quality, voice: VoiceSpec | None, built: Path,
                 gpu: bool, made: Path, timeline: Path, resume: Path, note: Callable[[str], None],
                 gpu_env: str | None = "", shots: bool = False) -> None:
    """Run Manim for `ep`, into `made`. `gpu`: rendered clear; `gpu_env`: MANIMVOX_GPU for the run ("" means "1"
    when `gpu`, else "plain" with post.gpu on, as before shots); `shots`: the episode may show 3D shots."""
    if gpu and quality == "final":  # an older final's chunks are of another picture; a draft leaves them be
        shutil.rmtree(resume, ignore_errors=True)
    if quality == "draft":  # a failed draft must not leave the last good run's layout behind
        (project.build_dir / ep.stem / "layout.json").unlink(missing_ok=True)
    timeline.unlink(missing_ok=True)  # nor the last run's GPU layers
    (timeline.parent / "shots.json").unlink(missing_ok=True)  # nor its shots
    env = {k: v for k, v in os.environ.items() if not k.startswith("MANIMVOX_") or k == "MANIMVOX_CACHE"}
    env |= {"MANIMVOX_PROJECT": str(project.root), "MANIMVOX_STEM": ep.stem, "PYTHONUTF8": "1"}
    if gpu_env == "":
        gpu_env = "1" if gpu else ("plain" if project.post.gpu.enabled else None)
    if gpu_env:  # "plain": a layer added from elsewhere says why it cannot be drawn
        env["MANIMVOX_GPU"] = gpu_env
    if shots:
        env["MANIMVOX_SHOTS"] = "1"
    if quality == "draft":
        env["MANIMVOX_NOTTS"] = "1"
    else:
        env["MANIMVOX_VOICE_RESOLVED"] = str(voice)
    made.unlink(missing_ok=True)
    try:
        r = subprocess.run(manim_command(ep, quality, built.parents[3], transparent=gpu), check=False,
                           cwd=project.root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except BaseException:
        if gpu:
            made.unlink(missing_ok=True)
        raise
    if r.returncode != 0 or not made.exists():
        if gpu:
            made.unlink(missing_ok=True)  # a partial clear render is gigabytes and of no use
        tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-25:])
        raise RenderError(f"manim failed for {ep.stem}:\n{tail}")


_SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".ruff_cache"}


def _input_stamp(project: Project, ep: EpisodeRef, quality: Quality, voice: VoiceSpec | None) -> str:
    """What Manim's render of `ep` depends on, as a digest: the path, size and time of change of every file in the
    project (but what the render itself writes, and tool caches) and in the manimvox package (its kit and built-in
    blocks), the MANIMVOX_ settings, the voice, the quality and the versions. The
    same stamp means Manim would draw the same picture, so its clear render can be reused."""
    import manim

    from . import __version__

    # what manimvox and Manim write themselves: the build, output and sheet folders, the voice cache (.manimvox),
    # and Manim's own media folder; the render must not change its own stamp
    skip = {d.resolve() for d in (project.build_dir, project.out_dir, project.sheets_dir, project.root / ".manimvox",
                                  project.root / "media")}
    if os.environ.get("MANIMVOX_CACHE"):  # the voice models' cache, wherever it is
        skip.add(Path(os.environ["MANIMVOX_CACHE"]).resolve())
    env = sorted((k, v) for k, v in os.environ.items() if k.startswith("MANIMVOX_"))  # what Manim's run is told
    h = hashlib.sha256(json.dumps([__version__, manim.__version__, quality, str(voice), ep.stem, ep.cls, env]).encode())
    # the kit itself (a checkout being edited, the built-in blocks), as the project's files are
    kit = Path(__file__).resolve().parent
    for f in sorted(kit.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            st = f.stat()
            h.update(f"kit/{f.relative_to(kit).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    for path in _episode_code(ep, project.root):  # the code itself by content: an edit that keeps the time counts
        h.update(hashlib.sha256(path.read_bytes()).digest())
    for dirpath, dirnames, filenames in os.walk(project.root):
        d = Path(dirpath)
        dirnames[:] = sorted(n for n in dirnames if n not in _SKIP_DIRS and (d / n).resolve() not in skip)
        for name in sorted(filenames):
            try:
                st = (d / name).stat()
            except OSError:
                continue
            h.update(f"{(d / name).relative_to(project.root).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def _episode_code(ep: EpisodeRef, root: Path) -> list[Path]:
    """The episode file and the project modules it imports, as `_calls_gpu` follows them."""
    seen: list[Path] = []
    todo = [ep.path.resolve()]
    root = root.resolve()
    while todo:
        path = todo.pop()
        if path in seen or not path.is_file():
            continue
        seen.append(path)
        try:
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except (SyntaxError, ValueError):
            continue
        for n in ast.walk(tree):
            todo += _local_modules(n, path, root)
    return sorted(seen)


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _save(project: Project, ep: EpisodeRef, resume: Path, timeline: Path, stamp: str, made: Path) -> None:
    """Keep what the Manim run wrote that a resumed render needs: the GPU timeline and the subtitles (`render`
    removes out/<stem>.srt before it starts)."""
    resume.mkdir(parents=True, exist_ok=True)
    for src, name in ((timeline, "gpu.json"), (timeline.parent / "shots.json", "shots.json"),
                      (project.out_dir / f"{ep.stem}.srt", "episode.srt")):
        if src.is_file():
            shutil.copyfile(src, resume / name)
    (resume / "made").write_text(str(made.stat().st_size), encoding="utf-8")  # a cut-short render is not resumed
    (resume / "stamp").write_text(stamp, encoding="utf-8")  # last: a stamp means the rest is there


def _restore(project: Project, ep: EpisodeRef, resume: Path, timeline: Path) -> None:
    for name, dst in (("gpu.json", timeline), ("shots.json", timeline.parent / "shots.json"),
                      ("episode.srt", project.out_dir / f"{ep.stem}.srt")):
        if (resume / name).is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(resume / name, dst)


def _compose(project: Project, ep: EpisodeRef, made: Path, built: Path, timeline: Path, backend,
             note: Callable[[str], None], chunks: Path | None = None, key: str = "",
             quality: Quality = "final", shot_where: str = "local",
             confirm: Callable[[str], bool] = lambda _: False) -> None:
    """Draw the episode's shots, GPU layers and post.gpu's effects around Manim's clear render `made`, into
    `built`."""
    from .blocks import blocks_path
    from .gpu import timeline as tl
    from .gpu.compose import compose
    from .kit.theme import Theme

    try:
        if timeline.is_file():
            layers = tl.load(timeline)
        elif project.post.gpu.enabled and _calls_gpu(ep, project.root):  # every Episode writes one: something
            # went wrong
            raise RenderError(f"{ep.stem} wrote no GPU timeline ({timeline}); is its scene a manimvox Episode?")
        else:  # here only for the effects: a scene that is not an Episode has no layers to tell
            layers = []
        roots = [d for d in (project.root / "blocks", blocks_path()) if d.is_dir()]
        fx = project.post.gpu.effects
        if backend is not None and (layers or fx):
            what = [f"{len(layers)} layer{'s' if len(layers) != 1 else ''}"] if layers else []
            what += [", ".join(fx)] if fx else []
            note(f"gpu: drawing {' and '.join(what)}, text {project.post.gpu.text} ...")
        shots = _shot_frames(project, ep, made, timeline.parent / "shots.json", quality, note, shot_where, confirm)
        compose(made, layers, Theme.from_dict(project.theme), built, backend, roots, progress=_every(),
                text=project.post.gpu.text, effects=fx, chunks=chunks, key=key, note=note, shots=shots)
    except RenderError:
        raise
    except Exception as e:  # a shader, device, frame or timeline fault, named for the episode it hit
        raise RenderError(f"gpu compose failed for {ep.stem}: {type(e).__name__}: {e}") from e


def _once(confirm: Callable[[str], bool]) -> Callable[[str], bool]:
    """`confirm`, asked at most once for sending shots away: a yes covers the episode's other shots too."""
    agreed: list[bool] = []

    def ask(question: str) -> bool:
        from .confirm import UPLOAD_QUESTION

        if not question.startswith(UPLOAD_QUESTION):
            return confirm(question)
        if not agreed:
            agreed.append(confirm(f"{question} The answer covers this episode's other shots too."))
        return agreed[0]

    return ask


def _shot_rect(use, w: int, h: int) -> tuple[int, int, int, int]:
    """Where a shot goes in a w x h frame, in pixels (left, top, width, height): the whole frame, or its box, at
    least 16 px each way (as engines need) and kept inside the frame."""
    if use.place == "full":
        return (0, 0, w, h)
    left, top, bw, bh = use.box
    rw, rh = min(w, max(16, round(bw * w))), min(h, max(16, round(bh * h)))
    return (max(0, min(round(left * w), w - rw)), max(0, min(round(top * h), h - rh)), rw, rh)


def _shot_frames(project: Project, ep: EpisodeRef, made: Path, timeline: Path, quality: Quality,
                 note: Callable[[str], None], where: str = "local",
                 confirm: Callable[[str], bool] = lambda _: False) -> list:
    """Render every shot the episode showed, for its span and with its marks where the narration placed them, at
    the video's size and rate (or its box's size), and return their frames for the compositor. A draft whose engine
    cannot render here draws them with the fake engine instead, with a warning; a final stops."""
    from fractions import Fraction

    from .gpu.compose import ShotFrames
    from .post.encode import frame_count, video_info
    from .shots import timeline as stl
    from .shots.engines import get_engine
    from .shots.render import engine_name, render_shot

    if not timeline.is_file():
        if _calls(ep, project.root, "shot"):  # every Episode shown shots writes one, even empty: something is wrong
            raise RenderError(f"{ep.stem} wrote no shot timeline ({timeline}); is its scene a manimvox Episode?")
        return []  # GPU layers or effects only
    uses = stl.load(timeline)
    if not uses:  # self.shot() is in the code but never ran (a branch not taken)
        return []
    w, h, fps = video_info(made)
    exact = Fraction(fps).limit_denominator(1001)  # the compositor's clock
    rate = round(float(exact))  # shots render at whole frames a second; each frame is drawn at its own time
    episode_end = float(frame_count(made) / exact)
    engine = engine_name(project.root)
    if quality == "draft" and where == "local" and not get_engine(engine).status().ready:
        note(f"warning: the {engine} engine cannot render here ({get_engine(engine).status().detail}), so this "
             "draft draws its shots with the fake engine: flat colours where the shots go")
        engine = "fake"
    out = []
    for i, use in enumerate(uses):
        if use.start() is None:
            continue  # never on screen
        rect = _shot_rect(use, w, h)
        try:
            # asked only for a shot with frames to render, and once an episode (_once)
            r = render_shot(project.root, use.name, quality, engine=engine, where=where, confirm=confirm,
                            times=use.marks(),
                            length=use.length(episode_end), size=rect[2:], fps=rate, use=f"{ep.stem}.{i}",
                            note=lambda m: m.startswith("shots:") and note(m))  # not a line per frame
        except (ValueError, OSError) as e:
            raise RenderError(f"{ep.stem}: shot {use.name}: {e}") from e
        except RuntimeError as e:  # the engine failed (EngineError)
            raise RenderError(f"{ep.stem}: shot {use.name}: {e}") from e
        if r.drawn:
            note(f"shots: {use.name}: {r.drawn} of {r.frames} frames drawn in {r.seconds:.0f} s on "
                 f"{r.device or r.engine}")
        out.append(ShotFrames(use, r.path, rate, r.frames, rect))
    return out


def _every(seconds: float = 10.0) -> Callable[[int], None]:
    """A compose progress callback that prints the frame count to stderr at most once every `seconds`: a sign of
    life on a long composite, kept out of the notes a render returns to an agent."""
    last = [time.monotonic()]

    def progress(n: int) -> None:
        if time.monotonic() - last[0] >= seconds:
            last[0] = time.monotonic()
            print(f"gpu: {n} frames composited", file=sys.stderr, flush=True)
    return progress
