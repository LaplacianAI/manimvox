"""The voice interface every text-to-speech engine implements."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from ..confirm import ONLINE_QUESTION  # re-exported: how every online-voice question starts

DEFAULT_VOICE = "kokoro:af_heart"


class VoiceError(Exception):
    """A voice cannot be used as asked. Never answered by switching voices silently."""


def installed_by_uv_tool(prefix: str | None = None) -> bool:
    """True when this manimvox runs from a `uv tool install` environment: uv leaves a receipt in it."""
    return (Path(prefix or sys.prefix) / "uv-receipt.toml").is_file()


def install_hint(extra: str, prefix: str | None = None) -> str:
    """How to add an extra, with the installer manimvox came from: uv's --force reinstalls with it (pip adds it
    in place), and naming kokoro keeps the default voice."""
    wanted = "kokoro" if extra == "kokoro" else f"kokoro,{extra}"
    if installed_by_uv_tool(prefix):
        return f'uv tool install --force "manimvox[{wanted}]"'
    return f'pip install "manimvox[{wanted}]"'


class EngineNotInstalled(VoiceError):
    def __init__(self, engine: str, extra: str):
        super().__init__(f"voice engine '{engine}' is not installed: {install_hint(extra)}")
        self.engine, self.extra = engine, extra


class UnknownEngine(VoiceError):
    pass


class OnlineNotAllowed(VoiceError):
    """An online voice would send the narration text to its service, and nobody agreed to that."""

    def __init__(self, spec: VoiceSpec, service: str):
        super().__init__(f"narration not sent: {spec} sends the narration text to {service}; ask the user, then "
                         "rerun with --yes (or set MANIMVOX_ALLOW_ONLINE=1), or choose an offline voice such as "
                         "kokoro:af_heart")
        self.spec, self.service = spec, service


def agree_online(engine: VoiceEngine, spec: VoiceSpec, confirm) -> None:
    """Go on only when nothing leaves the machine, or the user agreed to send the narration text to the service."""
    if engine.online and not confirm(f"{ONLINE_QUESTION} {engine.online} ({spec})?"):
        raise OnlineNotAllowed(spec, engine.online)


@dataclass(frozen=True)
class VoiceSpec:
    engine: str
    voice: str

    def __str__(self) -> str:
        return f"{self.engine}:{self.voice}"


def parse_voice(spec: str) -> VoiceSpec:
    s = (spec or "").strip()
    if s and ":" not in s:
        return VoiceSpec("kokoro", s)  # explainer-playlist projects stored bare Kokoro ids
    engine, _, voice = s.partition(":")
    if not engine.strip() or not voice.strip():
        raise VoiceError(f"voice '{spec}' must be engine:voice, e.g. {DEFAULT_VOICE}")
    return VoiceSpec(engine.strip().lower(), voice.strip())


def resolve_voice(flag: str | None, project_voice: str | None, env: Mapping[str, str]) -> VoiceSpec:
    for s in (flag, project_voice, env.get("MANIMVOX_VOICE"), DEFAULT_VOICE):
        if s and s.strip():
            return parse_voice(s)
    raise AssertionError("unreachable: DEFAULT_VOICE is set")


class EngineStatus(NamedTuple):
    ready: bool
    detail: str


class VoiceEngine:
    """What every engine provides. Subclasses override what differs; the defaults suit an offline engine."""

    name: str = ""
    extra: str | None = None  # the pip extra that installs it
    licence: str = ""
    default_voice: str = ""  # used by `voices --prepare ENGINE` with no voice
    online: str = ""  # the service that receives narration text; "" when nothing leaves the machine
    noncommercial: bool = False  # the model's licence forbids commercial use

    def status(self) -> EngineStatus:
        raise NotImplementedError

    def voices(self) -> list[str]:
        return []

    def describe_voices(self) -> list[tuple[str, str]]:
        return [(v, "") for v in self.voices()]

    def prepare(self, voice: str, confirm: Callable[[str], bool], root: Path) -> None:
        """Everything a render needs, checked before Manim starts. May ask (download) through `confirm`.
        prepare() checks the voice exists, for every engine: a misspelt voice is refused here, not inside Manim."""
        return

    def synth(self, text: str, voice: str, speed: float, out: Path) -> None:
        """Write a mono 16-bit WAV of `text` to `out`. Runs inside Manim (cwd = project root); never prompts."""
        raise NotImplementedError

    def speed_range(self, voice: str) -> tuple[float, float] | None:
        """The lowest and highest `speed` this voice accepts, or None when any speed above 0 works."""
        return None

    def voice_key(self, voice: str) -> str:
        """What the audio cache keys on. Cloning engines hash the recording so a new one is not served stale lines."""
        return voice


def clone_path(voice: str) -> str | None:
    """The speaker path in a parsed `clone=<path>` voice (stripped, may be empty), or None for any other voice."""
    return voice[len("clone="):].strip() if voice.startswith("clone=") else None


def clone_reference(voice: str, root: Path | None = None) -> Path:
    """`clone=path/to/speaker.wav` -> that file. A relative path is taken from `root` (default: the working directory)."""
    raw = clone_path(voice)
    if raw is None:
        raise VoiceError(f"a cloning voice is written clone=<speaker.wav>, got '{voice}'")
    if not raw:
        raise VoiceError("clone= needs a path to a short recording of the speaker (6-30 s WAV)")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = (Path(root) if root else Path.cwd()) / p
    if not p.is_file():
        raise VoiceError(f"speaker recording not found: {p}")
    return p
