"""Typed functions that mirror the manimvox command, for agents with no shell.

Every tool takes the project folder (or any folder inside it) as `project`, where the command uses the current
folder. It returns a dataclass of plain values, so `dataclasses.asdict` gives JSON. A failed check is a result
with `ok=False` and its findings, as the command exits 1. A tool that cannot do what was asked raises ToolError,
whose message says what to do first. Nothing here prompts: a download goes ahead only with allow_download=True.
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

Say = Callable[[str], None]
NEXT_STEPS = ("the brief into BRIEF.md (write_brief), facts into FACTS.md, outline into SERIES.md, episodes into "
              "series.json and episodes/")


class ToolError(Exception):
    """A tool could not do what was asked. The message says why, and what to run first."""


def _for_a_model(message: str) -> str:
    """A voice error as a tool caller should read it: no CLI flags, and a download is the user's decision."""
    if "--yes" in message:
        what, _, rest = message.partition(": rerun with --yes")
        limit = re.search(r"\(([^)]*)\)", rest)  # a licence limit the user must hear before agreeing
        note = f" Tell them it is for {limit.group(1)}." if limit else ""
        return (f"{what.rstrip('.')}. Ask the user whether to download it.{note} With their go-ahead, call this "
                "tool again with allow_download=true, or pass another voice.")
    return message.replace("with --voice", "with the voice argument")


def _tool(fn):
    """Re-raise every failure the command reports as an error as a ToolError with the same message."""

    @functools.wraps(fn)
    def run(*args, **kwargs):
        from .post.options import PostError
        from .project import ProjectError
        from .runner import RenderError
        from .voice import OnlineNotAllowed, VoiceError

        try:
            return fn(*args, **kwargs)
        except OnlineNotAllowed as e:
            raise ToolError(f"{e.spec} sends the narration text to {e.service}. Ask the user whether that is fine; "
                            "with their go-ahead, call this tool again with allow_online=true, or pass an offline "
                            "voice such as kokoro:af_heart.") from e
        except VoiceError as e:
            raise ToolError(_for_a_model(str(e))) from e
        except (ProjectError, RenderError, PostError, ValueError, OSError) as e:
            raise ToolError(str(e)) from e

    return run


def _open(project: str):
    from .project import find_project, load_project

    return load_project(find_project(Path(project).expanduser()))


def _layout_summary(found: list[str]) -> str:
    return "layout check: ok" if not found else f"layout check: {len(found)} finding(s)"


def _speed_range(pr) -> tuple[str, tuple[float, float] | None]:
    """The voice a plain `render` uses and the speeds it accepts (None: any). A voice that cannot be looked up
    gives no range; render reports that voice's own error."""
    from .voice import VoiceError, get_engine, resolve_voice

    try:
        spec = resolve_voice(None, pr.voice, os.environ)
        return str(spec), get_engine(spec.engine).speed_range(spec.voice)
    except VoiceError:
        return pr.voice or "this voice", None


def _audio_lines(rep) -> tuple[str, list[str]]:
    """The audio report's first line, and one row per silent line."""
    head, *rows = str(rep).splitlines()
    return head, [r.strip() for r in rows]


@dataclass(frozen=True)
class ProjectResult:
    ok: bool
    project: str
    next: str


@dataclass(frozen=True)
class DraftResult:
    ok: bool
    video: str
    sheets: list[str]
    findings: list[str]
    summary: str
    notes: list[str] = field(default_factory=list)  # such as GPU layers left out of this draft


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    check: str
    summary: str
    findings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SheetsResult:
    ok: bool
    video: str
    sheets: list[str]


@_tool
def new_project(directory: str, series: str, tagline: str = "", voice: str = "kokoro:af_heart") -> ProjectResult:
    """Create a project folder with series.json, BRIEF.md, FACTS.md, SERIES.md, episodes/, out/ and research/.

    Args:
        directory: The folder to create, best given as an absolute path; it must not already hold a project.
        series: The series name shown on every title card, e.g. "Hash Maps, Explained".
        tagline: A short line shown under the series name.
        voice: The narration voice as engine:voice.
    """
    from .scaffold import new_project as scaffold

    d = scaffold(Path(directory).expanduser(), series, tagline, voice)
    return ProjectResult(True, str(d), NEXT_STEPS)


@_tool
def draft(project: str, episode: str, every: float = 5.0) -> DraftResult:
    """Render a fast 480p draft with no voice, write contact sheets and run the layout check.

    Args:
        project: The project folder, or any folder inside it.
        episode: The episode as listed in series.json: ep01, 1, or its file stem.
        every: Seconds between the frames sampled into the contact sheets; above 0.
    """
    from . import runner
    from .checks.layout import check_layout, load_layout
    from .checks.sheets import contact_sheets

    if not every > 0:
        raise ValueError("every must be greater than 0")
    pr = _open(project)
    ep = pr.episode(episode)
    notes: list[str] = []
    mp4 = runner.render_episode(pr, ep, "draft", None, note=notes.append)
    sheets = contact_sheets(mp4, pr.sheets_dir / ep.stem, every=every)
    found = [str(f) for f in check_layout(load_layout(pr.build_dir / ep.stem / "layout.json"))]
    return DraftResult(not found, str(mp4), [str(s) for s in sheets], found, _layout_summary(found), notes)


@_tool
def check(project: str, what: str, episode: str | None = None) -> CheckResult:
    """Run one check: brief (every question in BRIEF.md answered or decided), theme (colour contrast and fonts),
    layout (the last draft) or audio (every line audible).

    Args:
        project: The project folder, or any folder inside it.
        what: brief, theme, layout, audio or edit (an edit in edits/ against its files).
        episode: The episode, for layout and audio: ep01, 1, or its file stem. For edit, the edit's name.
    """
    what = what.strip().lower()
    if what not in ("brief", "theme", "layout", "audio", "edit"):
        raise ValueError(f"check must be brief, theme, layout, audio or edit, got {what!r}")
    if what == "edit":
        return _check_edit(project, episode)
    pr = _open(project)
    if what == "brief":
        from .brief import check_brief

        found = check_brief(pr.root)
        return CheckResult(not found, "brief", "brief check: ok" if not found else
                           f"brief check: {len(found)} question(s) open", found)
    if what == "theme":
        from .checks.theme import check_theme, theme_notes
        from .kit.theme import Theme

        theme = Theme.from_dict(pr.theme)
        found = [str(f) for f in check_theme(theme, pr.root)]
        notes = [f"note: roles from the kit's neutral default: {', '.join(theme.defaulted)}"] if theme.defaulted else []
        notes += theme_notes(theme)
        summary = "theme check: ok" if not found else f"theme check: {len(found)} failure(s)"
        return CheckResult(not found, "theme", summary, found, notes)
    if not episode:
        raise ValueError(f"check {what} needs an episode")
    ep = pr.episode(episode)
    if what == "layout":
        from .checks.layout import check_layout, load_layout, variety_notes

        data = load_layout(pr.build_dir / ep.stem / "layout.json")
        found = [str(f) for f in check_layout(data)]
        return CheckResult(not found, "layout", _layout_summary(found), found, variety_notes(data))
    from .checks.audio import check_audio, pace_warning

    srt = pr.out_dir / f"{ep.stem}.srt"
    video = pr.out_dir / f"{ep.stem}.mp4"
    notes = []
    if pr.post.music is not None:
        from .runner import built_path

        video = built_path(pr, ep, "final")
        notes.append(f"note: checking the narration-only render {video}; out/{ep.stem}.mp4 has the music mixed in")
    rep = check_audio(video, srt)
    if rep.pace is not None:
        notes.append(f"pace: {round(rep.pace)} words a minute")
        voice, allowed = _speed_range(pr)
        warning = pace_warning(rep.pace, pr.speed, allowed, voice)
        if warning:
            notes.append(warning)
    summary, rows = _audio_lines(rep)
    return CheckResult(rep.ok, "audio", summary, rows, notes)


