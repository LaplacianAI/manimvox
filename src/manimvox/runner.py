"""Run Manim for one episode in a subprocess, with the environment the kit reads."""
from __future__ import annotations

import ast
import os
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
                   gpu_fallback: bool = False, note: Callable[[str], None] | None = None) -> Path:
    """Render `ep` with Manim and return the video. With post.gpu on and GPU layers in the episode or effects in
    post.gpu, Manim renders with a clear background and `gpu.compose` draws the layers and effects around it; a draft
    without a working renderer, or `gpu_fallback`, leaves them out with a warning."""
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
    backend = _gpu_backend(project, quality, gpu_fallback, note) if gpu else None
    if backend is None and not layers:
        gpu = False  # effects only, and nothing to draw them on: the plain render, not a clear one to composite
    if gpu and opts.bloom:
        _warn_idle_bloom(project, layers, note)  # before Manim spends any time
    built = built_path(project, ep, quality)
    built.unlink(missing_ok=True)  # only now: a render refused above keeps the last good video
    try:
        return _render(project, ep, quality, voice, built, gpu, backend, note)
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
    """Whether the episode calls self.gpu(...) (Episode.gpu) in its code (not a comment or a string), in its file or
    in a module of the project it imports, such as a shared base class. Only such an episode is rendered clear and
    composited, and needs a renderer; another one, even with post.gpu on, renders as usual and may not add a GPU
    layer (a layer from code this cannot see stops with a hint). A file that does not parse is left to Manim."""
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
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "gpu"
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
            backend, note: Callable[[str], None]) -> Path:
    if quality == "draft":  # a failed draft must not leave the last good run's layout behind
        (project.build_dir / ep.stem / "layout.json").unlink(missing_ok=True)
    timeline = project.build_dir / ep.stem / "gpu.json"
    timeline.unlink(missing_ok=True)  # nor the last run's GPU layers
    env = {k: v for k, v in os.environ.items() if not k.startswith("MANIMVOX_") or k == "MANIMVOX_CACHE"}
    env |= {"MANIMVOX_PROJECT": str(project.root), "MANIMVOX_STEM": ep.stem, "PYTHONUTF8": "1"}
    if gpu:
        env["MANIMVOX_GPU"] = "1"
    elif project.post.gpu.enabled:
        env["MANIMVOX_GPU"] = "plain"  # so a layer added from elsewhere says why it cannot be drawn
    if quality == "draft":
        env["MANIMVOX_NOTTS"] = "1"
    else:
        env["MANIMVOX_VOICE_RESOLVED"] = str(voice)
    media = built.parents[3]
    made = built.with_suffix(".mov") if gpu else built
    made.unlink(missing_ok=True)
    try:
        r = subprocess.run(manim_command(ep, quality, media, transparent=gpu), check=False, cwd=project.root, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if r.returncode != 0 or not made.exists():
            tail = "\n".join((r.stderr or r.stdout).strip().splitlines()[-25:])
            raise RenderError(f"manim failed for {ep.stem}:\n{tail}")
        if gpu:
            _compose(project, ep, made, built, timeline, backend, note)
    finally:
        if gpu:
            made.unlink(missing_ok=True)  # a clear 1080p .mov is gigabytes, finished or not; the MP4 is what stays
    return built


def _compose(project: Project, ep: EpisodeRef, made: Path, built: Path, timeline: Path, backend,
             note: Callable[[str], None]) -> None:
    """Draw the episode's GPU layers and post.gpu's effects around Manim's clear render `made`, into `built`."""
    from .blocks import blocks_path
    from .gpu import timeline as tl
    from .gpu.compose import compose
    from .kit.theme import Theme

    try:
        if timeline.is_file():
            layers = tl.load(timeline)
        elif _calls_gpu(ep, project.root):  # every Episode writes one, even with no layers: something went wrong
            raise RenderError(f"{ep.stem} wrote no GPU timeline ({timeline}); is its scene a manimvox Episode?")
        else:  # here only for the effects: a scene that is not an Episode has no layers to tell
            layers = []
        roots = [d for d in (project.root / "blocks", blocks_path()) if d.is_dir()]
        fx = project.post.gpu.effects
        if backend is not None and (layers or fx):
            what = [f"{len(layers)} layer{'s' if len(layers) != 1 else ''}"] if layers else []
            what += [", ".join(fx)] if fx else []
            note(f"gpu: drawing {' and '.join(what)}, text {project.post.gpu.text} ...")
        compose(made, layers, Theme.from_dict(project.theme), built, backend, roots, progress=_every(),
                text=project.post.gpu.text, effects=fx)
    except RenderError:
        raise
    except Exception as e:  # a shader, device, frame or timeline fault, named for the episode it hit
        raise RenderError(f"gpu compose failed for {ep.stem}: {type(e).__name__}: {e}") from e


def _every(seconds: float = 10.0) -> Callable[[int], None]:
    """A compose progress callback that prints the frame count to stderr at most once every `seconds`: a sign of
    life on a long composite, kept out of the notes a render returns to an agent."""
    last = [time.monotonic()]

    def progress(n: int) -> None:
        if time.monotonic() - last[0] >= seconds:
            last[0] = time.monotonic()
            print(f"gpu: {n} frames composited", file=sys.stderr, flush=True)
    return progress
