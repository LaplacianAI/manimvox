"""series.json → "post": the music bed, captions and end card that `render` adds after Manim, and the GPU layers it
draws under Manim's picture (experimental)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

KEYS = ("music", "music_db", "duck_db", "captions", "end_card", "card_seconds", "gpu")
GPU_KEYS = ("enabled", "renderer", "text", "bloom", "grain", "vignette")
TEXT_MODES = ("crisp", "soft")


class PostError(Exception):
    """A post step could not run: a missing or unreadable file, or nothing to work on."""


@dataclass(frozen=True)
class GpuOptions:
    """post.gpu: draw the episode's GPU layers (`self.gpu(...)`) and the built-in effects. Needs the experimental
    feature "gpu". `renderer` is a name `manimvox gpu status` lists, or "auto"; it is checked when a render starts.
    `text`: "crisp" keeps Manim's picture on top and untouched by every layer and effect; "soft" puts over and post
    layers and the effects on top of it too. `bloom`, `grain`, `vignette`: 0 (off, the default) to 1."""

    enabled: bool = False
    renderer: str = "auto"
    text: str = "crisp"
    bloom: float = 0.0
    grain: float = 0.0
    vignette: float = 0.0

    @property
    def effects(self) -> dict[str, float]:
        """The built-in effects that are on, by name."""
        return {k: v for k, v in (("bloom", self.bloom), ("grain", self.grain), ("vignette", self.vignette)) if v > 0}


@dataclass(frozen=True)
class PostOptions:
    music: Path | None = None  # relative to the project root, as written in series.json
    music_db: float = -16.0  # the music's level where nobody speaks
    duck_db: float = -12.0  # a further cut while the narration speaks
    captions: str = "srt"  # "srt": ship out/<stem>.srt; "burn": also draw them into the picture
    end_card: tuple[str, ...] = ()
    card_seconds: float = 3.0
    gpu: GpuOptions = GpuOptions()

    @property
    def active(self) -> bool:
        return self.music is not None or self.captions == "burn" or bool(self.end_card)


def _number(raw: dict, key: str, default: float, lo: float, hi: float, where: str = "post") -> float:
    v = raw.get(key, default)
    try:
        ok = not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi
    except OverflowError:  # an integer too large for a float is out of range, not a crash
        ok = False
    if not ok:
        raise ValueError(f"{where}.{key} must be a number from {lo:g} to {hi:g}, got {v!r}")
    return float(v)


def parse_post(raw: object) -> PostOptions:
    """series.json's "post" object, checked. Raises ValueError naming the bad key."""
    if raw is None:
        return PostOptions()
    if not isinstance(raw, dict):
        raise ValueError(f"'post' must be an object, got {raw!r}")  # noqa: TRY004 - callers catch ValueError
    unknown = sorted(set(raw) - set(KEYS))
    if unknown:
        raise ValueError(f"'post' has unknown key {unknown[0]!r} (known: {', '.join(KEYS)})")
    music = raw.get("music")
    if music is not None and (not isinstance(music, str) or not music.strip()):
        raise ValueError("post.music must be the path of an audio file, relative to the project")
    captions = raw.get("captions", "srt")
    if captions not in ("srt", "burn"):
        raise ValueError(f'post.captions must be "srt" or "burn", got {captions!r}')
    card = raw.get("end_card", [])
    if isinstance(card, str):
        card = [card]
    if not (isinstance(card, list) and len(card) <= 4
            and all(isinstance(s, str) and s.strip() and len(s) <= 80 for s in card)):
        raise ValueError("post.end_card must be a list of up to 4 lines of text, each at most 80 characters")
    return PostOptions(
        gpu=parse_gpu(raw.get("gpu")),
        music=Path(music) if music else None,
        music_db=_number(raw, "music_db", -16.0, -60, 0),
        duck_db=_number(raw, "duck_db", -12.0, -60, 0),
        captions=captions,
        end_card=tuple(card),
        card_seconds=_number(raw, "card_seconds", 3.0, 1, 10),
    )


def parse_gpu(raw: object) -> GpuOptions:
    """post.gpu, checked: {"enabled": bool, "renderer": str, "text": "crisp" | "soft", "bloom" | "grain" |
    "vignette": 0..1}. Raises ValueError naming the bad key."""
    if raw is None:
        return GpuOptions()
    if not isinstance(raw, dict):
        raise ValueError(f"post.gpu must be an object, got {raw!r}")  # noqa: TRY004 - callers catch ValueError
    unknown = sorted(set(raw) - set(GPU_KEYS))
    if unknown:
        raise ValueError(f"post.gpu has unknown key {unknown[0]!r} (known: {', '.join(GPU_KEYS)})")
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError(f"post.gpu.enabled must be true or false, got {enabled!r}")  # noqa: TRY004 - callers catch ValueError
    renderer = raw.get("renderer", "auto")
    if not isinstance(renderer, str) or not renderer.strip():
        raise ValueError(f"post.gpu.renderer must be a renderer name from `manimvox gpu status`, or \"auto\", got "
                         f"{renderer!r}")
    text = raw.get("text", "crisp")
    if text not in TEXT_MODES:
        raise ValueError(f"post.gpu.text must be \"crisp\" or \"soft\", got {text!r}")
    amounts = {k: _number(raw, k, 0.0, 0, 1, "post.gpu") for k in ("bloom", "grain", "vignette")}
    return GpuOptions(enabled, renderer.strip(), text, **amounts)
