"""Experimental features: off unless turned on, one name per feature, like uv's and ruff's preview mode.

A feature is on when the `MANIMVOX_EXPERIMENTAL` environment variable names it (names separated by commas, for a
whole machine or one shell) or a project's series.json lists it under "experimental" (for that project). An unknown
name is ignored, so a config keeps working after its feature graduates and its name is removed from FEATURES.
Agents ask the user before turning a feature on or off (the manimvox skills say so).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ENV = "MANIMVOX_EXPERIMENTAL"
KEY = "experimental"
FEATURES = {
    "gpu": "GPU layers (issue #77): WGSL shader blocks, their previews and the GPU spike",
}


class ExperimentalOff(ValueError):
    """A command needs an experimental feature that is off; the message says how to turn it on."""


def _names(raw: object) -> set[str]:
    return {n.strip() for n in raw.split(",") if n.strip()} if isinstance(raw, str) else set()


def project_features(root: Path | None) -> set[str]:
    """The names a project's series.json lists under "experimental" (none when there is no project or no key)."""
    if root is None:
        return set()
    try:
        data = json.loads((Path(root) / "series.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()  # load_project reports a broken series.json; the gate only reads it
    raw = data.get(KEY, []) if isinstance(data, dict) else []
    return {n for n in raw if isinstance(n, str)} if isinstance(raw, list) else set()


def here() -> Path | None:
    """The project the working folder is in, or None outside one (commands like the GPU spike run anywhere)."""
    from .project import ProjectError, find_project

    try:
        return find_project(Path.cwd())
    except ProjectError:
        return None


def enabled(name: str, root: Path | None = None) -> bool:
    """Whether `name` is on: in MANIMVOX_EXPERIMENTAL, or in the series.json of the project at `root`."""
    return name in _names(os.environ.get(ENV)) or name in project_features(root)


def check_names(raw: object) -> list[str]:
    """Validate series.json's "experimental" value and return it; raises ValueError when it is not a list of names."""
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise ValueError(f"'{KEY}' must be a list of feature names such as [\"gpu\"], got {raw!r}")
    return list(raw)


_warned: set[str] = set()


def require(name: str, root: Path | None = None) -> None:
    """Stop with a one-line hint when `name` is off; when it is on, say once per process that it is experimental."""
    if not enabled(name, root):
        raise ExperimentalOff(f"{FEATURES[name].split(' (')[0]} are experimental and off: set {ENV}={name}, or add "
                              f"\"{name}\" to \"{KEY}\" in series.json (`manimvox experimental on {name}`)")
    if name not in _warned:
        _warned.add(name)
        print(f"note: experimental feature '{name}' is on; it may change or go away", file=sys.stderr)


def set_feature(root: Path, name: str, on: bool) -> list[str]:
    """Turn `name` on or off in the series.json at `root`, keeping every other key, and return the new list."""
    if name not in FEATURES:
        raise ValueError(f"unknown experimental feature {name!r}; known: {', '.join(FEATURES)}")
    f = Path(root) / "series.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    names = [n for n in check_names(data.get(KEY, [])) if n != name] + ([name] if on else [])
    if names:
        data[KEY] = names
    else:
        data.pop(KEY, None)
    f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return names
