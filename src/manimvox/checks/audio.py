"""Audio check: every narration line must be audible in the final file. Frames cannot show a dropped line."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import av
import numpy as np

from .._media import open_media

RATE = 8000
SILENT_RMS = 60  # of 32768; speech sits in the thousands
PACE_MAX = 175  # words a minute; above this, narration sounds rushed
PACE_TARGET = 165  # words a minute the suggested speed aims for
_CUE = re.compile(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)\n(.+?)(?:\n\n|\Z)", re.DOTALL)


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


@dataclass
class AudioReport:
    total: int
    silent: list[Cue] = field(default_factory=list)
    error: str | None = None
    pace: float | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and not self.silent

    def __str__(self) -> str:
        if self.error:
            return f"audio check: FAILED  {self.error}"
        if not self.silent:
            return f"audio check: ok  ({self.total} lines, all audible)"
        rows = [f"audio check: FAILED  {len(self.silent)} of {self.total} lines are silent"]
        for c in self.silent:
            rows.append(f"    {int(c.start) // 60}:{int(c.start) % 60:02d}-{int(c.end) // 60}:{int(c.end) % 60:02d}"
                        f"  {c.text[:78]}")
        return "\n".join(rows)


def read_cues(srt: Path) -> list[Cue]:
    out = []
    for m in _CUE.finditer(Path(srt).read_text(encoding="utf-8")):
        g = [int(x) for x in m.groups()[:8]]
        out.append(Cue(g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000,
                       g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000, " ".join(m.group(9).split())))
    return out


def words_per_minute(cues: list[Cue]) -> float | None:
    """Speech rate: words in the cues divided by the time they cover, in minutes."""
    words = 0
    seconds = 0.0
    for c in cues:
        words += len(c.text.split())
        seconds += (c.end - c.start)
    if seconds == 0:
        return None
    return (words/seconds)*60


def suggested_speed(speed: float, pace: float) -> float:
    """The `speed` that brings `pace` (words a minute at `speed`) to PACE_TARGET, to two decimals."""
    return round(speed * PACE_TARGET / pace, 2)


def pace_warning(pace: float, speed: float, allowed: tuple[float, float] | None, voice: str) -> str | None:
    """A warning above PACE_MAX with the speed to set, kept inside the speeds `voice` accepts (`allowed`):
    a suggestion the voice refuses would only make the next render fail."""
    if pace <= PACE_MAX:
        return None
    head = f"warning: faster than {PACE_MAX} words a minute"
    want = suggested_speed(speed, pace)
    lowest = allowed[0] if allowed else 0.0
    if want >= lowest:
        return f"{head}; lower speed in series.json to {want}"
    if lowest < speed:
        return f"{head}; lower speed in series.json to {lowest}, the slowest {voice} allows ({want} would reach {PACE_TARGET})"
    return f"{head}; speed is already {speed}, the slowest {voice} allows; shorten the narration or use another voice"


def _pcm(video: Path) -> np.ndarray | None:
    with open_media(video) as c:
        if not c.streams.audio:
            return None
        res = av.AudioResampler(format="s16", layout="mono", rate=RATE)
        chunks = []
        for frame in c.decode(c.streams.audio[0]):
            for f in res.resample(frame):
                chunks.append(f.to_ndarray().reshape(-1))
        for f in res.resample(None):
            chunks.append(f.to_ndarray().reshape(-1))
    return np.concatenate(chunks).astype(np.float64) if chunks else np.zeros(0)


def check_audio(video: Path, srt: Path) -> AudioReport:
    if not Path(srt).exists():
        return AudioReport(0, error=f"no subtitles at {srt}; render writes them beside the video")
    cues = read_cues(srt)
    if not Path(video).exists():
        return AudioReport(len(cues), error=f"no video at {video}; run manimvox render first")
    try:
        pcm = _pcm(video)
    except (av.error.FFmpegError, OSError) as e:
        return AudioReport(len(cues), error=f"cannot read {Path(video).name}: {e}")
    if pcm is None:
        return AudioReport(len(cues), error=f"{Path(video).name} has no audio track")
    silent = []
    for c in cues:
        span = pcm[int((c.start + 0.15) * RATE):int((c.end - 0.15) * RATE)]
        rms = float(np.sqrt((span ** 2).mean())) if len(span) else 0.0
        if rms < SILENT_RMS:
            silent.append(c)
    return AudioReport(len(cues), silent, pace=words_per_minute(cues))
