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
    q = ["-ql", "--fps", "10", "--disable_caching"] if quality == "draft" else ["-qh", "--fps", "30"]
    if transparent:  # GPU layers go under the picture afterwards: a .mov with alpha
        q.append("--transparent")
    return [sys.executable, "-m", "manim", "render", *q, "--progress_bar", "none",
            "--media_dir", str(media_dir), "-o", ep.stem, str(ep.path), ep.cls]


def built_path(project: Project, ep: EpisodeRef, quality: Quality) -> Path:
    media = project.build_dir / ep.stem / ("media_draft" if quality == "draft" else "media")
    res = "480p10" if quality == "draft" else "1080p30"
    return media / "videos" / ep.stem / res / f"{ep.stem}.mp4"


def _gpu_backend(project: Project, quality: Quality, fallback: bool, note: Callable[[str], None]):
    """The renderer post.gpu names, open, or None to leave the GPU layers out (a draft, or `fallback`). Raises
    RenderError when none works and the caller did not ask to fall back, before Manim spends any time."""
    from .experimental import require
    from .gpu.backend import BackendUnavailable
    from .gpu.probe import select

    require("gpu", project.root)
    try:
        found, be = select(project.post.gpu.renderer)
    except ValueError as e:  # a renderer name select() does not know
        raise RenderError(f"post.gpu.renderer: {e}") from e
    except BackendUnavailable as e:
        if quality == "draft" or fallback:
            note(f"warning: no GPU renderer works here, so the GPU layers are left out: {e}")
            return None
        raise RenderError(f"post.gpu is on but no GPU renderer works here: {e}\n"
                          "render with --gpu-fallback to leave the GPU layers out, or set post.gpu.enabled to false") from e
    note(f"gpu: layers on {found.id} ({getattr(be, 'adapter', '') or found.adapter})")
    return be


def render_episode(project: Project, ep: EpisodeRef, quality: Quality, voice: VoiceSpec | None,
                   gpu_fallback: bool = False, note: Callable[[str], None] | None = None) -> Path:
    """Render `ep` with Manim and return the video. With post.gpu on, Manim renders with a clear background and the
    episode's GPU layers are drawn under it (`gpu.compose`); a draft without a working renderer, or `gpu_fallback`,
    leaves them out with a warning."""
    if not ep.path.exists():
        raise RenderError(f"{ep.path} does not exist")
    note = note or (lambda line: print(line, file=sys.stderr))
    gpu = project.post.gpu.enabled and _calls_gpu(ep)  # an episode without layers renders as if post.gpu were off
    built = built_path(project, ep, quality)
    built.unlink(missing_ok=True)
    backend = _gpu_backend(project, quality, gpu_fallback, note) if gpu else None
    try:
        return _render(project, ep, quality, voice, built, gpu, backend, note)
    finally:
        if backend is not None:
            from .gpu.probe import close_quietly

            close_quietly(backend)


def _calls_gpu(ep: EpisodeRef) -> bool:
    """Whether the episode file calls self.gpu(...) (Episode.gpu) in its code, not a comment or a string. Only such
    an episode is rendered clear and composited, and needs a renderer; another one, even with post.gpu on, renders
    as usual and may not add a GPU layer. A file that does not parse is left to Manim to report."""
    try:
        tree = ast.parse(ep.path.read_bytes(), filename=str(ep.path))
    except (SyntaxError, ValueError):
        return False
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "gpu"
               and isinstance(n.func.value, ast.Name) and n.func.value.id == "self" for n in ast.walk(tree))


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
    """Draw the episode's GPU layers under Manim's clear render `made`, into `built`."""
    from .blocks import blocks_path
    from .gpu import timeline as tl
    from .gpu.compose import compose
    from .kit.theme import Theme

    try:
        if not timeline.is_file():  # every Episode writes one, even with no layers: something went wrong
            raise RenderError(f"{ep.stem} wrote no GPU timeline ({timeline}); is its scene a manimvox Episode?")
        layers = tl.load(timeline)
        roots = [d for d in (project.root / "blocks", blocks_path()) if d.is_dir()]
        if layers and backend is not None:
            note(f"gpu: drawing {len(layers)} layer{'s' if len(layers) != 1 else ''} under the picture ...")
        compose(made, layers, Theme.from_dict(project.theme), built, backend, roots, progress=_every(note))
    except RenderError:
        raise
    except Exception as e:  # a shader, device, frame or timeline fault, named for the episode it hit
        raise RenderError(f"gpu compose failed for {ep.stem}: {type(e).__name__}: {e}") from e


def _every(note: Callable[[str], None], seconds: float = 10.0) -> Callable[[int], None]:
    """A compose progress callback that notes the frame count at most once every `seconds`."""
    last = [time.monotonic()]

    def progress(n: int) -> None:
        if time.monotonic() - last[0] >= seconds:
            last[0] = time.monotonic()
            note(f"gpu: {n} frames composited")
    return progress