@_tool
def contact_sheet(project: str, episode: str, every: float = 5.0) -> SheetsResult:
    """Write contact sheets (3 by 3 grids of frames) of an episode, from out/ if rendered, else the last draft.

    Args:
        project: The project folder, or any folder inside it.
        episode: The episode as listed in series.json: ep01, 1, or its file stem.
        every: Seconds between sampled frames; above 0.
    """
    from .checks.sheets import contact_sheets
    from .project import ProjectError
    from .runner import built_path

    if not every > 0:
        raise ValueError("every must be greater than 0")
    pr = _open(project)
    ep = pr.episode(episode)
    video = pr.out_dir / f"{ep.stem}.mp4"
    if not video.is_file():
        video = built_path(pr, ep, "draft")
    if not video.is_file():
        raise ProjectError(f"no video of {ep.stem} yet: draft it first (manimvox draft {ep.stem}, tool: draft)")
    sheets = contact_sheets(video, pr.sheets_dir / ep.stem, every=every)
    return SheetsResult(True, str(video), [str(s) for s in sheets])


@dataclass(frozen=True)
class RenderResult:
    ok: bool
    video: str
    subtitles: str
    voice: str
    audio: str  # the audio check's report: "audio check: ok  (N lines, all audible)" or FAILED with each silent line
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class EngineInfo:
    name: str
    ready: bool
    detail: str
    licence: str
    online: str  # the service that receives the narration text; "" when nothing leaves the machine
    noncommercial: bool


@dataclass(frozen=True)
class VoiceInfo:
    voice: str
    description: str


@dataclass(frozen=True)
class VoicesResult:
    ok: bool
    engines: list[EngineInfo] = field(default_factory=list)
    voices: list[VoiceInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PrepareResult:
    ok: bool
    voice: str


def _consent(allow: bool, online: bool = False, upload: bool = False) -> Callable[[str], bool]:
    """A confirm that never prompts: yes to a download when `allow` (or MANIMVOX_ASSUME_YES=1), yes to sending
    narration to an online voice when `online` (or MANIMVOX_ALLOW_ONLINE=1), yes to sending a shot to a render farm
    or cloud GPU when `upload` (or MANIMVOX_ALLOW_UPLOAD=1). Each is its own choice."""
    from .confirm import ONLINE_QUESTION, UPLOAD_QUESTION, env_agrees

    def confirm(prompt: str) -> bool:
        if env_agrees(prompt, os.environ):
            return True
        if prompt.startswith(ONLINE_QUESTION):
            return online
        return upload if prompt.startswith(UPLOAD_QUESTION) else allow

    return confirm


def _render(project: str, episode: str, voice: str | None, confirm: Callable[[str], bool],
            say: Say | None, gpu_fallback: bool = False, where: str | None = None) -> RenderResult:
    import shutil

    from . import runner
    from .checks.audio import check_audio
    from .voice import agree_online, get_engine, resolve_voice

    notes: list[str] = []

    def note(line: str) -> None:
        notes.append(line)
        if say:
            say(line)

    pr = _open(project)
    ep = pr.episode(episode)
    spec = resolve_voice(voice, pr.voice, os.environ)
    eng = get_engine(spec.engine)
    agree_online(eng, spec, confirm)  # before anything else, so nothing is spent or sent without the go-ahead
    eng.prepare(spec.voice, confirm, pr.root)
    if eng.online:
        note(f"note: narration text is sent to {eng.online} ({spec})")
    if eng.noncommercial:
        note(f"note: {spec.engine} is for non-commercial use only: {eng.licence}")
    out = pr.out_dir / f"{ep.stem}.mp4"
    srt = pr.out_dir / f"{ep.stem}.srt"
    if pr.post.music is not None and not (pr.root / pr.post.music).is_file():
        from .post.options import PostError

        raise PostError(f"post.music: no file at {pr.root / pr.post.music}")  # before a long render, not after
    out.unlink(missing_ok=True)
    srt.unlink(missing_ok=True)
    built = runner.render_episode(pr, ep, "final", spec, gpu_fallback=gpu_fallback, note=note, where=where,
                                  confirm=confirm)
    pr.out_dir.mkdir(parents=True, exist_ok=True)
    rep = check_audio(built, srt)  # the narration alone: a music bed would hide a silent line
    if pr.post.active and rep.ok:
        from .checks.audio import read_cues
        from .kit.theme import Theme
        from .post.finish import finish

        steps = [n for n, on in (("music", pr.post.music is not None), ("captions", pr.post.captions == "burn"),
                                 ("end card", bool(pr.post.end_card))) if on]
        note(f"post: finishing ({', '.join(steps)}) ...")  # the re-encode takes minutes on a long episode
        for line in finish(built, out, read_cues(srt), pr.post, Theme.from_dict(pr.theme), pr.root):
            note(f"post: {line}")
    else:
        shutil.copy2(built, out)
        if pr.post.active:
            note("post: skipped until the audio check passes")
    return RenderResult(rep.ok, str(out), str(srt), str(spec), str(rep), notes)


@_tool
def render(project: str, episode: str, voice: str | None = None, allow_download: bool = False,
           allow_online: bool = False, gpu_fallback: bool = False, where: str | None = None,
           allow_upload: bool = False) -> RenderResult:
    """Render the final 1080p episode with the voice, apply series.json post, and run the audio check; takes minutes.

    Args:
        project: The project folder, or any folder inside it.
        episode: The episode as listed in series.json: ep01, 1, or its file stem.
        voice: engine:voice for this render; by default series.json's voice, then MANIMVOX_VOICE, then kokoro:af_heart.
        allow_download: True only when the user has agreed to download the voice model if it is missing.
        allow_online: True only when the user has agreed that the narration text is sent to an online voice's service
            (openai, elevenlabs, sarvam, gnani, edge); without it an online voice is refused.
        gpu_fallback: With series.json post.gpu on (experimental), render without the GPU layers and effects when no
            GPU renderer works here or the experimental feature "gpu" is off, instead of stopping. The notes say so.
            It changes nothing for an episode without GPU layers or effects.
        where: EXPERIMENTAL. Where the episode's 3D shots render: "local", "flamenco" or "modal"; by default
            series.json's shots.where, else this machine.
        allow_upload: True only when the user has agreed that the shots' scenes and the project files they read are
            sent to the render farm or cloud GPU `where` names; without it such a render is refused.
    """
    return _render(project, episode, voice, _consent(allow_download, allow_online, allow_upload), None,
                   gpu_fallback, where)


@_tool
def voices(engine: str | None = None) -> VoicesResult:
    """List the voice engines (ready or not, licence, whether narration text leaves the machine), or one engine's voices.

    Args:
        engine: An engine name such as kokoro, to list its voices; leave it out to list the engines.
    """
    from .voice import engine_names, get_engine

    if engine:
        eng = get_engine(engine.strip().lower())
        rows = [VoiceInfo(v, d) for v, d in eng.describe_voices()]
        notes = [] if rows else [f"{eng.name}: no voices listed ({eng.status().detail})"]
        return VoicesResult(True, voices=rows, notes=notes)
    infos = []
    for name in engine_names():
        e = get_engine(name)
        st = e.status()
        infos.append(EngineInfo(name, st.ready, st.detail, e.licence, e.online, e.noncommercial))
    return VoicesResult(True, engines=infos)


def _prepare_voice(voice: str, project: str | None, confirm: Callable[[str], bool]) -> PrepareResult:
    from .project import ProjectError, find_project
    from .voice import get_engine, parse_voice

    if ":" in voice:
        spec = parse_voice(voice)
        eng, name = get_engine(spec.engine), spec.voice
    else:
        eng = get_engine(voice.strip().lower())
        name = eng.default_voice
    start = Path(project).expanduser() if project else Path.cwd()
    try:
        root = find_project(start)
    except ProjectError:
        root = start.resolve()
    eng.prepare(name, confirm, root)
    return PrepareResult(True, f"{eng.name}:{name}")


@_tool
def prepare_voice(voice: str, project: str | None = None, allow_download: bool = False) -> PrepareResult:
    """Get a voice engine, or one of its voices, ready to render: checks the voice and fetches a missing model.

    Args:
        voice: An engine (kokoro) or engine:voice (kokoro:af_heart).
        project: The project folder, where a cloning voice's reference recording is found.
        allow_download: True only when the user has agreed to download the model.
    """
    return _prepare_voice(voice, project, _consent(allow_download))


@dataclass(frozen=True)
class BlockInfo:
    name: str
    description: str
    tags: list[str]
    import_line: str  # the line an episode uses after add_block
    source: str  # the registry folder the block was read from
    kind: str = "manim"  # "gpu": an experimental WGSL layer, used by name with self.gpu("name")
    layer: str = ""  # a GPU block's placement: under, over or post ("" for a Manim block)
    uniforms: list[dict] = field(default_factory=list)  # a GPU block's values for self.gpu: name, type, default...
    events: list[str] = field(default_factory=list)  # a GPU block's verbs besides set(): show, hide, pulse
    error: str = ""  # why this block's block.json could not be read: then layer, uniforms and events are unknown


@dataclass(frozen=True)
class BlocksResult:
    ok: bool
    blocks: list[BlockInfo]


@dataclass(frozen=True)
class AddedBlock:
    name: str
    path: str
    import_line: str
    source: str  # the registry folder the block was copied from


@dataclass(frozen=True)
class AddResult:
    ok: bool
    added: list[AddedBlock]


@dataclass(frozen=True)
class JoinResult:
    ok: bool
    video: str
    subtitles: str
    episodes: list[str]
    seconds: float


@dataclass(frozen=True)
class IndexResult:
    ok: bool
    page: str
    episodes: int
    minutes: int
    skipped: list[str]  # episodes not rendered yet


@dataclass(frozen=True)
class PackageZip:
    path: str
    megabytes: float
    note: str = ""


@dataclass(frozen=True)
class PackageResult:
    ok: bool
    zips: list[PackageZip]
    skipped: list[str]


@dataclass(frozen=True)
class DoctorRow:
    mark: str  # "ok"; "FAIL": a required part is missing and hint is the fix; "--": optional, not ready
    what: str
    hint: str = ""


@dataclass(frozen=True)
class DoctorResult:
    ok: bool
    rows: list[DoctorRow]


def _roots(root: str | None) -> list[Path]:
    """The registry folders for an explicit `root`: one folder or several joined by os.pathsep, first one winning.
    No root means the bundled registry; the MANIMVOX_BLOCKS variable belongs to the command and is not read here."""
    from .blocks import blocks_path, registry_roots

    parts = [p for p in (root or "").split(os.pathsep) if p]
    return registry_roots(parts) if parts else [blocks_path()]


@_tool
def list_blocks(root: str | None = None, project: str | None = None, kind: str | None = None) -> BlocksResult:
    """List the blocks: ready-made charts and diagrams that add_block copies into a project. Blocks whose kind is
    "gpu" (experimental shader layers, used by name with self.gpu("name"); add_block copies one to change it) are
    listed only while the experimental feature "gpu" is on (see the experimental tool).

    Args:
        root: A registry folder of your own to read instead of the bundled one, or several joined by the path
            separator (":" on Linux and macOS, ";" on Windows), the first one winning when a name repeats. Each
            block says which folder it came from. Only name a folder you trust: its blocks are plain Python.
        project: The project folder, or any folder inside it, whose series.json may turn on experimental features.
            Blocks are listed before a project exists too: then only MANIMVOX_EXPERIMENTAL counts.
        kind: "manim" or "gpu" to list only that kind; leave out for both.
    """
    import json

    from .blocks import all_blocks_multi
    from .experimental import enabled, project_of

    if kind not in (None, "manim", "gpu"):
        raise ToolError(f'kind must be "manim" or "gpu", got {kind!r}')
    gpu = enabled("gpu", project_of(project))
    if kind == "gpu" and not gpu:  # say why there are none, never an empty list that reads as "no GPU blocks"
        from .experimental import require

        require("gpu", project_of(project))
    out = []
    for b in all_blocks_multi(_roots(root)):
        if (b.kind == "gpu" and not gpu) or (kind and b.kind != kind):
            continue
        extra = {}
        if b.kind == "gpu":
            try:
                data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise TypeError("it is not a JSON object")
            except (OSError, ValueError, TypeError) as e:  # one broken block must not hide the rest, nor look valid
                out.append(BlockInfo(b.name, b.description, list(b.tags), b.import_line, str(b.source), b.kind,
                                     error=f"block.json could not be read ({e}); run manimvox blocks check on it"))
                continue
            extra = {"layer": data.get("layer", "under"), "uniforms": list(data.get("uniforms", ())),
                     "events": list(data.get("events", ("show", "hide", "pulse")))}
        out.append(BlockInfo(b.name, b.description, list(b.tags), b.import_line, str(b.source), b.kind, **extra))
    return BlocksResult(True, out)


def _add_blocks(project: str, names: list[str], force: bool, hint: str, roots: list[Path] | None = None) -> AddResult:
    from .blocks import blocks_path, get_block_multi, install_block

    blocks = [get_block_multi(n, roots or [blocks_path()]) for n in names]  # every name checked before anything is copied
    pr = _open(project)
    if any(b.kind == "gpu" for b in blocks):  # checked up front, so nothing is copied when the feature is off
        from .experimental import require

        require("gpu", pr.root)
    if not force:
        clash = [b.name for b in blocks if b.installed(pr.root).exists()]
        if clash:
            raise ValueError(f"already in this project: {', '.join(clash)} (they may hold your edits); {hint}")
    return AddResult(True, [AddedBlock(b.name, str(install_block(pr.root, b, force)), b.import_line, str(b.source))
                            for b in blocks])


@_tool
def add_block(project: str, names: list[str], force: bool = False, root: str | None = None) -> AddResult:
    """Copy blocks into the project's blocks/ folder; an episode then imports them with each block's import_line.

    Args:
        project: The project folder, or any folder inside it.
        names: Block names from list_blocks, e.g. ["bar-ranking"].
        force: Replace a copy already in the project, losing any edits made to it.
        root: A registry folder of your own to copy from instead of the bundled one, or several joined by the path
            separator (":" on Linux and macOS, ";" on Windows), the first one winning when a name repeats; use the
            same value as for list_blocks. Each result says which folder the block came from. Only name a folder
            you trust: its blocks are plain Python that runs at render time.
    """
    if not names:
        raise ValueError("name at least one block; list_blocks lists them")
    return _add_blocks(project, names, force, "call add_block with force=True to replace them", _roots(root))


@_tool
def join(project: str, episodes: list[str] | None = None, output: str | None = None,
         cards: bool = True) -> JoinResult:
    """Join rendered episodes into one MP4 behind a title card, with the subtitles shifted to match.

    Args:
        project: The project folder, or any folder inside it.
        episodes: The episodes in order; by default every rendered episode in series.json order.
        output: The joined MP4, relative to the project folder or absolute; by default out/<Series>.mp4.
        cards: False for no title card. Each episode keeps its own end card either way.
    """
    from .checks.audio import Cue, read_cues
    from .kit.theme import Theme
    from .playlist import duration, series_slug
    from .post.finish import concat, srt_text
    from .project import ProjectError

    pr = _open(project)
    if episodes:
        eps = [pr.episode(e) for e in episodes]
        missing = [e.stem for e in eps if not (pr.out_dir / f"{e.stem}.mp4").is_file()]
        if missing:
            raise ProjectError(f"not rendered yet: {', '.join(missing)}; run manimvox render first")
    else:
        eps = [e for e in pr.episodes if (pr.out_dir / f"{e.stem}.mp4").is_file()]
        if not eps:
            raise ProjectError("no rendered episodes in out/: run `manimvox render <episode>` first")
    dst = Path(output).expanduser() if output else pr.out_dir / f"{series_slug(pr.series)}.mp4"
    if not dst.is_absolute():
        dst = pr.root / dst  # relative to the project, not to wherever the caller runs
    if dst.suffix.lower() != ".mp4":
        raise ValueError(f"the output must end in .mp4, got {dst.name}")
    parts = [pr.out_dir / f"{e.stem}.mp4" for e in eps]
    if dst.exists() and any(os.path.samefile(dst, p) for p in parts):  # samefile: case-insensitive disks too
        raise ValueError(f"{dst} is one of the episodes being joined; choose another output")
    dst.parent.mkdir(parents=True, exist_ok=True)
    title = [pr.series] + ([pr.tagline] if pr.tagline else []) if cards else None
    dst.with_suffix(".srt").unlink(missing_ok=True)  # a failed join must not leave subtitles for another film
    # no end card here: render already put post.end_card at the end of every episode
    starts = concat(parts, dst, Theme.from_dict(pr.theme), title=title, card_seconds=pr.post.card_seconds)
    cues = []
    for e, s in zip(eps, starts):
        srt = pr.out_dir / f"{e.stem}.srt"
        if srt.is_file():
            cues += [Cue(c.start + s, c.end + s, c.text) for c in read_cues(srt)]
    dst.with_suffix(".srt").write_text(srt_text(cues), encoding="utf-8")
    return JoinResult(True, str(dst), str(dst.with_suffix(".srt")), [e.stem for e in eps], round(duration(dst), 2))


@_tool
def index(project: str) -> IndexResult:
    """Write the playlist page out/index.html from the rendered episodes.

    Args:
        project: The project folder, or any folder inside it.
    """
    from .playlist import build_index, unrendered

    pr = _open(project)
    page, n, total = build_index(pr)
    return IndexResult(True, str(page), n, max(1, round(total / 60)), unrendered(pr))


@_tool
def package(project: str) -> PackageResult:
    """Write share/<Name>/ and share/<Name>-720p/ with a zip of each, from the rendered episodes.

    Args:
        project: The project folder, or any folder inside it.
    """
    from .playlist import package as build_packages
    from .playlist import unrendered

    pr = _open(project)
    zips = build_packages(pr)
    facts = (pr.root / "FACTS.md").is_file()
    return PackageResult(True, [
        PackageZip(str(z), round(z.stat().st_size / 1e6, 1),
                   f"share/{z.stem}/ includes FACTS.md (it cites your sources and code paths); "
                   "remove it before sharing if those are private" if facts else "")
        for z in zips], unrendered(pr))


@dataclass(frozen=True)
class FeatureInfo:
    name: str
    description: str
    on: bool
    where: str  # "series.json", "MANIMVOX_EXPERIMENTAL", both joined by " and ", or "" when off


@dataclass(frozen=True)
class ExperimentalResult:
    ok: bool
    features: list[FeatureInfo]
    unknown: list[str]  # names in series.json that are not features (any more); they are ignored


@_tool
def experimental(project: str | None = None) -> ExperimentalResult:
    """List the experimental features and whether each is on. Experimental features are off by default and may change
    or go away. This tool cannot turn one on or off: ask the user, and with their go-ahead run
    `manimvox experimental on|off NAME` in the project folder, or ask them to run it.

    Args:
        project: The project folder, or any folder inside it; leave out, or give a folder with no project, to see
            only what MANIMVOX_EXPERIMENTAL turns on.
    """
    from .experimental import ENV, FEATURES, env_features, project_features, project_of

    root = project_of(project)
    if root is not None:
        _open(str(root))  # a broken series.json, a bad "experimental" value included, is reported, not read as off
    listed, env = project_features(root), env_features()
    features = [FeatureInfo(n, d, n in listed or n in env,
                            " and ".join(w for w, hit in (("series.json", n in listed), (ENV, n in env)) if hit))
                for n, d in FEATURES.items()]
    return ExperimentalResult(True, features, sorted(listed - set(FEATURES)))


@dataclass(frozen=True)
class RendererInfo:
    id: str  # what --renderer takes: wgpu:metal, wgpu:vulkan, wgpu:d3d12, wgpu:gl, chromium
    backend: str  # wgpu or chromium
    api: str  # Vulkan, Metal, D3D12, OpenGL, WebGPU
    adapter: str  # the device's name
    device: str  # discrete, integrated, virtual, cpu or unknown
    hardware: bool  # a real GPU, discrete or integrated (not a virtual GPU, not a CPU driver)
    usable: bool  # it drew a test frame
    reason: str  # why it is not usable
    test_ms: float | None  # how long opening it and drawing the test frame took
    tried: bool  # False when it was skipped (Chromium while wgpu works): usable then says nothing; all_renderers=true


@dataclass(frozen=True)
class GpuStatusResult:
    ok: bool  # at least one renderer works
    renderers: list[RendererInfo]  # usable ones first, in the order auto tries them
    auto: str  # the renderer auto picks, "" when none works
    hint: str  # what to do when none works
    error: str = ""  # the probe did not run (the gpu feature is off, or the project cannot be read); "" when it ran


@_tool
def gpu_status(project: str | None = None, all_renderers: bool = False) -> GpuStatusResult:
    """EXPERIMENTAL: which GPU renderers work on this machine, and which one `auto` picks. Each renderer (wgpu on one
    adapter through Vulkan, Metal, D3D12 or OpenGL, on a GPU or a CPU driver; or headless Chromium) draws a small test
    frame first, so `usable` means it really drew. Call it before rendering a GPU block. Block previews and every
    other render use auto (a GPU first, then a CPU driver, then Chromium); only `python -m manimvox.gpu.spike
    --block` takes an `id` as --renderer, to draw on one renderer exactly. Needs the experimental
    feature "gpu" (see the experimental tool) and the gpu extra. Opening each renderer takes a second or two.

    Args:
        project: The project folder, or any folder inside it, whose series.json may turn the "gpu" feature on;
            leave out to go by MANIMVOX_EXPERIMENTAL alone.
        all_renderers: True also starts Chromium when a wgpu renderer already works (slower); by default it is
            listed as not tried, since auto reaches it only if every wgpu renderer fails.
    """
    from dataclasses import asdict

    from .experimental import project_of, require
    from .gpu.backend import BackendUnavailable
    from .gpu.probe import choose, probe

    require("gpu", project_of(project))
    found = probe(everything=all_renderers)
    try:
        auto = choose(found).id
    except BackendUnavailable:
        auto = ""
    hint = "" if auto else ("no renderer works here: install the extra (pip install 'manimvox[gpu]'), then a GPU "
                            "driver, a CPU driver such as Mesa llvmpipe for wgpu, or Chromium "
                            "(playwright install chromium); each renderer's reason says what it lacks")
    return GpuStatusResult(bool(auto), [RendererInfo(**asdict(r)) for r in found], auto, hint)


@dataclass(frozen=True)
class GpuPreviewResult:
    path: str  # the PNG, in the project's build/gpu_preview/
    renderer: str  # the renderer id it was drawn on
    adapter: str  # the device, its type and API
    layer: str  # under, over or post
    source: str  # the block's folder: the project's own copy (blocks/<name>) or the bundled one
    note: str = ""  # what the render would do differently, such as post.gpu being off


@_tool
def preview_gpu_block(project: str, block: str, time: float = 4.0, values: list[str] | None = None,
                      seed: int = 1) -> GpuPreviewResult:
    """EXPERIMENTAL: draw one frame of a GPU block as an episode in this project shows it, and return the PNG: the
    project's theme and ground, the block at full opacity with `values`, then post.gpu's effects, on post.gpu's
    renderer. The project's own copy in blocks/<name>/ wins over the bundled block, so this is the loop for writing
    one: change the shader, preview, look at the PNG, fix. A shader that does not compile is an error naming the
    WGSL line (counted in the whole module, header included). No Manim picture is drawn, so a post layer reads the
    ground alone. Needs the experimental feature "gpu" and a working renderer (see gpu_status); one at a time.

    Args:
        project: The project folder.
        block: The GPU block's name, such as nebula-bg.
        time: The time in seconds the shader sees as frame.time: preview a few to see its motion.
        values: Uniform values as NAME=VALUE, such as ["hue=accent", "intensity=0.8", "center=0.5,0.5"]: a
            number, numbers separated by commas for a vec2 or vec3, or a theme role name, as self.gpu(...) takes them.
        seed: The seed the shader sees as frame.seed.
    """
    from .blocks import _where
    from .gpu.backend import BackendUnavailable
    from .gpu.preview import parse_values, preview_block

    root = _open(project).root
    try:
        r = preview_block(root, block, time=time, values=parse_values(values), seed=seed)
    except BackendUnavailable as e:  # no renderer here, or the shader did not compile: the message says which
        raise ToolError(str(e)) from e
    source = _where(root, r.source) if r.own else "bundled"
    return GpuPreviewResult(str(r.path), r.renderer, r.adapter, r.layer, source, r.note)


@dataclass
class ShotEngineInfo:
    name: str  # blender, bloodshot, fake
    ready: bool  # it can render here
    detail: str  # where it was found and its version, or why it cannot render
    description: str
    licence: str


@dataclass
class ShotTargetInfo:
    name: str  # local, flamenco
    ready: bool  # shots can render there now
    detail: str  # where it is and what it runs, or why it cannot render and what to do
    description: str
    remote: bool  # it receives the scene and the project's files: rendering there needs allow_upload


@dataclass
class ShotsStatusResult:
    engine: str  # the engine this project uses (series.json shots.engine, default blender)
    ready: bool  # that engine can render here, and on `where`
    engines: list[ShotEngineInfo]
    shots: list[str]  # the shots in the project's shots/ folder
    where: str = "local"  # where a final renders (series.json shots.where, default local), or why it is not valid
    targets: list[ShotTargetInfo] = field(default_factory=list)


@_tool
def shots_status(project: str) -> ShotsStatusResult:
    """EXPERIMENTAL: the render engines for realistic 3D shots, whether each works here, which one the project
    uses, where shots render (this machine, or a Flamenco render farm the user runs) and whether each works, and the
    project's shots (shots/<name>.json). Blender and Bloodshot must be installed by the user: never install either
    without asking.
    Needs the experimental feature "shots".

    Args:
        project: The project folder.
    """
    from .experimental import require
    from .shots.engines import engine_names, get_engine
    from .shots.render import ShotsError, engine_name, target_name
    from .shots.shot import shot_names
    from .shots.targets import get_target, target_names

    root = _open(project).root
    require("shots", root)
    chosen = engine_name(root)
    infos = []
    for name in engine_names():
        eng = get_engine(name)
        st = eng.status()
        infos.append(ShotEngineInfo(name, st.ready, st.detail, eng.description, eng.licence))
    try:
        where = target_name(root, "final")
    except ShotsError as e:  # a bad shots.where: reported, with the engines and targets still listed
        where, bad = "", str(e)
    else:
        bad = ""
    targets = []
    for name in target_names():
        t = get_target(name)
        st = t.status(root, get_engine(chosen))
        targets.append(ShotTargetInfo(name, st.ready, st.detail, t.description, t.remote))
    final = next((t for t in targets if t.name == where), None)
    engine_here = any(i.ready for i in infos if i.name == chosen)
    # a farm's finals need no Blender here: its own status says whether it can render them
    ready = final is not None and final.ready and (final.remote or engine_here)
    return ShotsStatusResult(chosen, ready, infos, shot_names(root), where or bad, targets)


@dataclass
class ShotCheckResult:
    name: str
    assets: dict[str, str]  # asset id -> its model file, relative to the project
    marks: list[str]  # in order, without start and end
    moves: list[str]  # each camera move as "kind from->to amount"
    warnings: list[str]  # files with no source or licence on record
    motion: list[str] = field(default_factory=list)  # what moves each asset, as "asset play Walk from->to" or "asset fall from->to"
    places: list[str] = field(default_factory=list)  # where each placed asset stands, as "gear at [1.5, 0, 0] size 0.4"
    effects: list[str] = field(default_factory=list)  # each effect, as "body cut front 0.5 [skin] open->close"


@_tool
def check_shot(project: str, name: str) -> ShotCheckResult:
    """EXPERIMENTAL: check the shot shots/<name>.json without rendering it (no engine needed): a shot that is not
    valid is an error listing every fault; a valid one comes back with warnings for model or HDRI files with no
    source or licence in research/assets.json. Needs the experimental feature "shots".

    Args:
        project: The project folder.
        name: The shot, as in shots/<name>.json.
    """
    from .experimental import require
    from .shots.render import check_shot as check

    root = _open(project).root
    require("shots", root)
    shot, warnings = check(root, name)
    return ShotCheckResult(shot.name, {k: v.relative_to(root).as_posix() for k, v in shot.assets.items()},
                           list(shot.marks), [f"{m.text()} {m.amount:g}" for m in shot.moves],
                           warnings, [m.text() for m in shot.motion],
                           [p.text(aid) for aid, p in sorted(shot.places.items())], [e.text() for e in shot.effects])


@dataclass
class PresetInfo:
    name: str
    description: str
    own: bool = False  # the project's own, from shots/presets.json


@dataclass
class PresetsResult:
    materials: list[PresetInfo]
    lights: list[PresetInfo]
    moves: list[PresetInfo]  # camera moves: what each one's amount means
    faults: list[str] = field(default_factory=list)  # shots/presets.json's faults: those presets are left out
    shakes: list[PresetInfo] = field(default_factory=list)  # what a handheld move's `shake` can name, gentlest first
    particles: list[PresetInfo] = field(default_factory=list)  # what an effect's `emit` can name


@_tool
def list_presets(project: str) -> PresetsResult:
    """EXPERIMENTAL: the materials (assets.<id>.material), lights (world.light), camera moves, handheld shakes,
    particles, smoke and fire (effects' emit) a shot can name, with the project's own materials and lights from shots/presets.json. Presets are optional: with
    no material a model keeps its own; with no light the HDRI alone lights it. Needs the experimental feature
    "shots".

    Args:
        project: The project folder.
    """
    from .experimental import require
    from .shots import presets as ps
    from .shots import shakes
    from .shots.shot import FOLDER, hdri_in

    root = _open(project).root
    require("shots", root)
    materials, lights, faults = ps.project_presets(root / FOLDER, lambda v, at, errs: hdri_in(root, v, at, errs))

    return PresetsResult(
        [PresetInfo(n, ps.DESCRIBE_MATERIALS.get(n) or "the project's own", n not in ps.MATERIALS) for n in materials],
        [PresetInfo(n, ps.DESCRIBE_LIGHTS.get(n) or "the project's own", n not in ps.LIGHTS) for n in lights],
        [PresetInfo(n, f"amount: {d}" + (f" (default {dflt:g})" if n != "rack_focus" else ""))
         for n, (d, dflt, _) in ps.MOVES.items()],
        [f for fs in faults.values() for f in fs],  # every fault, though a shot reports only those it names
        [PresetInfo(n, d + (" (the default)" if n == shakes.DEFAULT else "")) for n, d in shakes.SHAKES.items()],
        [PresetInfo(n, d) for n, d in {**ps.DESCRIBE_PARTICLES, **ps.DESCRIBE_FLUIDS}.items()])


@dataclass
class ShotPreviewResult:
    path: str  # the PNG, in the project's build/shots/<name>/
    seconds_into_shot: float
    length: float  # the shot's length in seconds, with the marks' times used
    marks: dict[str, float]  # every mark's time, start and end included
    cached: bool  # the same frame was already rendered
    device: str  # what drew it ("" when it came from the cache)
    warnings: list[str]  # files with no source or licence on record


@_tool
def preview_shot(project: str, name: str, at: str = "start", times: list[str] | None = None,
                 length: float | None = None) -> ShotPreviewResult:
    """EXPERIMENTAL: render one frame of the shot shots/<name>.json at preview quality (960x540, EEVEE, a few
    seconds) and return the PNG: look at it, fix the shot, preview again. A shot that is not valid is an error
    listing every fault. The first preview with smoke or fire simulates it first, which takes minutes. Needs the
    experimental feature "shots" and a working engine (see shots_status).

    Args:
        project: The project folder.
        name: The shot, as in shots/<name>.json.
        at: A mark of the shot (start, end, or one of its marks), or a time in seconds such as "1.5".
        times: When marks happen, as MARK=SECONDS such as ["open=1.5"]; a mark not given comes 2 s after the one
            before (or the length shared evenly).
        length: The shot's length in seconds.
    """
    from .shots.process import EngineError
    from .shots.render import check_shot, parse_times
    from .shots.render import preview_shot as preview

    root = _open(project).root
    try:
        r = preview(root, name, at, times=parse_times(times), length=length)
    except EngineError as e:
        raise ToolError(str(e)) from e
    return ShotPreviewResult(str(r.path), r.timing.at(at), r.timing.length, r.timing.times, not r.drawn, r.device,
                             check_shot(root, name)[1])


@dataclass
class CloudUsage:
    gpu: str  # the GPU type, such as L40S
    wall_seconds: float  # on this machine, from the first call to the last frame back
    billed_gpu_seconds: float  # every call's time on its GPU, added up: measured, so close to the bill
    startup_seconds: float  # the part of it before drawing: starting containers and loading the scene
    gpu_cost_usd: float  # billed_gpu_seconds at the GPU's price; its CPU and memory are billed besides
    image_built: bool | None  # the image was built for this render (slow, the first time only); None: not known


@dataclass
class ShotRenderResult:
    folder: str  # the frames, 00001.png on, in the project's build/shots/<name>/
    quality: str
    frames: int  # in the shot
    drawn: int  # rendered by this call; the rest came from the cache or an earlier, interrupted render
    seconds: float  # this call's rendering time
    device: str
    usage: CloudUsage | None = None  # what a render on Modal used; None when it ran elsewhere or from the cache


@_tool
def render_shot(project: str, name: str, quality: str = "draft", times: list[str] | None = None,
                length: float | None = None, where: str | None = None,
                allow_upload: bool = False) -> ShotRenderResult:
    """EXPERIMENTAL: render every frame of the shot shots/<name>.json. A draft is 854x480 at 10 fps in EEVEE; a
    final is 1920x1080 at 30 fps in Cycles and takes about half a minute a frame on a laptop GPU, so render a final
    only when the user wants one, here or on the render farm they chose (where). Frames are cached, and an interrupted
    render goes on from the frames already there. Smoke and fire are simulated once first, on this machine, which takes
    minutes. Needs the experimental feature "shots".

    Args:
        project: The project folder.
        name: The shot, as in shots/<name>.json.
        quality: draft or final.
        times: When marks happen, as MARK=SECONDS such as ["open=1.5"].
        length: The shot's length in seconds.
        where: Where it renders: "local", "flamenco" or "modal"; by default series.json's shots.where for a final, else
            this machine. Without allow_upload a farm render is refused with a ToolError holding the question to put to
            the user: what is sent, where, and how many frames.
        allow_upload: True only when the user has agreed that the shot's scene and the project files it reads are
            sent to the render farm `where` names.
    """
    from .shots.process import EngineError
    from .shots.render import parse_times
    from .shots.render import render_shot as render_frames

    root = _open(project).root
    try:
        r = render_frames(root, name, quality, where=where, confirm=_consent(False, upload=allow_upload),
                          times=parse_times(times), length=length)
    except EngineError as e:
        raise ToolError(str(e)) from e
    u = r.usage
    return ShotRenderResult(str(r.path), r.quality, r.frames, r.drawn, round(r.seconds, 1), r.device,
                            u and CloudUsage(u.gpu, round(u.wall, 1), round(u.billed, 1), round(u.startup, 1),
                                             round(u.cost, 4), u.built))


@_tool
def doctor() -> DoctorResult:
    """Check Python, cairo, Pango and its fonts, Manim, the chart extras and every voice engine; a FAIL row names its fix."""
    import importlib.util
    import platform
    import sys

    rows: list[DoctorRow] = []

    def row(ok: bool, what: str, hint: str = "") -> None:
        rows.append(DoctorRow("ok" if ok else "FAIL", what, "" if ok else hint))

    row(sys.version_info >= (3, 11), f"python {platform.python_version()}", "manimvox needs Python 3.11+")
    cairo_hint = {
        "darwin": "brew install cairo pkg-config, then reinstall manimvox",
        "win32": "reinstall manimvox (pycairo ships Windows wheels; check your Python is 64-bit)",
    }.get(sys.platform, "sudo apt install libcairo2-dev libpango1.0-dev pkg-config python3-dev (or your distro's "
                        "cairo and pango dev packages), then reinstall manimvox")
    # manimpango builds from source where it has no wheel (some Linux and Python pairs), which needs Pango's headers
    pango_hint = cairo_hint if sys.platform not in ("darwin", "win32") else "reinstall manimvox"
    for mod, hint in (("cairo", cairo_hint), ("manimpango", pango_hint), ("av", "reinstall manimvox"),
                      ("manim", "reinstall manimvox")):
        try:
            m = __import__(mod)
            row(True, f"{mod} {getattr(m, '__version__', '')}".strip())
        except ImportError:
            row(False, mod, hint)
    try:
        import manimpango

        row(True, f"{len(manimpango.list_fonts())} fonts visible to Pango")
    except ImportError:
        pass
    for mod, extra in (("matplotlib", "matplotlib"), ("plotly", "plotly"), ("kaleido", "plotly")):
        found = importlib.util.find_spec(mod) is not None
        rows.append(DoctorRow("ok" if found else "--",
                              f"charts {mod}: {'installed' if found else 'not installed (extra: ' + extra + ')'}"))
    from .experimental import enabled, here
    from .shots.blender_app import BlenderError, find_blender, require_blender

    # optional: realistic 3D shots. Blender is started (to read its version) only while the feature is on
    if not enabled("shots", here()):
        found = find_blender()
        state = (f"found at {found}" if found and found.exists() else
                 f"{found} does not exist" if found else "not found")
        rows.append(DoctorRow("--", f"3d blender: {state} (the experimental feature shots is off)"))
    else:
        try:
            found, version = require_blender()
            rows.append(DoctorRow("ok", f"3d blender {'.'.join(map(str, version))}: {found}"))
        except BlenderError as e:
            rows.append(DoctorRow("--", f"3d blender: {e}"))
    from .voice import engine_names, get_engine

    for name in engine_names():
        st = get_engine(name).status()
        rows.append(DoctorRow("ok" if st.ready else "--", f"voice {name}: {st.detail}"))
    return DoctorResult(not any(r.mark == "FAIL" for r in rows), rows)


@dataclass(frozen=True)
class BriefQuestionsResult:
    ok: bool
    how: str
    questions: list[dict]


@_tool
def brief_questions() -> BriefQuestionsResult:
    """The creative-brief questions to ask the person before any outline: who the video is for, what they take
    away, how it should feel, their angle, how it opens and ends, tone, look, length and voice. Ask round 1, then
    round 2; options are suggestions. Then write the answers with write_brief."""
    from .brief import schema

    s = schema()
    return BriefQuestionsResult(True, s["how"], s["questions"])


@dataclass(frozen=True)
class BriefResult:
    ok: bool
    path: str
    open: list[str]


@_tool
def write_brief(project: str, audience: str = "", takeaway: str = "", feeling: str = "", angle: str = "",
                opening: str = "", ending: str = "", tone: str = "", look: str = "", length: str = "",
                voice: str = "", force: bool = False) -> BriefResult:
    """Write the person's answers to the brief questions (brief_questions) into the project's BRIEF.md. Leave a
    question empty, or answer "You decide", when the person left it to you: then decide it, and write your choice
    into BRIEF.md followed by "(chosen by the agent)". `open` lists the questions still to decide.

    Args:
        project: The project folder.
        audience: Who the video is for, and what they already know.
        takeaway: What they should understand, or be able to do, when it ends.
        feeling: How it should feel to watch.
        angle: The person's own angle: why this topic, a story or example they want in.
        opening: How it should open.
        ending: How it should end.
        tone: The tone of the narration.
        look: The look: a brand, colours, or videos whose look they like.
        length: How long, and how fast.
        voice: Which voice.
        force: Replace a BRIEF.md that already holds answers.
    """
    from .brief import check_brief
    from .brief import write_brief as write

    pr = _open(project)
    answers = {"audience": audience, "takeaway": takeaway, "feeling": feeling, "angle": angle,
               "opening": opening, "ending": ending, "tone": tone, "look": look, "length": length, "voice": voice}
    path = write(pr.root, answers, pr.series, force)
    return BriefResult(True, str(path), [f.split("'")[1] for f in check_brief(pr.root) if "'" in f])


@dataclass(frozen=True)
class AssetResult:
    ok: bool  # False: nothing was downloaded yet; `ask` says what to put to the user
    downloaded: bool
    file: str
    url: str
    licence: str
    licence_basis: str
    credit: str
    non_commercial: bool
    size: int | None = None
    archive: bool = False
    ask: str = ""
    next: str = ""


@_tool
def fetch_asset(project: str, url: str, licence: str = "", credit: str = "", name: str = "",
                non_commercial: bool = False, yes: bool = False, resolution: str = "") -> AssetResult:
    """Fetch a real file an explainer needs (a 3D model, a scan, a dataset, an image) into the project's
    research/assets/, and record its source, licence and credit line in research/assets.json and FACTS.md. Without
    yes=True nothing is downloaded: the result (ok=False) holds the details in `ask`; put them to the user, and
    with their go-ahead call again with yes=True.

    Zenodo, Wikimedia Commons, Poly Haven (CC0: HDRIs, and glTF models with their textures) and BodyParts3D
    (bodyparts3d:<part>, anatomy, CC BY 4.0, saved as one .glb) have their licence detected. For Smithsonian 3D,
    any other URL, or a file on this machine (a model, an HDRI or an image), pass licence. A licence that does not
    allow the use (no derivatives, unknown, all rights reserved, or non-commercial without non_commercial=True)
    raises ToolError.

    Args:
        project: The project folder, or any folder inside it.
        url: A Zenodo record or file URL, a Wikimedia Commons file page, a Poly Haven page
            (https://polyhaven.com/a/<id>), a Smithsonian 3D .glb link, any https URL to the file,
            bodyparts3d:<FMA id or English name> such as bodyparts3d:heart, make:<name> for a model made in
            Blender from the recipe research/models/<name>.json (experimental: a script, a .blend's collection,
            or a human made with MPFB; built again only when the recipe changes), or a file on this machine.
        licence: The licence the source states, e.g. "CC-BY-4.0"; needed unless the source publishes it.
        credit: The credit line to show on screen; by default built from what the source publishes.
        name: The file name to save as; by default the one in the URL.
        non_commercial: True only when the user agreed the video is never used commercially.
        yes: True only when the user has agreed to this download.
        resolution: A Poly Haven size: 1k, 2k, 4k, 8k (default 2k for an HDRI, 1k for a model).
    """
    from . import assets
    from .project import find_project

    root = find_project(Path(project).expanduser())
    p = assets.plan(root, url, licence, credit, name, non_commercial, resolution)
    base = {"url": p.url, "licence": p.licence, "licence_basis": p.licence_basis, "credit": p.credit,
                "non_commercial": p.non_commercial, "size": p.size}
    if not yes and not p.present:
        return AssetResult(False, False, p.file, ask=p.question(),
                           next="ask the user; with their go-ahead call fetch_asset again with yes=true", **base)
    f = assets.fetch(root, p, lambda _q: True)
    note = " It is an archive, saved as downloaded; extracting it is your choice." if f.archive else ""
    return AssetResult(True, not p.present, p.file, archive=f.archive,
                       next=f"credit it on screen with the credit line; recorded in research/assets.json and FACTS.md.{note}",
                       **base)


@dataclass(frozen=True)
class AssetsResult:
    ok: bool
    assets: list[dict]


@_tool
def list_assets(project: str) -> AssetsResult:
    """List the assets fetched into the project (research/assets.json): file, source, licence and credit line.

    Args:
        project: The project folder, or any folder inside it.
    """
    from . import assets
    from .project import find_project

    return AssetsResult(True, assets.load(find_project(Path(project).expanduser())))


def _check_edit(project: str, name: str | None) -> CheckResult:
    from .edit.check import check_edit
    from .edit.load import edit_path, load
    from .project import find_project

    if not name:
        raise ValueError("check edit needs the edit's name (edits/<name>.json or .py)")
    root = find_project(Path(project).expanduser())
    edit_path(root, name)  # a missing edit is an error, not a finding
    try:
        tl = load(root, name)
    except ValueError as e:
        return CheckResult(False, "edit", "edit check: 1 finding", [str(e)])
    rep = check_edit(root, tl)
    secs = round(rep.seconds, 2)
    summary = (f"edit check: ok ({secs:g} s)" if rep.ok else f"edit check: {len(rep.findings)} finding(s)")
    return CheckResult(rep.ok, "edit", summary, rep.findings, rep.cuts + rep.plan)


@dataclass(frozen=True)
class MediaResult:
    ok: bool
    path: str
    kind: str
    seconds: float | None
    width: int | None
    height: int | None
    fps: float | None
    audio: bool
    description: str
    sheets: list[str]


@_tool
def probe_media(project: str, path: str, every: float | None = None, sheets: bool = True) -> MediaResult:
    """Say what a video, sound or image file holds (length, size, frame rate, sound) and, for a video, write
    contact sheets of it to sheets/probe/<file>/, so cut points can be picked by looking.

    Args:
        project: The project folder, or any folder inside it.
        path: The file, relative to the project or absolute.
        every: Seconds between sampled frames (default: about 18 frames over the whole video).
        sheets: Write contact sheets of a video.
    """
    from .checks.sheets import contact_sheets
    from .edit.load import resolve_path
    from .edit.probe import probe
    from .project import find_project

    root = find_project(Path(project).expanduser())
    m = probe(resolve_path(root, path))
    out = []
    if sheets and m.kind == "video" and m.seconds:
        step = every if every is not None else max(0.5, round(m.seconds / 18, 1))
        if not step > 0:
            raise ValueError("every must be greater than 0")
        out = [str(s) for s in contact_sheets(Path(m.path), root / "sheets" / "probe" / Path(m.path).stem, every=step)]
    return MediaResult(True, m.path, m.kind, m.seconds, m.width, m.height, m.fps, m.audio, m.describe(), out)


@dataclass(frozen=True)
class TranscriptResult:
    ok: bool
    path: str
    language: str
    model: str
    words: int
    seconds: float
    text: str  # build/edit/transcripts/<file>.txt: one line per phrase, [start-end] words
    words_json: str  # build/edit/transcripts/<file>.json: every word with its start, end and confidence
    cached: bool
    preview: list[str]


def _transcribe_media(project: str, path: str, model: str, language: str | None,
                      confirm: Callable[[str], bool]) -> TranscriptResult:
    import json

    from .edit.load import resolve_path
    from .edit.probe import probe
    from .edit.transcribe import packed, transcribe
    from .project import find_project

    root = find_project(Path(project).expanduser())
    full = resolve_path(root, path)
    m = probe(full)
    if not (m.kind == "audio" or m.audio):
        raise ValueError(f"{full.name} has no sound to transcribe")
    tr, hit = transcribe(root, full, model, language, confirm)
    out = root / "build" / "edit" / "transcripts"
    out.mkdir(parents=True, exist_ok=True)
    text = packed(tr)
    (out / f"{full.stem}.txt").write_text(text + "\n", encoding="utf-8")
    (out / f"{full.stem}.json").write_text(json.dumps(tr.to_json(), indent=1), encoding="utf-8")
    return TranscriptResult(True, str(full), tr.language, tr.model, len(tr.words), tr.seconds,
                            str(out / f"{full.stem}.txt"), str(out / f"{full.stem}.json"), hit,
                            text.splitlines()[:40])


@_tool
def transcribe_media(project: str, path: str, model: str = "small", language: str | None = None,
                     allow_download: bool = False) -> TranscriptResult:
    """Transcribe what is said in a video or sound file, on this computer, with each word's time, so a clip can
    be cut by words (from_words, to_words), its pauses and "um"s removed (cut_silences, cut_fillers), and the
    speaker captioned (captions). Needs the transcribe extra. Cached: the same file is never transcribed twice.

    Args:
        project: The project folder, or any folder inside it.
        path: The file, relative to the project or absolute.
        model: tiny (78 MB), base (148 MB), small (486 MB, the default), medium (1.5 GB) or large-v3 (3.1 GB).
            Larger is more accurate and slower.
        language: The spoken language as a code such as en or hi (default: detected). Give en for English, so
            "um"s are kept for cut_fillers.
        allow_download: Let it download the model; ask the user first, and say its size.
    """
    from .edit.transcribe import TranscribeError

    try:
        return _transcribe_media(project, path, model, language, _consent(allow_download))
    except TranscribeError as e:
        raise ToolError(_for_a_model(str(e))) from e


@dataclass(frozen=True)
class SyncResult:
    ok: bool
    files: list[str]
    offsets: list[float | None]  # where each file starts on the first file's clock; None where it could not be found
    confidence: list[float | None]
    problems: list[str]


@_tool
def sync_media(project: str, files: list[str]) -> SyncResult:
    """Line up recordings of one moment (several cameras, or a camera and a separate sound recorder) by their sound:
    where each file starts on the first file's clock, in seconds, with a confidence (the match's peak over the
    next-best). Use the offsets in a multicam segment, or leave them out and `check` finds the same ones.

    Args:
        project: The project folder, or any folder inside it.
        files: Two or more files, relative to the project or absolute; the first is the clock.
    """
    from .edit.load import resolve_path
    from .edit.sync import SyncError, find_offset
    from .project import find_project

    if len(files) < 2:
        raise ValueError("give at least two files to line up")
    root = find_project(Path(project).expanduser())
    paths = [resolve_path(root, f) for f in files]
    for f in paths:
        if not f.is_file():
            raise FileNotFoundError(f"no file {f}")
    offs: list[float | None] = [0.0]
    conf: list[float | None] = [None]
    problems = []
    for f in paths[1:]:
        try:
            o = find_offset(root, paths[0], f)
            offs.append(o.seconds)
            conf.append(o.confidence)
        except SyncError as e:
            offs.append(None)
            conf.append(None)
            problems.append(str(e))
    return SyncResult(not problems, [str(f) for f in paths], offs, conf, problems)


@dataclass(frozen=True)
class EditResult:
    ok: bool
    path: str
    next: str


@_tool
def new_edit(project: str, name: str, files: list[str]) -> EditResult:
    """Start edits/<name>.json from videos and images, one after another, joined by cuts. Then edit the JSON
    (or replace it with edits/<name>.py) and check it with check(project, "edit", name).

    Args:
        project: The project folder, or any folder inside it.
        name: The edit's name: letters, digits, - and _.
        files: Videos and images in order, relative to the project or absolute.
    """
    from .edit.load import new_edit as start
    from .project import find_project

    root = find_project(Path(project).expanduser())
    p = start(root, name, files, base=root)
    return EditResult(True, str(p), f"probe each file (probe_media), set start and end, then check(project, "
                                    f"'edit', {Path(p).stem!r})")


@dataclass(frozen=True)
class EditRenderResult:
    ok: bool
    video: str
    srt: str | None
    seconds: float
    size: list[int]
    sheets: list[str]
    notes: list[str]


def _render_edit(project: str, name: str, voice: str | None, confirm: Callable[[str], bool], draft: bool,
                 start: float | None, end: float | None, say: Say | None, copy: bool = False) -> EditRenderResult:
    from .edit.render import render_edit as run
    from .project import find_project

    root = find_project(Path(project).expanduser())
    r = run(root, name, voice=voice, confirm=confirm, draft=draft, start=start, end=end, say=say, copy=copy)
    return EditRenderResult(True, r.video, r.srt, r.seconds, list(r.size), r.sheets, r.notes)


@_tool
def render_edit(project: str, name: str, draft: bool = False, start: float | None = None, end: float | None = None,
                voice: str | None = None, allow_download: bool = False, copy: bool = False,
                allow_online: bool = False) -> EditRenderResult:
    """Render an edit (edits/<name>.json or .py) to out/<name>.mp4 and .srt, then write contact sheets of it to
    sheets/edit/<name>/. Check it first with check(project, "edit", name): a render refuses an edit with findings.

    Args:
        project: The project folder, or any folder inside it.
        name: The edit's name.
        draft: Render at 480p with a fast encoder, into build/edit/<name>/, to look at quickly.
        start: Render only from this second of the film (with end, a window into build/edit/<name>/).
        end: Render only up to this second of the film.
        voice: engine:voice for the narration lines, instead of the project's.
        allow_download: Let the voice download its model; ask the user first.
        copy: When the edit is one untouched clip, copy its picture instead of re-encoding it (its own quality,
            much faster); any other edit is encoded as usual, and the notes say why.
        allow_online: True only when the user has agreed that the narration text is sent to an online voice's service
            (openai, elevenlabs, sarvam, gnani, edge); without it an online voice is refused.
    """
    return _render_edit(project, name, voice, _consent(allow_download, allow_online), draft, start, end, None, copy)


@dataclass(frozen=True)
class EditExportResult:
    ok: bool
    path: str  # out/<name>.otio
    rendered: list[str]  # pieces only manimvox can draw, made into files the timeline points at
    notes: list[str]


def _export_edit(project: str, name: str, voice: str | None, confirm: Callable[[str], bool],
                 say: Say | None) -> EditExportResult:
    from .edit.otio import export_edit as run
    from .project import find_project

    r = run(find_project(Path(project).expanduser()), name, voice=voice, confirm=confirm, say=say)
    return EditExportResult(True, r.path, r.rendered, r.notes)


@_tool
def export_edit(project: str, name: str, voice: str | None = None, allow_download: bool = False,
                allow_online: bool = False) -> EditExportResult:
    """Write an edit as an OpenTimelineIO timeline, out/<name>.otio, to see and adjust it in Kdenlive, DaVinci
    Resolve or another editor that reads OTIO. Footage, episodes and plain stills are clips of their own files;
    title cards, code-made frames, graded or otherwise changed pieces and every overlay are drawn into files in
    build/edit/<name>/otio/ first. Check the edit first with check(project, "edit", name).

    Args:
        project: The project folder, or any folder inside it.
        name: The edit's name.
        voice: engine:voice for the narration lines, instead of the project's.
        allow_download: Let the voice download its model; ask the user first.
        allow_online: True only when the user has agreed that the narration text is sent to an online voice's service
            (openai, elevenlabs, sarvam, gnani, edge); without it an online voice is refused.
    """
    return _export_edit(project, name, voice, _consent(allow_download, allow_online), None)


TOOLS = (new_project, brief_questions, write_brief, draft, render, check, contact_sheet, voices, prepare_voice,
         list_blocks, add_block, join, index, package, doctor, fetch_asset, list_assets, probe_media, new_edit,
         render_edit, transcribe_media, sync_media, export_edit, experimental, gpu_status, preview_gpu_block,
         shots_status, check_shot, preview_shot, render_shot, list_presets)
# the tool for each command a skill may name; `gpu status` is gpu_status (`gpu preview`, preview_gpu_block), `shots status` is shots_status (`shots check`, check_shot; `shots presets`, list_presets; `shots preview`, preview_shot; `shots render`, render_shot) and `voices --prepare` is prepare_voice and `add --list` is list_blocks and `assets list` is list_assets and `edit new` is new_edit and `edit probe` is probe_media (with --transcribe, transcribe_media) and `edit sync` is sync_media and `edit export` is export_edit
COMMANDS = {"new": "new_project", "brief": "write_brief", "draft": "draft", "render": "render", "check": "check", "sheets": "contact_sheet", "voices": "voices",
            "add": "add_block", "join": "join", "index": "index", "package": "package", "doctor": "doctor",
            "assets": "fetch_asset", "edit": "render_edit", "experimental": "experimental",
            "gpu": "gpu_status", "shots": "shots_status"}
SHELL_ONLY = frozenset({"skills", "blocks"})  # skills installs into coding agents; blocks check runs a folder's code: neither is an agent tool
